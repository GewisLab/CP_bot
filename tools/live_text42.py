"""Save one real subscription text-only candidate and its actual gfont paths."""
import json
import sys
import time
from pathlib import Path

source=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(source))
for name in ('.vendor','.vendor_v55'):sys.path.insert(0,str(source/name))
from writer3.codex_provider import CodexTransport,list_models
from writer3.poetry_ai import AISettings,generate_scene
from writer3.poetry import compose,check_glyphs,layout_parameters,poetry_setup,save_bundle
from writer3.text_v42 import paper_context
from writer3.gfont_source import listing

target=source.parent/'验收记录/4.2文本真实Codex'
target.mkdir(parents=True,exist_ok=True)
status={'ok':False,'generation_mode':'text','hardware_executed':False,'artistic_acceptance':False}
began=time.monotonic()
try:
    catalog=list_models(target,30)
    model=next((m['model'] for m in catalog['models'] if m.get('isDefault')),catalog['models'][0]['model'])
    settings=AISettings('codex-cli://local',model,'',True,16384,'codex_cli')
    text='春江水暖鸭先知';setup=poetry_setup()
    font=next(r['path'] for r in listing() if r['name']=='毛笔楷书3500')
    glyphs=check_glyphs(text,font)
    context=paper_context(text,layout_parameters(text,setup,glyphs))
    transport=CodexTransport(workdir=target)
    scene,report=generate_scene(text,settings,transport=transport,mode='text',design_context=context,
                               progress=lambda m:print(m,flush=True))
    work=compose(text,scene,setup,font)
    save_bundle(work,target,report)
    status.update(ok=True,model=model,prompt_version=report['prompt_version'],
                  schema=scene['schema'],attempts=report['attempts'],paths=len(scene['paths']),
                  commands=sum(len(p['commands']) for p in scene['paths']),
                  quality=report['quality'],gfont_sha256=work['glyph_source_sha256'])
except Exception as exc:
    status['error']=str(exc)
finally:
    status['seconds']=round(time.monotonic()-began,3)
    (target/'live_report.json').write_text(json.dumps(status,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(status,ensure_ascii=False),flush=True)
if not status['ok']:raise SystemExit(1)
