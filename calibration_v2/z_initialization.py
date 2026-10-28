"""GRBL sleep/reset handshake. Never writes settings, homes, or changes zero."""
from __future__ import annotations

import re
import json
import time
import uuid
from pathlib import Path

from .grbl import Cancelled, MachineError


def firmware_identity(report):
    return sorted(re.findall(r'\[(?:VER|OPT):[^\]]*\]',report))


def save_sleep_journal(link):
    path=getattr(link,'sleep_journal',None)
    if path is None:return
    path=Path(path)
    if not getattr(link,'expected_bottom_sleep',False):
        path.unlink(missing_ok=True);return
    value={'port':link.bottom_sleep_port,'firmware':link.bottom_sleep_firmware,'stage':link.bottom_sleep_stage}
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8');temp.replace(path)


def load_sleep_journal(link, path):
    link.sleep_journal=Path(path)
    if not link.sleep_journal.exists():return
    value=json.loads(link.sleep_journal.read_text(encoding='utf-8'))
    if (set(value)!={'port','firmware','stage'} or not isinstance(value['port'],str)
            or not isinstance(value['firmware'],list) or not all(isinstance(v,str) for v in value['firmware'])
            or value['stage'] not in ('requested','sleep','reset')):
        raise ValueError('Z 初始化恢复记录无效')
    link.bottom_sleep_port=value['port'];link.bottom_sleep_firmware=value['firmware']
    link.bottom_sleep_stage=value['stage'];link.expected_bottom_sleep=True


def initialize_bottom(link, cancel, settle_seconds=2.):
    def check():
        if cancel.is_set() or link.closing.is_set():raise Cancelled('Z 初始化已停止，请重新连接')

    def wait_status(wanted, timeout=4):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            check(); state = link.refresh(timeout=min(1., max(.05, until-time.monotonic())))
            if state['status'] in wanted:return state
            if state['status'].startswith(('Alarm', 'Door')):
                raise MachineError('Z 初始化遇到非预期状态：' + state['status'])
            if cancel.wait(.04):check()
        raise MachineError('Z 初始化等待状态超时：' + '/'.join(wanted))

    check()
    if not link.startup_checked or link.state.status != 'Idle':raise MachineError('控制器尚未通过空闲及启动代码检查')
    if link.state.settings.get('1') != 255:
        raise MachineError('Z 自动抬笔需要当前 $1=255 保持锁定；未修改固件设置')
    help_lines = link.command('$'); check()
    if not any('$SLP' in line for line in help_lines):
        raise MachineError('当前固件未报告 $SLP 支持，无法自动释放落底')
    # Parking firmware can retract during sleep. It is outside this machine profile.
    option = re.search(r'\[OPT:([^,\]]*)', link.state.firmware)
    if option is None or 'P' in option[1]:
        raise MachineError('无法确认无自动停靠动作的固件配置，未执行释放')
    link.state.ready = False; link.publish()
    link.emit('notice', '正在释放落底（全部电机短暂释放）')
    sleeping = False
    try:
        check()
        link.bottom_sleep_port=link.state.port;link.bottom_sleep_firmware=firmware_identity(link.state.firmware)
        link.bottom_sleep_stage='requested'
        link.expected_bottom_sleep=True
        save_sleep_journal(link)
        link.command('$SLP'); sleeping = True
        wait_status({'Sleep'})
        link.bottom_sleep_stage='sleep'
        save_sleep_journal(link)
        if cancel.wait(settle_seconds):check()
        check()
        # Expect exactly one reset banner; all other resets still invalidate the link.
        # Preserve unread alarm/reset lines; a queued alarm must not disappear
        # merely because this operation is about to request its own reset.
        link.opening = True;link.bottom_sleep_stage='reset';save_sleep_journal(link);link.realtime(b'\x18')
        until = time.monotonic() + 4
        while True:
            check(); line = link.line(until)
            if line.startswith('Grbl '):break
        link.opening = False
        state = link.refresh(); check()
        if state['status'] != 'Alarm':raise MachineError('睡眠恢复未进入预期锁定状态，未自动解锁')
        link.command('$X');link.expected_bottom_sleep=False;save_sleep_journal(link);check()  # Only our own sleep/reset alarm.
        # Discard pre-reset WCO and modal state, including volatile G92 offsets.
        link.state.wco = None; link.state.frame = ''; link.parser_state()
        state = wait_status({'Idle'})
        until = time.monotonic() + 4
        while (state['xyz'] is None or state['wco'] is None) and time.monotonic() < until:
            check(); state = link.refresh()
        if state['xyz'] is None or state['wco'] is None:raise MachineError('恢复后缺少坐标或工作偏移')
        check(); link.generation = str(uuid.uuid4())
        link.abort.clear(); link.paused.clear(); link.motion_cancel.clear(); link.reset_pending = False
        link.state.ready = True
        return link.snapshot()
    except Exception as exc:
        # Do not reset/unlock/move after cancellation or an unexpected alarm.
        link.state.ready = False
        if '控制器报警' in str(exc) or '控制器拒绝' in str(exc):
            link.expected_bottom_sleep=False;save_sleep_journal(link)
        if sleeping:link.state.status = 'Z 初始化未完成，请重新连接'
        link.publish()
        raise
    finally:
        link.opening = False


def recover_interrupted_sleep(link):
    """A new explicit connect may wake only a sleep initiated by this link."""
    if not getattr(link,'expected_bottom_sleep',False):return
    if link.state.port != link.bottom_sleep_port:
        link.expected_bottom_sleep=False;save_sleep_journal(link);return
    state=link.refresh()
    if state['status']=='Idle':
        link.expected_bottom_sleep=False;save_sleep_journal(link);return
    if state['status']=='Sleep':
        link.bottom_sleep_stage='reset';save_sleep_journal(link);link.write(b'\x18');until=time.monotonic()+4
        while not link.line(until).startswith('Grbl '):pass
        state=link.refresh()
    if state['status']!='Alarm' or link.bottom_sleep_stage!='reset':
        link.expected_bottom_sleep=False
        save_sleep_journal(link)
        raise MachineError('上次 Z 初始化未恢复，当前不是本流程的睡眠锁定')
    identity=firmware_identity(' '.join(link.command('$I')))
    if identity!=link.bottom_sleep_firmware:
        link.expected_bottom_sleep=False
        save_sleep_journal(link)
        raise MachineError('控制器身份已改变，未自动解锁')
    # Recheck startup blocks before any reset on the newly opened connection.
    seen=set()
    for line in link.command('$N'):
        match=re.fullmatch(r'\$N([01])=(.*)',line)
        if match:
            seen.add(match[1]);code=match[2].strip();words=re.findall(r'[A-Z][-+0-9.]+',code)
            if ''.join(words)!=code.replace(' ','') or any(w not in {'G17','G21','G90','G94','G54','M5','M9'} for w in words):
                raise MachineError('控制器启动代码不安全，未恢复睡眠')
    if seen!={'0','1'}:raise MachineError('未完整读取启动代码，未恢复睡眠')
    link.command('$X');state=link.refresh()
    if state['status']!='Idle':raise MachineError('上次 Z 初始化未恢复，请重新连接')
    link.expected_bottom_sleep=False;save_sleep_journal(link);link.state.wco=None
