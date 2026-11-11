from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))
for vendor in ('.vendor','.vendor_v55'):
    if (ROOT/vendor).exists():sys.path.insert(0,str(ROOT/vendor))


def default_records(base):
    pointer=base/'工作记录目录.txt'
    if pointer.exists():
        return (base/pointer.read_text(encoding='utf-8-sig').strip()).resolve()
    return base/'工作记录'


def main():
    parser=argparse.ArgumentParser(description='书画工作台 v1.4：诗词意象素材、轨迹组合与机器书写')
    parser.add_argument('--gfont',help='使用指定gfont原形字库');parser.add_argument('--version',action='store_true');parser.add_argument('--data-dir');parser.add_argument('--self-test')
    parser.add_argument('--studio-test',help='v1.4双工作区与模拟设备验收报告；不联网、不连接真实机器')
    parser.add_argument('--poem');parser.add_argument('--scene');parser.add_argument('--output');parser.add_argument('--setup')
    parser.add_argument('--generate',action='store_true',help='从环境变量读取API配置；不在命令行接受密钥')
    parser.add_argument('--generation-mode',choices=('text','image','moxing2'),default='text')
    parser.add_argument('--moxing-complexity',choices=('简练','标准','细致'),default='标准')
    parser.add_argument('--moxing-test',help='墨行接入界面验收报告路径；不联网、不连接机器')
    parser.add_argument('--layout-test',help='预览拖拽布局验收报告路径；不联网、不连接机器')
    parser.add_argument('--text-flow-test',help='横竖排与居中验收报告路径；不联网、不连接机器')
    parser.add_argument('--frame-align-test',help='字体框内居中验收报告路径；不联网、不连接机器')
    parser.add_argument('--lettering-size-test',help='自由字号、文字越纸及尺寸显示验收；不联网、不连接机器')
    parser.add_argument('--glyph-edit-test',help='逐字移动与缩放验收；不联网、不连接机器')
    parser.add_argument('--image-import-test',help='图像导入转换界面验收；不联网、不连接机器')
    parser.add_argument('--gap-import-test',help='GAP 实际画稿导入界面验收；不联网、不连接机器')
    parser.add_argument('--raster-import-test',help='常见图片、识别阈值与去杂点界面验收；不联网、不连接机器')
    parser.add_argument('--editing-test',help='线条编辑、长按多选删除和字体实时替换界面验收；不联网、不连接机器')
    parser.add_argument('--trajectory-test',help='素材库与轨迹组合界面验收；仅临时本机HTTP服务，不连接机器')
    parser.add_argument('--release-test',help='独立笔高、参数状态和自定义补墨间隔验收；仅使用模拟串口')
    parser.add_argument('--import-image',help='本地 PNG/JPG/BMP/WebP/GIF/TIFF/SVG/GAP 转线描；--poem 可选')
    parser.add_argument('--import-mode',choices=('centerline','edges'),default='centerline')
    parser.add_argument('--import-threshold',type=int,default=180)
    parser.add_argument('--import-smoothing',type=float,default=.6)
    parser.add_argument('--import-resolution',type=int,choices=(512,1024,1536,2048),default=1024)
    parser.add_argument('--remove-noise',action='store_true',help='删除面积不大于杂点阈值的独立小块')
    parser.add_argument('--noise-area',type=int,default=8,help='杂点面积阈值，转换后像素数（默认8）')
    parser.add_argument('--feature-test',help='v1.2功能验收报告路径；仅使用模拟串口')
    parser.add_argument('--revise-scene',help='基于已有AI构图JSON联网修改')
    parser.add_argument('--instruction',help='配画修改要求，正文保持不变')
    args=parser.parse_args()
    if args.version:print('1.4.4');return
    if args.release_test:
        from writer3.v144_testing import self_test
        self_test(args.release_test,ROOT);return
    if args.trajectory_test:
        from writer3.trajectory_testing import self_test
        self_test(args.trajectory_test,ROOT);return
    if args.editing_test:
        from writer3.editing_testing import self_test
        self_test(args.editing_test,ROOT);return
    if args.raster_import_test:
        from writer3.raster_import_testing import self_test
        self_test(args.raster_import_test,ROOT);return
    if args.gap_import_test:
        from writer3.gap_import_testing import self_test
        self_test(args.gap_import_test,ROOT);return
    graphics=Path(args.gfont) if args.gfont else ROOT/'data/graphics.txt'
    ui_report = (args.studio_test or args.self_test or args.feature_test or args.moxing_test or args.layout_test
                 or args.text_flow_test or args.frame_align_test or args.lettering_size_test or args.glyph_edit_test or args.image_import_test)
    if ui_report:
        from writer3.studio_testing import self_test
        self_test(ui_report,ROOT);return
    if args.import_image:
        from writer3.image_import import convert_file
        from writer3.poetry import compose,poetry_setup,save_bundle
        from writer3.model import Setup
        if not args.output:parser.error('--import-image 需要 --output')
        setup=poetry_setup(Setup.load(args.setup)) if args.setup else poetry_setup()
        scene,report=convert_file(args.import_image,args.poem or '',setup,graphics,mode=args.import_mode,
            threshold=args.import_threshold,smoothing=args.import_smoothing,resolution=args.import_resolution,
            remove_noise=args.remove_noise,noise_area=args.noise_area)
        result=save_bundle(compose(scene['poem'],scene,setup,graphics),args.output,report)
        print(json.dumps(result,ensure_ascii=False));return
    if args.scene or args.generate or args.revise_scene:
        from writer3.model import Setup
        from writer3.poetry import (INTEGRATED_SCENE_SCHEMA, compose, composition_context, save_bundle,
                                   poem_text, check_glyphs, layout_parameters, poetry_setup)
        began=time.monotonic()
        if not args.output:parser.error('--scene/--generate需要--output')
        setup=poetry_setup(Setup.load(args.setup)) if args.setup else poetry_setup()
        if args.generate or args.revise_scene:
            previous=json.loads(Path(args.revise_scene).read_text(encoding='utf-8')) if args.revise_scene else None
            raw=args.poem or (previous.get('poem','') if previous else '')
            if not raw:parser.error('--generate需要--poem')
            text=poem_text(raw);layout_parameters(text,setup,check_glyphs(text,graphics))
            if previous is not None:
                layout_path=Path(args.revise_scene).parent/'手动布局.json'
                if layout_path.exists():compose(raw,previous,setup,graphics,json.loads(layout_path.read_text('utf-8')))
            from writer3.poetry_ai import AISettings, generate_scene
            from writer3.poetry_providers import ProviderStore
            base=Path(sys.executable).parent if getattr(sys,'frozen',False) else ROOT.parent
            records=Path(args.data_dir) if args.data_dir else default_records(base)
            profile=ProviderStore(records/'模型商配置.json',records/'AI设置.json').profile()
            settings=AISettings(os.getenv('POETRY_API_BASE',profile['base_url']),os.getenv('POETRY_MODEL',profile['model']),os.getenv('POETRY_API_KEY',profile['api_key']),profile['json_mode'],profile['max_output_tokens'],'codex_cli' if profile['base_url']=='codex-cli://local' else 'api_key')
            design=composition_context(text,setup,check_glyphs(text,graphics)) if previous is None or previous['schema']==INTEGRATED_SCENE_SCHEMA else None
            from writer3.poetry_media import WorkflowStore
            roles=WorkflowStore(records/'创作流程设置.json')
            image=roles.settings('image');vision=roles.settings('vision')
            for role,prefix in ((image,'POETRY_IMAGE'),(vision,'POETRY_VISION')):
                role.base_url=os.getenv(prefix+'_BASE',role.base_url)
                role.model=os.getenv(prefix+'_MODEL',role.model)
                role.api_key=os.getenv(prefix+'_KEY',role.api_key)
            if design is not None:
                from writer3.poetry import integrated_frame
                design['paper_scale']=integrated_frame(layout_parameters(text,setup,check_glyphs(text,graphics)))[2]
            if args.generation_mode in ('text','moxing2') and (previous is None or previous['schema']=='poetry-scene/1'):
                from writer3.text_v42 import paper_context
                design=paper_context(text,layout_parameters(text,setup,check_glyphs(text,graphics)))
            previous_report=None
            if previous is not None and args.generation_mode=='moxing2':
                report_path=Path(args.revise_scene).parent/'生成报告.json'
                if report_path.exists():previous_report=json.loads(report_path.read_text('utf-8')).get('generation',{})
            scene,report=generate_scene(raw,settings,previous_scene=previous,instruction=args.instruction,design_context=design,mode=args.generation_mode,
                                        image_settings=image if args.generation_mode=='image' else None,vision_settings=vision if args.generation_mode=='image' else None,detail_mm=roles.value['detail_mm'],
                                        previous_report=previous_report,moxing_complexity=args.moxing_complexity)
        else:
            scene=json.loads(Path(args.scene).read_text(encoding='utf-8'));report={'mode':'imported_scene','online_ai_verified':False}
            layout_path=Path(args.scene).parent/'手动布局.json'
            if layout_path.exists():report['manual_layout']=json.loads(layout_path.read_text('utf-8'))
        if args.revise_scene:
            layout_path=Path(args.revise_scene).parent/'手动布局.json'
            if layout_path.exists():report['manual_layout']=json.loads(layout_path.read_text('utf-8'))
        work=compose(args.poem or scene.get('poem',''),scene,setup,graphics,report.get('manual_layout'))
        report['generation_seconds']=round(time.monotonic()-began,3)
        result=save_bundle(work,args.output,report)
        report.update(generation_seconds=round(time.monotonic()-began,3))
        report['within_10_minutes']=report['generation_seconds']<600
        report['within_budget']=report['generation_seconds']<=report.get('deadline_seconds',1200)
        result['generation']=report
        (Path(args.output)/'生成报告.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        if not report['within_budget']:raise SystemExit('生成超出本次限时')
        print(json.dumps(result,ensure_ascii=False));return
    import tkinter as tk
    from writer3.poetry_app import PoetryWorkbench
    base=Path(sys.executable).parent if getattr(sys,'frozen',False) else ROOT.parent
    root=tk.Tk();app=PoetryWorkbench(root,ROOT/'writer_data/artwork.json',args.data_dir or default_records(base),graphics)
    root.report_callback_exception=lambda typ,value,tb:(app.control.stalled(),app.status.set('界面异常，已请求停止：'+str(value)))
    root.mainloop()


if __name__=='__main__':main()
