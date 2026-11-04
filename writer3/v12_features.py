"""Add local fonts, source review and measured brush control to the 5.5.3 UI."""

from __future__ import annotations

import copy
import json
import math
import queue
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk, filedialog

from . import gfont_source
from .brush import BrushProfile, digest
from .poetry import compose, layout_signature, SCHEMA


def pressure_profiles(work, profile, single=False):
    """Keep XY and painting unchanged; map text envelopes directly to three heights."""
    from .gfont_styles import _brush
    from .stroke_shape import classify_stroke

    profile.validate()
    result = []
    for stroke in work["strokes"]:
        if single and stroke.get("char_index") != 0:
            continue
        item = {"phase": stroke["phase"]}
        if stroke["phase"] == "text":
            points = stroke["points"]
            # Classifier operates in screen coordinates just like paper XY.
            box = [min(p[0] for p in points), min(p[1] for p in points)]
            extent = max(
                max(p[0] for p in points) - box[0], max(p[1] for p in points) - box[1], 1e-6
            )
            shape = [[(x - box[0]) * 900 / extent, (y - box[1]) * 900 / extent] for x, y in points]
            kind = classify_stroke(shape)
            curve = _brush(points, kind)
            from .brush import widths_at

            base = {"1": 0.048, "2": 0.062, "3": 0.050, "4": 0.064, "5": 0.055}.get(kind, 0.052)
            ratios = [w / base for w in widths_at(points, curve)]
            item["heights_mm"] = [profile.height_for_ratio(ratio) for ratio in ratios]
        result.append(item)
    return result


