"""Generate an isolated real Moxing AI 2.0 candidate through the workbench route."""
import json
import sys
import time
from pathlib import Path

source=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(source))
for vendor in ('.vendor','.vendor_v55'):sys.path.insert(0,str(source/vendor))
from writer3.codex_provider import CodexTransport,list_models
from writer3.poetry_ai import AISettings,generate_scene
from writer3.poetry import check_glyphs,compose,layout_parameters,poetry_setup,save_bundle
from writer3.text_v42 import paper_context
from writer3.gfont_source import listing
from writer3.moxing2_engine import flatten

target=source.parent/'验收记录/墨行AI2接入_20261025/真实模型候选'
target.mkdir(parents=True,exist_ok=True)
status={'ok':False,'generation_mode':'moxing2','hardware_executed':False,'artistic_acceptance':False}
began=time.monotonic()
try:
    catalog=list_models(target,30)
    model=next((m['model'] for m in catalog['models'] if m.get('isDefault')),catalog['models'][0]['model'])
    settings=AISettings('codex-cli://local',model,'',True,16384,'codex_cli')
    text='春江水暖鸭先知';setup=poetry_setup()
    font=next(r['path'] for r in listing() if r['name']=='毛笔楷书3500')
    glyphs=check_glyphs(text,font)
    context=paper_context(text,layout_parameters(text,setup,glyphs))
    scene,report=generate_scene(text,settings,transport=CodexTransport(workdir=target),mode='moxing2',
                               design_context=context,moxing_complexity='简练',
                               progress=lambda message:print(message,flush=True))
    work=compose(text,scene,setup,font)
    save_bundle(work,target,report)
    (target/'墨行原始配画.json').write_text(json.dumps(report['moxing_scene'],ensure_ascii=False,indent=2),encoding='utf-8')
    from PIL import Image,ImageDraw
    image=Image.new('RGB',(1000,1000),'white');draw=ImageDraw.Draw(image)
    for stroke in report['moxing_scene']['strokes']:
        draw.line(flatten(stroke['d']),fill='black',width=3)
    image.save(target/'墨行原始轨迹.png')
    status.update(ok=True,model=model,prompt_version=report['prompt_version'],attempts=report['attempts'],
                  paths=len(scene['paths']),commands=sum(len(p['commands']) for p in scene['paths']),
                  quality=report['quality'],gfont_sha256=work['glyph_source_sha256'])
except Exception as exc:
    status['error']=str(exc)
finally:
    status['seconds']=round(time.monotonic()-began,3)
    (target/'live_report.json').write_text(json.dumps(status,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(status,ensure_ascii=False),flush=True)
if not status['ok']:raise SystemExit(1)
