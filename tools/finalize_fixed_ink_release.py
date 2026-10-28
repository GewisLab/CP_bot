"""Package fixed-ink-layout v1.3.6 after source and frozen UI validation."""
import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
RECORDS=ROOT/'验收记录/固定补墨_v1.3.6'
DELIVERY=ROOT/'独立发布/书画工作台_v1.3.6_独立版'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    unit=(RECORDS/'unit.log').read_text('utf-8')
    match=re.search(r'Ran (\d+) tests',unit)
    assert match and '\nOK' in unit and 'FAILED' not in unit
    reports={'unit':{'ok':True,'count':int(match.group(1))}}
    for name,path in (('source','源码/report.json'),('exe','独立EXE/report.json'),
                      ('gap_exe','GAP回归EXE/report.json')):
        value=json.loads((RECORDS/path).read_text('utf-8'))
        assert value['ok'],name
        if name.endswith('exe'):assert value['frozen'],name
        reports[name]={'ok':True,'count':len(value['checks']),'path':path}
    exe=DELIVERY/'书画工作台_v1.3.exe'
    assert digest(exe)==digest(ROOT/'发布/书画工作台_v1.3.exe')
    for folder in (DELIVERY,ROOT/'发布'):
        shutil.copy2(ROOT/'使用说明.md',folder/'使用说明.md')
    summary=('书画工作台 v1.3.6 — 固定补墨布局\n\n'
             '每次连接前先将机器手动移到整套布局的左上角。\n'
             '连接时自动采用当前位置：取墨点0 mm，向右40 mm刮墨起点、80 mm刮墨终点、110 mm纸面左上角。\n'
             '连接只进行原有Z初始化和抬笔，不自动横移；无需逐点标定或盒沿确认。\n'
             '自动补墨页只保留刮墨高度、刮墨速度、蓄墨停留秒三个输入。\n'
             '取墨高度固定距底部0 mm，补墨间隔500 mm，当前Y保持不变，往返刮墨两轮后抬笔返回。\n'
             '直接执行、预演和G-code导出使用同一固定位置。\n\n'
             f'{reports["unit"]["count"]}项单元测试、源码与独立EXE各19项界面检查、EXE的5项GAP回归检查通过。\n'
             '本次仅使用串口模拟器，没有连接真实机器或验证纸面输出。\n')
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
    previous_records=ROOT/'独立发布/书画工作台_v1.3.5_独立版/工作记录'
    if previous_records.is_dir():
        (DELIVERY/'工作记录目录.txt').write_text('../书画工作台_v1.3.5_独立版/工作记录','utf-8')
    result={'ok':True,'version':'1.3.6','feature':'固定40+40+30mm补墨布局和三项设置',
            'offsets_mm':{'ink':0,'scrape_start':40,'scrape_end':80,'paper':110},
            'reference':'current machine position at each connection; optional single reanchor action',
            'connection_sends_xy_motion':False,'per_point_calibration_required':False,
            'clearance_confirmation_required':False,'ink_height_mm':0,'redip_mm':500,
            'editable_ink_fields':['scrape_height_mm','scrape_feed','dwell_seconds'],
            'reports':reports,'exe':str(exe),'exe_sha256':digest(exe),
            'zip':str(archive),'zip_sha256':digest(archive),'zip_integrity_verified':True,
            'local_records_directory':str(previous_records) if previous_records.is_dir() else None,
            'local_records_pointer_excluded_from_zip':True,
            'settings_preview_reviewed':True,'hardware_executed':False,'paper_output_verified':False}
    (RECORDS/'更新验收.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
    (RECORDS/'使用与验收说明.md').write_text(summary,'utf-8')
    shutil.copy2(ROOT/'验收记录/build.log',RECORDS/'build.log')
    print(json.dumps({'ok':True,'exe':str(exe),'zip':str(archive),'reports':reports},ensure_ascii=False))


if __name__=='__main__':main()
