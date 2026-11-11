"""Render execution from frozen task paths and controller position/checkpoints."""

from __future__ import annotations

import math


class ExecutionPreview:
    def init_execution_preview(self):
        self.execution = None
        self.preview_map = None
        self.preview_base_text = ""
        self._run_work = None
        self._run_kind = None

    def begin_program_preview(self, value):
        program = value["program"]
        data = program.get("preview", {})
        if not data.get("paths"):
            return
        self.execution = {
            "data": data,
            "action": program["action"],
            "stroke": None,
            "phase": "lift",
            "completed": 0,
            "running": True,
            "trails": {},
            "owner": self._run_work,
            "kind": self._run_kind,
            "status": "运行中",
        }
        self.preview()

    def execution_phase(self, value, complete=False):
        live = self.execution
        if not live or not live["running"]:
            return
        live["stroke"] = value.get("stroke")
        live["phase"] = value.get("phase")
        if complete and live["stroke"] and live["phase"] in ("draw", "dry"):
            live["completed"] = max(live["completed"], live["stroke"])
        self.paint_execution_preview()
        self.execution_position(self.state)

    def execution_position(self, state):
        if not self.preview_map:
            return
        self.canvas.delete("pen_cursor")
        live = self.execution
        data = (
            live["data"]
            if live
            else {
                "origin": self.control.setup.origin,
                "x_sign": self.control.setup.x_sign,
                "y_sign": self.control.setup.y_sign,
                "paper": [self.control.setup.area_width, self.control.setup.area_height],
            }
        )
        xyz = state.get("xyz")
        origin = data.get("origin")
        if not state.get("ready") or xyz is None or origin is None:
            return
        point = [(xyz[0] - origin[0]) * data["x_sign"], (xyz[1] - origin[1]) * data["y_sign"]]
        if not (0 <= point[0] <= data["paper"][0] and 0 <= point[1] <= data["paper"][1]):
            return
        scale, ox, oy = self.preview_map
        x, y = ox + point[0] * scale, oy + point[1] * scale
        self.canvas.create_oval(
            x - 5, y - 5, x + 5, y + 5, outline="#be4237", width=2, tags="pen_cursor"
        )
        self.canvas.create_line(x - 8, y, x + 8, y, fill="#be4237", tags="pen_cursor")
        self.canvas.create_line(x, y - 8, x, y + 8, fill="#be4237", tags="pen_cursor")
        ranges = data.get("contact_ranges", [])
        contact = (
            ranges[live["stroke"] - 1]
            if live and live["stroke"] and live["stroke"] <= len(ranges)
            else [data.get("down_z"), data.get("down_z")]
        )
        if (
            live
            and live["running"]
            and live["phase"] == "draw"
            and live["stroke"]
            and contact[0] is not None
            and min(contact) - 0.03 <= xyz[2] <= max(contact) + 0.03
        ):
            trail = live["trails"].setdefault(live["stroke"], [])
            if not trail or math.dist(trail[-1], point) > 0.001:
                trail.append(point)
            self.paint_trail(live["stroke"], trail)
        self.canvas.tag_raise("pen_cursor")

    def paint_trail(self, index, points):
        tag = f"live_trail_{index}"
        self.canvas.delete(tag)
        if len(points) < 2 or not self.preview_map:
            return
        scale, ox, oy = self.preview_map
        self.canvas.create_line(
            *[v for p in points for v in (ox + p[0] * scale, oy + p[1] * scale)],
            fill="#2b8462",
            width=2.4,
            tags=("live_trail", tag),
        )

    def paint_execution_preview(self):
        live = self.execution
        if not live:
            return
        for index in range(1, len(live["data"]["paths"]) + 1):
            color = (
                "#2b8462"
                if index <= live["completed"]
                else "#d17c32" if index == live["stroke"] else "#a8afa6"
            )
            self.canvas.itemconfigure(f"stroke_{index}", fill=color)
        for index, points in live["trails"].items():
            self.paint_trail(index, points)
        current = f" · 当前第{live['stroke']}笔" if live["stroke"] else ""
        self.preview_info.set(
            self.preview_base_text
            + f"\n{live['status']} · 已完成 {live['completed']}/{len(live['data']['paths'])} 笔{current} · 红圈为控制器回读位置"
        )

    def finish_execution_preview(self, completed=False):
        live = self.execution
        if not live or not live["running"]:
            return
        live["running"] = False
        live["status"] = "已完成" if completed else "已停止"
        if completed and live["action"] in ("write", "dry", "bounds"):
            live["completed"] = len(live["data"]["paths"])
        if self.work is not live["owner"] or self.kind.get() != live["kind"]:
            self.execution = None
            self.preview()
        else:
            self.paint_execution_preview()

    def reset_preview(self):
        if not self.control.busy:
            self.execution = None
        self.preview()
