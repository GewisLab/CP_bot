"""Desktop workspace for local trajectories and the shared imagery library."""

from __future__ import annotations

import copy
import webbrowser
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from writer3.line_editor import LineEditor
from writer3.line_editor_ui import LineEditingUI
from writer3.material_client import MaterialClient
from writer3.trajectory import (
    SOURCE_PATTERNS,
    MAX_SOURCE_BYTES,
    dumps,
    empty_scene,
    load_source,
    save,
    to_paper,
    scene_from_work,
)


class TrajectoryWorkspace(LineEditingUI):
    def __init__(self, app, scene=None):
        self.app = app
        self.window = tk.Toplevel(app.root)
        self.window.title("诗词意象素材与轨迹组合")
        self.window.geometry(
            f"{min(1500,self.window.winfo_screenwidth()-40)}x{min(980,self.window.winfo_screenheight()-80)}"
        )
        self.window.minsize(960, 620)
        self.window.transient(app.root)
        self.closed = False
        self.ready = True
        self.working = False
        self.events = queue.Queue()
        self.poll_timer = None
        self.lettering_work = copy.deepcopy(app.displayed_work())
        self.result = {"scene": to_paper(scene or empty_scene(), app.control.setup)}
        self.show_lettering = tk.BooleanVar(self.window, value=True)
        self.view = tk.StringVar(self.window, value="单线轨迹")
        self.status = tk.StringVar(self.window, value="导入多个文件，或检索素材后加入组合。")
        self.on_ready = lambda ready: None
        self.actions = []
        self.library_items = {}
        self.zoom = 1.0
        self.pan = [0.0, 0.0]
        self.group_choice = tk.StringVar(self.window)
        self.angle = tk.StringVar(self.window, value="15")
        self.merge_gap = tk.StringVar(self.window, value="0")
        self.simplify_error = tk.StringVar(self.window, value="0.6")

        files = ttk.Frame(self.window, padding=(12, 8))
        files.pack(fill="x")
        for text, action in (
            ("导入多个文件…", self.import_files),
            ("保存轨迹 JSON…", self.save_json),
            ("导出 SVG…", self.save_svg),
            ("生成纸面候选", self.stage),
        ):
            self.action_button(files, text, action).pack(side="left", padx=(0, 6))
        self.selected_only = tk.BooleanVar(self.window)
        ttk.Checkbutton(files, text="仅导出选中线条", variable=self.selected_only).pack(side="left")
        self.status_label = ttk.Label(
            self.window, textvariable=self.status, padding=12, wraplength=1150, foreground="#315f4c"
        )
        self.status_label.pack(side="bottom", fill="x")

        body = ttk.Panedwindow(self.window, orient="horizontal")
        body.pack(fill="both", expand=True, padx=12)
        from writer3.layout import scroll_panel

        library_outer, library, _ = scroll_panel(body, 240)
        body.add(library_outer, weight=0)
        editor = ttk.Frame(body)
        body.add(editor, weight=1)
        self.build_library(library)
        bar = ttk.Frame(editor)
        bar.pack(fill="x", pady=(0, 6))
        drawing = ttk.Frame(editor)
        self.canvas = tk.Canvas(
            drawing, bg="#f7f9f5", highlightthickness=1, highlightbackground="#cfdbd0"
        )
        self.build_line_editor(bar)
        self.advanced = ttk.Frame(editor)
        operations = ttk.LabelFrame(self.advanced, text="选中线条的变换与整合", padding=6)
        operations.pack(fill="x", pady=(0, 6))
        for text, operation in (
            ("缩小线条", lambda: self.line_model.transform(0.8)),
            ("放大线条", lambda: self.line_model.transform(1.25)),
            ("反向", self.reverse_selected),
            ("前移", lambda: self.line_model.reorder(-1)),
            ("后移", lambda: self.line_model.reorder(1)),
            ("按笔序拼接", lambda: self.line_model.join()),
        ):
            self.action_button(
                operations, text, lambda operation=operation: self._line_commit(operation), width=10
            ).pack(side="left", padx=2)
        controls = ttk.Frame(self.advanced)
        controls.pack(fill="x", pady=4)
        ttk.Label(controls, text="旋转角度 °").pack(side="left")
        ttk.Entry(controls, textvariable=self.angle, width=7).pack(side="left", padx=4)
        self.action_button(
            controls,
            "应用旋转",
            lambda: self._line_commit(
                lambda: self.line_model.transform(degrees=float(self.angle.get()))
            ),
        ).pack(side="left")
        ttk.Label(controls, text="  接点距离").pack(side="left")
        ttk.Entry(controls, textvariable=self.merge_gap, width=5).pack(side="left")
        ttk.Label(controls, text="  简化精度").pack(side="left")
        ttk.Entry(controls, textvariable=self.simplify_error, width=5).pack(side="left")
        self.action_button(
            controls,
            "整合精简",
            lambda: self._line_commit(
                lambda: self.line_model.consolidate(
                    float(self.merge_gap.get()), float(self.simplify_error.get())
                )
            ),
        ).pack(side="left", padx=4)
        groups = ttk.Frame(editor)
        groups.pack(fill="x", pady=4)
        self.action_button(groups, "更多操作 ▾", self.toggle_advanced).pack(side="right", padx=4)
        ttk.Checkbutton(
            groups, text="显示文字", variable=self.show_lettering, command=self.draw
        ).pack(side="right", padx=5)
        ttk.Label(groups, text="按意象选择").pack(side="left")
        self.group_box = ttk.Combobox(
            groups, textvariable=self.group_choice, state="readonly", width=26
        )
        self.group_box.pack(side="left", padx=5)
        self.group_box.bind("<<ComboboxSelected>>", self.select_group)
        self.action_button(groups, "全选", self.select_all).pack(side="left")
        self.action_button(groups, "适合窗口", self.reset_view).pack(side="right")
        self.zoom_label = ttk.Label(groups, text="100%")
        self.zoom_label.pack(side="right", padx=8)
        ttk.Label(
            editor,
            text="整张纸面自由排版 · 选择“文字布局”可移动或缩放文字 · 滚轮缩放 · 中键平移 · Ctrl/Shift 多选",
            wraplength=780,
        ).pack(fill="x", pady=4)
        ttk.Label(
            self.advanced,
            text="整合只连接距离以内的端点（0=重合），精度越大节点越少；拼接会新增落笔连接线。所有编辑均可撤销。",
            wraplength=780,
        ).pack(fill="x", pady=4)
        drawing.pack(fill="both", expand=True)
        listing = ttk.Frame(drawing)
        listing.pack(side="right", fill="y", padx=(8, 0))
        self.path_list = tk.Listbox(listing, width=16, exportselection=False, selectmode="extended")
        scrollbar = ttk.Scrollbar(listing, orient="vertical", command=self.path_list.yview)
        scrollbar.pack(side="right", fill="y")
        self.path_list.configure(yscrollcommand=scrollbar.set)
        self.path_list.pack(side="left", fill="y")
        self.path_list.bind("<<ListboxSelect>>", self.select_paths)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda event: self.draw())
        self.line_mode_box.configure(
            values=("选择 / 移动", "文字布局", "新增线条", "编辑节点", "截断线条", "局部擦除")
        )
        self.canvas.bind("<MouseWheel>", self.zoom_wheel)
        self.canvas.bind("<Button-4>", self.zoom_wheel)
        self.canvas.bind("<Button-5>", self.zoom_wheel)
        self.canvas.bind("<ButtonPress-2>", self.pan_start)
        self.canvas.bind("<B2-Motion>", self.pan_motion)
        self.line_model = LineEditor(self.result["scene"])
        from writer3.manual_layout_ui import CanvasLayoutEditor

        self.text_editor = CanvasLayoutEditor(
            self.canvas,
            lambda: self.lettering_work,
            lambda: self.app.control.setup,
            lambda: self.line_mode.get() == "文字布局"
            and self.show_lettering.get()
            and bool(self.lettering_work.get("glyphs"))
            and not self.working
            and not self.closed,
            self.commit_lettering,
            self.draw,
            self.status.set,
        )
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.poll_timer = self.window.after(40, self.poll)
        self.draw()

    def toggle_advanced(self):
        if self.advanced.winfo_manager():
            self.advanced.pack_forget()
        else:
            self.advanced.pack(fill="x", after=self.line_mode_box.master)

    def commit_lettering(self, work):
        self.lettering_work = work
        self.status.set("文字布局已调整；生成纸面候选后与素材一起采用。")

    def action_button(self, parent, text, action, **kwargs):
        button = ttk.Button(parent, text=text, command=lambda: self.guard(action), **kwargs)
        self.actions.append(button)
        return button

    def guard(self, action):
        try:
            if self.working:
                raise ValueError("正在处理，请稍候")
            return action()
        except (ValueError, OSError, tk.TclError) as exc:
            self.status.set(str(exc))
            self.status_label.configure(foreground="#ab412c")

    def build_library(self, parent):
        ttk.Label(parent, text="诗词意象素材库", font=("Microsoft YaHei UI", 12, "bold")).pack(
            anchor="w", pady=(0, 8)
        )
        self.query = tk.StringVar(self.window)
        self.category_filter = tk.StringVar(self.window)
        ttk.Label(parent, text="主题关键词").pack(anchor="w")
        query_entry = ttk.Entry(parent, textvariable=self.query, width=30)
        query_entry.pack(fill="x", pady=5)
        query_entry.bind("<Return>", lambda event: self.guard(self.search_library))
        ttk.Label(parent, text="分类（留空为全部）").pack(anchor="w")
        self.category_box = ttk.Combobox(parent, textvariable=self.category_filter, width=28)
        self.category_box.pack(fill="x", pady=(2, 5))
        self.action_button(parent, "检索素材", self.search_library).pack(fill="x", pady=4)
        self.material_list = tk.Listbox(parent, height=7, exportselection=False, width=30)
        self.material_list.pack(fill="both", expand=True, pady=4)
        self.material_list.bind(
            "<<ListboxSelect>>", lambda event: self.guard(self.preview_material)
        )
        self.action_button(parent, "将所选素材加入组合", self.add_material).pack(fill="x", pady=4)
        self.action_button(parent, "在网页管理 / 上传素材", self.open_library_web).pack(
            fill="x", pady=8
        )
        ttk.Label(
            parent,
            text="上传与管理在网页进行。服务器地址可在主工作台“模型与服务”中修改。",
            wraplength=240,
        ).pack(fill="x", pady=4)

    def client(self):
        from writer3.material_settings import library_url

        return MaterialClient(library_url(self.app))

    def open_library_web(self):
        webbrowser.open(self.client().base_url + "/")

    def run_background(self, operation, apply, message):
        if self.working:
            raise ValueError("正在处理，请稍候")
        self.cancel_line_drag()
        self.working = True
        self.ready = False
        self.status.set(message)
        self.status_label.configure(foreground="#315f4c")
        self.sync_line_buttons()
        for button in self.actions:
            button.state(["disabled"])

        def worker():
            try:
                self.events.put((True, operation(), apply))
            except Exception as exc:
                self.events.put(
                    (
                        False,
                        (
                            str(exc)
                            if isinstance(exc, (ValueError, OSError))
                            else "处理失败，请检查素材或服务状态"
                        ),
                        apply,
                    )
                )

        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        self.poll_timer = None
        if self.closed:
            return
        try:
            ok, value, apply = self.events.get_nowait()
        except queue.Empty:
            pass
        else:
            self.working = False
            self.ready = True
            for button in self.actions:
                button.state(["!disabled"])
            if ok:
                self.guard(lambda: apply(value))
            else:
                self.status.set(value)
                self.status_label.configure(foreground="#ab412c")
            self.draw()
        self.poll_timer = self.window.after(40, self.poll)

    def import_files(self, paths=None):
        if paths is None:
            paths = filedialog.askopenfilenames(
                parent=self.window,
                title="导入多个图片或轨迹文件",
                filetypes=[("图片及轨迹", SOURCE_PATTERNS)],
            )
        if not paths:
            return
        from writer3.image_import import RASTER_EXTENSIONS

        pending = list(map(Path, paths))

        def next_file():
            if self.closed or not pending:
                return
            path = pending.pop(0)
            if path.suffix.lower() in RASTER_EXTENSIONS:
                from writer3.trajectory_import_dialog import RasterImportDialog

                self.import_dialog = RasterImportDialog(
                    self, path, lambda scene: accept(scene, path), next_file
                )
            else:

                def read():
                    if path.stat().st_size > MAX_SOURCE_BYTES:
                        raise ValueError(path.name + " 超过20MB")
                    return load_source(path.read_bytes(), path.name)

                def apply(scene):
                    accept(scene, path)
                    next_file()

                self.run_background(read, apply, "正在读取轨迹…")

        def accept(scene, path):
            self.append_imagery(scene, path.stem, preserve_groups=path.suffix.lower() == ".json")

        next_file()

    def append_imagery(self, scene, name, preserve_groups=False):
        scene = to_paper(scene, self.app.control.setup)
        names = {p["label"].split("/")[0] for p in self.line_model.scene["paths"]}
        mapping = {}
        for i, path in enumerate(scene["paths"]):
            original = (
                path["label"].split("/")[0] if preserve_groups and "/" in path["label"] else name
            )
            if original not in mapping:
                group = original.replace("/", "／")[:40] or "意象"
                count = 2
                while group in names:
                    group = f"{original[:34]} ({count})"
                    count += 1
                mapping[original] = group
                names.add(group)
            detail = (
                path["label"].split("/", 1)[-1] if preserve_groups else f'{i+1} {path["label"]}'
            )
            path["label"] = f"{mapping[original]}/{detail}"[:80]
        self.line_model.append([scene])
        self._line_commit(lambda: None)
        self.group_choice.set(next(iter(mapping.values()), ""))

    def export_scene(self):
        return (
            self.line_model.selected_scene()
            if self.selected_only.get()
            else copy.deepcopy(self.line_model.scene)
        )

    def save_file(self, suffix, path=None):
        scene = self.export_scene()
        # Validate before showing the picker, including an empty editor.
        dumps(scene)
        if path is None:
            path = filedialog.asksaveasfilename(
                parent=self.window,
                title="保存可复用轨迹",
                defaultextension=suffix,
                initialfile="意象组合" + suffix,
                filetypes=[("SVG" if suffix == ".svg" else "轨迹 JSON", "*" + suffix)],
            )
        if path:
            save(scene, path)
            self.status.set("已保存：" + str(path))

    def save_json(self, path=None):
        self.save_file(".trajectory.json", path)

    def save_svg(self, path=None):
        self.save_file(".svg", path)

    def select_paths(self, event=None):
        if self.working or self.line_model is None:
            return
        selected = set(self.path_list.curselection())
        if selected != self.line_model.selection:
            self.line_model.selection = selected
            self._line_status()
            self.draw()

    def draw(self):
        if self.closed or self.line_model is None:
            return
        width, height = max(100, self.canvas.winfo_width()), max(100, self.canvas.winfo_height())
        pw, ph = self.line_model.scene["paper_mm"]
        scale = min((width - 32) / pw, (height - 32) / ph) * self.zoom
        x, y = (width - pw * scale) / 2 + self.pan[0], (height - ph * scale) / 2 + self.pan[1]
        self.canvas.delete("all")
        self.canvas.create_rectangle(
            x,
            y,
            x + pw * scale,
            y + ph * scale,
            fill="#fcfaf4",
            outline="#438798",
            width=2,
            tags="paper",
        )
        self.draw_lines(self.canvas, scale, x, y)
        if self.show_lettering.get():
            work = self.text_editor.draft or self.lettering_work
            for stroke in work.get("strokes", []):
                if stroke.get("phase") == "text":
                    self.canvas.create_line(
                        *[v for a, b in stroke["points"] for v in (x + a * scale, y + b * scale)],
                        fill="#176baa",
                        width=1.4,
                        tags="lettering",
                    )
            self.text_editor.overlay(work, (scale, x, y), phases=("text",))
        self.canvas.create_text(
            x + 4, y + 4, text=f"{pw:g} × {ph:g} mm", anchor="nw", fill="#678579", tags="paper_size"
        )
        labels = [
            f'{i+1}. {path["label"]}' for i, path in enumerate(self.line_model.scene["paths"])
        ]
        if tuple(self.path_list.get(0, "end")) != tuple(labels):
            self.path_list.delete(0, "end")
            for label in labels:
                self.path_list.insert("end", label)
        if set(self.path_list.curselection()) != self.line_model.selection:
            self.path_list.selection_clear(0, "end")
            for index in sorted(self.line_model.selection):
                self.path_list.selection_set(index)
        self.group_box.configure(
            values=list(
                dict.fromkeys(p["label"].split("/")[0] for p in self.line_model.scene["paths"])
            )
        )
        self.zoom_label.configure(text=f"{self.zoom:.0%}")
        self.sync_line_buttons()

    def reverse_selected(self):
        return self.line_model.reverse()

    def select_group(self, event=None):
        if self.working:
            return
        self.line_model.selection = {
            i
            for i, p in enumerate(self.line_model.scene["paths"])
            if p["label"].split("/")[0] == self.group_choice.get()
        }
        self._line_status()
        self.draw()

    def select_all(self):
        self.line_model.selection = set(range(len(self.line_model.scene["paths"])))
        self._line_status()
        self.draw()

    def reset_view(self):
        self.zoom = 1.0
        self.pan = [0.0, 0.0]
        self.draw()

    def zoom_wheel(self, event):
        if self.line_drag is not None:
            return "break"
        old = self.zoom
        new = max(
            0.25,
            min(
                16.0,
                old
                * (
                    1.2
                    if getattr(event, "delta", 0) > 0 or getattr(event, "num", 0) == 4
                    else 1 / 1.2
                ),
            ),
        )
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        self.pan = [
            event.x - width / 2 - (event.x - width / 2 - self.pan[0]) * new / old,
            event.y - height / 2 - (event.y - height / 2 - self.pan[1]) * new / old,
        ]
        self.zoom = new
        self.draw()
        return "break"

    def pan_start(self, event):
        self.pan_origin = (event.x, event.y, *self.pan)

    def pan_motion(self, event):
        if not hasattr(self, "pan_origin"):
            return
        x, y, px, py = self.pan_origin
        self.pan = [px + event.x - x, py + event.y - y]
        self.draw()

    def line_press(self, event):
        if self.line_mode.get() == "文字布局":
            return
        if not self.editable_lines():
            return
        if self.line_mode.get() == "截断线条":
            self._line_commit(lambda: self.line_model.cut(self._point(event), 7 / self.mapping[0]))
            return
        if self.line_mode.get() == "局部擦除":
            self.canvas.focus_set()
            self.line_drag = {
                "kind": "erase",
                "start": self._point(event),
                "end": self._point(event),
            }
            return
        super().line_press(event)

    def line_motion(self, event):
        if (self.line_drag or {}).get("kind") == "erase":
            self.line_drag["end"] = self._point(event)
            self.draw()
            return
        super().line_motion(event)

    def line_release(self, event):
        if (self.line_drag or {}).get("kind") == "erase":
            rect = [*self.line_drag["start"], *self._point(event)]
            self.cancel_line_drag()
            self._line_commit(lambda: self.line_model.erase_box(rect))
            return
        super().line_release(event)

    def draw_lines(self, canvas, scale, x, y):
        super().draw_lines(canvas, scale, x, y)
        drag = self.line_drag or {}
        if drag.get("kind") == "erase":
            a, b = drag["start"], drag["end"]
            canvas.create_rectangle(
                x + a[0] * scale,
                y + a[1] * scale,
                x + b[0] * scale,
                y + b[1] * scale,
                outline="#c44b36",
                dash=(4, 3),
            )

    def search_library(self):
        client = self.client()
        query, category = self.query.get(), self.category_filter.get()

        def apply(value):
            self.library_items = {i: item for i, item in enumerate(value["items"])}
            self.material_list.delete(0, "end")
            for item in value["items"]:
                self.material_list.insert("end", f'{item["name"]} · {item["category"]}')
            self.category_box.configure(values=value["categories"])
            self.status.set(f'找到 {value["total"]} 项素材；显示前200项，选择后可加入组合。')

        self.run_background(lambda: client.search(query, category), apply, "正在检索素材…")

    def preview_material(self):
        selected = self.material_list.curselection()
        if not selected:
            return
        item = self.library_items[selected[0]]
        self.status.set(
            f'「{item["name"]}」共 {item["path_count"]} 条轨迹；点击加入组合后可预览与编辑。'
        )

    def add_material(self):
        selected = self.material_list.curselection()
        if not selected:
            raise ValueError("请先在检索结果中选择素材")
        item = self.library_items[selected[0]]
        client = self.client()
        from writer3.trajectory import loads

        self.run_background(
            lambda: client.get(item["id"]),
            lambda value: self.append_imagery(loads(json_bytes(value["trajectory"])), item["name"]),
            "正在调用素材轨迹…",
        )

    def stage(self):
        self.app.stage_trajectory(self.line_model.scene, self.lettering_work)
        self.status.set("组合已生成纸面候选；在主工作台查看并采用。")

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.text_editor._clear()
        self.cancel_line_drag()
        if self.poll_timer is not None:
            self.window.after_cancel(self.poll_timer)
        self.window.destroy()