class VersionFeatures:
    def initialize_features(self, data_dir, graphics):
        self.builtin_graphics = Path(__file__).resolve().parents[1] / "data/graphics.txt"
        self.gfont_extra_paths = []
        self.selected_font = ""
        if Path(graphics).suffix.lower() == ".gfont":
            self.selected_font = str(graphics)
        self.model_events = queue.Queue()
        self.model_refreshing = False
        self.model_refresh_pending = False
        self.codex_catalog = {}
        self.catalog_path = Path(data_dir) / "Codex模型列表.json"
        if self.catalog_path.exists():
            cached = json.loads(self.catalog_path.read_text("utf-8"))
            if isinstance(cached, dict) and cached.get("models"):
                self.codex_catalog = cached
        gfont_source.set_config(Path(data_dir) / "gfont.json")
        active = gfont_source.settings()
        if not self.selected_font and active.get("enabled"):
            self.selected_font = active.get("path", "")
        self.brush_file = Path(data_dir) / "提按标定.json"
        self.brush_profile = BrushProfile.load(self.brush_file)
        self.features_file = Path(data_dir) / "v1.2功能设置.json"
        self.features = (
            json.loads(self.features_file.read_text("utf-8")) if self.features_file.exists() else {}
        )

    def build_font_controls(self):
        panel = ttk.LabelFrame(self.creation_panel, text="字体与笔顺", padding=8)
        panel.pack(fill="x", before=self.creation_panel.winfo_children()[0], pady=(0, 6))
        self.glyph_source = tk.StringVar(self.root, value="v5.5.3 内置单线字体")
        self.glyph_box = ttk.Menubutton(panel, textvariable=self.glyph_source)
        self.glyph_box.pack(fill="x")
        self.glyph_menu = tk.Menu(
            self.glyph_box, tearoff=False, postcommand=self.refresh_gfont_choices
        )
        self.glyph_box.configure(menu=self.glyph_menu)
        row = ttk.Frame(panel)
        row.pack(fill="x", pady=4)
        ttk.Button(row, text="选择字库…", command=lambda: self.guard(self.import_gfont)).pack(
            side="left"
        )
        ttk.Button(row, text="笔顺核验…", command=lambda: self.guard(self.audit_gfont)).pack(
            side="right"
        )
        self.brush_enabled = tk.BooleanVar(
            self.root, value=bool(self.features.get("brush_enabled", False))
        )
        ttk.Checkbutton(
            panel, text="启用字体笔锋提按", variable=self.brush_enabled, command=self.save_features
        ).pack(anchor="w")
        ttk.Button(
            panel,
            text="笔锋高度设置…",
            command=lambda: self.guard(lambda: self.open_settings("brush")),
        ).pack(fill="x", pady=3)
        ttk.Label(
            panel,
            text="字体用于下次生成，当前作品保留原字体。关闭笔锋时沿用 v5.5.3 恒高；配画保持恒高。",
            wraplength=230,
            style="Muted.TLabel",
        ).pack(fill="x")
        self.poem_input.bind("<<Modified>>", self.editor_changed, add="+")
        self.refresh_gfont_choices()

    def editor_changed(self, event=None):
        if self.poem_input.edit_modified():
            self.poem_input.edit_modified(False)
            self.refresh_gfont_choices()

    def editor_text(self):
        return self.poem_input.get("1.0", "end-1c")

    def refresh_gfont_choices(self):
        rows = gfont_source.listing()
        known = {str(Path(r["path"]).resolve()).lower() for r in rows}
        for path in [self.selected_font, *self.gfont_extra_paths]:
            if path and str(Path(path).resolve()).lower() not in known:
                rows.append({"path": path, "name": Path(path).stem})
                known.add(str(Path(path).resolve()).lower())
        self.glyph_menu.delete(0, "end")
        self.glyph_menu.add_command(
            label="内置单线字体", command=lambda: self.guard(lambda: self.select_glyph_source(""))
        )
        self.gfont_rows = rows
        selected_label = "内置单线字体"
        for row in rows:
            screen = gfont_source.screen_file(row["path"], self.editor_text())
            row["screen"] = screen
            label = row["name"] + (
                "" if screen["eligible"] else "（不可用：" + screen["reason"] + "）"
            )
            self.glyph_menu.add_command(
                label=label,
                state="normal" if screen["eligible"] else "disabled",
                command=lambda path=row["path"]: self.guard(lambda: self.select_glyph_source(path)),
            )
            if (
                self.selected_font
                and Path(row["path"]).resolve() == Path(self.selected_font).resolve()
            ):
                selected_label = label
        self.glyph_source.set(selected_label)

    def select_glyph_source(self, path):
        if self.generating or self.control.busy:
            raise ValueError("请等待当前任务完成再更换字体")
        if path:
            screen = gfont_source.screen_file(path, self.editor_text())
            if not screen["eligible"]:
                raise ValueError(screen["reason"])
            gfont_source.choose(path, fallback=False, text=self.editor_text())
        else:
            active = gfont_source.settings()
            active.update(schema=gfont_source.SCHEMA, enabled=False)
            gfont_source.config_path().write_text(
                json.dumps(active, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        self.selected_font = str(path)
        self.graphics = Path(path) if path else self.builtin_graphics
        self.refresh_gfont_choices()
        self.set_ai_status("字体已选定；下次生成或导入构图时使用。当前作品保留原字体。")

    def prepare_font(self, text):
        if self.selected_font:
            screen = gfont_source.screen_file(self.selected_font, text)
            if not screen["eligible"]:
                raise ValueError("当前字体不可用：" + screen["reason"] + "；请选择其他字库")
            self.graphics = Path(self.selected_font)
        else:
            self.graphics = self.builtin_graphics

    def import_gfont(self):
        path = filedialog.askopenfilename(
            parent=self.root,
            title="选择本地 .gfont 字库",
            filetypes=[("gfont 单线字库", "*.gfont")],
        )
        if path:
            self.gfont_extra_paths.append(path)
            try:
                self.select_glyph_source(path)
            finally:
                self.refresh_gfont_choices()

    def require_gfont(self):
        if not self.selected_font:
            raise ValueError("请先选择 .gfont 字库")
        return gfont_source.load(self.selected_font)

    def audit_gfont(self):
        from .gfont_ui import open_audit

        return open_audit(self)

    def save_features(self):
        self.features["brush_enabled"] = self.brush_enabled.get()
        self.features_file.parent.mkdir(parents=True, exist_ok=True)
        self.features_file.write_text(
            json.dumps(self.features, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def reflow_current(self):
        if self.work.get("schema") == SCHEMA and self.work.get(
            "layout_signature"
        ) != layout_signature(self.control.setup):
            previous = self.work
            if (
                previous.get("glyph_source_sha256")
                and gfont_source.load(previous["glyph_source"]).sha256
                != previous["glyph_source_sha256"]
            ):
                raise ValueError("原 gfont 文件已变化，请重新生成并核验；不会替换当前轨迹")
            self.work = compose(
                previous["input"],
                previous["scene"],
                self.control.setup,
                previous.get("glyph_source", self.graphics),
                previous.get("manual_layout"),
            )
            self.work["generation"] = copy.deepcopy(previous.get("generation", {}))

    def brush_profiles(self, work, single=False):
        if not self.brush_enabled.get():
            return [
                {"phase": s["phase"]}
                for s in work["strokes"]
                if not single or s.get("char_index") == 0
            ]
        return pressure_profiles(work, self.brush_profile, single)

    def run_with_brush(self, action):
        self.require_applied(action)
        motion = action not in ("up", "down", "ink", "ink_dry")
        paths = self.paths() if motion else []
        profiles = None
        if motion and self.work.get("schema") == SCHEMA and not self.kind.get().startswith("短线"):
            single = self.kind.get() == "首字试写"
            if self.kind.get() == "仅画图":
                profiles = [
                    {"phase": s["phase"]} for s in self.work["strokes"] if s["phase"] == "painting"
                ]
            elif action == "write" or self.brush_profile.configured:
                profiles = self.brush_profiles(self.work, single)
            else:
                profiles = [
                    {"phase": s["phase"]}
                    for s in self.work["strokes"]
                    if not single or s.get("char_index") == 0
                ]
        self._run_work = self.work
        self._run_kind = self.kind.get()
        self.control.run(paths, action, profiles, copy.deepcopy(self.brush_profile))
        self.progress.set(0)
        self.stage.set(
            "轨迹已冻结；字体提按已启用。"
            if profiles and self.brush_enabled.get()
            else "准备动作；沿用恒高书写。"
        )
