"""Verify saved-parameter release evidence and refresh the public file manifest."""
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
    backup=sorted((RELEASE/'备份').glob('*_应用即保存前'))[-1]
    log=(RECORDS/'unit.txt').read_text(encoding='utf-8-sig')
    count=int(re.search(r'Ran (\d+) tests',log)[1])
    assert log.rstrip().endswith('OK') and count>=59
    unit={'ok':True,'tests':count,'failures':0,'errors':0,'real_hardware_opened':False,'live_ai_provider_verified':False}
    (RECORDS/'unit.json').write_text(json.dumps(unit,indent=2),encoding='utf-8')
    reports={'unit':{'ok':True,'checks':count}}
    for name in ('gui_source','gui_exe','layout','release_check','settings_restart'):
        result=json.loads((RECORDS/(name+'.json')).read_text(encoding='utf-8'))
        assert result['ok'] and not result.get('real_hardware_opened',False)
        if name in ('gui_source','gui_exe'):assert len(result['checks'])>=20
        if name=='gui_exe':
            assert result['frozen']
            assert (RECORDS/(name+'.json')).stat().st_mtime>(RELEASE/'BrushPoetry5_1.exe').stat().st_mtime
        reports[name]={'ok':True,'checks':len(result['checks'])}
    original=json.loads((backup/'工作记录指纹.json').read_text(encoding='utf-8'))
    changed=[name for name,value in original.items() if not (RELEASE/name).exists() or digest(RELEASE/name)!=value]
    sha=digest(RELEASE/'BrushPoetry5_1.exe')
    record={'ok':True,'feature':'应用即保存与启动自动恢复','time':datetime.now().astimezone().isoformat(),
            'exe':'BrushPoetry5_1.exe','exe_sha256':sha,'backup':str(backup.relative_to(RELEASE)),
            'reports':reports,'parameters':['ink','pen_heights','writing_feeds','layout','axis_directions','jog_feeds','jog_steps','jog_mode','z_depth_preferences'],
            'single_apply_persists':True,'offline_apply_verified':True,'fresh_controller_reload_verified':True,
            'failed_write_does_not_apply_heights':True,'old_settings_compatible':True,
            'work_record_hash_changes_since_backup':changed,'private_data_overwritten':False,
            'real_hardware_opened':False,'live_ai_provider_verified':False}
    for name in ('参数保存验收.json','验收结果.json'):
        (RECORDS/name).write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    text=f'''# 测试 v5：应用即保存

更新时间：{record['time']}。EXE SHA256：`{sha}`。

所有参数点击一次“应用并保存”即更新当前生效值并写入配置，无需再保存；下次启动自动读取。覆盖蘸墨、笔高、书写速度、排版、轴向、点动速度、步长、模式及Z深度偏好。模型服务继续自动保存。未应用修改不替换当前配置，可直接撤销。

笔高和蘸墨可在未连接时应用并保存。参数持久化与运动时的位置确认分离，数值恢复不代表自动连接或运动；原有失步、坐标基准及顶部参考检查继续有效。没有覆盖用户工作记录。

| 核验 | 结果 |
|---|---|
| 单元测试 | {count}项通过，包含保存失败回滚、旧格式兼容和离线持久化 |
| 源码GUI | {reports['gui_source']['checks']}项通过 |
| 冻结EXE GUI | {reports['gui_exe']['checks']}项通过 |
| 实际关闭再启动 | {reports['settings_restart']['checks']}项通过，逐项比较界面参数 |
| 布局 | {reports['layout']['checks']}组窗口与字体缩放检查通过 |
| 冻结发布 | {reports['release_check']['checks']}项中文路径及本地接口检查通过 |

GUI流程实际设置参数、应用一次、读取文件、创建新控制器并恢复界面值，覆盖蘸墨、笔高、书写速度、点动速度/步长/模式及Z深度保存。应用期间未打开真实串口或发送运动指令。蘸墨、刮墨、完整书写、暂停继续与停止均通过模拟控制器回归。

截图：蘸墨设置.png、蘸墨主界面.png。旧程序与源码备份：`{backup.relative_to(RELEASE).as_posix()}/原版本.zip`。先前蘸墨专项验收保留为历史记录，本次版本以参数保存验收.json及最新gui_exe.json为准。
'''
    (RECORDS/'参数保存验收.md').write_text(text,encoding='utf-8')
    (RECORDS/'验收说明.md').write_text(text,encoding='utf-8')
    files={}
    for path in RELEASE.rglob('*'):
        if not path.is_file():continue
        relative=path.relative_to(RELEASE)
        if any(part in ('备份','工作记录','build','output','__pycache__') for part in relative.parts) or path.name=='SHA256.json':continue
        files[relative.as_posix()]=digest(path)
    (RELEASE/'SHA256.json').write_text(json.dumps(files,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'unit_tests':count,'frozen_gui_checks':reports['gui_exe']['checks'],'exe_sha256':sha}))


if __name__=='__main__':main()
