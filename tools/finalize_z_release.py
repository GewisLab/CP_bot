"""Assemble current v5.3 evidence and verify original user files and EXEs."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import zipfile

SOURCE=Path(__file__).resolve().parent.parent
RELEASE=SOURCE.parent
RECORDS=RELEASE/'核验记录'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    backup=RELEASE/'备份/20261018_135436_Z自动落底前'
    original=json.loads((backup/'工作记录原始哈希.json').read_text(encoding='utf-8'))
    original={Path(name).name:sha for name,sha in original.items()}
    current={p.name:digest(p) for p in (RELEASE/'工作记录').iterdir() if p.is_file()}
    changed=[name for name,sha in original.items() if current.get(name)!=sha]
    added=sorted(set(current)-set(original))
    concurrent={'作品历史.json','模型商配置.json','生成作品.json'}
    assert not (set(changed)-concurrent) and not added, 'Unexpected work record change: '+repr((changed,added))
    delivery_snapshot=json.loads((backup/'交付前当前工作记录哈希.json').read_text(encoding='utf-8'))
    assert current==delivery_snapshot, 'Latest user records changed after preservation snapshot'
    exe=RELEASE/'BrushPoetry5_3.exe';exe_hash=digest(exe)
    reports={}
    for name in ('unit','gui_source','gui_exe','layout','release_check'):
        report=json.loads((RECORDS/(name+'.json')).read_text(encoding='utf-8'))
        assert report['ok'] and not report.get('real_hardware_opened',False),name
        reports[name]=report
    assert reports['unit']['tests']>=86
    assert len(reports['gui_source']['checks'])>=25
    assert reports['gui_exe']['frozen'] and len(reports['gui_exe']['checks'])>=25
    assert reports['gui_exe']['exe_sha256']==exe_hash==reports['release_check']['exe_sha256']
    assert len(reports['layout']['checks'])==12
    old_exes={}
    with zipfile.ZipFile(backup/'原版本.zip') as archive:
        for name in ('BrushPoetry5.exe','BrushPoetry5_1.exe','BrushPoetry5_2.exe'):
            old_hash=hashlib.sha256(archive.read(name)).hexdigest()
            assert digest(RELEASE/name)==old_hash, 'Previous EXE changed: '+name
            old_exes[name]=old_hash
    screenshots=['Z自动落底主界面.png','Z自动落底蘸墨设置.png','Z轴设置.png']
    assert all((RECORDS/name).is_file() for name in screenshots)
    result={'ok':True,'feature':'Z 轴自动落底与界面精简','version':'5.3',
            'time':datetime.now().astimezone().isoformat(),'exe':exe.name,'exe_sha256':exe_hash,
            'backup':str(backup.relative_to(RELEASE)),
            'defaults_mm':{'lift':4.1,'write':.2,'ink':0,'maximum':4.55},
            'sleep_settle_seconds':2,'releases_all_axes':True,'auto_lifts_z_only':True,
            'xy_requires_confirmation':True,'writes_firmware_settings':False,
            'reports':{name:{'ok':True,'checks':report.get('tests',len(report.get('checks',[])))} for name,report in reports.items()},
            'user_records_unchanged_since_backup':not changed,
            'machine_and_other_original_records_unchanged':True,
            'current_user_records_preserved':True,'user_record_files_checked':len(original),
            'records_updated_during_execution':changed,
            'concurrent_update_note':'作品、历史和模型配置在执行期间更新；已原样保留当前内容并另存快照，未恢复旧备份。相关生成记录为 online_ai / online_ai_revision，本次自检只使用模拟接口。',
            'previous_executables_unchanged':old_exes,
            'gui_visual_review':{'source_screenshots_reviewed':True,'screenshots':screenshots},
            'real_hardware_opened':False,'live_ai_provider_verified':False,
            'physical_bottom_repeatability_verified':False,'paper_writing_verified':False,
            'previous_reports_note':'旧版本的其他历史核验记录保留；本次结果以本报告和引用的五份报告为准。'}
    for name in ('Z自动落底验收.json','验收结果.json'):
        (RECORDS/name).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    text=f'''# 测试 v5.3：Z 自动落底验收

入口：`{exe.name}`。点击连接后释放全部电机、等待自然落底 2 秒、恢复控制、只沿 Z 抬笔；不自动横移、书写或蘸墨。纸张 XY 仍需确认。

| 核验 | 结果 |
|---|---:|
| 单元与模拟串口回归 | {reports['unit']['tests']} 项通过 |
| 源码 GUI | {len(reports['gui_source']['checks'])} 项通过 |
| 新冻结 EXE GUI | {len(reports['gui_exe']['checks'])} 项通过 |
| 窗口尺寸与缩放 | 12 组通过，100% / 125% / 150% |
| 冻结 EXE 中文和空格路径、本地 HTTP 协议 | {len(reports['release_check']['checks'])} 项通过 |
| 机器等其余原记录 | {len(original)-len(changed)} 个文件哈希与原备份一致 |
| 执行期间更新的作品、历史、模型配置 | {len(changed)} 份最新内容保留，与交付前快照哈希一致 |
| 原三个 EXE | 哈希保持一致 |

三项相对高度初值为 4.1 / 0.2 / 0 mm，可修改保存；范围 0–4.55 mm。每次连接自动建立本次 Z 基准，纸张 XY 的保存基准独立管理。源码 GUI 与新 EXE 均覆盖书写、实时预览、AI 并行、蘸墨、自动补墨、暂停及停止恢复。

新增测试覆盖任意控制器 Z 起点、双方向、旧设置换算、离线保存、超程与停写保护、初始化取消及竞态、异常报警、通信丢失、不支持睡眠、取消后重连、取消后关闭重开、控制器身份改变时拒绝解锁，以及导出和直接规划一致。

截图已目视检查：{', '.join(screenshots)}。全部自动核验使用隔离目录和模拟控制器，没有连接真实机器或调用真实模型服务。自然落底重复性、抬笔结果、纸面实写与墨盒间隙尚待实机验证。

备份：`{backup.relative_to(RELEASE).as_posix()}/原版本.zip`。旧 EXE 保留，回退时同时恢复备份工作记录。机器位置、笔高及旧参考未变。作品、历史与模型配置在执行期间有在线生成更新，保留当前内容，另存“执行期间更新的记录快照.zip”和“交付前当前工作记录哈希.json”；未用旧备份覆盖这些更新。新版首次运行将迁移位置文件为 writer-setup/4。

EXE SHA-256：`{exe_hash}`。
'''
    (RECORDS/'验收说明.md').write_text(text,encoding='utf-8')
    files={}
    for path in RELEASE.rglob('*'):
        rel=path.relative_to(RELEASE)
        if (path.is_file() and not any(part in ('备份','工作记录','build','__pycache__','.vendor') for part in rel.parts)
                and rel.as_posix()!='SHA256.json'):
            files[rel.as_posix()]=digest(path)
    (RELEASE/'SHA256.json').write_text(json.dumps(files,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'exe':exe.name,'unit_tests':reports['unit']['tests'],
                      'gui_source':len(reports['gui_source']['checks']),
                      'gui_exe':len(reports['gui_exe']['checks']),
                      'current_user_records_preserved':True,'concurrent_record_updates':changed,'previous_exes_unchanged':True}))


if __name__=='__main__':main()
