"""Independent encrypted model roles and bounded compatible image transports."""
from __future__ import annotations

import base64
import io
import json
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass,field
from pathlib import Path

from .poetry_ai import AISettings,NoRedirect,HTTP_USER_AGENT,http_error_message
from .poetry_providers import protect,unprotect
from .poetry_machine import DEFAULT_DETAIL_MM,detail_value


@dataclass
class ImageSettings:
    base_url:str=''
    model:str=''
    api_key:str=field(default='',repr=False)
    size:str='1024x1536'
    quality:str=''
    edits:bool=False
    auth_mode:str='api_key'

    def endpoint(self,edit=False):
        if self.auth_mode=='codex_cli':
            if not self.model.strip():raise ValueError('请先获取并选择 Codex 模型')
            return 'codex-cli://image-generation'
        AISettings(self.base_url,self.model,self.api_key).endpoint()
        base=self.base_url.strip().rstrip('/')
        for suffix in ('/images/generations','/images/edits','/chat/completions'):
            if base.endswith(suffix):base=base[:-len(suffix)]
        return base+('/images/edits' if edit else '/images/generations')


class WorkflowStore:
    def __init__(self,path):
        self.path=Path(path)
        self.value={'schema':'poetry-workflow/1','mode':'text','image':{},'vision':{},'detail_mm':DEFAULT_DETAIL_MM,'moxing_complexity':'标准'}
        if self.path.exists():
            value=json.loads(self.path.read_text(encoding='utf-8'))
            if value.get('schema')!='poetry-workflow/1':raise ValueError('创作流程配置版本不符')
            self.value.update(value)

    def settings(self,role):
        data=dict(self.value.get(role,{}))
        data['api_key']=unprotect(data.pop('api_key_protected',''))
        return ImageSettings(**data) if role=='image' else AISettings(**data)

    def save(self,mode,image,vision,detail_mm=None,moxing_complexity=None):
        from dataclasses import asdict
        if mode not in ('text','image','moxing2'):raise ValueError('生成方案无效')
        complexity=self.value.get('moxing_complexity','标准') if moxing_complexity is None else moxing_complexity
        if complexity not in ('简练','标准','细致'):raise ValueError('墨行生图细节无效')
        value={'schema':'poetry-workflow/1','mode':mode,'detail_mm':detail_value(self.value.get('detail_mm',DEFAULT_DETAIL_MM) if detail_mm is None else detail_mm),'moxing_complexity':complexity}
        for role,settings in (('image',image),('vision',vision)):
            data=asdict(settings);data['api_key_protected']=protect(data.pop('api_key'))
            value[role]=data
        self.path.parent.mkdir(parents=True,exist_ok=True)
        tmp=self.path.with_suffix('.tmp');tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(self.path)
        self.value=value


def _read(request,remaining,limit=32_000_000):
    # Identify this application: some gateways reject urllib's default agent.
    # Apply to both API calls and the subsequent image-storage download.
    request.add_header('User-Agent',HTTP_USER_AGENT)
    try:
        with urllib.request.build_opener(NoRedirect()).open(request,timeout=max(.1,min(remaining,240))) as response:
            data=response.read(limit+1)
        if len(data)>limit:raise ValueError('图像响应超过大小上限')
        return data
    except urllib.error.HTTPError as exc:
        raise ValueError(http_error_message(exc,'图像')) from None
    except (urllib.error.URLError,OSError,TimeoutError):
        raise ValueError('图像服务连接失败或超时') from None


def image_request(settings,prompt,remaining,source=None):
    edit=source is not None and settings.edits
    headers={'Accept':'application/json'}
    if settings.api_key:headers['Authorization']='Bearer '+settings.api_key.strip()
    fields={'model':settings.model,'prompt':prompt,'n':1}
    if settings.size:fields['size']=settings.size
    if settings.quality:fields['quality']=settings.quality
    if edit:
        boundary='BrushPoetry'+uuid.uuid4().hex;body=bytearray()
        for key,value in fields.items():
            body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="draft.png"\r\nContent-Type: image/png\r\n\r\n'.encode())
        body.extend(source);body.extend(f'\r\n--{boundary}--\r\n'.encode())
        headers['Content-Type']='multipart/form-data; boundary='+boundary
    else:
        body=json.dumps(fields,ensure_ascii=False).encode('utf-8');headers['Content-Type']='application/json'
    raw=_read(urllib.request.Request(settings.endpoint(edit),data=bytes(body),headers=headers,method='POST'),remaining)
    try:
        if settings.api_key and settings.api_key.encode() in raw:raise ValueError('图像响应含凭据，已拒绝')
        item=json.loads(raw)['data'][0]
        if item.get('b64_json'):
            data=base64.b64decode(item['b64_json'],validate=True)
        else:
            url=item['url'];parsed=urllib.parse.urlsplit(url)
            if parsed.scheme!='https' and not (parsed.scheme=='http' and parsed.hostname in ('localhost','127.0.0.1','::1')):
                raise ValueError('图像下载地址须为HTTPS或本机测试地址')
            # Never forward provider Authorization to the image storage host.
            data=_read(urllib.request.Request(url,headers={'Accept':'image/*'}),remaining)
        from PIL import Image
        with Image.open(io.BytesIO(data)) as image:
            if image.width*image.height>16_000_000:raise ValueError('画稿像素过大')
            image.load();output=io.BytesIO();image.convert('RGB').save(output,format='PNG')
        return output.getvalue()
    except (KeyError,IndexError,TypeError,OSError,json.JSONDecodeError,base64.binascii.Error):
        raise ValueError('图像接口未返回可用的data[0].b64_json或url画稿') from None


def effective_roles(settings,image,vision):
    if settings.auth_mode!='codex_cli':return image,vision
    from dataclasses import replace
    return replace(image or ImageSettings(),base_url='codex-cli://local',model=settings.model,api_key='',edits=True,auth_mode='codex_cli'),settings
