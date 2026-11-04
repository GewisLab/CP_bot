"""Uniform paper-space transforms; source scenes and ordered glyphs stay intact."""

from __future__ import annotations

import copy
import math

from calibration_v2.artwork import bbox
from writer3.planner import check_bounds

SCHEMA = "poetry-manual-layout/1"
PHASES = ("text", "painting")


def layout_state(value=None):
    result = {"schema": SCHEMA}
    if value is not None and (not isinstance(value, dict) or value.get("schema") != SCHEMA):
        raise ValueError("手动布局格式无效")
    for phase in PHASES:
        data = (value or {}).get(phase, {"offset_mm": [0.0, 0.0], "scale": 1.0})
        if not isinstance(data, dict):
            raise ValueError("手动布局变换无效")
        offset = data.get("offset_mm")
        scale = data.get("scale")
        if (
            not isinstance(offset, (list, tuple))
            or len(offset) != 2
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in offset)
            or type(scale) not in (int, float)
            or not math.isfinite(scale)
            or scale <= 0
        ):
            raise ValueError("手动布局位置须为有限数值，缩放须大于0")
        result[phase] = {"offset_mm": list(offset), "scale": scale}
    if value is not None and "text_flow" in value:
        from writer3.text_flow import settings

        result["text_flow"] = settings(value["text_flow"])
    if value is not None and "text_frame" in value:
        from writer3.frame_alignment import settings

        result["text_frame"] = settings(value["text_frame"])
    if value is not None and "glyph_edits" in value:
        from writer3.glyph_adjustment import settings

        result["glyph_edits"] = settings(value["glyph_edits"])
    return result


def group_bounds(work, phase):
    points = [p for s in work["strokes"] if s["phase"] == phase for p in s["points"]]
    if not points:
        raise ValueError("作品缺少文字或配画轨迹")
    return bbox(points)


def frame_bounds(work, phase):
    if phase == "painting" and "painting_frame_bounds" in work:
        return list(work["painting_frame_bounds"])
    if phase == "text" and work.get("glyphs") and all("cell_bounds" in g for g in work["glyphs"]):
        from writer3.lettering_size import cells_box

        return cells_box(work)
    if phase == "text" and work.get("text_frame_bounds") is not None:
        return list(work["text_frame_bounds"])
    return group_bounds(work, phase)


def prepare_layout(base, setup, state):
    from writer3.lettering_size import drawing_only

    if drawing_only(base):
        for key in ("text_flow", "text_frame", "glyph_edits"):
            state.pop(key, None)
        return base, None
    if "text_flow" in state:
        from writer3.text_flow import reflow

        base = reflow(base, setup, state["text_flow"])
    if "text_frame" in state:
        from writer3.frame_alignment import align

        base, state["text_frame"] = align(base, state["text_frame"], state.get("text_flow", {}))
    from writer3.lettering_size import cells_box

    reference = cells_box(base)
    if state.get("glyph_edits"):
        from writer3.glyph_adjustment import apply

        base = apply(base, state["glyph_edits"])
    return base, reference


def apply_layout(base, setup, value):
    """Apply once to a freshly composed baseline, never repeatedly to a draft."""
    if base.get("manual_layout"):
        raise ValueError("请从原始布局应用变换，不能重复缩放")
    state = layout_state(value)
    base, reference = prepare_layout(base, setup, state)
    result = copy.deepcopy(base)
    from writer3.lettering_size import cells_box, validate

    boxes = {
        p: frame_bounds(base, p) for p in PHASES if any(s["phase"] == p for s in base["strokes"])
    }
    boxes["text"] = reference
    for stroke in result["strokes"]:
        phase = stroke["phase"]
        box = boxes[phase]
        transform = state[phase]
        stroke["points"] = [
            [
                round(box[k] + transform["offset_mm"][k] + (p[k] - box[k]) * transform["scale"], 6)
                for k in (0, 1)
            ]
            for p in stroke["points"]
        ]
    if "painting_frame_bounds" in result:
        box = boxes["painting"]
        transform = state["painting"]
        result["painting_frame_bounds"] = [
            box[k % 2] + transform["offset_mm"][k % 2] + (box[k] - box[k % 2]) * transform["scale"]
            for k in range(4)
        ]
    box = boxes["text"]
    transform = state["text"]
    s = transform["scale"]
    dx, dy = transform["offset_mm"]
    for glyph in result["glyphs"]:
        b = glyph["cell_bounds"]
        glyph["cell_bounds"] = [
            box[0] + dx + (b[0] - box[0]) * s,
            box[1] + dy + (b[1] - box[1]) * s,
            box[0] + dx + (b[2] - box[0]) * s,
            box[1] + dy + (b[3] - box[1]) * s,
        ]
    if result["glyphs"]:
        result["text_frame_bounds"] = cells_box(result)
    check_bounds(
        [s["points"] for s in result["strokes"]], setup, [s["phase"] for s in result["strokes"]]
    )
    result["manual_layout"] = state
    validate(result, setup)
    return result


def drag_state(base, value, phase, mode, delta, setup):
    """Move/resize lettering freely; keep the painting inside the paper."""
    state = layout_state(value)
    if phase not in PHASES or mode not in ("move", "resize"):
        raise ValueError("布局拖拽类型无效")
    if len(delta) != 2 or any(not math.isfinite(v) for v in delta):
        raise ValueError("拖拽位置无效")
    from writer3.lettering_size import cells_box

    if phase == "text":
        base, reference = prepare_layout(base, setup, state)
        box = cells_box(base)
    else:
        box = frame_bounds(base, phase)
        reference = box
    data = state[phase]
    w, h = box[2] - box[0], box[3] - box[1]
    if max(w, h) <= 0:
        raise ValueError("布局框尺寸无效")
    x = reference[0] + data["offset_mm"][0] + (box[0] - reference[0]) * data["scale"]
    y = reference[1] + data["offset_mm"][1] + (box[1] - reference[1]) * data["scale"]
    if mode == "move":
        x += delta[0]
        y += delta[1]
        if phase != "text":
            x = min(max(0.0, x), max(0.0, setup.area_width - w * data["scale"]))
            y = min(max(0.0, y), max(0.0, setup.area_height - h * data["scale"]))
        data["offset_mm"] = [
            x - reference[0] - (box[0] - reference[0]) * data["scale"],
            y - reference[1] - (box[1] - reference[1]) * data["scale"],
        ]
    else:
        factor = data["scale"] + (w * delta[0] + h * delta[1]) / (w * w + h * h)
        if phase == "text":
            data["scale"] = max(factor, 1e-6)
        else:
            maximum = min(
                (setup.area_width - x) / w if w else float("inf"),
                (setup.area_height - y) / h if h else float("inf"),
            )
            minimum = min(1 / max(w, h), maximum)
            data["scale"] = min(max(minimum, factor), maximum)
        data["offset_mm"] = [
            x - reference[0] - (box[0] - reference[0]) * data["scale"],
            y - reference[1] - (box[1] - reference[1]) * data["scale"],
        ]
    return state
