"""Package v1.3.5 after source and standalone GAP/UI checks pass."""
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECORDS = ROOT / '验收记录/GAP导入_v1.3.5'
DELIVERY = ROOT / '独立发布/书画工作台_v1.3.5_独立版'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    reports = {}
    for name, path in {'unit': 'unit.json', 'gap_source': '源码/report.json',
                       'gap_exe': '独立EXE/report.json', 'studio_source': '全流程源码/report.json',
                       'studio_exe': '全流程EXE/report.json'}.items():
        report = json.loads((RECORDS / path).read_text('utf-8'))
        assert report['ok'], name
        if name.endswith('_exe'):
            assert report['frozen'], name
        reports[name] = {'ok': True, 'count': report.get('tests', len(report.get('checks', []))), 'report': path}
    exe = DELIVERY / '书画工作台_v1.3.exe'
    assert digest(exe) == digest(ROOT / '发布/书画工作台_v1.3.exe')
    for folder in (DELIVERY, ROOT / '发布'):
        shutil.copy2(ROOT / '使用说明.md', folder / '使用说明.md')
    summary = ('书画工作台 v1.3.5 — 奎享 GAP 导入\n\n'
               '运行书画工作台_v1.3.exe，点击“导入 SVG / PNG / GAP…”选择 .gap。\n'
               '保留正文可带入题字；取消勾选后为纯画作。预览后点击“采用候选”。\n'
               '当前支持已验证的 GAP v2 普通矢量画稿，原文件随作品导出。\n\n'
               '286 项单元测试通过；源码与独立 EXE 各通过 19 项全流程界面检查和 5 项 GAP 专项检查。\n'
               '使用用户提供的荷花蜻蜓画稿验证了导入、采用、再次导入和导出。\n'
               '未连接真实机器，未验证纸面输出。\n')
    (DELIVERY / '验收摘要.txt').write_text(summary, 'utf-8')
    archive = DELIVERY.with_name(DELIVERY.name + '_Windows_x64.zip')
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for path in sorted(DELIVERY.rglob('*')):
            if path.is_file():
                assert '工作记录' not in path.relative_to(DELIVERY).parts
                z.write(path, Path(DELIVERY.name) / path.relative_to(DELIVERY))
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert hashlib.sha256(z.read(DELIVERY.name + '/' + exe.name)).hexdigest() == digest(exe)
    sample = ROOT / '源码/examples/poetry/GAP导入样例.gap'
    report = {'ok': True, 'version': '1.3.5', 'feature': '奎享 GAP v2 矢量画稿导入',
              'supported_gap_versions': [2], 'supported_header': 'two_zero_bytes',
              'sample_original': r'D:\Software\Develop\MCU\KuiXiang\gaps\未命名1793095100003.gap',
              'sample_sha256': digest(sample), 'sample_records': 45, 'sample_independent_subpaths': 62,
              'sample_cubic_curves': 1207, 'sample_output_paths': 63,
              'path_split_note': '一条较长子路径在原有端点拆段，以符合每笔200命令限制；不连接原有子路径。',
              'reports': reports, 'exe': str(exe), 'exe_sha256': digest(exe),
              'zip': str(archive), 'zip_sha256': digest(archive), 'zip_integrity_verified': True,
              'source_and_frozen_previews_reviewed': True,
              'hardware_executed': False, 'paper_output_verified': False, 'network_used': False}
    (RECORDS / '更新验收.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), 'utf-8')
    (RECORDS / '使用与验收说明.md').write_text(summary, 'utf-8')
    shutil.copy2(ROOT / '验收记录/build.log', RECORDS / 'build.log')
    print(json.dumps({'ok': True, 'exe': str(exe), 'zip': str(archive), 'reports': reports}, ensure_ascii=False))


if __name__ == '__main__':
    main()
