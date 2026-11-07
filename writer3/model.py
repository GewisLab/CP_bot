from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class InkSettings:
    enabled: bool = False
    ink_x: float | None = None
    scrape_start_x: float | None = None
    scrape_end_x: float | None = None
    ink_z: float | None = None
    redip_mm: float = 500
    dwell_seconds: float = 1
    scrape_feed: float = 120
    scrape_height_mm: float | None = None
    # Legacy edge-contact values are retained for settings-file compatibility only.
    edge_start_x: float | None = None
    edge_end_x: float | None = None
    edge_height_mm: float | None = None
    edge_feed: float = 60
    scrape_round_trips: int = 2

    def validate(self, setup):
        coordinates = (self.ink_x, self.scrape_start_x, self.scrape_end_x, self.ink_z)
        if any(
            v is None or not isinstance(v, (int, float)) or not math.isfinite(v)
            for v in coordinates
        ):
            raise ValueError("请设置取墨X、刮墨起点X、刮墨终点X及取墨高度")
        contacts = (self.scrape_height_mm,)
        if any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
            for v in contacts
        ):
            raise ValueError("请实测记录刮墨高度")
        if not 0 <= self.scrape_height_mm <= 4.55:
            raise ValueError("刮墨高度须为距机械底部0–4.55 mm")
        if not isinstance(self.enabled, bool):
            raise ValueError("自动补墨开关无效")
        if type(self.scrape_round_trips) is not int or self.scrape_round_trips < 1:
            raise ValueError("刮墨次数须为大于0的整数，每次为起点到终点再回起点")
        if any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0
            for v in (self.redip_mm, self.scrape_feed)
        ):
            raise ValueError("补墨长度与刮墨速度须为大于0的有限数字")
        if (
            not isinstance(self.dwell_seconds, (int, float))
            or not math.isfinite(self.dwell_seconds)
            or not 0 <= self.dwell_seconds <= 30
        ):
            raise ValueError("蓄墨停留须为0–30秒")
        if setup.origin is None:
            raise ValueError("先记录纸张XY，再确认墨盒位置")
        xs = [round(v, 3) * setup.x_sign for v in (*coordinates[:3], setup.origin[0])]
        if not all(b - a >= 0.001 - 1e-9 for a, b in zip(xs, xs[1:])):
            raise ValueError("沿纸面向右应依次为：取墨X → 刮墨起点X → 刮墨终点X → 纸张左边界")


