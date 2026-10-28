from __future__ import annotations

import math
import re
import threading
import time
from dataclasses import asdict, dataclass, field


class MachineError(RuntimeError):
    pass


class Cancelled(MachineError):
    pass


@dataclass
class State:
    connected: bool = False
    ready: bool = False
    port: str = ""
    firmware: str = ""
    status: str = "未连接"
    frame: str = ""
    xyz: tuple | None = None
    wco: tuple | None = None
    settings: dict = field(default_factory=dict)
    updated: float = 0


def numbers(text):
    try:
        result = tuple(float(x) for x in text.split(",")[:3])
    except ValueError as exc:
        raise MachineError("坐标报告包含非数字") from exc
    if len(result) != 3 or not all(math.isfinite(x) for x in result):
        raise MachineError("坐标报告不完整")
    return result


class Link:
    """One I/O owner, with a separate locked realtime jog-cancel path."""

    def __init__(self, emit=None, serial_factory=None):
        self.emit = emit or (lambda *args: None)
        self.serial_factory = serial_factory
        self.serial = None
        self.state = State()
        self.buffer = bytearray()
        self.write_lock = threading.Lock()
        self.motion_cancel = threading.Event()
        self.closing = threading.Event()
        self.moving = False
        self.scale = None
        self.opening = False

    def snapshot(self):
        return asdict(self.state)

    def publish(self):
        self.emit("state", self.snapshot())

    def fail(self, reason):
        self.state.ready = False
        self.state.xyz = None
        self.state.status = str(reason)
        self.publish()

    def write(self, data, motion=False):
        with self.write_lock:
            if self.closing.is_set():
                raise MachineError("正在断开连接")
            if motion and self.motion_cancel.is_set():
                raise Cancelled("移动已取消")
            if self.serial is None:
                raise MachineError("串口未连接")
            if self.serial.write(data) != len(data):
                raise MachineError("串口发送不完整；没有重发移动命令")
        self.emit("log", {"direction": "TX", "text": repr(data)})

    def cancel_jog(self):
        # Fence every motion write, including release-before-worker-start races.
        self.motion_cancel.set()
        with self.write_lock:
            if self.serial is not None:
                try:
                    self.serial.write(b"\x85")
                    self.emit("log", {"direction": "TX", "text": "Jog cancel 0x85"})
                except (OSError, ValueError):
                    pass

    def line(self, deadline):
        while time.monotonic() < deadline:
            if self.closing.is_set():
                raise MachineError("连接已关闭")
            if b"\n" in self.buffer:
                raw, _, rest = self.buffer.partition(b"\n")
                self.buffer = bytearray(rest)
                text = raw.decode("ascii", errors="replace").strip()
                if not text:
                    continue
                self.emit("log", {"direction": "RX", "text": text})
                if text.startswith("Grbl ") and not self.opening:
                    raise MachineError("控制器重启，位置记录已失效；请重新连接")
                if text.upper().startswith("ALARM"):
                    raise MachineError("控制器报警：" + text)
                return text
            chunk = self.serial.read(4096)
            if chunk:
                self.buffer.extend(chunk)
            if len(self.buffer) > 32768:
                raise MachineError("收到异常串口数据，请核对波特率")
        raise MachineError("串口响应超时；没有重发移动命令")

    def status_line(self, text):
        if not (text.startswith("<") and text.endswith(">")):
            return False
        parts = text[1:-1].split("|")
        values = dict(p.split(":", 1) for p in parts[1:] if ":" in p)
        self.state.status = parts[0]
        if self.scale is not None:
            self.state.xyz = None
            if "WCO" in values:
                offset = tuple(x * self.scale for x in numbers(values["WCO"]))
                if self.state.wco is not None and self.state.ready:
                    if max(abs(a-b) for a, b in zip(offset, self.state.wco)) > .002:
                        raise MachineError("工作坐标偏移发生变化，原位置记录已失效")
                self.state.wco = offset
            if "WPos" in values:
                self.state.xyz = tuple(x * self.scale for x in numbers(values["WPos"]))
            elif "MPos" in values and self.state.wco is not None:
                self.state.xyz = tuple(x*self.scale-o for x, o in zip(numbers(values["MPos"]), self.state.wco))
            if self.state.xyz is not None:
                self.state.updated = time.monotonic()
        self.publish()
        return True

    def command(self, text, timeout=4, motion=False):
        self.write((text+"\n").encode("ascii"), motion=motion)
        result = []
        until = time.monotonic()+timeout
        while True:
            line = self.line(until)
            if self.status_line(line):
                continue
            if line == "ok":
                return result
            if line.lower().startswith("error:"):
                raise MachineError("控制器拒绝命令：" + line)
            result.append(line)

    def refresh(self, timeout=3):
        self.write(b"?")
        until = time.monotonic()+timeout
        while True:
            line = self.line(until)
            if self.status_line(line):
                return self.snapshot()

    def parser_state(self):
        lines = self.command("$G")
        report = next((x for x in lines if x.startswith("[GC:") and x.endswith("]")), None)
        if not report:
            raise MachineError("无法读取当前工作坐标系")
        modes = report[4:-1].split()
        frame = next((x for x in modes if x in ("G54", "G55", "G56", "G57", "G58", "G59")), None)
        if not frame:
            raise MachineError("未知工作坐标系")
        if self.state.ready and frame != self.state.frame:
            raise MachineError("工作坐标系已改变，需要重新标定")
        self.state.frame = frame
        return report

    def connect(self, port, baud=115200, dtr=False, rts=False):
        self.close()
        self.closing.clear()
        self.motion_cancel.clear()
        self.buffer.clear()
        self.scale = None
        self.state = State(port=port, status="正在识别")
        self.opening = True
        try:
            if self.serial_factory is None:
                import serial
                factory = serial.Serial
            else:
                factory = self.serial_factory
            wire = factory(port=None, baudrate=int(baud), timeout=.05, write_timeout=.5)
            self.serial = wire
            wire.dtr = bool(dtr)
            wire.rts = bool(rts)
            wire.port = port
            wire.open()
            self.state.connected = True
            self.closing.wait(0 if self.serial_factory else 1.8)
            if getattr(self,'expected_bottom_sleep',False):
                from .z_initialization import recover_interrupted_sleep
                recover_interrupted_sleep(self)
            info = self.command("$I")
            if not any(re.match(r"\[VER:1\.1(?:[a-z.]|\])", x, re.I) for x in info):
                raise MachineError("未识别为 GRBL 1.1，暂不允许运动；请保存诊断日志")
            self.state.firmware = " ".join(info)
            for line in self.command("$$"):
                match = re.fullmatch(r"\$(\d+)=([-+0-9.]+)", line)
                if match:
                    self.state.settings[match[1]] = float(match[2])
            report_units = self.state.settings.get("13")
            if report_units not in (0, 1):
                raise MachineError("无法确定 $13 坐标报告单位")
            self.scale = 25.4 if report_units else 1
            for axis, key in zip("XYZ", ("110", "111", "112")):
                value = self.state.settings.get(key)
                if value is None or not math.isfinite(value) or value <= 0:
                    raise MachineError("无法读取 "+axis+" 轴的固件速度上限")
            self.parser_state()
            until = time.monotonic()+6
            while time.monotonic() < until:
                self.refresh()
                if self.state.xyz is not None:
                    break
                self.closing.wait(.1)
            if self.state.xyz is None:
                raise MachineError("未收到工作坐标/WCO；没有把机器坐标冒充纸面坐标")
            if self.state.status != "Idle":
                raise MachineError("控制器当前为 "+self.state.status+"；请先在原软件中停止任务")
            self.opening = False
            self.state.ready = True
            self.publish()
            return self.snapshot()
        except Exception as exc:
            self.close()
            self.fail(str(exc))
            raise

    def capture(self):
        if not self.state.ready:
            raise MachineError("请先连接并识别控制器")
        self.refresh()
        if self.state.status != "Idle" or self.state.xyz is None:
            raise MachineError("请先停止移动，等控制器空闲后再记录")
        self.parser_state()
        return self.snapshot()

    def jog(self, axis, distance, feed, release):
        if axis not in ("X", "Y", "Z"):
            raise ValueError("请选择 X/Y/Z")
        if not all(math.isfinite(x) for x in (distance, feed)) or not .001 <= abs(distance) <= 10000 or feed <= 0:
            raise ValueError("移动距离应为 0.001–10000 mm，速度应大于0")
        if release.is_set() or self.motion_cancel.is_set():
            raise Cancelled("按键已松开，没有发送移动命令")
        start = self.capture()
        actual_feed = min(feed, self.state.settings[str(110+"XYZ".index(axis))])
        self.moving = True
        try:
            if release.is_set():
                raise Cancelled("按键已松开")
            self.command(f"$J=G91 G21 {axis}{distance:.3f} F{actual_feed:.1f}", motion=True)
            until = time.monotonic()+60*abs(distance)/actual_feed+10
            while time.monotonic() < until:
                if release.is_set() and not self.motion_cancel.is_set():
                    self.cancel_jog()
                self.refresh()
                if self.state.status == "Idle":
                    # Acknowledgement alone never means the physical move finished.
                    return {"start": start["xyz"], "end_counts": self.state.xyz,
                            "cancelled": self.motion_cancel.is_set(), "feed": actual_feed,
                            "physical_position_measured": False}
                release.wait(.06) if not release.is_set() else self.closing.wait(.06)
            raise MachineError("移动未按时结束；已取消并作废位置记录")
        except Exception:
            self.cancel_jog()
            raise
        finally:
            self.moving = False

    def close(self):
        if self.moving:
            self.cancel_jog()
        self.closing.set()
        with self.write_lock:
            if self.serial is not None:
                try:
                    self.serial.close()
                finally:
                    self.serial = None
        self.state.connected = self.state.ready = False
        self.state.xyz = None

