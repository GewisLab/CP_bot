"""Real text-provider acceptance; no credentials or provider bodies in outputs."""
from __future__ import annotations
import argparse,json,sys,time,traceback
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent;sys.path.insert(0,str(ROOT))
from writer3.poetry import poetry_setup,check_glyphs,composition_context,compose,save_bundle,integrated_frame,layout_parameters
from writer3.poetry_ai import AISettings,generate_scene
from writer3.poetry_providers import ProviderStore


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--all',action='store_true');parser.add_argument('--output');args=parser.parse_args()
    records=ROOT.parent/'工作记录';profile=ProviderStore(records/'模型商配置.json').profile()
    settings=AISettings(profile['base_url'],profile['model'],profile['api_key'],profile['json_mode'],profile['max_output_tokens'])
    setup=poetry_setup();graphics=ROOT/'data/graphics.txt';target=Path(args.output) if args.output else ROOT.parent/'核验记录'/'真实模型v55';target.mkdir(parents=True,exist_ok=True)
    poems=['春江水暖鸭先知','接天莲叶无穷碧','枯藤老树昏鸦','落霞与孤鹜齐飞','二十四桥明月夜','古道西风瘦马','春江水暖鸭先知','枯藤老树昏鸦'] if args.all else ['春江水暖鸭先知']
    report=[]
    for index,text in enumerate(poems):
        folder=target/f'{index+1:02d}_{text}';folder.mkdir(exist_ok=True);began=time.monotonic()
        try:
            glyphs=check_glyphs(text,graphics);context=composition_context(text,setup,glyphs)
            context['paper_scale']=integrated_frame(layout_parameters(text,setup,glyphs))[2]
            scene,generation=generate_scene(text,settings,design_context=context,progress=lambda m:print(text+' '+m,flush=True))
            try:
                work=compose(text,scene,setup,graphics);save_bundle(work,folder,generation)
            except ValueError:
                (folder/'AI构图.json').write_text(json.dumps(scene,ensure_ascii=False,indent=2),encoding='utf-8')
                (folder/'质检.json').write_text(json.dumps(generation,ensure_ascii=False,indent=2),encoding='utf-8')
            record={'poem':text,'model':settings.model,'generated':True,'quality':generation['quality'],'calls':len(generation['calls']),'seconds':round(time.monotonic()-began,2),'visual_review':'pending'}
        except Exception as exc:
            message=str(exc).replace(settings.api_key,'[hidden]') if settings.api_key else str(exc)
            record={'poem':text,'generated':False,'error':message,'seconds':round(time.monotonic()-began,2)}
        report.append(record);(target/'验收进度.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({k:v for k,v in record.items() if k!='quality'},ensure_ascii=False),flush=True)
    (target/'图像路线状态.json').write_text(json.dumps({'verified':False,'reason':'尚未配置并验证图像生成与视觉服务','fixture_tests_separate':True},ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':main()
