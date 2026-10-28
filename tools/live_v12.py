"""Exercise the installed subscription with 5.5.3's real image pipeline."""
import json
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
for name in ('.vendor','.vendor_v55'):
    sys.path.insert(0,str(ROOT/name))
from writer3.codex_provider import CodexTransport,list_models
from writer3.poetry_ai import AISettings,generate_scene
from writer3.poetry_media import ImageSettings
from writer3.poetry import check_glyphs,poem_text,poetry_setup,layout_parameters,composition_context,integrated_frame,compose,save_bundle

target=ROOT.parent/'验收记录/真实Codex图像'
target.mkdir(parents=True,exist_ok=True)
began=time.monotonic()
status={'ok':False,'hardware_executed':False,'artistic_acceptance':False}
def save():
    (target/'live_report.json').write_text(json.dumps(status,ensure_ascii=False,indent=2),encoding='utf-8')
try:
    catalog=list_models(target,30)
    model=next((m['model'] for m in catalog['models'] if m.get('isDefault')),catalog['models'][0]['model'])
    status.update(model=model,model_discovery=True);save();print('MODEL',model,flush=True)
    transport=CodexTransport(workdir=target)
    settings=AISettings('codex-cli://local',model,'',True,16384,'codex_cli')
    answer=json.loads(transport(settings,[{'role':'user','content':'{"operation":"integration_probe","task":"返回JSON：ok为true，message为订阅接入成功"}'}],120))
    status['text_inference']=answer.get('ok') is True;save();print('TEXT',status['text_inference'],flush=True)
    class RecordedTransport:
        def __call__(self,*args):return transport(*args)
        def image_request(self,*args,**kwargs):
            data=transport.image_request(*args,**kwargs)
            (target/'实际模型画稿.png').write_bytes(data)
            status['image_inference']=True;save();print('IMAGE saved',flush=True)
            return data
    active=RecordedTransport()
    raw='春江水暖鸭先知';text=poem_text(raw);setup=poetry_setup()
    graphics=ROOT/'data/graphics.txt';glyphs=check_glyphs(text,graphics)
    context=composition_context(text,setup,glyphs)
    context['paper_scale']=integrated_frame(layout_parameters(text,setup,glyphs))[2]
    scene,report=generate_scene(raw,settings,progress=lambda m:print(m,flush=True),budget=900,
        transport=active,image_transport=active.image_request,mode='image',image_settings=ImageSettings(),
        vision_settings=settings,design_context=context)
    work=compose(raw,scene,setup,graphics);save_bundle(work,target,report)
    status.update(ok=True,full_image_pipeline=True,quality=report.get('quality'),
                  prompt_version=report.get('prompt_version'),painting_paths=len(scene['paths']))
except Exception as exc:
    status['error']=str(exc);print('FAILED',str(exc),flush=True)
finally:
    status['seconds']=round(time.monotonic()-began,3);save()
    print(json.dumps(status,ensure_ascii=False),flush=True)
if not status['ok']:raise SystemExit(1)