def json_bytes(value):
    import json

    return json.dumps(value, ensure_ascii=False).encode("utf-8")


class TrajectoryUI:
    def open_trajectory_workspace(self):
        if self.generating or self.control.busy or self.control.closing:
            raise ValueError("请先结束当前操作再编辑轨迹")
        existing = getattr(self, "trajectory_workspace", None)
        if existing is not None and not existing.closed:
            existing.window.lift()
            return existing
        self.flush_live_text()
        work = self.displayed_work()
        scene = scene_from_work(work, self.control.setup) if work.get("scene") else None
        self.trajectory_workspace = TrajectoryWorkspace(self, scene)
        return self.trajectory_workspace

    def stage_trajectory(self, scene, lettering_work=None):
        if self.generating or self.control.busy or self.control.closing:
            raise ValueError("请先结束当前操作再生成候选")
        if "settings" in self.dirty_groups:
            raise ValueError("请先应用纸面和排版参数")
        from writer3.poetry import compose
        from writer3.poetry_quality import inspect_scene
        from writer3.poetry_machine import check_machine_quality
        from writer3.trajectory import portable_scene, svg_bytes
        from writer3.image_import import scene_box
        from calibration_v2.artwork import bbox

        value = portable_scene(scene)
        lettering_work = lettering_work or self.displayed_work()
        raw = lettering_work.get("input", "") if lettering_work.get("glyphs") else ""
        from writer3.poetry import poem_text

        value["poem"] = poem_text(raw) if raw else ""
        manual = copy.deepcopy(
            lettering_work.get("manual_layout") or {"schema": "poetry-manual-layout/1"}
        )
        manual["painting"] = {"scale": 1.0, "offset_mm": [0.0, 0.0]}
        graphics = lettering_work.get("glyph_source", self.graphics) if raw else self.graphics
        work = compose(raw, value, self.control.setup, graphics, manual)
        source = scene_box(value)
        target = bbox([p for s in work["strokes"] if s["phase"] == "painting" for p in s["points"]])
        scale = max(
            (target[2] - target[0]) / max(1e-9, source[2] - source[0]),
            (target[3] - target[1]) / max(1e-9, source[3] - source[1]),
        )
        quality = check_machine_quality(inspect_scene(value), value, {"paper_scale": scale}, 1.2)
        report = {
            "mode": "trajectory_composition",
            "generation_mode": "trajectory_composition",
            "quality": quality,
            "glyph_source": str(graphics),
            "manual_layout": manual,
            "generation_seconds": 0,
            "network_used": False,
            "hardware_executed": False,
            "_assets_bytes": {"original_svg": svg_bytes(value)},
        }
        self.stage_candidate(raw, value, report)
