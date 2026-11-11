from __future__ import annotations

import json
import copy
import queue
import threading
import time
from datetime import datetime
from pathlib import Path

from calibration_v2.grbl import Cancelled, MachineError
from calibration_v2.writer_protocol import DirectLink
from .model import Setup
from .planner import build_program


class Controller:
    def __init__(self, data_dir, serial_factory=None, auto_z=False):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.setup_file = self.data_dir / "位置与笔高.json"
        self.setup = Setup.load(self.setup_file) if self.setup_file.exists() else Setup()
        self.events = queue.Queue()
        self.tasks = queue.Queue()
        self.link = DirectLink(self.emit, serial_factory)
        self.busy = False
        self.poll_pending = False
        self.active = ""
        self.closing = False
        self.closed = False
        self.pending_disconnect = False
        self.release = threading.Event()
        self.holding = False
        self.logs = []
        self.last_program = None
        self.last_result = None
        self.height_guard = None
        self.run_guard = None
        self.reference_invalidated = None
        self.heights_committed = None
        self.z_reference = None
        self.auto_z = auto_z
        self.init_cancel = threading.Event()
        self.settle_seconds = 2.0
        self.z_file = self.data_dir / "Z轴设置.json"
        if auto_z:
            from .z_bottom import BottomReference

            self.z_reference = BottomReference.load_or_migrate(
                self.z_file, self.setup, self.data_dir / "Z顶部参考.json"
            )
            self.setup.fixed_ink_layout = True
            self.setup.configure_fixed_ink()
            self.reference_invalidated = self.z_reference.invalidate
            from calibration_v2.z_initialization import load_sleep_journal

            load_sleep_journal(self.link, self.data_dir / "Z初始化恢复.json")
        self.recovering = False
        self.worker = threading.Thread(target=self._worker, daemon=True)
        self.worker.start()

    def emit(self, kind, value):
        if kind == "log":
            value = {"time": datetime.now().astimezone().isoformat(), **value}
            self.logs.append(value)
        self.events.put((kind, value))

    def _worker(self):
        while True:
            name, fn = self.tasks.get()
            if name == "shutdown":
                self.link.close()
                self._save_session()
                self.closed = True
                self.emit("closed", None)
                return
            try:
                if self.closing:
                    raise Cancelled("正在关闭")
                result = fn()
                if name == "run" and self.link.abort.is_set():
                    raise Cancelled("任务已停止")
                if name == "disconnect":
                    self.setup.confirmed.clear()
                    if self.reference_invalidated:
                        self.reference_invalidated()
                if name != "poll":
                    self.emit("result", {"name": name, "value": result})
            except Cancelled as exc:
                message = str(exc)
                if name == "connect":
                    self.setup.confirmed.clear()
                    if self.z_reference:
                        self.z_reference.invalidate()
                    self.link.fail(message)
                if name == "run":
                    self.setup.confirmed.clear()
                    if self.reference_invalidated:
                        self.reference_invalidated()
                    if not self.closing and not self.pending_disconnect:
                        try:
                            self.recovering = True
                            self.emit("controls", None)
                            self.link.recover_after_stop()
                            message = "任务已停止并清空，连接已恢复；可点动和配置，书写前重新连接自动落底并确认纸张 XY。"
                        except Exception as recovery:
                            self.link.paused.clear()
                            self.link.fail(str(recovery))
                            message = "任务已停止；" + str(recovery)
                        finally:
                            self.recovering = False
                self.emit("cancelled", {"name": name, "message": message})
            except Exception as exc:
                if not isinstance(exc, ValueError):
                    self.setup.confirmed.clear()
                    if self.reference_invalidated:
                        self.reference_invalidated()
                    self.link.fail(str(exc))
                self.emit("error", {"name": name, "message": str(exc)})
            finally:
                if name == "poll":
                    self.poll_pending = False
                else:
                    self.busy = False
                    self.active = ""
                    self.holding = False
                if self.pending_disconnect:
                    self.pending_disconnect = False
                    self.link.close()
                    self.setup.confirmed.clear()
                    if self.reference_invalidated:
                        self.reference_invalidated()
                    self.emit("state", self.link.snapshot())
                    self.emit("notice", "已断开，已保存的位置与笔高仍保留。")
                self.emit("controls", None)

    def submit(self, name, fn):
        if self.closing:
            raise ValueError("正在关闭")
        if self.busy:
            raise ValueError("先等待当前动作完成，或停止当前任务")
        self.busy = True
        self.active = name
        self.tasks.put((name, fn))
        self.emit("controls", None)

    def poll(self):
        if self.link.state.ready and not self.busy and not self.poll_pending and not self.closing:
            self.poll_pending = True
            self.tasks.put(("poll", self.link.refresh))

    def connect(self, port):
        if self.busy:
            raise ValueError("先等待当前动作结束")
        self.setup.confirmed.clear()
        if self.z_reference:
            self.z_reference.invalidate()
        self.init_cancel = threading.Event()

        def operation():
            self.emit("notice", "正在连接")
            self.link.connect(port)
            if not self.auto_z:
                return self.link.snapshot()
            from calibration_v2.z_initialization import initialize_bottom

            state = initialize_bottom(self.link, self.init_cancel, self.settle_seconds)
            if self.init_cancel.is_set():
                raise Cancelled("Z 初始化已停止，请重新连接")
            self.z_reference.bind_bottom(state, self.link.generation)
            self.z_reference.ink_mm = 0
            self.z_reference.apply_to(self.setup, state, self.link.generation)
            self.setup.record("machine_top_left", state, self.link.generation)
            self.setup.configure_fixed_ink(self.z_reference)
            self.z_reference.save(self.z_file)
            self.save_setup()
            self.emit("notice", "正在抬笔")
            # The normal checked sender fences stop requests and verifies the Z-only endpoint.
            program = build_program(
                self.setup, state, self.link.generation, [], "up", self.z_reference
            )
            if self.init_cancel.is_set():
                raise Cancelled("Z 初始化已停止，请重新连接")
            self.link.stream(program, self.setup.reference())
            if self.init_cancel.is_set():
                raise Cancelled("Z 初始化已停止，请重新连接")
            self.emit("notice", "固定布局已就绪：刮墨 +30/+80 mm，纸面 +110 mm")
            return self.link.snapshot()

        self.submit("connect", operation)

    def disconnect(self):
        if self.busy:
            self.pending_disconnect = True
            self.stop()
        else:
            self.submit("disconnect", self.link.close)

    def save_setup(self):
        self.setup.save(self.setup_file)

    def record(self, kind):
        if self.auto_z and kind in ("up", "down", "ink_z"):
            raise ValueError("请在主界面“笔高”输入距机械底部的高度")

        def operation():
            state = self.link.capture()
            if kind in ("scrape_height_mm", "edge_height_mm"):
                if self.z_reference is None:
                    raise ValueError("先建立本次Z基准，再记录接触高度")
                self.z_reference.require(state, self.link.generation)
                self.setup.bind(state, self.link.generation)
                height = self.z_reference.height(state["xyz"][2])
                if not 0 <= height <= 4.55:
                    raise ValueError("当前笔高超出0–4.55 mm范围")
                setattr(self.setup.ink, kind, height)
                self.setup.confirmed.discard("ink")
            else:
                self.setup.record(kind, state, self.link.generation)
            self.save_setup()
            return kind

        self.submit("record", operation)

    def reuse(self):
        def operation():
            state = self.link.capture()
            if self.auto_z:
                self.z_reference.require(state, self.link.generation)
                self.setup.reuse_xy(state, self.link.generation)
            else:
                self.setup.reuse(state, self.link.generation)

        self.submit("reuse", operation)

    def heights(self, up, down, ink=None, painting=None):
        if self.auto_z:

            def relative_operation():
                z = copy.deepcopy(self.z_reference)
                z.set_heights(up, down, z.ink_mm if ink is None else ink, painting)
                setup = copy.deepcopy(self.setup)
                setup.confirmed.discard("ink")
                state = self.link.capture() if self.link.state.ready else self.link.snapshot()
                if z.confirmed:
                    z.apply_to(setup, state, self.link.generation)
                # Relative settings are authoritative. Derived absolute coordinates
                # are snapshotted by connect/run, not committed in a second file here.
                z.save(self.z_file)
                self.z_reference.__dict__.update(z.__dict__)
                self.setup = setup

            self.submit("heights", relative_operation)
            return

        def operation():
            state = self.link.capture() if self.link.state.ready else self.link.snapshot()
            candidate = copy.deepcopy(self.setup)
            confirmed = bool(state.get("ready"))
            if self.z_reference and self.z_reference.active:
                self.z_reference.check_height_values(up, down)
                try:
                    self.z_reference.require(state, self.link.generation)
                except ValueError:
                    confirmed = False
            if confirmed:
                if self.height_guard:
                    self.height_guard(up, down, state, self.link.generation)
                candidate.apply_heights(up, down, state, self.link.generation)
            else:
                candidate.set_heights(up, down)
            candidate.save(self.setup_file)
            self.setup = candidate
            if self.heights_committed:
                self.heights_committed(up, down)

        self.submit("heights", operation)

    def trim(self, amount):
        if self.busy:
            raise ValueError("先等待当前动作完成")
        if self.auto_z:
            self.heights(
                self.z_reference.lift_mm,
                round(self.z_reference.write_mm - amount, 3),
                self.z_reference.ink_mm,
            )
            return
        self.setup.validate(self.link.snapshot(), self.link.generation, needs_origin=False)
        candidate = copy.copy(self.setup)
        candidate.trim(amount)
        if self.height_guard:
            self.height_guard(
                candidate.up_z, candidate.down_z, self.link.snapshot(), self.link.generation
            )
        self.setup.down_z = candidate.down_z
        self.save_setup()
        if self.heights_committed:
            self.heights_committed(self.setup.up_z, self.setup.down_z)
        self.emit("result", {"name": "trim", "value": self.setup.down_z})

    def jog(self, axis, sign, distance, feed, hold=False):
        if self.busy:
            raise ValueError("移动没有结束，不会追加排队")
        if not self.link.state.ready:
            raise ValueError("先连接机器")
        self.release = threading.Event()
        self.link.motion_cancel.clear()
        self.holding = hold

        def operation():
            travel = sign * (1000 if hold else distance)
            if self.auto_z and axis == "Z":
                from .z_bottom import MAX_HEIGHT

                state = self.link.capture()
                z = self.z_reference
                z.require(state, self.link.generation)
                current = z.height(state["xyz"][2])
                target = current - z.down_sign * travel
                if hold:
                    target = 0 if sign * z.down_sign > 0 else MAX_HEIGHT
                if not 0 <= target <= MAX_HEIGHT:
                    raise ValueError("Z 点动超出距底部 0–4.55 mm 范围")
                travel = round(z.coordinate(target) - state["xyz"][2], 3)
                if abs(travel) < 0.001:
                    raise ValueError("Z 已到允许边界")
            return self.link.jog(axis, travel, feed, self.release)

        self.submit("jog", operation)

    def release_hold(self):
        if self.holding:
            self.release.set()
            self.link.cancel_jog()
            self.holding = False

    def run(self, strokes, action, stroke_profiles=None, brush_profile=None):
        if self.busy:
            raise ValueError("先等待当前动作完成")
        if self.link.abort.is_set():
            raise ValueError("上次任务已取消，请重新连接并确认设置")
        import copy

        strokes = copy.deepcopy(strokes)
        stroke_profiles = copy.deepcopy(stroke_profiles)
        brush_profile = copy.deepcopy(brush_profile)
        self.last_result = None

        def operation():
            if self.link.abort.is_set():
                raise Cancelled("任务在开始前已取消")
            try:
                state = self.link.capture()
            except MachineError:
                if self.link.abort.is_set():
                    raise Cancelled("任务在开始前已取消") from None
                raise
            if self.link.abort.is_set():
                raise Cancelled("任务在开始前已取消")
            if self.run_guard:
                self.run_guard(state, self.link.generation, action)
            program = build_program(
                self.setup,
                state,
                self.link.generation,
                strokes,
                action,
                self.z_reference,
                stroke_profiles,
                brush_profile,
            )
            self.last_program = program
            # The task identity is frozen before the first move so the UI monitor
            # and the on-disk record always describe the same execution.
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            target = self.data_dir / ("任务_" + stamp + ".json")
            started_at = datetime.now().astimezone().isoformat(timespec="seconds")
            task = {
                "id": "任务_" + stamp,
                "started_at": started_at,
                "action": action,
                "strokes": len(strokes),
                "ideal_seconds": program.get("ideal_seconds"),
            }
            self.emit("program_started", {"program": program, "start": state, "task": task})
            # Persist the exact setup and program before the first move.
            record = {
                "schema": "writer-run/3",
                "time": started_at,
                "task": task,
                "setup": json.loads(self.setup_file.read_text(encoding="utf-8")),
                "start": state,
                "program": program,
                "physical_result_verified": False,
            }
            target.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                result = self.link.stream(program, self.setup.reference())
                record["result"] = result
                self.last_result = result
                return {"action": action, **result}
            except Exception as exc:
                record["error"] = str(exc)
                raise
            finally:
                target.write_text(
                    json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
                )

        self.save_setup()
        self.submit("run", operation)

    def stop(self):
        if self.active == "connect":
            self.init_cancel.set()
            self.link.abort.set()
            if self.link.program_running:
                self.link.stop_program()
            return "initializing"
        if self.recovering:
            return "recovering"
        if self.link.program_running or (self.active == "run" and self.last_result is None):
            self.link.stop_program()
            return "program"
        if self.active == "jog" or self.link.moving:
            self.release.set()
            self.link.cancel_jog()
            return "jog"
        return "idle"

    def stalled(self):
        self.stop()
        self.setup.confirmed.clear()
        if self.reference_invalidated:
            self.reference_invalidated()
        self.emit("notice", "位置已作废。重新连接自动落底后，确认纸张 XY。")

    def _save_session(self):
        if self.logs:
            target = self.data_dir / datetime.now().strftime("通信_%Y%m%d_%H%M%S.jsonl")
            target.write_text(
                "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in self.logs),
                encoding="utf-8",
            )

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.stop()
        self.tasks.put(("shutdown", None))
