"""Check the saved image service without changing artwork, settings or hardware."""
from __future__ import annotations

import hashlib
import io
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
sys.path[:0]=[str(ROOT),str(ROOT/'.vendor'),str(ROOT/'.vendor_v55')]
from PIL import Image
from writer3.poetry_ai import HTTP_USER_AGENT,NoRedirect,http_error_message
from writer3.poetry_media import WorkflowStore,image_request


def main():
    target=ROOT.parent/'核验记录/图像API修复'
    target.mkdir(parents=True,exist_ok=True)
    settings=WorkflowStore(ROOT.parent/'工作记录/创作流程设置.json').settings('image')
    from urllib.parse import urlsplit,urlunsplit
    parsed=urlsplit(settings.endpoint())
    models=urlunsplit((parsed.scheme,parsed.netloc,parsed.path.removesuffix('/images/generations')+'/models','',''))
    report={'endpoint':settings.endpoint(),'model':settings.model,'user_agent':HTTP_USER_AGENT,
            'settings_changed':False,'real_hardware_opened':False}
    began=time.monotonic()
    try:
        request=urllib.request.Request(models,headers={'Authorization':'Bearer '+settings.api_key,
            'Accept':'application/json','User-Agent':HTTP_USER_AGENT})
        try:
            with urllib.request.build_opener(NoRedirect()).open(request,timeout=30) as response:
                listing=json.loads(response.read(2_000_000))
                report['models_http_status']=response.status
                report['configured_model_available']=settings.model in [item.get('id') for item in listing['data']]
        except urllib.error.HTTPError as exc:
            raise ValueError(http_error_message(exc,'图像')) from None
        print('模型查询通过；正在调用真实图像接口…',flush=True)
        png=image_request(settings,'纯白背景的极简写意白描：一根细曲线作竹枝，三片狭长竹叶只勾简洁外形，不画叶脉、竹节或内部平行线。总共约8条清楚均匀的细黑线，大幅留白。不要写实细节、纹理、毛刺、文字、印章、边框、灰度、阴影或大块涂黑。',240)
        (target/'画稿.png').write_bytes(png)
        with Image.open(io.BytesIO(png)) as image:
            report.update(image_dimensions=list(image.size),image_bytes=len(png),image_sha256=hashlib.sha256(png).hexdigest())
        report['live_image_provider_verified']=True
    except Exception as exc:
        # Production transport has deliberately bounded, body-free errors.
        report.update(live_image_provider_verified=False,error=str(exc).replace(settings.api_key,'[hidden]') if settings.api_key else str(exc))
    report['seconds']=round(time.monotonic()-began,3)
    (target/'真实接口验收.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False),flush=True)
    if not report['live_image_provider_verified']:raise SystemExit(1)


if __name__=='__main__':main()
