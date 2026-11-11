"""Rebuild editable lettering while retaining the displayed painting placement."""

import copy

from writer3.poetry import (
    compose,
    poem_text,
    IMPORTED_SCENE_SCHEMA,
    INTEGRATED_SCENE_SCHEMA,
)
from writer3.manual_layout import layout_state, group_bounds, frame_bounds, prepare_layout
from writer3.lettering_size import cells_box


def replace_text(work, setup, graphics, raw):
    scene = copy.deepcopy(work["scene"])
    if scene["schema"] == INTEGRATED_SCENE_SCHEMA:
        for path in scene["paths"]:
            for command in path["commands"]:
                command[1:] = [v / 3 for v in command[1:]]
    scene["schema"] = IMPORTED_SCENE_SCHEMA
    scene["poem"] = poem_text(raw) if raw.strip() else ""
    base = compose(raw, scene, setup, graphics)
    state = layout_state(work.get("manual_layout"))
    # Character indices belong to the previous text and cannot be reused.
    state.pop("glyph_edits", None)
    if base.get("glyphs"):
        prepared, reference = prepare_layout(base, setup, state)
        box = cells_box(prepared)
        w, h = box[2] - box[0], box[3] - box[1]
        before = frame_bounds(work, "text") if work.get("glyphs") else box
        scale = min((before[2] - before[0]) / w, (before[3] - before[1]) / h)
        x = (before[0] + before[2] - w * scale) / 2
        y = (before[1] + before[3] - h * scale) / 2
        state["text"] = {
            "scale": scale,
            "offset_mm": [
                x - reference[0] - (box[0] - reference[0]) * scale,
                y - reference[1] - (box[1] - reference[1]) * scale,
            ],
        }
    old = group_bounds(work, "painting")
    new = group_bounds(base, "painting")
    w, h = new[2] - new[0], new[3] - new[1]
    # Refitting rounded paths can change either extent by a few micrometres.
    scale = min(
        (old[2] - old[0]) / w if w > 1e-9 else float("inf"),
        (old[3] - old[1]) / h if h > 1e-9 else float("inf"),
    )
    state["painting"] = {"scale": scale, "offset_mm": [old[0] - new[0], old[1] - new[1]]}
    if "paper_mm" in scene:
        state["painting"] = layout_state(work.get("manual_layout"))["painting"]
    result = compose(raw, scene, setup, graphics, state)
    result["generation"] = copy.deepcopy(work.get("generation", {}))
    result["generation"]["text_replacement"] = {"painting_regenerated": False}
    return result
