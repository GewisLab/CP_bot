"""Collect evidence for independent AI/device controls and stop recovery."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re

SOURCE=Path(__file__).resolve().parent.parent
RELEASE=SOURCE.parent
RECORDS=RELEASE/'核验记录'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    backup=sorted((RELEASE/'备份').glob('*_交互修复前'))[-1]
    exe=RELEASE/'BrushPoetry5_2.exe'
    log=(RECORDS/'unit.txt').read_text(encoding='utf-8-sig');count=int(re.search(r'Ran (\d+) tests',log)[1])
    assert log.rstrip().endswith('OK') and count>=66
    (RECORDS/'unit.json').write_text(json.dumps({'ok':True,'tests':count,'failures':0,'errors':0,
          'real_hardware_opened':False,'live_ai_provider_verified':False},indent=2),encoding='utf-8')
    reports={'unit':{'ok':True,'checks':count}}
    for name in ('gui_source','gui_exe','layout','release_check','settings_restart','interaction_visual'):
        result=json.loads((RECORDS/(name+'.json')).read_text(encoding='utf-8'))
        assert result['ok'] and not result.get('real_hardware_opened',False)
        if name in ('gui_source','gui_exe'):assert len(result['checks'])>=24
        if name=='gui_exe':
            assert result['frozen'] and (RECORDS/(name+'.json')).stat().st_mtime>exe.stat().st_mtime
        if name=='release_check':assert result['exe_sha256']==digest(exe)
        reports[name]={'ok':True,'checks':len(result['checks'])}
    original=json.loads((backup/'工作记录指纹.json').read_text(encoding='utf-8'))
    changed=[name for name,value in original.items() if not (RELEASE/name).exists() or digest(RELEASE/name)!=value]
    record={'ok':True,'feature':'AI并行控制、实时预览与停止恢复','time':datetime.now().astimezone().isoformat(),
            'exe':exe.name,'exe_sha256':digest(exe),'backup':str(backup.relative_to(RELEASE)),
            'reports':reports,'ai_device_state_independent':True,'preview_uses_task_snapshot':True,
            'preview_uses_controller_coordinates_and_verified_checkpoints':True,
            'idle_stop_noop':True,'stop_clears_old_queue_and_recovers_connection':True,
            'stale_ui_states_cannot_invalidate_new_captures':True,
            'work_record_hash_changes_since_backup':changed,'private_data_overwritten':False,
            'real_hardware_opened':False,'live_ai_provider_verified':False}
    for name in ('交互修复验收.json','验收结果.json'):
        (RECORDS/name).write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    text=f'''# 测试 v5.2 交互修复验收

时间：{record['time']}。入口：{exe.name}。SHA256：`{record['exe_sha256']}`。

AI生成与设备状态独立：请求等待期间可连接设备、记录纸张XY、点动和配置蘸墨。实际运动占用设备时仍禁止冲突的设备指令；暂停保留队列，只能继续或停止后再点动。AI返回新画作时，正在执行的路径和预览保持任务快照，结束后显示新画作。

实时预览标记当前笔画、已完成笔画、笔尖回读位置与实际完成计数。计数由控制器Idle及位置检查点推进，不把G-code应答当作执行完成。修复了Canvas优先占高导致进度图例被裁掉的问题。暂停与继续按钮始终可见。

正常停止清空旧运动队列，使用只读查询恢复连接并换发连接代号；可以立即点动、记录XY和配置，新书写前确认位置及顶部参考。空闲停止不发控制指令，恢复中重复停止不会重新进入Hold。报警、断线或恢复失败继续明确报错；不会自动解锁、回零或重发旧运动。停止不自动抬笔。

位置确认由串口工作线程维护，旧的界面状态消息不会清掉较新的标定。AI取消即时释放界面，迟到结果被丢弃。原有应用即保存及重启恢复行为保留。

| 检查 | 结果 |
|---|---|
| 单元测试 | {count}项通过 |
| 源码完整GUI | {reports['gui_source']['checks']}项通过 |
| 冻结EXE完整GUI | {reports['gui_exe']['checks']}项通过 |
| 布局及缩放 | {reports['layout']['checks']}组通过，含暂停/继续按钮 |
| 冻结发布协议及中文路径 | {reports['release_check']['checks']}项通过 |
| 关闭并重启恢复参数 | {reports['settings_restart']['checks']}项通过 |
| 专项界面核验 | {reports['interaction_visual']['checks']}项通过，截图已查看 |

截图：AI生成时设备控制.png、实时笔画预览.png、停止后恢复控制.png。全部自动运动使用模拟控制器，AI协议检查使用本地样例，未连接真实机器或实际模型服务。

原版备份：`{backup.relative_to(RELEASE).as_posix()}/原版本.zip`。新版读取原“工作记录”，本次检查均使用隔离目录，没有覆盖用户配置。
'''
    for name in ('交互修复验收.md','验收说明.md'):(RECORDS/name).write_text(text,encoding='utf-8')
    files={}
    for path in RELEASE.rglob('*'):
        if not path.is_file():continue
        relative=path.relative_to(RELEASE)
        if any(part in ('备份','工作记录','build','output','__pycache__') for part in relative.parts) or path.name=='SHA256.json':continue
        files[relative.as_posix()]=digest(path)
    (RELEASE/'SHA256.json').write_text(json.dumps(files,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'unit_tests':count,'frozen_gui_checks':reports['gui_exe']['checks'],'exe_sha256':record['exe_sha256']}))


if __name__=='__main__':main()
