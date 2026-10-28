"""Buffered GRBL sender with independent hold/resume and full-task cancellation."""
from __future__ import annotations

import math
import re
import threading
import time
import uuid
from collections import deque

from .grbl import Cancelled, Link, MachineError


def checked_program(lines):
    allowed = {"G21", "G94", "G90", "G4P0"}
    result = []
    for text in lines:
        if text not in allowed:
            dwell=re.fullmatch(r'G4P(\d+(?:\.\d{1,3})?)',text)
            if dwell:
                if not 0<=float(dwell[1])<=30:raise ValueError('停留须为0–30秒')
            elif not text.startswith("G1 "):
                raise ValueError("直接书写只接受已检查的直线轨迹")
            tokens = [] if dwell else text[3:].split()
            keys = set()
            for token in tokens:
                if not re.fullmatch(r"[XYZF][-+]?(?:\d+(?:\.\d*)?|\.\d+)", token):
                    raise ValueError("轨迹字段格式无效")
                if token[0] in keys or not math.isfinite(float(token[1:])):
                    raise ValueError("轨迹字段重复或数值无效")
                keys.add(token[0])
            if not dwell and ("F" not in keys or not keys.intersection("XYZ")):
                raise ValueError("移动必须有轴和明确进给")
            feed = 1 if dwell else next(float(t[1:]) for t in tokens if t[0] == "F")
            if feed <= 0:
                raise ValueError("进给必须大于0")
        encoded = (text+"\n").encode("ascii")
        if len(encoded) > 79:
            raise ValueError("轨迹单行过长")
        result.append(encoded)
    if not result or result[:3] != [b"G21\n", b"G94\n", b"G90\n"] or result[-1] != b"G4P0\n":
        raise ValueError("轨迹缺少单位、坐标模式或完成同步")
    return result


