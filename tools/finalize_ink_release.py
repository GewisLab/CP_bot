"""Summarize completed checks and refresh distribution hashes; no device access."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re

SOURCE=Path(__file__).resolve().parent.parent
RELEASE=SOURCE.parent
ROOT=RELEASE.parent
RECORDS=RELEASE/'核验记录'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    backup=sorted((RELEASE/'备份').glob('*_蘸墨功能前'))[-1]
    for name in ('验收结果.json','验收说明.md','unit.json'):
        target=backup/('旧_'+name)
        if not target.exists():target.write_bytes((RECORDS/name).read_bytes())
    log=(RECORDS/'unit.txt').read_text(encoding='utf-8-sig')
    count=int(re.search(r'Ran (\d+) tests',log)[1])
    assert log.rstrip().endswith('OK') and count>=54
    unit={'ok':True,'tests':count,'failures':0,'errors':0,
          'real_hardware_opened':False,'live_ai_provider_verified':False}
    (RECORDS/'unit.json').write_text(json.dumps(unit,indent=2),encoding='utf-8')
    checks={}
    for name in ('gui_source','gui_exe','layout','release_check'):
        report=json.loads((RECORDS/(name+'.json')).read_text(encoding='utf-8'))
        assert report['ok'] and not report.get('real_hardware_opened',False)
        if name=='gui_exe':
            assert report['frozen'] and len(report['checks'])>=19
            assert (RECORDS/(name+'.json')).stat().st_mtime>(RELEASE/'BrushPoetry5.exe').stat().st_mtime
        checks[name]={'ok':True,'checks':len(report['checks'])}
    changed={}
    for name in ('工作记录指纹.json','根目录源码指纹.json'):
        original=json.loads((backup/name).read_text(encoding='utf-8'))
        changed[name]=[path for path,value in original.items() if not (ROOT/path).exists() or digest(ROOT/path)!=value]
    assert not changed['根目录源码指纹.json']
    important=('位置与笔高.json','Z顶部参考.json','生成作品.json','作品历史.json')
    assert not any(Path(path).name in important for path in changed['工作记录指纹.json'])
    exe_hash=digest(RELEASE/'BrushPoetry5.exe')
    report={'ok':True,'feature':'蘸墨与单向刮墨','time':datetime.now().astimezone().isoformat(),
            'exe':'BrushPoetry5.exe','exe_sha256':exe_hash,'backup':str(backup.relative_to(RELEASE)),
            'defaults':{'enabled':False,'redip_mm':900,'dwell_seconds':1,'scrape_feed':120},
            'reports':{'unit':{'ok':True,'checks':count},**checks},
            'gui_visual_review':{'source_screenshots_reviewed':True,'frozen_flow_verified':True,
                                 'screenshots':['蘸墨主界面.png','蘸墨设置.png']},
            'original_root_sources_unchanged':True,'paper_heights_artwork_history_unchanged':True,
            'work_record_hash_changes_since_backup':changed['工作记录指纹.json'],
            'work_record_note':'构建及自动核验均使用隔离目录，不覆盖用户工作记录；保留当前模型配置。',
            'real_hardware_opened':False,'live_ai_provider_verified':False,'physical_drag_ink_verified':False,
            'prior_reports_note':'migration_check.json及portable_check.json保留为原EXE的历史记录，不计入本次验收。'}
    for name in ('蘸墨功能验收.json','验收结果.json'):
        (RECORDS/name).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    text=f'''# 测试 v5 蘸墨与刮墨验收

更新：{report['time']}。程序：BrushPoetry5.exe。SHA256：`{exe_hash}`。

| 检查 | 结果 |
|---|---|
| 回归测试 | {count} 项通过，含 13 项新增蘸墨测试 |
| 源码 GUI | {checks['gui_source']['checks']} 项通过 |
| 冻结 EXE GUI | {checks['gui_exe']['checks']} 项通过，包含标定、预演、蘸墨、自动补墨及停止 |
| 布局 | {checks['layout']['checks']} 组通过，100%/125%/150%字体DPI，四种窗口尺寸 |
| 冻结版发布 | {checks['release_check']['checks']} 项通过，含中文空格路径、离线构图、本地HTTP生成及修改 |
| 窗口截图 | 蘸墨主界面.png、蘸墨设置.png：源码样例窗口，已目视检查 |
| 原数据 | 根目录旧版源码、纸张位置、笔高、顶部参考、当前作品和历史未覆盖 |

已验证：蘸墨全程Y不变；三个X按实际轴向排序；蓄墨和刮墨共用Z；跨区抬笔；只在沟槽内向纸面单向刮墨；返回出发XY并保持抬笔；0–30秒原生G4等待；固件速度限幅；首笔前补墨；仅落笔长度计数；阈值在下一笔前生效；不拆笔画且末笔后不补墨。

未应用参数、缺少盒沿确认、失效参考及超限Z会拦截动作。模拟测试覆盖暂停/继续、蘸墨停留时停止、错误位置回读中止，以及直接控制与导出G-code一致。原有设置缺少蘸墨配置时默认关闭；确认状态不持久化。

默认参数为900mm、1秒、120mm/min。实际三个X及共用Z必须实测，未写入任何虚构机器标定。全部运动验证使用模拟串口，模型协议使用本地HTTP样例，未连接真实机器。拖墨改善、毛笔含墨量和盒沿间隙仍需纸面试写确认。

回退备份：`{backup.relative_to(RELEASE).as_posix()}/原版本.zip`。旧版迁移与便携记录对应旧EXE，保留作历史参考；本次发布结果以gui_exe.json、release_check.json和蘸墨功能验收.json为准。用户工作记录未由核验程序覆盖，模型配置保留当前内容。构建日志见build.txt。
'''
    (RECORDS/'验收说明.md').write_text(text,encoding='utf-8')
    diagnostic=RECORDS/'gui_diagnostic.json'
    if diagnostic.exists():diagnostic.unlink()
    # Keep private configuration, temporary output, caches and backups out of the manifest.
    manifest={}
    for path in RELEASE.rglob('*'):
        if not path.is_file():continue
        relative=path.relative_to(RELEASE)
        if any(part in ('备份','工作记录','build','output','__pycache__') for part in relative.parts):continue
        if path.name=='SHA256.json':continue
        manifest[relative.as_posix()]=digest(path)
    (RELEASE/'SHA256.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'unit_tests':count,'frozen_gui_checks':checks['gui_exe']['checks'],'exe_sha256':exe_hash},ensure_ascii=False))


if __name__=='__main__':main()
