"""Assemble v5.4 evidence without altering any saved user parameters."""
from datetime import datetime
from pathlib import Path
import hashlib
import json
import zipfile

SOURCE=Path(__file__).resolve().parent.parent
RELEASE=SOURCE.parent
RECORDS=RELEASE/'核验记录'


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    exe=RELEASE/'BrushPoetry5_4.exe';exe_hash=digest(exe)
    backup=sorted((RELEASE/'备份').glob('*_往返刮墨与回正前'))[-1]
    reports={}
    for name in ('unit','gui_source','gui_exe','layout','release_check','scrape_visual'):
        value=json.loads((RECORDS/(name+'.json')).read_text(encoding='utf-8'))
        assert value['ok'] and not value.get('real_hardware_opened',False),name
        reports[name]={'ok':True,'checks':value.get('tests',len(value.get('checks',[])))}
        if name=='gui_exe':assert value['frozen'] and value['exe_sha256']==exe_hash
        if name=='release_check':assert value['exe_sha256']==exe_hash
    assert reports['unit']['checks']>=90
    assert reports['gui_source']['checks']>=27 and reports['gui_exe']['checks']>=27
    assert reports['layout']['checks']==12
    previous={}
    with zipfile.ZipFile(backup/'原版本.zip') as archive:
        for name in archive.namelist():
            if '/' not in name and name.endswith('.exe'):
                original_hash=hashlib.sha256(archive.read(name)).hexdigest()
                assert digest(RELEASE/name)==original_hash,name
                previous[name]=original_hash
    original=json.loads((backup/'工作记录指纹.json').read_text(encoding='utf-8'))
    current={p.name:digest(p) for p in (RELEASE/'工作记录').iterdir() if p.is_file()}
    changed=[name for name,sha in original.items() if current.get(name)!=sha]
    result={'ok':True,'version':'5.4','feature':'两轮往返刮墨、墨碟边缘轻蹭与可调补墨间隔',
            'time':datetime.now().astimezone().isoformat(),'exe':exe.name,'exe_sha256':exe_hash,
            'backup':str(backup.relative_to(RELEASE)),'reports':reports,
            'scrape_round_trips':2,'scrape_legs':4,'edge_round_trips':1,
            'new_configuration_redip_mm':500,'saved_redip_preserved':True,
            'separate_calibrated_scrape_and_edge_heights':True,
            'edge_travel_mm':[.05,5],'same_y':True,'cross_regions_raised':True,
            'private_data_overwritten':False,'user_record_changes_since_backup':changed,
            'previous_executables_unchanged':previous,
            'real_hardware_opened':False,'physical_brush_recovery_verified':False,
            'live_ai_provider_verified':False}
    for name in ('往返刮墨与回正验收.json','验收结果.json'):
        (RECORDS/name).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    text=f'''# 测试 v5.4：往返刮墨与边缘回正

入口：{exe.name}。修改前完整备份：`{backup.relative_to(RELEASE).as_posix()}/原版本.zip`。原四个 EXE 保留，哈希未变。

每次补墨：抬笔到取墨点、下降停留、抬笔到沟槽起点、下降到独立刮墨高度、起点→终点→起点共两轮（四程）、抬笔到墨碟边缘、下降到独立轻触高度、边缘两点短距离轻蹭一来回、抬笔返回出发 X。整个流程 Y 不变，每次升降、定位和每一程结束均经控制器空闲与位置回读检查。直接书写和导出使用同一规划。

自动补墨间隔可在设置页修改，新配置初始 500 mm；已有配置的间隔原样保留。首笔前取墨，只累计落笔书写长度，到阈值后在下一笔前补墨，不拆分长笔画、末笔后不补墨。空移、刮墨、边缘轻蹭不计入。蓄墨停留、刮墨速度和边缘轻蹭速度可调，均受原有范围或固件速度上限约束。

新版首次使用需在“设置→蘸墨与刮墨”实测记录独立刮墨高度、边缘回正起点/终点 X 和轻触高度。高度为距机械底部的毫米数，数值越大笔越高。边缘两点均须位于纸外，行程 0.05–5 mm；各接触高度至少低于安全抬笔 0.05 mm。程序没有猜测的接触默认值，参数不全或墨盒未确认时禁止蘸墨。先抬笔预演，再低速试蘸。

应用即保存，下次启动读取；记录和应用不运动。位置配置升级为 writer-setup/5，兼容读入 /3 与 /4。实测接触高度使用相对底部的数值，新连接换算到本次 Z 基准，不沿用旧绝对 Z。其他坐标、速度、模型商与作品未被核验程序修改。当前工作记录与备份相比变动文件：{len(changed)} 份；若用户在核验期间操作旧版，保留其最新内容。

| 核验 | 结果 |
|---|---:|
| 单元与模拟控制器 | {reports['unit']['checks']} 项通过 |
| 源码 GUI | {reports['gui_source']['checks']} 项通过 |
| 冻结 EXE GUI | {reports['gui_exe']['checks']} 项通过 |
| 窗口与 DPI | {reports['layout']['checks']} 组通过 |
| 冻结发布与本地 HTTP 协议 | {reports['release_check']['checks']} 项通过 |
| 专项设置界面核验 | {reports['scrape_visual']['checks']} 项通过 |

覆盖正反 X/Z、两轮往返及边缘阶段顺序、跨区抬笔、返回出发点、全程抬笔预演、500 mm 阈值、旧设置迁移与保存恢复、缺失参数/超程/纸内边缘拦截、暂停/继续、停止及错误回读阻止后续动作。保留 AI 生成并行控制、实时笔画预览和停止恢复回归。

窗口截图：往返刮墨主界面.png、往返刮墨设置_接触位置.png、往返刮墨设置_补墨参数.png。所有串口运动使用模拟控制器，模型协议使用本地样例；未连接真实机器或调用真实模型服务。实际笔毛是否回正、含墨和拖墨效果仍需在标定后的实物试验中确认。

SHA-256：`{exe_hash}`。
'''
    for name in ('往返刮墨与回正验收.md','验收说明.md'):(RECORDS/name).write_text(text,encoding='utf-8')
    files={}
    for path in RELEASE.rglob('*'):
        relative=path.relative_to(RELEASE)
        if path.is_file() and path.name!='SHA256.json' and not any(x in ('备份','工作记录','build','output','__pycache__','.vendor') for x in relative.parts):
            files[relative.as_posix()]=digest(path)
    (RELEASE/'SHA256.json').write_text(json.dumps(files,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'exe':exe.name,'reports':reports,'private_data_overwritten':False}))


if __name__=='__main__':main()