class DirectLink(Link):
    def __init__(self, emit=None, serial_factory=None):
        super().__init__(emit, serial_factory)
        self.generation = None
        self.program_running = False
        self.abort = threading.Event()
        self.paused = threading.Event()
        self.startup_checked = False
        self.response_timeout = 4
        self.stop_wait = 3
        self.reset_pending = False
        self.buffer_budget = 120

    def connect(self, *args, **kwargs):
        self.startup_checked = False
        result = super().connect(*args, **kwargs)
        try:
            # GRBL reports WCO intermittently. WPos alone can be shown on
            # screen, but a reusable paper reference also requires the offset.
            until = time.monotonic()+6
            while self.state.wco is None and time.monotonic()<until:
                self.refresh()
                if self.state.wco is None:self.closing.wait(.1)
            if self.state.wco is None or self.state.status!='Idle':
                raise MachineError('尚未取得完整空闲坐标与工作偏移，请稍后重新连接')
            seen = set()
            for line in self.command("$N"):
                match = re.match(r"\$N(\d+)=(.*)", line)
                if match:
                    seen.add(match[1])
                    code = match[2].strip()
                    words = re.findall(r"[A-Z][-+0-9.]+", code)
                    if "".join(words) != code.replace(" ", "") or any(w not in {"G17","G21","G90","G94","G54","M5","M9"} for w in words):
                        raise MachineError("控制器启动代码含运动或其他操作，无法保证取消任务后不再移动")
            if not {"0","1"}.issubset(seen):
                raise MachineError("未能完整读取控制器启动代码")
            self.startup_checked = True
            size=re.search(r"\[OPT:[^,\]]+,\d+,(\d+)\]",self.state.firmware)
            self.buffer_budget=min(120,int(size[1])-1) if size else 120
            self.generation = str(uuid.uuid4())
            self.reset_pending = False
            return self.snapshot()
        except Exception:
            self.close()
            raise

    def realtime(self, data):
        with self.write_lock:
            if self.serial is not None:
                if self.serial.write(data) != len(data):
                    raise MachineError("实时控制发送失败")
        self.emit("log", {"direction": "TX", "text": repr(data)})

    def pause_program(self):
        with self.write_lock:
            if not self.program_running or self.abort.is_set():
                return
            self.paused.set()
            if self.serial is not None:
                self.serial.write(b"!")
        self.emit("job_state", "正在减速暂停")

    def resume_program(self):
        with self.write_lock:
            if not self.program_running or self.abort.is_set() or not self.paused.is_set():
                return
            if self.state.status not in ("Hold:0", "Idle"):
                raise MachineError("请等待减速完成后再继续")
            self.serial.write(b"~")
            self.paused.clear()
        self.emit("job_state", "继续书写")

    def stop_program(self):
        # Lock and cancellation flag fence all future ordinary G-code writes.
        self.abort.set()
        self.paused.set()
        try:self.realtime(b"!")
        except (OSError,MachineError):pass
        self.emit("job_state", "正在停止并取消任务")

    def cancel_jog(self):
        if self.program_running:
            self.stop_program()
        else:
            super().cancel_jog()

    def _send_program_line(self, data):
        with self.write_lock:
            if self.abort.is_set() or self.paused.is_set() or self.closing.is_set():
                return False
            if self.serial is None or self.serial.write(data) != len(data):
                raise MachineError("发送中断；没有重新发送运动命令")
        self.emit("log", {"direction": "TX", "text": repr(data)})
        return True

    def _stream_lines(self):
        chunk = self.serial.read(4096)
        if chunk:
            self.buffer.extend(chunk)
        if len(self.buffer) > 32768:
            raise MachineError("串口接收缓冲异常")
        result = []
        while b"\n" in self.buffer:
            raw, _, tail = self.buffer.partition(b"\n")
            self.buffer = bytearray(tail)
            line = raw.decode("ascii", errors="replace").strip()
            if line:
                self.emit("log", {"direction": "RX", "text": line})
                result.append(line)
        return result

    def _cancel_and_flush(self):
        # Feed-hold decelerates first. Reset then clears RX/planner queues so a
        # later '~' or new task cannot resume old moves. Startup was checked.
        try:
            self.realtime(b"!")
            until = time.monotonic()+self.stop_wait
            last_query = 0
            while self.serial is not None and time.monotonic() < until:
                now = time.monotonic()
                if now-last_query >= .2:
                    self.realtime(b"?"); last_query = now
                stopped = False
                for line in self._stream_lines():
                    if line.startswith("<"):
                        self.status_line(line)
                        stopped = self.state.status in ("Hold:0", "Idle", "Alarm")
                if stopped:
                    break
        except (OSError, ValueError, MachineError):
            pass
        finally:
            try:
                if self.serial is not None and self.startup_checked:
                    self.realtime(b"\x18");self.reset_pending=True
            except (OSError,MachineError):pass
            self.state.ready = False
            self.state.xyz = None
            self.state.status = "任务已取消，需要重新连接并确认纸张位置"
            self.publish()

    def recover_after_stop(self):
        """Read back a stopped controller without resending any old movement."""
        if self.program_running:raise MachineError('先等待任务停止')
        if self.serial is None or not self.state.connected:raise MachineError('串口已断开，请重新连接')
        if not self.reset_pending:self._cancel_and_flush()
        self.opening=True
        try:
            deadline=time.monotonic()+4;reset_seen=False
            while time.monotonic()<deadline and not reset_seen:
                for line in self._stream_lines():
                    if line.startswith('Grbl '):reset_seen=True
                    elif line.upper().startswith('ALARM'):raise MachineError('控制器报警，需排除后重新连接')
            if not reset_seen:raise MachineError('停止后未收到控制器就绪信息，请重新连接')
            self.parser_state()
            deadline=time.monotonic()+4
            while time.monotonic()<deadline:
                self.refresh()
                if self.state.status=='Idle' and self.state.xyz is not None and self.state.wco is not None:break
            else:raise MachineError('停止后控制器未空闲，请重新连接')
            self.generation=str(uuid.uuid4())
            self.abort.clear();self.paused.clear();self.motion_cancel.clear();self.reset_pending=False
            self.state.ready=True;self.publish()
            return self.snapshot()
        finally:self.opening=False

    def stream(self, program, reference):
        data = checked_program(program["lines"])
        checkpoints = program.get('checkpoints', [])
        previous_checkpoint = -1
        for checkpoint in checkpoints:
            index = checkpoint['line']
            if not isinstance(index,int) or not previous_checkpoint < index < len(data)-1 or data[index] != b'G4P0\n':
                raise ValueError('动作同步点无效')
            if len(checkpoint['xyz']) != 3 or not all(math.isfinite(v) for v in checkpoint['xyz']):
                raise ValueError('动作同步位置无效')
            previous_checkpoint = index
        if any(len(line)>self.buffer_budget for line in data):
            raise MachineError("控制器串口缓冲区不足以接收轨迹单行")
        if self.program_running:
            raise MachineError("已有书写任务在运行")
        if reference.get("generation") != self.generation:
            raise MachineError("纸张位置不属于本次连接，请重新采用或记录")
        if self.abort.is_set():
            raise Cancelled("任务已取消")
        try:state = self.capture()
        except MachineError:
            if self.abort.is_set():raise Cancelled('任务已取消') from None
            raise
        if state["frame"] != reference["frame"] or state["wco"] is None or max(abs(a-b) for a,b in zip(state["wco"],reference["wco"])) > .002:
            raise MachineError("工作坐标已改变，请重新确定纸张位置")
        if not self.startup_checked:
            raise MachineError("控制器启动状态尚未核对")
        self.program_running = True
        self.paused.clear()
        pending = deque()
        outstanding = 0
        sent = acknowledged = 0
        max_outstanding = 0
        last_valid = last_ack = time.monotonic()
        last_query = 0
        began = time.monotonic()
        paused_seconds = 0
        pause_began = None
        final_query = False
        final_status_seen = False
        checkpoint_index = 0
        checkpoint_query = False
        checkpoint_status_seen = False
        checkpoint_completed_at = None
        announced_checkpoint = None
        try:
            while True:
                now = time.monotonic()
                if self.abort.is_set():
                    self._cancel_and_flush()
                    raise Cancelled("任务已停止并清空；请重新连接、确认纸张位置后再开始")
                if self.paused.is_set():
                    if pause_began is None:pause_began = now
                elif pause_began is not None:
                    paused_seconds += now-pause_began
                    pause_began = None
                    last_ack = now
                checkpoint = checkpoints[checkpoint_index] if checkpoint_index < len(checkpoints) else None
                if checkpoint and announced_checkpoint!=checkpoint_index:
                    announced_checkpoint=checkpoint_index
                    self.emit('phase_started',{k:checkpoint.get(k) for k in ('label','stroke','phase','line')})
                send_limit = checkpoint['line']+1 if checkpoint else len(data)
                while sent < send_limit and outstanding+len(data[sent]) <= self.buffer_budget:
                    if not self._send_program_line(data[sent]):
                        break
                    pending.append(len(data[sent])); outstanding += len(data[sent]); sent += 1
                    max_outstanding=max(max_outstanding,outstanding)
                if now-last_query >= .25:
                    self.realtime(b"?"); last_query = now
                for line in self._stream_lines():
                    last_valid = time.monotonic()
                    if line == "ok":
                        if not pending:
                            raise MachineError("收到无法匹配的应答，已停止任务")
                        outstanding -= pending.popleft(); acknowledged += 1; last_ack = last_valid
                        self.emit("program_progress", {"acknowledged": acknowledged, "total": len(data),
                                  "fraction": min(.99,acknowledged/len(data)), "completed": False})
                    elif line.lower().startswith(("error:", "alarm")) or line.startswith("Grbl "):
                        raise MachineError("控制器中断书写："+line)
                    elif self.status_line(line):
                        if checkpoint_query:checkpoint_status_seen = True
                        if final_query:final_status_seen = True
                        if self.paused.is_set() and self.state.status == "Hold:0":
                            self.emit("job_state", "已暂停，可继续")
                if checkpoint and acknowledged > checkpoint['line'] and not pending:
                    if not checkpoint_query:
                        self.realtime(b'?');checkpoint_query = True
                    elif checkpoint_status_seen and not self.paused.is_set() and self.state.status == 'Idle':
                        if self.state.xyz is None or max(abs(a-b) for a,b in zip(self.state.xyz,checkpoint['xyz'])) >= .03:
                            raise MachineError('动作终点与回读不同，后续动作未发送：'+checkpoint.get('label',''))
                        if checkpoint_completed_at is None:
                            checkpoint_completed_at = time.monotonic()
                        if time.monotonic()-checkpoint_completed_at >= checkpoint.get('settle',0):
                            self.emit('phase_complete', {'label':checkpoint.get('label',''),
                                      'index':checkpoint_index+1,'total':len(checkpoints),
                                      'stroke':checkpoint.get('stroke'),'phase':checkpoint.get('phase'),
                                      'xyz':self.state.xyz})
                            checkpoint_index += 1
                            checkpoint_query = checkpoint_status_seen = False
                            checkpoint_completed_at = None
                if sent == len(data) and not pending:
                    # Final G4P0 acknowledgement is a planner-completion barrier;
                    # completion also needs a later Idle and final position.
                    if not final_query:
                        self.realtime(b"?"); final_query = True
                    elif final_status_seen and not self.abort.is_set() and not self.paused.is_set() and self.state.status == "Idle" and self.state.xyz is not None and max(abs(a-b) for a,b in zip(self.state.xyz,program["end"])) < .03:
                        self.emit("program_progress", {"acknowledged": acknowledged, "total": len(data), "fraction": 1., "completed": True})
                        return {"completed": True, "position": self.state.xyz, "elapsed_seconds": round(time.monotonic()-began,2),
                                "physical_position_measured": False,"max_unacked_bytes":max_outstanding}
                if now-last_valid > self.response_timeout:
                    raise MachineError("书写时串口无响应，没有重发运动命令")
                if pending and not self.paused.is_set() and now-last_ack > program.get("ack_timeout",45):
                    raise MachineError("轨迹应答超时，任务已取消")
                active_pause = now-pause_began if pause_began is not None else 0
                if now-began-paused_seconds-active_pause > program.get("max_seconds",1800):
                    raise MachineError("任务超过允许用时，已停止")
        except Cancelled:
            raise
        except Exception:
            self.abort.set()
            self._cancel_and_flush()
            raise
        finally:
            self.program_running = False
            self.paused.clear()

    def close(self):
        if getattr(self,"program_running",False):
            self.stop_program()
            self._cancel_and_flush()
            self.program_running = False
        super().close()
        self.generation = None
        self.abort.clear()
        self.paused.clear()
