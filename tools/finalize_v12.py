"""Write release evidence after the built executable has passed its checks."""
import ast
import hashlib
import json
import re
from pathlib import Path

source=Path(__file__).resolve().parents[1]
root=source.parent
workspace=root.parent
report_dir=root/'验收记录'
def read_json(path):return json.loads(path.read_text('utf-8-sig'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write_json(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
manifest=read_json(root/'release.json')
checks={name:read_json(report_dir/(name+'.json')) for name in ('source_self_test','source_features','frozen_self_test','frozen_features')}
assert all(v['ok'] for v in checks.values())
assert checks['frozen_self_test']['frozen'] and checks['frozen_features']['frozen']
unit_log=(report_dir/'unit_tests.log').read_text('utf-8-sig')
assert re.search(r'Ran 170 tests',unit_log) and unit_log.strip().endswith('OK')
exe=root/'发布'/manifest['exe_name']
assert exe.is_file()
original=workspace/'测试v5/源码'
unchanged={}
for name in ('poetry_trace.py','poetry_machine.py','poetry_quality.py','poetry_outline.py'):
    before=sha(original/'writer3'/name);after=sha(source/'writer3'/name)
    assert before==after,name
    unchanged[name]={'sha256':after,'identical_to_v5_5_3':True}
def function_ast(path,name):
    tree=ast.parse(path.read_text('utf-8-sig'))
    node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name)
    return ast.dump(node,include_attributes=False)
assert function_ast(original/'writer3/poetry_workflow.py','_image_route')==function_ast(source/'writer3/poetry_workflow.py','_image_route')
live=read_json(report_dir/'真实Codex图像/live_report.json')
assert live['ok'] and live['full_image_pipeline'] and live['text_inference'] and live['image_inference']
text_live=read_json(report_dir/'4.2文本真实Codex/live_report.json')
assert text_live['ok'] and text_live['prompt_version']=='poetry-text/4.2-compatible/1'
# Read original constants as data; never execute code from the attached archive.
reference=ast.parse((root/'版本来源/4.2原件/writer3/poetry_ai.py').read_text('utf-8-sig'))
current=ast.parse((source/'writer3/text_v42.py').read_text('utf-8'))
def constants(tree):
    return {n.targets[0].id:ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign)
            and isinstance(n.targets[0],ast.Name) and n.targets[0].id in ('SYSTEM_PROMPT','CREATIVE_DIRECTIONS')}
assert constants(reference)==constants(current)
provenance={'base':str(original),'baseline_exe':str(workspace/'测试v5/BrushPoetry5_5_3.exe'),
            'baseline_exe_sha256':sha(workspace/'测试v5/BrushPoetry5_5_3.exe'),
            'unchanged_modules':unchanged,'image_route_ast_identical':True,
            'feature_donor':str(workspace/'正式版v2/源码'),
            'model_settings_ui_donor':str(workspace/'测试v5.10.1/源码'),
            'text_strategy_source':str(workspace/'交付/书画生成工作台4.2_全新生成与Z参考版.zip'),
            'text_archive_sha256':sha(workspace/'交付/书画生成工作台4.2_全新生成与Z参考版.zip'),
            'text_prompt_and_directions_identical_to_42':True,
            'previous_release_backup':str(root/'备份/1.2.0_文本方案切换前'),
            'independent_directory':True,'old_versions_retained':True}
write_json(root/'版本来源/来源与原版保持.json',provenance)
report={'ok':True,'app_version':manifest['app_version'],'build_id':manifest['build_id'],
        'exe':str(exe),'exe_bytes':exe.stat().st_size,'exe_sha256':sha(exe),
        'baseline':'5.5.3','image_prompt_version':'poetry-xieyi-machine/5.5.3',
        'text_prompt_version':text_live['prompt_version'],
        'unchanged_image_route':True,'unit_tests':170,
        'checks':{k:{'ok':v['ok'],'count':len(v['checks']),'frozen':v['frozen']} for k,v in checks.items()},
        'live_codex':{'verified':True,'model':live['model'],'text':True,'image':True,'vision':True,
                      'full_pipeline':True,'seconds':live['seconds'],'painting_paths':live['painting_paths']},
        'text_live_codex':text_live,
        'image_live_evidence_reused_with_unchanged_image_functions':True,
        'real_local_gfont_composition':(report_dir/'真实Codex图像/gfont整幅预览/artwork.json').is_file(),
        'physical_serial_opened':False,'hardware_executed':False,'artistic_acceptance':False,
        'brush_acceptance':'software and serial simulator only; physical trial pending',
        'manual_stroke_order_acceptance':'provided UI; operator review pending',
        'visual_review':'source image, traced picture, integrated preview and frozen UI screenshots inspected',
        'old_versions_retained':True}
write_json(report_dir/'release_report.json',report)
write_json(report_dir/'exe_sha256.json',{'Hash':report['exe_sha256'],'Path':str(exe)})
(workspace/'启动书画工作台.cmd').write_text('@echo off\nchcp 65001 >nul\ncall "%~dp0正式版v1.2\\启动正式版.cmd"\n',encoding='utf-8')
(root/'启动正式版.cmd').write_text('@echo off\nchcp 65001 >nul\nsetlocal\ncd /d "%~dp0"\nstart "" "发布\\'+manifest['exe_name']+'" --data-dir "%~dp0工作记录"\n',encoding='utf-8')
(workspace/'README.md').write_text('''# 书画工作台项目

当前维护入口：**[正式版 v1.2 · 1.2.1](正式版v1.2/README.md)**。图像方案保持 **v5.5.3** 作画流程，纯文字方案采用 **4.2 直接整幅矢量策略**，保留 gfont、Codex 订阅、可选字体笔锋和字体笔顺核验。

双击根目录 **启动书画工作台.cmd**。独立入口为 `正式版v1.2/启动正式版.cmd`；发布件为 `正式版v1.2/发布/BrushPoetry_v1.2.1.exe`。

## 使用与验证

- [v1.2 使用、功能边界和构建说明](正式版v1.2/README.md)
- [最终发布验证报告](正式版v1.2/验收记录/release_report.json)
- [真实 Codex 作画整幅预览](正式版v1.2/验收记录/真实Codex图像/gfont整幅预览/作品预览.png)
- [基线来源与保持记录](正式版v1.2/版本来源/来源与原版保持.json)

图像方案保留 v5.5.3 提示词、转线和质量规则；纯文字方案采用附件 4.2 的原始构图提示与方向，直接生成1000×600配画，和正文分区排版，新画与修订严格分开。选择“图像与视觉方案”进行图像作画；字体笔锋默认关闭，开启后需完成实际笔宽标定。

## 版本目录

| 路径 | 用途 |
| --- | --- |
| `正式版v1.2/` | 本次独立新版本；源码、EXE、工作记录和验收证据分开保存 |
| `测试v5/` | v5.5.3 基准及原 EXE，原路径保留 |
| `正式版v1/` | 原版源码、发布件和作品保留 |
| `正式版v2/` | 原独立 v2 源码、发布件和作品保留，仍可使用其启动入口 |
| 其他 `测试v5*`、`交付/`、`版本副本/` | 历史版本保留 |

v1.2 新工作记录不复制旧版机器位置或已确认状态，旧参数通过文件菜单显式导入。根 README 和启动入口修改前的副本保存在 `正式版v1.2/版本来源/`。

软件单测、冻结 EXE 和真实 Codex 图像流程已验证；真实机器书写、笔锋纸面效果与人工逐字艺术验收尚未完成。
''',encoding='utf-8')
print(json.dumps({'ok':True,'version':manifest['app_version'],'exe_bytes':report['exe_bytes'],
                  'unit_tests':170,'frozen_checks':sum(len(v['checks']) for k,v in checks.items() if k.startswith('frozen')),
                  'live_codex_verified':True,'hardware_executed':False},ensure_ascii=False))
