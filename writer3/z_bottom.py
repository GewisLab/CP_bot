"""Persistent heights above a gravity-settled bottom; reference is session-only."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

MAX_HEIGHT = 4.55


@dataclass
class BottomReference:
    lift_mm: float = 4.1
    write_mm: float = 0.2
    ink_mm: float = 0.0
    down_sign: int = 1
    bottom_z: float | None = None
    frame: str = ""
    wco: list | None = None
    generation: str = ""
    confirmed: bool = False
    active: bool = True
    paint_mm: float | None = None

    @property
    def painting_mm(self):
        return self.write_mm if self.paint_mm is None else self.paint_mm

    def validate_values(self, lift, writing, ink, painting=None):
        painting = self.painting_mm if painting is None else painting
        if any(
            isinstance(v, bool)
            or not isinstance(v, (int, float))
            or not math.isfinite(v)
            or not 0 <= v <= MAX_HEIGHT
            for v in (lift, writing, ink, painting)
        ):
            raise ValueError("距机械底部的高度须为 0–4.55 mm")
        if lift - max(writing, painting, ink) < 0.05 - 1e-9:
            raise ValueError("抬笔须比写字、画画及蘸墨高度至少高 0.05 mm")

    def set_heights(self, lift, writing, ink, painting=None):
        if painting is None:
            painting = writing if self.paint_mm is None else self.paint_mm
        values = tuple(round(float(v), 3) for v in (lift, writing, ink, painting))
        self.validate_values(lift, writing, ink, painting)
        self.validate_values(*values)
        self.lift_mm, self.write_mm, self.ink_mm, self.paint_mm = values

    def invalidate(self):
        self.confirmed = False

    def bind_bottom(self, state, generation):
        if (
            not state.get("ready")
            or state.get("status") != "Idle"
            or state.get("xyz") is None
            or state.get("wco") is None
        ):
            raise ValueError("Z 初始化尚未取得完整空闲坐标")
        self.bottom_z = float(state["xyz"][2])
        self.frame = state["frame"]
        self.wco = list(state["wco"])
        self.generation = generation
        self.confirmed = True

    def require(self, state, generation):
        if not self.confirmed or self.bottom_z is None or generation != self.generation:
            raise ValueError("Z 基准尚未就绪，请重新连接以自动落底")
        if not state.get("ready") or state.get("status") != "Idle":
            raise ValueError("先连接并等待机器空闲")
        if (
            state.get("frame") != self.frame
            or state.get("wco") is None
            or self.wco is None
            or max(abs(a - b) for a, b in zip(state["wco"], self.wco)) >= 0.002
        ):
            raise ValueError("工作坐标已变，请重新连接以自动建立 Z 基准")

    def coordinate(self, height):
        if self.bottom_z is None:
            raise ValueError("Z 基准尚未就绪，请先连接机器")
        if not math.isfinite(height) or not 0 <= height <= MAX_HEIGHT:
            raise ValueError("距机械底部的高度须为 0–4.55 mm")
        return round(self.bottom_z - self.down_sign * height, 3)

    def height(self, coordinate):
        if self.bottom_z is None or coordinate is None or not math.isfinite(coordinate):
            raise ValueError("Z 基准或笔高无效")
        return round((self.bottom_z - coordinate) * self.down_sign, 3)

    def coordinate_from_bottom(self, height):
        return self.coordinate(height)

    def check_heights(self, up, down, state, generation):
        self.require(state, generation)
        self.validate_values(self.height(up), self.height(down), self.ink_mm)

    def check_ink_heights(self, up, ink, state, generation):
        self.require(state, generation)
        self.validate_values(self.height(up), self.write_mm, self.height(ink))

    def apply_to(self, setup, state, generation):
        self.require(state, generation)
        setup.apply_heights(
            self.coordinate(self.lift_mm), self.coordinate(self.write_mm), state, generation
        )
        setup.paint_z = self.coordinate(self.painting_mm)
        setup.ink.ink_z = self.coordinate(self.ink_mm)

    def save(self, path):
        self.validate_values(self.lift_mm, self.write_mm, self.ink_mm)
        value = {
            "schema": "writer-z-bottom/1",
            "lift_mm": self.lift_mm,
            "write_mm": self.write_mm,
            "paint_mm": self.painting_mm,
            "ink_mm": self.ink_mm,
            "down_sign": self.down_sign,
        }
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(path)

    @classmethod
    def load_or_migrate(cls, path, setup, legacy_path):
        path = Path(path)
        if path.exists():
            value = json.loads(path.read_text(encoding="utf-8"))
            if value.pop("schema", None) != "writer-z-bottom/1":
                raise ValueError("Z 轴设置文件格式不符")
            if set(value) - {"paint_mm"} != {"lift_mm", "write_mm", "ink_mm", "down_sign"}:
                raise ValueError("Z 轴设置仅允许持久化相对高度与方向")
            result = cls(**value)
        else:
            result = cls()
            legacy_path = Path(legacy_path)
            if legacy_path.exists():
                old = json.loads(legacy_path.read_text(encoding="utf-8"))
                if (
                    old.get("schema") == "writer-z-reference/1"
                    and old.get("top_z") is not None
                    and old.get("down_sign") in (-1, 1)
                ):
                    result.down_sign = old["down_sign"]
                    bottom = float(old["top_z"]) + result.down_sign * 4.6
                    values = [
                        None if v is None else round((bottom - v) * result.down_sign, 3)
                        for v in (setup.up_z, setup.down_z, setup.ink.ink_z)
                    ]
                    defaults = (4.1, 0.2, 0.0)
                    values = [defaults[i] if v is None else v for i, v in enumerate(values)]
                    # Never silently replace an existing, unconvertible physical setting.
                    result.set_heights(*values)
        if result.down_sign not in (-1, 1):
            raise ValueError("保存的 Z 方向无效")
        if result.paint_mm is None:
            result.paint_mm = result.write_mm
        result.validate_values(result.lift_mm, result.write_mm, result.ink_mm)
        return result
