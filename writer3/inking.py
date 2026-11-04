"""Ink controls for the fixed 35 + 45 + 30 mm layout."""

from __future__ import annotations

import copy
import math
import tkinter as tk
from tkinter import ttk

INK_LABELS = {
    "redip_mm": "补墨间隔 mm（累计笔迹长度）",
    "scrape_height_mm": "刮墨高度 mm（距底部）",
    "scrape_feed": "刮墨速度 mm/min",
    "dwell_seconds": "蓄墨停留秒（0–30）",
    "scrape_round_trips": "刮墨次数（每次往返一轮）",
}


class InkControls:
    def init_ink_fields(self):
        self.ink_enabled = tk.BooleanVar(self.root, value=False)
        self.ink_status = tk.StringVar(self.root)
        self.ink_vars = {key: tk.StringVar(self.root) for key in INK_LABELS}
        for variable in (self.ink_enabled, *self.ink_vars.values()):
            variable.trace_add(
                "write", lambda *args: self.edited("ink") if hasattr(self, "canvas") else None
            )

    def sync_ink_fields(self, fields=None):
        previous = self.loading
        self.loading = True
        ink = self.control.setup.ink
        for key in fields or INK_LABELS:
            if key not in self.ink_vars:
                continue
            value = getattr(ink, key)
            self.ink_vars[key].set("" if value is None else f"{value:g}")
        if fields is None:
            self.ink_enabled.set(ink.enabled)
        expected = {
            key: "" if getattr(ink, key) is None else f"{getattr(ink,key):g}" for key in INK_LABELS
        }
        if (
            all(var.get() == expected[key] for key, var in self.ink_vars.items())
            and self.ink_enabled.get() == ink.enabled
        ):
            self.dirty_groups.discard("ink")
        self.loading = previous
        self.dirty = bool(self.dirty_groups)

    def build_ink_panel(self, panel):
        ttk.Label(panel, text="固定补墨布局", font=("Microsoft YaHei UI", 13, "bold")).pack(
            anchor="w", pady=(5, 8)
        )
        ttk.Label(
            panel,
            text="连接前将机器手动移至左上角。以该位置为取墨点，向右 35 mm 为刮墨起点，向右 80 mm 为刮墨终点，向右 110 mm 为纸面左上角。连接时自动采用，无需逐点标定。",
            wraplength=560,
        ).pack(fill="x", pady=5)
        self.ink_input_widgets = []
        for key, label in INK_LABELS.items():
            row = ttk.Frame(panel)
            row.pack(fill="x", pady=4)
            ttk.Label(row, text=label).pack(side="left")
            entry = ttk.Entry(row, textvariable=self.ink_vars[key], width=13)
            entry.pack(side="left", padx=10)
            self.ink_input_widgets.append(entry)
        ttk.Label(
            panel,
            text="取墨后按所选次数往返刮墨，最后停在刮墨起点并抬笔，再前往下一笔起点。次数须为正整数，默认 2 次。补墨全程保持当前 Y；取墨高度固定为距底部 0 mm。累计写字与画画笔迹达到所设间隔后，在下一笔前补墨；间隔默认 500 mm，可自行修改。",
            wraplength=560,
        ).pack(fill="x", pady=8)
        self.ink_apply_button = self.button(panel, "应用并保存", self.apply_ink, fill="x", pady=5)
        self.button(panel, "撤销未应用的修改", lambda: self.sync_fields(("ink",)), fill="x", pady=3)
        ttk.Label(panel, textvariable=self.ink_status, wraplength=560).pack(fill="x", pady=8)

    def apply_ink(self):
        if self.control.busy:
            raise ValueError("先等待设备当前动作结束")
        candidate = copy.deepcopy(self.control.setup.ink)
        candidate.enabled = self.ink_enabled.get()
        for key, var in self.ink_vars.items():
            raw = var.get().strip()
            if key == "scrape_round_trips":
                try:
                    count = int(raw)
                except ValueError:
                    raise ValueError("刮墨次数须为大于0的整数") from None
                if count < 1:
                    raise ValueError("刮墨次数须为大于0的整数")
                candidate.scrape_round_trips = count
                continue
            value = float(raw) if raw else None
            if value is None and (key != "scrape_height_mm" or candidate.enabled):
                raise ValueError("请填写" + INK_LABELS[key])
            if value is not None and not math.isfinite(value):
                raise ValueError(INK_LABELS[key] + "须为有限数字")
            setattr(candidate, key, round(value, 3) if value is not None else None)
        if (
            candidate.redip_mm <= 0
            or candidate.scrape_feed <= 0
            or not 0 <= candidate.dwell_seconds <= 30
        ):
            raise ValueError("补墨间隔、刮墨速度须大于0，蓄墨停留须为0–30秒")
        for height in (candidate.scrape_height_mm,):
            if height is not None and not 0 <= height <= 4.55:
                raise ValueError("接触高度须为距底部0–4.55 mm")

        def operation():
            setup = copy.deepcopy(self.control.setup)
            setup.ink = candidate
            setup.fixed_ink_layout = True
            setup.confirmed.discard("ink")
            z = self.control.z_reference
            setup.configure_fixed_ink(z)
            if z and z.confirmed:
                z.check_ink_heights(
                    setup.up_z,
                    candidate.ink_z,
                    self.control.link.snapshot(),
                    self.control.link.generation,
                )
                for height in (candidate.scrape_height_mm,):
                    if height is not None:
                        z.check_ink_heights(
                            setup.up_z,
                            z.coordinate_from_bottom(height),
                            self.control.link.snapshot(),
                            self.control.link.generation,
                        )
            if candidate.enabled and z and z.confirmed and "origin" in setup.confirmed:
                setup.confirm_ink(self.control.link.snapshot(), self.control.link.generation, z)
            setup.save(self.control.setup_file)
            self.control.setup = setup
            return {"confirmed": "ink" in setup.confirmed}

        self.control.submit("ink_settings", operation)

    def sync_ink_status(self):
        setup = self.control.setup
        ink = setup.ink
        valid = (
            "origin" in setup.confirmed
            and self.control.z_reference.confirmed
            and setup.generation == self.control.link.generation
            and setup.same_basis(self.state)
            and self.state.get("ready")
        )
        mode = f"自动补墨：每 {ink.redip_mm:g} mm" if ink.enabled else "自动补墨关闭"
        mode += f" · 刮墨 {ink.scrape_round_trips} 次往返"
        missing = ink.scrape_height_mm is None
        self.ink_status.set(
            mode
            + "\n"
            + (
                "请填写刮墨高度"
                if missing
                else "固定位置已就绪" if valid else "连接前手动移至左上角，连接时自动采用"
            )
        )
        idle = not self.control.busy and not self.control.closing
        for widget in getattr(self, "ink_input_widgets", []):
            if widget.winfo_exists():
                widget.state(["!disabled"] if idle else ["disabled"])
        for button in (getattr(self, "ink_button", None), getattr(self, "ink_dry_button", None)):
            if button is not None:
                button.state(
                    ["!disabled"]
                    if idle
                    and self.state.get("ready")
                    and not self.dirty_groups.intersection(("ink", "heights"))
                    else ["disabled"]
                )
