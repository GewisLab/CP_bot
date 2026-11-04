"""Canvas drag/resize editor shared by installed works and isolated candidates."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from tkinter import ttk

from writer3.manual_layout import (
    PHASES,
    apply_layout,
    drag_state,
    frame_bounds,
    layout_state,
)
from writer3.poetry import SCHEMA, compose, save_bundle, layout_signature
from writer3.text_flow import arrange, center_on_paper, reset_positions
from writer3.text_flow_ui import TextFlowControls
from writer3.frame_alignment import set_alignment
from writer3.lettering_size import (
    assessment,
    compose_saved,
    LetteringSizeError,
    size_caption,
)
from writer3.glyph_adjustment import drag as drag_glyph, reset as reset_glyph
from writer3.glyph_adjustment_ui import GlyphEditControls

LABELS = {"text": "文字框", "painting": "画作框"}
COLORS = {"text": "#176baa", "painting": "#a45a19"}


class CanvasLayoutEditor:
    def __init__(self, canvas, get_work, get_setup, editable, commit, redraw, error):
        self.canvas = canvas
        self.get_work = get_work
        self.get_setup = get_setup
        self.editable = editable
        self.commit = commit
        self.redraw = redraw
        self.error = error
        self.selected = "text"
        self.mapping = None
        self.boxes = {}
        self.drag = None
        self.draft = None
        self.glyph_mode = False
        self.selected_glyph = 0
        self.glyph_boxes = {}
        self.selection_changed = lambda index: None
        canvas.bind("<ButtonPress-1>", self.press, add="+")
        canvas.bind("<B1-Motion>", self.motion, add="+")
        canvas.bind("<ButtonRelease-1>", self.release, add="+")
        canvas.bind("<Motion>", self.hover, add="+")
        canvas.bind("<Escape>", self.cancel, add="+")

    def overlay(self, work, mapping, phases=PHASES):
        self.mapping = mapping
        self.boxes = {}
        self.glyph_boxes = {}
        self.canvas.delete("layout_overlay")
        if not self.editable():
            return
        scale, ox, oy = mapping
        legacy_painting = "painting_frame_bounds" not in work and any(
            s["phase"] == "painting" for s in work["strokes"]
        )
        if legacy_painting and "painting" in phases:
            pw, ph = work["paper_mm"]
            self.canvas.create_rectangle(
                ox,
                oy,
                ox + pw * scale,
                oy + ph * scale,
                outline=COLORS["painting"],
                dash=(5, 3),
                tags="layout_overlay",
            )
            self.canvas.create_text(
                ox + 3,
                max(16, oy - 3),
                text=LABELS["painting"],
                fill=COLORS["painting"],
                anchor="sw",
                tags="layout_overlay",
            )
        for phase in phases:
            if not any(s["phase"] == phase for s in work["strokes"]):
                continue
            box = frame_bounds(work, phase)
            rect = [
                ox + box[0] * scale,
                oy + box[1] * scale,
                ox + box[2] * scale,
                oy + box[3] * scale,
            ]
            self.boxes[phase] = rect
            x, y, x1, y1 = rect
            color = COLORS[phase]
            selected = phase == self.selected and not self.glyph_mode
            if phase == "painting" and legacy_painting and not selected:
                continue
            self.canvas.create_rectangle(
                *rect,
                outline=color,
                width=2 if selected else 1,
                dash=() if selected else (5, 3),
                tags="layout_overlay",
            )
            if not self.glyph_mode:
                label = self.canvas.create_text(
                    x + 3,
                    max(16, y - 3),
                    text="配画内容" if phase == "painting" and legacy_painting else LABELS[phase],
                    fill=color,
                    anchor="sw",
                    tags="layout_overlay",
                )
                background = self.canvas.create_rectangle(
                    *self.canvas.bbox(label), fill="#fcfaf4", outline="", tags="layout_overlay"
                )
                self.canvas.tag_lower(background, label)
                self.canvas.create_rectangle(
                    x1 - 5,
                    y1 - 5,
                    x1 + 5,
                    y1 + 5,
                    fill=color,
                    outline="white",
                    tags="layout_overlay",
                )
        if self.glyph_mode:
            for i, glyph in enumerate(work["glyphs"]):
                b = glyph["cell_bounds"]
                rect = [ox + b[0] * scale, oy + b[1] * scale, ox + b[2] * scale, oy + b[3] * scale]
                self.glyph_boxes[i] = rect
                selected = i == self.selected_glyph
                color = "#8b3d99" if selected else "#7893a5"
                self.canvas.create_rectangle(
                    *rect,
                    outline=color,
                    width=2 if selected else 1,
                    dash=() if selected else (3, 3),
                    tags="layout_overlay",
                )
                if selected:
                    x, y, x1, y1 = rect
                    label = self.canvas.create_text(
                        x + 2,
                        max(16, y - 3),
                        text=f'{i+1} · {glyph["char"]}',
                        fill=color,
                        anchor="sw",
                        tags="layout_overlay",
                    )
                    background = self.canvas.create_rectangle(
                        *self.canvas.bbox(label), fill="#fcfaf4", outline="", tags="layout_overlay"
                    )
                    self.canvas.tag_lower(background, label)
                    self.canvas.create_rectangle(
                        x1 - 5,
                        y1 - 5,
                        x1 + 5,
                        y1 + 5,
                        fill=color,
                        outline="white",
                        tags="layout_overlay",
                    )

    def render(self, work):
        canvas = self.canvas
        canvas.delete("all")
        w, h = max(100, canvas.winfo_width()), max(100, canvas.winfo_height())
        pw, ph = work["paper_mm"]
        from calibration_v2.artwork import bbox

        points = [[0, 0], [pw, ph]] + [p for s in work["strokes"] for p in s["points"]]
        for glyph in work.get("glyphs", []):
            b = glyph["cell_bounds"]
            points.extend((b[:2], b[2:]))
        left, top, right, bottom = bbox(points)
        scale = min((w - 32) / (right - left), (h - 32) / (bottom - top))
        ox = (w - (right - left) * scale) / 2 - left * scale
        oy = (h - (bottom - top) * scale) / 2 - top * scale
        canvas.create_rectangle(
            ox, oy, ox + pw * scale, oy + ph * scale, fill="#fcfaf4", outline="#438798", width=2
        )
        for stroke in work["strokes"]:
            points = [v for p in stroke["points"] for v in (ox + p[0] * scale, oy + p[1] * scale)]
            canvas.create_line(*points, fill="#253b30", width=1.5, tags="stroke")
        self.overlay(work, (scale, ox, oy))
        return scale, ox, oy

    def hit(self, x, y):
        if self.glyph_mode:
            rect = self.glyph_boxes.get(self.selected_glyph)
            if rect and abs(x - rect[2]) <= 9 and abs(y - rect[3]) <= 9:
                return f"glyph:{self.selected_glyph}", "resize"
            order = [
                self.selected_glyph,
                *[i for i in self.glyph_boxes if i != self.selected_glyph],
            ]
            for i in order:
                if i not in self.glyph_boxes:
                    continue
                x0, y0, x1, y1 = self.glyph_boxes[i]
                if x0 - 2 <= x <= x1 + 2 and y0 - 2 <= y <= y1 + 2:
                    return f"glyph:{i}", "move"
            return None
        order = [self.selected, *[p for p in PHASES if p != self.selected]]
        for phase in order:
            if phase in self.boxes:
                rect = self.boxes[phase]
                if abs(x - rect[2]) <= 9 and abs(y - rect[3]) <= 9:
                    return phase, "resize"
        for phase in order:
            if phase in self.boxes:
                x0, y0, x1, y1 = self.boxes[phase]
                if x0 - 3 <= x <= x1 + 3 and y0 - 3 <= y <= y1 + 3:
                    return phase, "move"
        return None

    def hover(self, event):
        hit = self.hit(event.x, event.y) if self.editable() else None
        self.canvas.configure(
            cursor=("size_nw_se" if hit[1] == "resize" else "fleur") if hit else ""
        )

    def press(self, event):
        if not self.editable() or self.mapping is None:
            return
        hit = self.hit(event.x, event.y)
        if not hit:
            return
        try:
            work = self.get_work()
            setup = copy.deepcopy(self.get_setup())
            base = compose(work["input"], work["scene"], setup, work["glyph_source"])
            base["generation"] = copy.deepcopy(work.get("generation", {}))
            state = layout_state(work.get("manual_layout"))
            if hit[0].startswith("glyph:"):
                self.selected_glyph = int(hit[0].split(":")[1])
                self.selection_changed(self.selected_glyph)
            else:
                self.selected = hit[0]
            self.drag = {
                "phase": hit[0],
                "mode": hit[1],
                "base": base,
                "setup": setup,
                "state": state,
                "start": (event.x, event.y),
                "mapping": self.mapping,
            }
            self.canvas.focus_set()
            self.canvas.grab_set()
            self.redraw()
        except (ValueError, OSError) as exc:
            self.error(str(exc))

    def motion(self, event):
        if not self.drag:
            return
        if not self.editable():
            self.cancel()
            return
        try:
            drag = self.drag
            scale = drag["mapping"][0]
            delta = ((event.x - drag["start"][0]) / scale, (event.y - drag["start"][1]) / scale)
            if drag["phase"].startswith("glyph:"):
                state = drag_glyph(
                    drag["base"],
                    drag["state"],
                    int(drag["phase"].split(":")[1]),
                    drag["mode"],
                    delta,
                    drag["setup"],
                )
            else:
                state = drag_state(
                    drag["base"], drag["state"], drag["phase"], drag["mode"], delta, drag["setup"]
                )
            self.draft = apply_layout(drag["base"], drag["setup"], state)
            self.redraw()
        except ValueError as exc:
            self.error(str(exc))

    def release(self, event=None):
        if not self.drag:
            return
        draft = self.draft
        state = self.drag["state"]
        self._clear()
        try:
            if draft is not None and self.editable() and draft["manual_layout"] != state:
                self.commit(draft)
        except (ValueError, OSError) as exc:
            self.error("布局未保存：" + str(exc))
        finally:
            self.redraw()

    def _clear(self):
        self.drag = None
        self.draft = None
        if self.canvas.grab_current() == self.canvas:
            self.canvas.grab_release()
        self.canvas.configure(cursor="")

    def cancel(self, event=None):
        self._clear()
        self.redraw()


class ManualLayoutUI:
    def initialize_layout_editor(self):
        self.layout_editor = CanvasLayoutEditor(
            self.canvas,
            lambda: self.work,
            lambda: self.control.setup,
            self.layout_editable,
            self.commit_manual_layout,
            self.preview,
            lambda message: self.status.set(message),
        )
        toolbar = ttk.Frame(self.canvas.master)
        toolbar.pack(fill="x", before=self.canvas, pady=(0, 5))
        self.layout_text_button = ttk.Button(
            toolbar, text="文字框", command=lambda: self.select_layout_group("text")
        )
        self.layout_text_button.pack(side="left")
        self.layout_painting_button = ttk.Button(
            toolbar, text="画作框", command=lambda: self.select_layout_group("painting")
        )
        self.layout_painting_button.pack(side="left", padx=4)
        self.layout_reset_button = ttk.Button(
            toolbar, text="重置布局", command=lambda: self.guard(self.reset_manual_layout)
        )
        self.layout_reset_button.pack(side="right")
        self.text_flow_controls = TextFlowControls(
            self.canvas.master,
            lambda: self.guard(self.apply_text_flow),
            lambda: self.guard(self.center_text_on_paper),
            lambda: self.guard(self.apply_text_frame_alignment),
        )
        self.text_flow_controls.pack(fill="x", before=self.canvas)
        self.glyph_controls = GlyphEditControls(
            self.canvas.master,
            self.change_glyph_mode,
            self.select_individual_glyph,
            lambda: self.guard(self.reset_selected_glyph),
            lambda: self.guard(lambda: self.reset_selected_glyph(all_glyphs=True)),
        )
        self.glyph_controls.pack(fill="x", before=self.canvas, pady=(1, 4))
        self.layout_editor.selection_changed = lambda index: self.glyph_controls.select(index)
        self.sync_text_flow_controls()
        self.preview()

    def sync_text_flow_controls(self):
        if hasattr(self, "text_flow_controls"):
            state = self.work.get("manual_layout", {})
            self.text_flow_controls.load(state.get("text_flow"), state.get("text_frame"))
            self.text_flow_controls.set_available(bool(self.work.get("glyphs")))
            self.text_flow_controls.pack_forget()
            if self.work.get("glyphs"):
                self.text_flow_controls.pack(fill="x", before=self.canvas)
        if hasattr(self, "glyph_controls"):
            self.glyph_controls.load(self.work, self.layout_editor.selected_glyph)
            self.glyph_controls.pack_forget()
            if self.work.get("glyphs"):
                self.glyph_controls.pack(fill="x", before=self.canvas, pady=(1, 4))
            self.layout_editor.selected_glyph = self.glyph_controls.index()
            if not self.work.get("glyphs"):
                self.layout_editor.glyph_mode = False
                self.layout_editor.selected = "painting"
        if hasattr(self, "layout_text_button"):
            self.layout_text_button.configure(
                state="normal" if self.work.get("glyphs") else "disabled"
            )

    def change_glyph_mode(self):
        if self.control.busy or self.generating or self.control.closing:
            self.layout_editor.glyph_mode = False
            self.glyph_controls.enabled.set(False)
            self.glyph_controls.activate()
            return
        self.kind.set("完整书画")
        self.execution = None
        self.layout_editor.glyph_mode = self.glyph_controls.enabled.get()
        self.layout_editor.selected_glyph = self.glyph_controls.index()
        self.glyph_controls.activate()
        self.preview()

    def select_individual_glyph(self):
        self.glyph_controls.enabled.set(True)
        self.change_glyph_mode()

    def reset_selected_glyph(self, all_glyphs=False):
        if not self.layout_editable():
            raise ValueError("请先结束当前操作再调整单字")
        base = compose(
            self.work["input"], self.work["scene"], self.control.setup, self.work["glyph_source"]
        )
        base["generation"] = copy.deepcopy(self.work.get("generation", {}))
        index = None if all_glyphs else self.layout_editor.selected_glyph
        self.commit_manual_layout(
            reset_glyph(base, self.control.setup, self.work.get("manual_layout"), index)
        )

    def change_text_flow(self, center=False, frame=False):
        if not self.work.get("glyphs"):
            raise ValueError("纯画作没有正文，无需调整文字排列")
        if self.control.busy or self.generating or self.control.closing:
            raise ValueError("请先结束当前操作再调整文字排列")
        if "settings" in self.dirty_groups:
            raise ValueError("请先应用纸面与排版参数")
        if self.work.get("schema") != SCHEMA:
            raise ValueError("请先生成或导入书画")
        flow = self.text_flow_controls.read()
        self.select_layout_group("text")
        self.reflow_current()
        base = compose(
            self.work["input"], self.work["scene"], self.control.setup, self.work["glyph_source"]
        )
        base["generation"] = copy.deepcopy(self.work.get("generation", {}))
        alignment = self.text_flow_controls.read_frame_alignment()
        try:
            if (
                frame
                or "text_frame" in self.work.get("manual_layout", {})
                or any(alignment.values())
            ):
                work = set_alignment(
                    base, self.control.setup, self.work.get("manual_layout"), alignment, flow
                )
            else:
                work = arrange(base, self.control.setup, self.work.get("manual_layout"), flow)
        except LetteringSizeError as exc:
            self.sync_text_flow_controls()
            self.text_flow_controls.feedback.set(str(exc))
            raise
        if center:
            work = center_on_paper(base, self.control.setup, work["manual_layout"])
        self.commit_manual_layout(work)
        self.status.set("文字排列已更新；" + size_caption(work, self.control.setup))

    def apply_text_flow(self):
        self.change_text_flow()

    def center_text_on_paper(self):
        self.change_text_flow(center=True)

    def apply_text_frame_alignment(self):
        self.change_text_flow(frame=True)

    def layout_editable(self):
        return (
            self.work.get("schema") == SCHEMA
            and self.kind.get() == "完整书画"
            and self.work.get("layout_signature") == layout_signature(self.control.setup)
            and not self.generating
            and not self.control.busy
            and not self.control.closing
            and not self.execution
            and "settings" not in self.dirty_groups
        )

    def select_layout_group(self, phase):
        if self.control.busy or self.generating or self.control.closing:
            return
        self.kind.set("完整书画")
        self.execution = None
        self.layout_editor.selected = phase
        self.layout_editor.glyph_mode = False
        if hasattr(self, "glyph_controls"):
            self.glyph_controls.enabled.set(False)
            self.glyph_controls.activate()
        self.preview()

    def preview(self):
        super().preview()
        editor = getattr(self, "layout_editor", None)
        if editor is None:
            return
        if editor.draft is not None and self.layout_editable():
            self.preview_map = editor.render(editor.draft)
            mm = assessment(editor.draft)["min_actual_mm"]
            self.preview_info.set("拖动中：" + size_caption(editor.draft, self.control.setup))
        elif self.layout_editable():
            try:
                editor.overlay(self.work, self.preview_map)
                mm = assessment(self.work)["min_actual_mm"]
                if mm:
                    self.preview_base_text = self.preview_base_text.replace(
                        f"字号 {self.control.setup.char_size:g} mm",
                        f"最小字格 {mm[0]:.1f}×{mm[1]:.1f} mm",
                    )
                self.preview_map = editor.render(self.work)
                self.preview_info.set(
                    size_caption(self.work, self.control.setup) + "\n拖动框内移动，右下角等比缩放。"
                )
            except ValueError:
                editor.boxes = {}
        else:
            editor.boxes = {}
            self.canvas.delete("layout_overlay")
        if self.layout_editable() and editor.glyph_mode and hasattr(self, "glyph_controls"):
            work = editor.draft if editor.draft is not None else self.work
            self.glyph_controls.update_metrics(work, editor.selected_glyph)
            self.preview_info.set(
                size_caption(work, self.control.setup) + "\n逐字调整：拖动字框移动，右下角缩放。"
            )

    def commit_manual_layout(self, work):
        self.install_work(work, copy.deepcopy(work.get("generation", {})))
        self.status.set(
            "手动布局已保存；预览、导出和执行使用当前文字及画作位置。可用“撤回上一版”恢复。"
        )

    def reset_manual_layout(self):
        if not self.layout_editable():
            raise ValueError("请先结束当前操作，并切到完整书画预览")
        work = compose(
            self.work["input"],
            self.work["scene"],
            self.control.setup,
            self.work["glyph_source"],
            reset_positions(self.work),
        )
        self.install_work(work, copy.deepcopy(self.work.get("generation", {})))
        self.status.set("已重置位置和大小，保留当前文字排列。")

    def candidate_work(self):
        value = self.candidate
        if not value:
            raise ValueError("当前没有候选")
        work = compose_saved(
            value["input"],
            value["scene"],
            self.control.setup,
            value.get("glyph_source", self.graphics),
            value.get("manual_layout", value["report"].get("manual_layout")),
        )
        if work.get("layout_recovery"):
            value["manual_layout"] = copy.deepcopy(work.get("manual_layout"))
            value["report"]["manual_layout"] = copy.deepcopy(work.get("manual_layout"))
            value["report"]["layout_recovery"] = copy.deepcopy(work["layout_recovery"])
            self.set_ai_status(work["layout_recovery"]["message"])
        work["generation"] = copy.deepcopy(value["report"])
        return work

    def build_candidate_editor(self, parent):
        import tkinter as tk

        try:
            self.candidate_work()
        except ValueError:
            return None
        panel = ttk.Frame(parent)
        bar = ttk.Frame(panel)
        bar.pack(fill="x", pady=3)
        flow_controls = TextFlowControls(
            panel,
            lambda: self.guard(apply_flow),
            lambda: self.guard(center_flow),
            lambda: self.guard(apply_frame),
        )
        flow_controls.pack(fill="x")
        saved_state = self.candidate_work().get("manual_layout", {})
        flow_controls.load(saved_state.get("text_flow"), saved_state.get("text_frame"))
        flow_controls.set_available(bool(self.candidate_work().get("glyphs")))
        self.candidate_flow_controls = flow_controls
        glyph_controls = GlyphEditControls(
            panel,
            lambda: change_mode(),
            lambda: select_glyph(),
            lambda: self.guard(reset_one),
            lambda: self.guard(lambda: reset_one(all_glyphs=True)),
        )
        glyph_controls.pack(fill="x", pady=(1, 4))
        glyph_controls.load(self.candidate_work())
        if not self.candidate_work().get("glyphs"):
            flow_controls.pack_forget()
            glyph_controls.pack_forget()
        self.candidate_glyph_controls = glyph_controls
        canvas = tk.Canvas(panel, bg="#e4e9e2", highlightthickness=0)
        canvas.pack(fill="both", expand=True)

        def draw():
            if canvas.winfo_exists():
                work = editor.draft if editor.draft is not None else self.candidate_work()
                editor.render(work)
                glyph_controls.update_metrics(work, editor.selected_glyph)

        def commit(work):
            value = copy.deepcopy(self.candidate)
            if work.get("manual_layout"):
                value["manual_layout"] = copy.deepcopy(work["manual_layout"])
            else:
                value.pop("manual_layout", None)
            report = copy.deepcopy(value["report"])
            save_bundle(work, value["folder"], report)
            value["report"] = report
            for path in (
                Path(value["folder"]) / "候选.json",
                self.control.data_dir / "候选作品.json",
            ):
                temp = path.with_suffix(".tmp")
                temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
                temp.replace(path)
            self.candidate = value
            saved_state = work.get("manual_layout", {})
            flow_controls.load(saved_state.get("text_flow"), saved_state.get("text_frame"))
            flow_controls.set_available(bool(work.get("glyphs")))
            glyph_controls.load(work, editor.selected_glyph)
            editor.selected_glyph = glyph_controls.index()
            self.set_ai_status("候选手动布局已保存；采用后按此位置和大小执行。")

        editor = CanvasLayoutEditor(
            canvas,
            self.candidate_work,
            lambda: self.control.setup,
            lambda: bool(self.candidate)
            and not self.generating
            and not self.control.busy
            and not self.control.closing,
            commit,
            draw,
            lambda message: self.set_ai_status(message),
        )
        self.candidate_layout_editor = editor
        editor.selection_changed = lambda index: glyph_controls.select(index)

        def change_mode():
            if self.generating or self.control.busy or self.control.closing:
                editor.glyph_mode = False
                glyph_controls.enabled.set(False)
                glyph_controls.activate()
                return
            editor.glyph_mode = glyph_controls.enabled.get()
            editor.selected_glyph = glyph_controls.index()
            glyph_controls.activate()
            draw()

        def select_glyph():
            glyph_controls.enabled.set(True)
            change_mode()

        def reset_one(all_glyphs=False):
            if self.generating or self.control.busy or self.control.closing:
                raise ValueError("请先结束当前操作再调整单字")
            original = self.candidate_work()
            base = compose(
                original["input"], original["scene"], self.control.setup, original["glyph_source"]
            )
            base["generation"] = copy.deepcopy(original.get("generation", {}))
            commit(
                reset_glyph(
                    base,
                    self.control.setup,
                    original.get("manual_layout"),
                    None if all_glyphs else editor.selected_glyph,
                )
            )
            draw()

        def select(phase):
            editor.selected = phase
            editor.glyph_mode = False
            glyph_controls.enabled.set(False)
            glyph_controls.activate()
            draw()

        has_text = bool(self.candidate_work().get("glyphs"))
        if not has_text:
            editor.selected = "painting"
        ttk.Button(
            bar,
            text="文字框",
            command=lambda: select("text"),
            state="normal" if has_text else "disabled",
        ).pack(side="left", padx=3)
        ttk.Button(bar, text="画作框", command=lambda: select("painting")).pack(side="left", padx=3)

        def change_flow(center=False, frame=False):
            if self.generating or self.control.busy or self.control.closing:
                raise ValueError("请先结束当前操作再调整文字排列")
            original = self.candidate_work()
            base = compose(
                original["input"], original["scene"], self.control.setup, original["glyph_source"]
            )
            base["generation"] = copy.deepcopy(original.get("generation", {}))
            alignment = flow_controls.read_frame_alignment()
            try:
                if (
                    frame
                    or "text_frame" in original.get("manual_layout", {})
                    or any(alignment.values())
                ):
                    work = set_alignment(
                        base,
                        self.control.setup,
                        original.get("manual_layout"),
                        alignment,
                        flow_controls.read(),
                    )
                else:
                    work = arrange(
                        base,
                        self.control.setup,
                        original.get("manual_layout"),
                        flow_controls.read(),
                    )
            except LetteringSizeError as exc:
                saved = original.get("manual_layout", {})
                flow_controls.load(saved.get("text_flow"), saved.get("text_frame"))
                flow_controls.feedback.set(str(exc))
                raise
            if center:
                work = center_on_paper(base, self.control.setup, work["manual_layout"])
            commit(work)
            draw()

        def apply_flow():
            change_flow()

        def center_flow():
            change_flow(center=True)

        def apply_frame():
            change_flow(frame=True)

        def reset():
            original = self.candidate_work()
            work = compose(
                self.candidate["input"],
                self.candidate["scene"],
                self.control.setup,
                self.candidate.get("glyph_source", self.graphics),
                reset_positions(original),
            )
            commit(work)
            draw()

        ttk.Button(bar, text="重置布局", command=lambda: self.guard(reset)).pack(
            side="left", padx=3
        )
        ttk.Label(bar, text="拖动框内移动 · 右下角等比缩放 · 松开保存 · Esc取消").pack(
            side="right", padx=6
        )
        canvas.bind("<Configure>", lambda event: draw())
        return panel
