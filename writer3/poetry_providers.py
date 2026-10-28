"""Provider profiles with per-Windows-user encrypted credentials."""
from __future__ import annotations

import base64
import copy
import ctypes
import json
import os
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from .poetry_ai import AISettings

PRESETS = {
    'deepseek': {'name':'DeepSeek','base_url':'https://api.deepseek.com',
                 'model':'deepseek-flash','models':['deepseek-flash','deepseek-v4-pro']},
    'qwen': {'name':'阿里云百炼 / 通义千问','base_url':'https://dashscope.aliyuncs.com/compatible-mode/v1',
             'model':'qwen3.8-max','models':['qwen3.8-max','qwen-plus']},
    'kimi': {'name':'月之暗面 / Kimi','base_url':'https://api.moonshot.cn/v1',
             'model':'kimi-k3','models':['kimi-k3']},
    'openai': {'name':'OpenAI','base_url':'https://api.openai.com/v1','model':'','models':[]},
    'openai_chatgpt': {'name':'OpenAI · Codex 订阅（文字 / 图像）',
                       'base_url':'codex-cli://local','model':'','models':[]},
    'custom': {'name':'自定义 / OpenAI兼容','base_url':'','model':'','models':[]},
}


def _crypt(data, decrypt=False):
    if os.name!='nt':raise ValueError('保存密钥需要Windows账户加密支持')
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]
    buffer=ctypes.create_string_buffer(data)
    source=Blob(len(data),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)))
    destination=Blob()
    crypto=ctypes.WinDLL('crypt32',use_last_error=True)
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
    if decrypt:
        operation=crypto.CryptUnprotectData
        operation.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
        ok=operation(ctypes.byref(source),None,None,None,None,1,ctypes.byref(destination))
    else:
        operation=crypto.CryptProtectData
        operation.argtypes=[ctypes.POINTER(Blob),wintypes.LPCWSTR,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
        ok=operation(ctypes.byref(source),'BrushPoetry provider key',None,None,None,1,ctypes.byref(destination))
    if not ok:raise ValueError('Windows账户密钥加密/解密失败，请在当前账户重新填写API Key')
    try:return ctypes.string_at(destination.data,destination.size)
    finally:kernel.LocalFree(destination.data)


def protect(key):
    return 'dpapi-user:'+base64.b64encode(_crypt(key.encode('utf-8'))).decode('ascii') if key else ''


def unprotect(value):
    if not value:return ''
    if not isinstance(value,str) or not value.startswith('dpapi-user:'):raise ValueError('密钥存储格式不符')
    try:return _crypt(base64.b64decode(value.split(':',1)[1],validate=True),True).decode('utf-8')
    except (UnicodeError,ValueError) as exc:raise ValueError('无法读取已保存密钥，请在本机重新填写') from exc


class ProviderStore:
    def __init__(self,path,legacy=None):
        self.path=Path(path);self.selected='openai_chatgpt';self.profiles={};self.notice=''
        if self.path.exists():
            try:
                value=json.loads(self.path.read_text(encoding='utf-8'))
                if value.get('schema')!='poetry-providers/1' or not isinstance(value.get('profiles'),dict):raise ValueError()
                self.profiles=value['profiles'];self.selected=value.get('selected','deepseek')
            except (ValueError,OSError):
                raise ValueError('模型商配置文件无法读取，请保留文件后重新配置') from None
        elif legacy and Path(legacy).exists():
            value=json.loads(Path(legacy).read_text(encoding='utf-8'))
            host=urlsplit(value.get('base_url','')).hostname
            provider=next((key for key,p in PRESETS.items() if host and urlsplit(p['base_url']).hostname==host),'custom')
            self.selected=provider
            self.profiles[provider]={k:v for k,v in value.items() if k in ('base_url','model','json_mode','max_output_tokens')}
        if self.selected not in self.ids():self.selected='openai_chatgpt'

    def ids(self):return list(dict.fromkeys([*PRESETS,*self.profiles]))

    def profile(self,identity=None):
        identity=identity or self.selected
        value=copy.deepcopy(PRESETS.get(identity,{'name':'自定义模型商','base_url':'','model':'','models':[]}))
        value.update(copy.deepcopy(self.profiles.get(identity,{})))
        value.setdefault('json_mode',True);value.setdefault('max_output_tokens',16384)
        try:value['api_key']=unprotect(value.pop('api_key_protected',''))
        except ValueError:
            value['api_key']='';self.notice='已保存密钥无法在当前Windows账户解密，请重新填写。'
        return value

    def save(self,identity,settings,name=None):
        if not isinstance(settings,AISettings):raise ValueError('模型商设置无效')
        if not 1024<=settings.max_output_tokens<=65536:raise ValueError('最大输出须在1024–65536 tokens之间')
        if identity=='openai_chatgpt' and settings.api_key.strip():
            raise ValueError('ChatGPT 登录模式不填写 API Key')
        value={'name':name or self.profile(identity)['name'],'base_url':settings.base_url.strip(),
               'model':settings.model.strip(),'json_mode':bool(settings.json_mode),
               'max_output_tokens':settings.max_output_tokens,'api_key_protected':protect(settings.api_key.strip())}
        # Commit profiles and the selection atomically, even for partial drafts.
        profiles=copy.deepcopy(self.profiles);profiles[identity]=value
        payload={'schema':'poetry-providers/1','selected':identity,'profiles':profiles}
        self.path.parent.mkdir(parents=True,exist_ok=True)
        tmp=self.path.with_suffix('.tmp');tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(self.path)
        self.profiles=profiles;self.selected=identity

    def add_custom(self,name):
        name=name.strip()
        if not name or len(name)>50:raise ValueError('自定义模型商名称须为1–50个字符')
        identity='custom-'+uuid.uuid4().hex[:12]
        self.save(identity,AISettings('','',''),name)
        return identity
