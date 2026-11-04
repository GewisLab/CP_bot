from __future__ import annotations

import json
import queue
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog


def port_list():
    try:
        from serial.tools.list_ports import comports

        return [(p.device, p.description) for p in comports()]
    except ImportError:
        return []


from .controller import Controller
from .planner import strokes_for
from .inking import InkControls
from .live_preview import ExecutionPreview


class Workbench(InkControls, ExecutionPreview):
    def __init__(self, root, artwork_file, data_dir, serial_factory=None):
        self.root = root
        self.work = json.loads(Path(artwork_file).read_text(encoding="utf-8"))
        self.control = Controller(data_dir, serial_factory, auto_z=True)
        self.state = self.control.link.snapshot()
        self.z_reference = self.control.z_reference
        self.z_file = self.control.z_file
        self.loading = False
        self.dirty = False
        self.dirty_groups = set()
        self.last_poll = 0
        self.log_window = None
        root.title("书画工作台 · 正式版 v1.2")
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", font=("Microsoft YaHei UI", 10))
        style.configure("TButton", padding=(7, 5))
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 17, "bold"))
        style.configure("Stop.TButton", background="#b94839", foreground="white")
        self.port = tk.StringVar(root, value="COM4")
        self.status = tk.StringVar(
            root, value="输入诗句生成配画，或导入图片 / SVG / GAP；需要书写时切换工作区。"
        )
        self.position = tk.StringVar(root, value="未连接")
        self.setup_summary = tk.StringVar(root)
        self.stage = tk.StringVar(root, value="未运行")
        self.kind = tk.StringVar(root, value="短线与方框")
        self.mode = tk.StringVar(root, value="step")
        self.xy_step = tk.StringVar(root, value="10")
        self.z_step = tk.StringVar(root, value="0.1")
        self.xy_jog_feed = tk.StringVar(root, value="2000")
        self.z_jog_feed = tk.StringVar(root, value="60")
        self.up = tk.StringVar(root)
        self.down = tk.StringVar(root)
        self.paint = tk.StringVar(root)
        self.ink_height = tk.StringVar(root)
        self.z_status = tk.StringVar(root)
        self.write_feed = tk.StringVar(root)
        self.travel_feed = tk.StringVar(root)
        self.z_feed = tk.StringVar(root)
        self.size = tk.StringVar(root)
        self.inset = tk.StringVar(root)
        self.area_width = tk.StringVar(root)
        self.area_height = tk.StringVar(root)
        self.edge_clearance = tk.StringVar(root)
        self.top_margin = tk.StringVar(root)
        self.xmap = tk.StringVar(root)
        self.ymap = tk.StringVar(root)
        self.progress = tk.DoubleVar(root, value=0)
        self.idle_buttons = []
        self.jog_buttons = []
        self.init_execution_preview()
        self.init_ink_fields()
        self.build()
        self.sync_fields()
        for group, variables in [
            ("heights", (self.up, self.down, self.paint, self.ink_height)),
            (
                "settings",
                (
                    self.write_feed,
                    self.travel_feed,
                    self.z_feed,
                    self.size,
                    self.inset,
                    self.xmap,
                    self.ymap,
                    self.area_width,
                    self.area_height,
                    self.edge_clearance,
                    self.top_margin,
                ),
            ),
            ("jog", (self.xy_jog_feed, self.z_jog_feed, self.xy_step, self.z_step, self.mode)),
        ]:
            for variable in variables:
                variable.trace_add("write", lambda *args, g=group: self.edited(g))
        root.bind("<Escape>", lambda e: self.stop())
        root.bind("<ButtonRelease-1>", lambda e: self.control.release_hold(), add="+")
        root.bind("<FocusOut>", lambda e: root.after_idle(self.focus_check), add="+")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.timer = root.after(40, self.tick)
        self.refresh_ports()
        self.update_controls()
        self.preview()

    def guard(self, fn):
        try:
            return fn()
        except Exception as exc:
            self.status.set(str(exc))

    def button(self, parent, text, fn, **pack):
        b = ttk.Button(parent, text=text, command=lambda: self.guard(fn))
        if pack:
            b.pack(**pack)
        self.idle_buttons.append(b)
        return b

    def entry(self, parent, label, variable, width=9):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=2)
        ttk.Label(row, text=label).pack(side="left")
        ttk.Entry(row, textvariable=variable, width=width).pack(side="right")

    def build(self):
        from .layout import build_shell

        build_shell(self)

    def connect_machine(self):
        if "heights" in self.dirty_groups:
            raise ValueError("请先应用或撤销修改的笔高")
        self.control.connect(self.port.get())

    def refresh_ports(self):
        self.port_box.configure(values=[p[0] for p in port_list()])

    def edited(self, group):
        if not self.loading:
            self.pending_action = None
            from .pending_settings import describe

            pending = self.refresh_pending()
            self.status.set(
                "待应用：" + describe(pending) if pending else "参数与已应用值一致，可继续操作。"
            )
            self.update_controls()
            self.preview()

    def refresh_pending(self):
        from .pending_settings import changes

        pending = changes(self)
        self.dirty_groups = {p["group"] for p in pending}
        self.dirty = bool(pending)
        return pending

    def pending_note(self):
        from .pending_settings import describe, relevant

        pending = self.refresh_pending()
        if not pending:
            return ""
        label = "待应用：" if relevant(self, pending, "write") else "待应用（可书写）："
        return label + describe(pending)

    def require_applied(self, action):
        from .pending_settings import relevant, describe, application_locations

        pending = relevant(self, self.refresh_pending(), action)
        if pending:
            self.pending_action = action
            raise ValueError(
                "请先应用：" + describe(pending) + "。位置：" + application_locations(pending)
            )
        self.pending_action = None

    def sync_fields(
        self, groups=("heights", "settings", "jog", "ink"), height_fields=("up", "down")
    ):
        self.loading = True
        s = self.control.setup
        if "heights" in groups:
            z = self.control.z_reference
            self.up.set(f"{z.lift_mm:.3f}")
            self.down.set(f"{z.write_mm:.3f}")
            self.paint.set(f"{z.painting_mm:.3f}")
            self.ink_height.set(f"{z.ink_mm:.3f}")
            self.dirty_groups.discard("heights")
            self.sync_ink_fields(("ink_z",))
        if "settings" in groups:
            for var, value in [
                (self.write_feed, s.write_feed),
                (self.travel_feed, s.travel_feed),
                (self.z_feed, s.z_feed),
                (self.size, s.char_size),
                (self.inset, s.inset),
                (self.area_width, s.area_width),
                (self.area_height, s.area_height),
                (self.edge_clearance, s.edge_clearance),
            ]:
                var.set(f"{value:g}")
            self.top_margin.set("" if s.top_margin is None else f"{s.top_margin:g}")
            self.xmap.set("X+" if s.x_sign == 1 else "X−")
            self.ymap.set("Y−" if s.y_sign == -1 else "Y+")
            self.dirty_groups.discard("settings")
        if "ink" in groups:
            self.sync_ink_fields()
        if "jog" in groups:
            for key in ("xy_jog_feed", "z_jog_feed", "xy_step", "z_step"):
                getattr(self, key).set(f"{getattr(s,key):g}")
            self.mode.set(s.jog_mode)
            self.dirty_groups.discard("jog")
        if self.execution and not self.execution["running"]:
            self.execution = None
        self.loading = False
        self.dirty = bool(self.dirty_groups)
        self.summary()
        self.preview()

    def summary(self):
        s = self.control.setup
        xy = "未设置" if s.origin is None else "%.3f / %.3f" % tuple(s.origin)
        ready = "固定偏移已就绪" if "origin" in s.confirmed else "连接时采用当前左上角"
        self.setup_summary.set(f"纸面左上角：{xy}\n{ready}\n刮墨 +35 / +80 mm · 纸面 +110 mm")
        self.sync_z_status()
        self.sync_ink_status()

    def apply_heights(self):
        # Applying commits immediately to disk and never moves hardware.
        self.control.heights(
            float(self.up.get()), float(self.down.get()), 0, painting=float(self.paint.get())
        )

    def jog_candidate(self, candidate):
        for key in ("xy_jog_feed", "z_jog_feed", "xy_step", "z_step"):
            setattr(candidate, key, float(getattr(self, key).get()))
        candidate.jog_mode = self.mode.get()
        candidate.validate_jog()
        return candidate

    def apply_jog(self):
        if self.control.busy:
            raise ValueError("先等待设备当前动作结束")
        import copy

        candidate = self.jog_candidate(copy.deepcopy(self.control.setup))
        candidate.save(self.control.setup_file)
        self.control.setup = candidate
        self.sync_fields(("jog",))
        self.status.set("点动参数已应用并保存，下次启动自动读取。")
        self.update_controls()

    def apply_settings(self):
        if self.control.busy:
            raise ValueError("先等待当前动作完成")
        s = self.control.setup
        values = [
            float(v.get())
            for v in (
                self.write_feed,
                self.travel_feed,
                self.z_feed,
                self.size,
                self.inset,
                self.area_width,
                self.area_height,
                self.edge_clearance,
            )
        ]
        import math

        if not all(math.isfinite(v) for v in values) or min(values[:3]) <= 0:
            raise ValueError("参数须为有限数字，速度须大于0")
        import copy

        candidate = self.jog_candidate(copy.deepcopy(s))
        (
            candidate.write_feed,
            candidate.travel_feed,
            candidate.z_feed,
            candidate.char_size,
            candidate.inset,
            candidate.area_width,
            candidate.area_height,
            candidate.edge_clearance,
        ) = values
        candidate.top_margin = (
            float(self.top_margin.get()) if self.top_margin.get().strip() else None
        )
        candidate.validate_layout()
        new_x_sign = 1 if self.xmap.get() == "X+" else -1
        if s.x_sign != new_x_sign:
            candidate.confirmed.difference_update(("ink", "origin"))
        candidate.x_sign = new_x_sign
        candidate.y_sign = -1 if self.ymap.get() == "Y−" else 1
        candidate.configure_fixed_ink(self.z_reference)
        candidate.save(self.control.setup_file)
        self.control.setup = candidate
        self.dirty_groups.difference_update(("settings", "jog"))
        self.dirty = bool(self.dirty_groups)
        self.execution = None
        self.status.set(
            "速度、排版和点动参数已应用并保存，下次启动自动读取。"
            + ("另有参数尚未应用。" if self.dirty else "")
        )
        self.preview()
        self.update_controls()

    def import_calibration(self, path=None):
        path = path or filedialog.askopenfilename(
            parent=self.root,
            title="导入已有标定，只读取XY与两个笔高",
            filetypes=[("标定 JSON", "*.json")],
        )
        if not path:
            return
        from calibration_v2.marker_job import marker_calibration

        c = marker_calibration(path)
        source = c["source"]
        s = self.control.setup
        s.origin = list(source["records"]["paper"]["xyz"][:2])
        s.up_z = c["safe_z"]
        s.down_z = c["contact_z"]
        s.frame = source["device"]["frame"]
        s.wco = source["device"]["wco"]
        s.confirmed.clear()
        s.generation = ""
        s.origin_frame = s.frame
        s.origin_wco_xy = None if s.wco is None else list(s.wco[:2])
        self.z_reference.invalidate()
        self.control.save_setup()
        self.sync_fields()
        self.update_controls()
        self.status.set(
            "已读取历史纸张位置。重新连接前手动移至机器左上角，连接后自动采用固定布局；相对笔高保持当前设置。"
        )

    def jog(self, axis, direction, hold):
        if "jog" in self.dirty_groups:
            self.apply_jog()
        sign = direction * (
            self.control.setup.x_sign
            if axis == "X"
            else self.control.setup.y_sign if axis == "Y" else -self.z_reference.down_sign
        )
        distance = float(self.z_step.get() if axis == "Z" else self.xy_step.get())
        feed = float(self.z_jog_feed.get() if axis == "Z" else self.xy_jog_feed.get())
        self.control.jog(axis, sign, distance, feed, hold)
        self.status.set("松开停止。" if hold else "执行一次移动；不会累计排队。")

    def trim(self, amount):
        if "heights" in self.dirty_groups:
            raise ValueError("先应用已输入的笔高，再使用浅/深微调")
        self.control.trim(amount)

    def paths(self):
        kind = (
            "test"
            if self.kind.get().startswith("短线")
            else "single" if self.kind.get() == "单字春" else "full"
        )
        return strokes_for(self.work, kind, self.control.setup)

    def run(self, action):
        self.require_applied(action)
        self._run_work = self.work
        self._run_kind = self.kind.get()
        self.control.run([] if action in ("up", "down", "ink", "ink_dry") else self.paths(), action)
        self.progress.set(0)
        self.stage.set("准备动作；逐次核对抬笔、定位、落笔。")

    def stop(self):
        action = self.control.stop()
        if action == "initializing":
            self.status.set("正在停止 Z 初始化；完成后请重新连接。")
            return
        self.status.set(
            "已请求停止并清空任务，正在恢复连接。"
            if action in ("program", "recovering")
            else "已停止点动。" if action == "jog" else "设备空闲，可继续操作。"
        )

    def focus_check(self):
        if not self.control.closed and self.root.focus_displayof() is None:
            self.control.release_hold()

    def update_controls(self):
        idle = not self.control.busy and not self.control.closing
        connected = self.state.get("ready", False)
        self.idle_buttons = [b for b in self.idle_buttons if b.winfo_exists()]
        for b in self.idle_buttons:
            b.state(["!disabled"] if idle else ["disabled"])
        for b in self.jog_buttons:
            b.state(["!disabled"] if idle and connected else ["disabled"])
        self.refresh_pending()
        self.start_button.state(["!disabled"] if idle and connected else ["disabled"])
        for b in (self.up_button, self.down_button):
            b.state(
                ["!disabled"]
                if idle and connected and "heights" not in self.dirty_groups
                else ["disabled"]
            )
        self.kind_box.configure(state="readonly" if idle else "disabled")
        running = self.control.link.program_running
        self.pause_button.state(
            ["!disabled"] if running and not self.control.link.paused.is_set() else ["disabled"]
        )
        self.resume_button.state(
            ["!disabled"]
            if running
            and self.control.link.paused.is_set()
            and self.state.get("status") in ("Hold:0", "Idle")
            and not self.control.link.abort.is_set()
            else ["disabled"]
        )
        self.sync_ink_status()

    def preview(self):
        if not hasattr(self, "canvas") or not hasattr(self, "preview_info"):
            return
        from calibration_v2.artwork import bbox

        canvas = self.canvas
        canvas.delete("all")
        w = max(100, canvas.winfo_width())
        h = max(100, canvas.winfo_height())
        s = self.control.setup
        live = self.execution
        left = top = 0
        right, bottom = live["data"]["paper"] if live else (s.area_width, s.area_height)
        try:
            paths = live["data"]["paths"] if live else self.paths()
        except ValueError as exc:
            self.preview_info.set(str(exc))
            return
        box = bbox([p for stroke in paths for p in stroke])
        vx, vy, vr, vb = (
            min(left, box[0]),
            min(top, box[1]),
            max(right, box[2]),
            max(bottom, box[3]),
        )
        scale = min((w - 28) / (vr - vx), (h - 28) / (vb - vy))
        ox = (w - (vr - vx) * scale) / 2 - vx * scale
        oy = (h - (vb - vy) * scale) / 2 - vy * scale

        def mapped(x, y):
            return (ox + x * scale, oy + y * scale)

        self.preview_map = (scale, ox, oy)
        canvas.create_rectangle(
            *mapped(left, top),
            *mapped(right, bottom),
            fill="#fcfaf4",
            outline="#438798",
            width=2,
            tags="writable_boundary",
        )
        for index, stroke in enumerate(paths, 1):
            canvas.create_line(
                *[v for p in stroke for v in mapped(*p)],
                fill="#253b30",
                width=1.5,
                tags=("stroke", f"stroke_{index}"),
            )
        canvas.create_rectangle(
            *mapped(box[0], box[1]), *mapped(box[2], box[3]), outline="#bf6446", dash=(4, 3)
        )
        x, y = mapped(*paths[0][0])
        canvas.create_oval(x - 4, y - 4, x + 4, y + 4, fill="#bd493c", outline="")
        x, y = mapped(0, 0)
        canvas.create_line(x - 4, y, x + 4, y, fill="#438798")
        canvas.create_line(x, y - 4, x, y + 4, fill="#438798")
        s = self.control.setup
        first = paths[0][0]
        self.preview_base_text = f"可写区 {s.area_width:g} × {s.area_height:g} mm · 收边 {s.edge_clearance:g} mm\n笔迹 X {box[0]:.1f}–{box[2]:.1f} / Y {box[1]:.1f}–{box[3]:.1f} mm · 上留白 {box[1]:.1f} mm\n首笔：右 {first[0]:.1f} / 下 {first[1]:.1f} mm · 字号 {s.char_size:g} mm"
        if live:
            self.paint_execution_preview()
        else:
            self.preview_info.set(self.preview_base_text)
        self.execution_position(self.state)

    def tick(self):
        while True:
            try:
                kind, value = self.control.events.get_nowait()
            except queue.Empty:
                break
            if kind == "closed":
                self.root.destroy()
                return
            if kind == "state":
                self.state = value
                xyz = value.get("xyz")
                z = self.z_reference
                z_text = (
                    f"{z.height(xyz[2]):.3f} mm"
                    if xyz
                    and value.get("ready")
                    and z.confirmed
                    and z.generation == self.control.link.generation
                    else "未就绪"
                )
                self.position.set(
                    f"X {xyz[0]:.3f}   Y {xyz[1]:.3f}   Z 高度 {z_text}   "
                    + value.get("status", "")
                    if xyz
                    else value.get("status", "未连接")
                )
                # Reference validity belongs to the I/O worker. An older queued
                # UI snapshot must not erase a newer capture/connection.
                self.execution_position(value)
            elif kind == "program_started":
                self.begin_program_preview(value)
            elif kind == "phase_started":
                self.execution_phase(value)
            elif kind == "result":
                name = value["name"]
                if name == "connect":
                    self.sync_fields(("heights",))
                elif name == "reuse":
                    self.sync_fields()
                elif name == "record" and value["value"] in ("origin", "machine_top_left"):
                    self.execution = None
                    self.preview()
                elif name == "record" and value["value"] in ("up", "down"):
                    self.sync_fields(("heights",), (value["value"],))
                elif name == "heights":
                    self.sync_fields(("heights",))
                elif name == "trim":
                    self.sync_fields(("heights",), ("down",))
                elif name == "record" and value["value"] in (
                    "ink_x",
                    "scrape_start_x",
                    "scrape_end_x",
                    "ink_z",
                    "scrape_height_mm",
                    "edge_start_x",
                    "edge_end_x",
                    "edge_height_mm",
                ):
                    self.sync_ink_fields((value["value"],))
                elif name == "ink_settings":
                    self.sync_fields(("ink",))
                    self.status.set(
                        f"补墨间隔 {self.control.setup.ink.redip_mm:g} mm、刮墨高度、速度、停留及次数已保存。"
                    )
                if name == "connect":
                    self.status.set(
                        "固定布局已就绪：刮墨起点 +35 mm，终点 +80 mm，纸面左上角 +110 mm。"
                    )
                elif name == "jog":
                    self.status.set("移动完成。笔高可输入修改，或使用浅 / 深微调。")
                elif name in ("record", "heights", "trim"):
                    self.status.set("参数已应用并保存，下次启动自动读取。")
                elif name == "reuse":
                    self.status.set("已确认沿用。建议先抬笔、空走外框，再试短线。")
                elif name == "run":
                    self.stage.set("动作完成")
                    self.status.set("已核对控制器终点。")
                    self.finish_execution_preview(True)
            elif kind in ("error", "cancelled"):
                self.status.set(value["message"])
                self.stage.set("未完成：" + value["message"])
                if value["name"] == "run":
                    self.finish_execution_preview(False)
            elif kind == "notice":
                self.status.set(value)
            elif kind == "phase_complete":
                self.stage.set(value["label"])
                self.execution_phase(value, True)
            elif kind == "program_progress":
                self.progress.set(value["fraction"] * 100)
            elif kind == "job_state":
                self.stage.set(value)
                if self.execution and self.execution["running"]:
                    self.execution["status"] = value
                    self.paint_execution_preview()
            self.summary()
            self.update_controls()
        if getattr(self, "pending_action", None):
            from .pending_settings import relevant, describe, application_locations

            pending = relevant(self, self.refresh_pending(), self.pending_action)
            if pending:
                self.status.set(
                    "请先应用：" + describe(pending) + "。位置：" + application_locations(pending)
                )
            else:
                self.pending_action = None
        now = time.monotonic()
        if now - self.last_poll > 0.5:
            self.last_poll = now
            self.control.poll()
        self.timer = self.root.after(40, self.tick)

    def show_log(self):
        if self.log_window and self.log_window.winfo_exists():
            self.log_window.lift()
            return
        self.log_window = tk.Toplevel(self.root)
        self.log_window.title("串口日志")
        self.log_window.geometry("850x500")
        text = tk.Text(self.log_window, font=("Consolas", 10))
        text.pack(fill="both", expand=True)
        text.insert(
            "end",
            "\n".join(
                row["time"] + " " + row["direction"] + " " + row["text"]
                for row in self.control.logs
            ),
        )
        text.see("end")

    def close(self):
        self.status.set("正在停止并保存记录，完成后关闭。")
        self.control.close()
        self.update_controls()
