"""Real-provider style/scale check, writing only an isolated verification bundle."""
from __future__ import annotations
import argparse,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
sys.path[:0]=[str(ROOT),str(ROOT/'.vendor'),str(ROOT/'.vendor_v55')]
from writer3.poetry import poetry_setup,check_glyphs,composition_context,integrated_frame,layout_parameters,compose,save_bundle
from writer3.poetry_ai import AISettings,generate_scene
from writer3.poetry_media import WorkflowStore
from writer3.poetry_providers import ProviderStore
from writer3.model import Setup


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--mode',choices=('text','image'),default='text');parser.add_argument('--poem',default='清风竹影');args=parser.parse_args()
    records=ROOT.parent/'工作记录';target=ROOT.parent/'核验记录/写意实用化'/args.mode;target.mkdir(parents=True,exist_ok=True)
    profile=ProviderStore(records/'模型商配置.json').profile();settings=AISettings(profile['base_url'],profile['model'],profile['api_key'],profile['json_mode'],profile['max_output_tokens'])
    roles=WorkflowStore(records/'创作流程设置.json');saved=records/'位置与笔高.json'
    setup=poetry_setup(Setup.load(saved)) if saved.exists() else poetry_setup()
    glyphs=check_glyphs(args.poem,ROOT/'data/graphics.txt');context=composition_context(args.poem,setup,glyphs)
    context['paper_scale']=integrated_frame(layout_parameters(args.poem,setup,glyphs))[2]
    began=time.monotonic()
    scene,report=generate_scene(args.poem,settings,budget=300,design_context=context,mode=args.mode,
        image_settings=roles.settings('image') if args.mode=='image' else None,vision_settings=roles.settings('vision') if args.mode=='image' else None,
        detail_mm=roles.value['detail_mm'],progress=lambda message:print(message,flush=True))
    try:
        work=compose(args.poem,scene,setup,ROOT/'data/graphics.txt');save_bundle(work,target,report);report['compose_verified']=True
    except ValueError as exc:
        report.update(compose_verified=False,compose_error=str(exc))
        for kind,data in report.pop('_assets_bytes',{}).items():(target/('画稿.png' if kind=='source' else '轨迹回绘.png')).write_bytes(data)
    (target/'AI构图.json').write_text(json.dumps(scene,ensure_ascii=False,indent=2),encoding='utf-8')
    report.update(seconds=round(time.monotonic()-began,2),painting_paths=len(scene['paths']),painting_commands=sum(len(p['commands']) for p in scene['paths']),real_hardware_opened=False)
    (target/'验收.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:report.get(k) for k in ('generation_mode','art_style','painting_paths','painting_commands','conversion','quality','compose_verified','seconds')},ensure_ascii=False),flush=True)
    if not report['compose_verified']:raise SystemExit(1)


if __name__=='__main__':main()