@dataclass
class Setup:
    origin: list | None = None
    up_z: float | None = None
    down_z: float | None = None
    frame: str = ""
    wco: list | None = None
    origin_frame: str = ""
    origin_wco_xy: list | None = None
    generation: str = ""
    confirmed: set = field(default_factory=set)
    write_feed: float = 600
    travel_feed: float = 1200
    z_feed: float = 120
    xy_jog_feed: float = 2000
    z_jog_feed: float = 60
    xy_step: float = 10
    z_step: float = 0.1
    jog_mode: str = "step"
    x_sign: int = 1
    y_sign: int = -1
    char_size: float = 70
    inset: float = 20
    area_width: float = 420
    area_height: float = 594
    edge_clearance: float = 30
    top_margin: float | None = None
    ink: InkSettings = field(default_factory=InkSettings)
    fixed_ink_layout: bool = False
    paint_z: float | None = None

    def configure_fixed_ink(self, z_reference=None):
        """Derive the fixed 30 + 50 + 30 mm layout from the paper origin."""
        if not self.fixed_ink_layout:
            return
        if self.origin is not None:
            self.ink.ink_x = round(self.origin[0] - 110 * self.x_sign, 3)
            self.ink.scrape_start_x = round(self.origin[0] - 80 * self.x_sign, 3)
            self.ink.scrape_end_x = round(self.origin[0] - 30 * self.x_sign, 3)
        if z_reference is not None and z_reference.confirmed:
            self.ink.ink_z = z_reference.coordinate_from_bottom(0)

    def validate_layout(self):
        if not all(
            math.isfinite(v)
            for v in (
                self.char_size,
                self.inset,
                self.area_width,
                self.area_height,
                self.edge_clearance,
            )
        ):
            raise ValueError("排版参数必须是有限数字")
        if self.char_size <= 0 or self.inset < 0 or self.edge_clearance < 0:
            raise ValueError("字号须大于0，纸边留白和收边须大于或等于0")
        if self.area_width <= 0 or self.area_height <= 0:
            raise ValueError("可写宽高须为大于0的有限数字")
        if self.top_margin is not None and (
            not math.isfinite(self.top_margin) or not 0 <= self.top_margin <= self.area_height
        ):
            raise ValueError("完整作品上边距须在0与可写高之间，或留空使用自动值")

    def same_basis(self, state):
        return (
            self.frame == state.get("frame")
            and self.wco is not None
            and state.get("wco") is not None
            and max(abs(a - b) for a, b in zip(self.wco, state["wco"])) < 0.002
        )

    def bind(self, state, generation):
        if (
            not state.get("ready")
            or state.get("status") != "Idle"
            or state.get("xyz") is None
            or state.get("wco") is None
        ):
            raise ValueError("先连接并等待机器空闲")
        if not self.same_basis(state) or self.generation != generation:
            self.confirmed.clear()
        self.frame = state["frame"]
        self.wco = list(state["wco"])
        self.generation = generation

    def record(self, kind, state, generation):
        self.bind(state, generation)
        if kind in ("origin", "machine_top_left"):
            self.origin = list(state["xyz"][:2])
            if kind == "machine_top_left":
                self.fixed_ink_layout = True
                self.origin[0] = round(self.origin[0] + 110 * self.x_sign, 3)
            self.confirmed.discard("ink")
            self.confirmed.add("origin")
            self.origin_frame = state["frame"]
            self.origin_wco_xy = list(state["wco"][:2])
            self.configure_fixed_ink()
        elif kind == "up":
            self.up_z = float(state["xyz"][2])
            self.confirmed.discard("ink")
        elif kind == "down":
            self.down_z = float(state["xyz"][2])
        elif kind in (
            "ink_x",
            "scrape_start_x",
            "scrape_end_x",
            "ink_z",
            "edge_start_x",
            "edge_end_x",
        ):
            setattr(self.ink, kind, round(float(state["xyz"][2 if kind == "ink_z" else 0]), 3))
            self.confirmed.discard("ink")
        else:
            raise ValueError("记录项无效")
        self.confirmed.add("origin" if kind == "machine_top_left" else kind)

    def reuse(self, state, generation):
        if not self.same_basis(state):
            raise ValueError("坐标基准已变，需重新设置位置和高度；已保存数值仍保留供核对")
        self.bind(state, generation)
        if self.origin is not None:
            self.confirmed.add("origin")
        if self.up_z is not None:
            self.confirmed.add("up")
        if self.down_z is not None:
            self.confirmed.add("down")

    def reuse_xy(self, state, generation):
        if self.origin is None:
            raise ValueError("尚未保存纸张 XY，请记录纸张左上角")
        if (
            self.origin_frame != state.get("frame")
            or self.origin_wco_xy is None
            or state.get("wco") is None
            or max(abs(a - b) for a, b in zip(self.origin_wco_xy, state["wco"][:2])) >= 0.002
        ):
            raise ValueError("纸张 XY 坐标基准已变，请重新记录纸张左上角")
        self.bind(state, generation)
        self.confirmed.add("origin")

    def set_heights(self, up, down):
        if not all(math.isfinite(v) for v in (up, down)) or not 0.05 <= abs(up - down) <= 100:
            raise ValueError("抬笔和落笔高度差须为0.05–100mm，请按实际方向设置")
        if self.up_z != round(up, 3):
            self.confirmed.discard("ink")
        self.confirmed.difference_update(("up", "down"))
        self.up_z = round(up, 3)
        self.down_z = round(down, 3)

    def apply_heights(self, up, down, state, generation):
        self.bind(state, generation)
        self.set_heights(up, down)
        self.confirmed.update(("up", "down"))

    def validate_jog(self):
        if any(
            not math.isfinite(v) or v <= 0
            for v in (self.xy_jog_feed, self.z_jog_feed, self.xy_step, self.z_step)
        ):
            raise ValueError("点动速度和步长须为大于0的有限数字")
        if self.jog_mode not in ("step", "hold"):
            raise ValueError("点动模式无效")

    def trim(self, amount):
        if not {"up", "down"}.issubset(self.confirmed):
            raise ValueError("先设置抬笔与落笔高度")
        # Positive amount means deeper, independent of motor Z direction.
        direction = 1 if self.down_z > self.up_z else -1
        new = round(self.down_z + direction * amount, 3)
        if (new - self.up_z) * direction < 0.05:
            raise ValueError("新落笔高度太接近抬笔位置")
        self.down_z = new

    def validate(self, state, generation, needs_origin=True, needs_down=True):
        if not state.get("ready") or state.get("status") != "Idle":
            raise ValueError("先连接并等待机器空闲")
        wanted = (
            {"up"} | ({"origin"} if needs_origin else set()) | ({"down"} if needs_down else set())
        )
        if not wanted.issubset(self.confirmed):
            raise ValueError(
                "请先设置："
                + "、".join(
                    {"origin": "纸张XY", "up": "抬笔Z", "down": "落笔Z"}[k]
                    for k in sorted(wanted - self.confirmed)
                )
            )
        if self.generation != generation or not self.same_basis(state):
            raise ValueError("本次连接或工作坐标已变，请确认保存设置或重新记录")
        if needs_down and not 0.05 <= abs(self.up_z - self.down_z) <= 100:
            raise ValueError("抬落笔高度差无效")
        for v in (self.write_feed, self.travel_feed, self.z_feed, self.char_size, self.inset):
            if not math.isfinite(v):
                raise ValueError("参数必须是有限数字")
        if min(self.write_feed, self.travel_feed, self.z_feed) <= 0:
            raise ValueError("速度必须大于0")
        if self.x_sign not in (-1, 1) or self.y_sign not in (-1, 1):
            raise ValueError("轴向无效")
        self.validate_layout()

    def reference(self):
        return {"generation": self.generation, "frame": self.frame, "wco": tuple(self.wco)}

    def validate_ink(self, state, generation, z_reference, require_confirmation=True):
        self.validate(state, generation, needs_down=False)
        self.configure_fixed_ink(z_reference)
        self.ink.validate(self)
        if z_reference is None or not z_reference.active:
            raise ValueError("蘸墨前须建立本次 Z 基准")
        z_reference.check_ink_heights(self.up_z, self.ink.ink_z, state, generation)
        for height in (self.ink.scrape_height_mm,):
            z_reference.check_ink_heights(
                self.up_z, z_reference.coordinate_from_bottom(height), state, generation
            )
        if require_confirmation and not self.fixed_ink_layout and "ink" not in self.confirmed:
            raise ValueError("请在蘸墨设置中确认墨盒未动，且安全抬笔高度能够跨过盒沿")

    def confirm_ink(self, state, generation, z_reference, clearance_confirmed=False):
        if not self.fixed_ink_layout and not clearance_confirmed:
            raise ValueError("请确认安全抬笔高度可跨过墨盒边沿")
        self.validate_ink(state, generation, z_reference, require_confirmation=False)
        self.confirmed.add("ink")

    def save(self, path):
        value = asdict(self)
        value.pop("generation")
        value.pop("confirmed")
        value["schema"] = "writer-setup/5"
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    @classmethod
    def load(cls, path):
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        if value.pop("schema", None) not in ("writer-setup/3", "writer-setup/4", "writer-setup/5"):
            raise ValueError("设置文件格式不符")
        # Older settings without a Z step retain their original fine step.
        value.setdefault("z_step", 0.05)
        if value.get("origin") is not None:
            value.setdefault("origin_frame", value.get("frame", ""))
            value.setdefault(
                "origin_wco_xy", None if value.get("wco") is None else value["wco"][:2]
            )
        value["ink"] = InkSettings(**value.get("ink", {}))
        result = cls(**value)
        for coordinate in (result.origin, result.wco):
            if coordinate is not None and not all(math.isfinite(v) for v in coordinate):
                raise ValueError("保存坐标无效")
        if result.origin_wco_xy is not None and (
            len(result.origin_wco_xy) != 2
            or not all(math.isfinite(v) for v in result.origin_wco_xy)
        ):
            raise ValueError("保存的纸张 XY 基准无效")
        return result
