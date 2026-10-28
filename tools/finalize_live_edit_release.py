"""Package the combined live preview, line editor and live font release."""
import hashlib
import json
import os
import re
import shutil
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
RECORDS=ROOT/'验收记录/实时图片预览_v1.3.8'
DELIVERY=ROOT/'独立发布/书画工作台_v1.3.8_独立版'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    unit=(RECORDS/'unit.log').read_text('utf-8');match=re.search(r'Ran (\d+) tests',unit)
    assert match and '\nOK' in unit and 'FAILED' not in unit
    reports={'unit':{'ok':True,'count':int(match.group(1))}}
    for name,path in (('live_source','源码/report.json'),('editing_source','线条字体源码/report.json'),
                      ('studio_source','全流程源码/report.json'),('live_exe','独立EXE/report.json'),
                      ('editing_exe','线条字体EXE/report.json'),('studio_exe','全流程EXE/report.json'),
                      ('gap_exe','GAP回归EXE/report.json')):
        value=json.loads((RECORDS/path).read_text('utf-8'));assert value['ok'],name
        if name.endswith('_exe'):assert value['frozen'],name
        reports[name]={'ok':True,'count':len(value['checks']),'path':path}
    exe=DELIVERY/'书画工作台_v1.3.exe'
    assert digest(exe)==digest(ROOT/'发布/书画工作台_v1.3.exe')
    for folder in (DELIVERY,ROOT/'发布'):shutil.copy2(ROOT/'使用说明.md',folder/'使用说明.md')
    summary=('书画工作台 v1.3.8 — 实时预览、线条编辑、即时换字体\n\n'
             '导入普通图片后自动显示实时对照，阈值可拖动滑条或输入。参数变化约200ms后后台更新，只显示最新结果。\n'
             '单线轨迹页：选择/移动、按住新增绘线、拖动节点修改、长按250ms后拖框多选，Delete或“删除选中”批量删除；支持撤销重做。\n'
             '按用户选择，每次修改识别参数都会重新识别并清空手动编辑。确认生成候选与导出使用编辑后的线条。\n'
             '主画布切换字体立即替换当前显示的文字框或候选文字框，保留配画构图和位置，不覆盖未生成的正文草稿。\n'
             '缺字或排版失败时保留原作品；当前作品换字体可撤回。\n'
             'PNG/JPG/BMP/WebP/GIF/TIFF、SVG/GAP导入及固定补墨布局保留。\n\n'
             f'{reports["unit"]["count"]}项单元测试；源码和EXE各11项实时预览检查、9项线条/字体检查、19项全流程检查；EXE 5项GAP检查通过。\n'
             '没有连接真实机器，没有验证纸面输出。\n')
    (DELIVERY/'验收摘要.txt').write_text(summary,'utf-8')
    archive=DELIVERY.with_name(DELIVERY.name+'_Windows_x64.zip')
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for path in sorted(DELIVERY.rglob('*')):
            if path.is_file() and path.name!='工作记录目录.txt':
                assert '工作记录' not in path.relative_to(DELIVERY).parts
                z.write(path,Path(DELIVERY.name)/path.relative_to(DELIVERY))
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert hashlib.sha256(z.read(DELIVERY.name+'/'+exe.name)).hexdigest()==digest(exe)
    previous=ROOT/'独立发布/书画工作台_v1.3.7_独立版';pointer=previous/'工作记录目录.txt'
    records=(previous/pointer.read_text('utf-8-sig').strip()).resolve() if pointer.exists() else previous/'工作记录'
    if records.is_dir():(DELIVERY/'工作记录目录.txt').write_text(Path(os.path.relpath(records,DELIVERY)).as_posix(),'utf-8')
    result={'ok':True,'version':'1.3.8','feature':'实时图片预览、鼠标线条编辑和字体实时替换',
            'preview_debounce_ms':200,'latest_result_only':True,'background_workers_per_dialog':1,
            'manual_line_edits_reset_on_parameter_change':True,'box_select_hold_ms':250,
            'line_editing':['add freehand polyline','move selected lines','move nodes','long-press box selection','delete selection','undo','redo'],
            'edited_paths_used_by_candidate_and_export':True,'font_changes_apply_to_displayed_text_frame':True,
            'font_replacement_preserves_draft_text':True,'reports':reports,
            'exe':str(exe),'exe_sha256':digest(exe),'zip':str(archive),'zip_sha256':digest(archive),
            'zip_integrity_verified':True,'local_records_directory':str(records) if records.is_dir() else None,
            'local_records_pointer_excluded_from_zip':True,'source_and_frozen_previews_reviewed':True,
            'hardware_executed':False,'paper_output_verified':False,'network_used':False}
    (RECORDS/'更新验收.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
    (RECORDS/'使用与验收说明.md').write_text(summary,'utf-8')
    shutil.copy2(ROOT/'验收记录/build.log',RECORDS/'build.log')
    print(json.dumps({'ok':True,'exe':str(exe),'zip':str(archive),'reports':reports},ensure_ascii=False))


if __name__=='__main__':main()
