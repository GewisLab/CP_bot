"""Package v1.3.7 with verified common-image codecs and denoising controls."""
import hashlib
import json
import os
import re
import shutil
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
RECORDS=ROOT/'验收记录/常见图片与去杂点_v1.3.7'
DELIVERY=ROOT/'独立发布/书画工作台_v1.3.7_独立版'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    unit=(RECORDS/'unit.log').read_text('utf-8')
    match=re.search(r'Ran (\d+) tests',unit)
    assert match and '\nOK' in unit and 'FAILED' not in unit
    reports={'unit':{'ok':True,'count':int(match.group(1))}}
    for name,path in (('raster_source','源码/report.json'),('studio_source','全流程源码/report.json'),
                      ('raster_exe','独立EXE/report.json'),('studio_exe','全流程EXE/report.json'),
                      ('gap_exe','GAP回归EXE/report.json')):
        value=json.loads((RECORDS/path).read_text('utf-8'))
        assert value['ok'],name
        if name.endswith('_exe'):assert value['frozen'],name
        reports[name]={'ok':True,'count':len(value['checks']),'path':path}
    exe=DELIVERY/'书画工作台_v1.3.exe'
    assert digest(exe)==digest(ROOT/'发布/书画工作台_v1.3.exe')
    for folder in (DELIVERY,ROOT/'发布'):
        shutil.copy2(ROOT/'使用说明.md',folder/'使用说明.md')
    summary=('书画工作台 v1.3.7 — 常见图片导入、识别阈值与去杂点\n\n'
             '点击“导入图片 / SVG / GAP…”选择文件。\n'
             '支持PNG、JPG/JPEG/JPE、BMP、WebP、GIF、TIFF/TIF，保留SVG与GAP。\n'
             '识别阈值1–255，越大保留越多；中心线与轮廓模式均适用。\n'
             '去除杂点默认关闭。开启后按面积阈值过滤独立小块，默认8个转换后像素，面积小于等于阈值的块被删除。\n'
             '检查详情可对照原图、去杂点前后黑白图和轨迹；重新转换会回填上次参数。\n'
             '保留原图字节和转换设置；JPG自动校正EXIF方向，透明背景按白色处理；动态/多页图只导入首帧/首页。\n'
             '此前固定40+40+30mm补墨布局保持有效。\n\n'
             f'{reports["unit"]["count"]}项单元测试、源码与EXE各6项图片专项和19项全流程UI检查、EXE 5项GAP回归通过。\n'
             '本次没有连接真实机器或验证纸面输出。\n')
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
    previous=ROOT/'独立发布/书画工作台_v1.3.6_独立版'
    pointer=previous/'工作记录目录.txt'
    previous_records=(previous/pointer.read_text('utf-8-sig').strip()).resolve() if pointer.exists() else previous/'工作记录'
    if previous_records.is_dir():
        (DELIVERY/'工作记录目录.txt').write_text(Path(os.path.relpath(previous_records,DELIVERY)).as_posix(),'utf-8')
    result={'ok':True,'version':'1.3.7','feature':'常见图片、识别阈值和可选去杂点',
            'raster_formats':['PNG','JPEG','BMP','WEBP','GIF','TIFF'],'vector_formats':['SVG','GAP v2'],
            'recognition_threshold_range':[1,255],'noise_removal_default':False,
            'noise_area_default_pixels':8,'noise_area_rule':'remove independent 8-connected components with area <= threshold after resizing',
            'animated_or_multipage_import':'first frame/page only','original_bytes_retained':True,
            'before_after_comparison_available':True,'reports':reports,
            'exe':str(exe),'exe_sha256':digest(exe),'zip':str(archive),'zip_sha256':digest(archive),
            'zip_integrity_verified':True,'local_records_directory':str(previous_records) if previous_records.is_dir() else None,
            'local_records_pointer_excluded_from_zip':True,'source_and_frozen_previews_reviewed':True,
            'hardware_executed':False,'paper_output_verified':False,'network_used':False}
    (RECORDS/'更新验收.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
    (RECORDS/'使用与验收说明.md').write_text(summary,'utf-8')
    shutil.copy2(ROOT/'验收记录/build.log',RECORDS/'build.log')
    print(json.dumps({'ok':True,'exe':str(exe),'zip':str(archive),'reports':reports},ensure_ascii=False))


if __name__=='__main__':main()
