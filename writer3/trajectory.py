"""Portable drawing trajectories shared by the editor and material server.

Legacy imagery uses 1000 x 600; paper compositions include their millimetre size.
Paths are independent and ordered. No machine
coordinates, pen heights, credentials or font data are stored in this format.
"""

from __future__ import annotations

import copy
import html
import json
import uuid
from pathlib import Path

from writer3.poetry import IMPORTED_SCENE_SCHEMA, validate_scene

TRAJECTORY_SCHEMA = "poetry-trajectory/1"
MAX_SOURCE_BYTES = 20_000_000
SOURCE_PATTERNS = "*.json *.svg *.gap *.png *.jpg *.jpeg *.jpe *.bmp *.webp *.gif *.tif *.tiff"


def empty_scene():
    return {
        "schema": IMPORTED_SCENE_SCHEMA,
        "poem": "",
        "description": "诗词意象轨迹组合",
        "paths": [],
    }


def portable_scene(scene):
    if not isinstance(scene, dict) or scene.get("schema") != IMPORTED_SCENE_SCHEMA:
        raise ValueError("请选择导入线描或 poetry-trajectory/1 轨迹文件")
    result = copy.deepcopy(scene)
    result["poem"] = ""
    validate_scene(result, "")
    return result


def document(scene):
    return {"schema": TRAJECTORY_SCHEMA, "scene": portable_scene(scene)}


def dumps(scene):
    return json.dumps(document(scene), ensure_ascii=False, indent=2).encode("utf-8")


def loads(data):
    try:
        value = json.loads(data)
    except (ValueError, UnicodeError, TypeError):
        raise ValueError("轨迹 JSON 格式错误") from None
    if isinstance(value, dict) and value.get("schema") == TRAJECTORY_SCHEMA:
        if set(value) != {"schema", "scene"}:
            raise ValueError("轨迹文件须只包含 schema 和 scene")
        value = value["scene"]
    return portable_scene(value)


def load_source(data, filename, **options):
    """Convert a single upload using the same offline converters as the app."""
    if not data or len(data) > MAX_SOURCE_BYTES:
        raise ValueError("素材文件不能为空或超过20MB")
    suffix = Path(filename).suffix.lower()
    if suffix == ".json":
        return loads(data)
    from writer3.image_import import (
        RASTER_EXTENSIONS,
        raster_scene,
        svg_scene,
        validate_raster_options,
    )

    settings = {
        "mode": "centerline",
        "threshold": 180,
        "smoothing": 0.6,
        "resolution": 1024,
        "remove_noise": False,
        "noise_area": 8,
    }
    settings.update(options)
    try:
        validate_raster_options(**settings)
    except TypeError:
        raise ValueError("不支持的图像转换参数") from None
    if suffix == ".svg":
        scene, _ = svg_scene(data, "")
    elif suffix == ".gap":
        from writer3.gap_import import gap_scene

        scene, _ = gap_scene(data, "")
    elif suffix in RASTER_EXTENSIONS:
        scene, _, _ = raster_scene(data, "", **settings)
    else:
        raise ValueError("支持轨迹 JSON、SVG、GAP 及常见图片格式")
    for path in scene["paths"]:
        path["label"] = (Path(filename).stem + "/" + path["label"])[:80]
    return portable_scene(scene)


def svg_bytes(scene):
    scene = portable_scene(scene)
    paths = []
    for path in scene["paths"]:
        commands = " ".join(
            command[0] + " " + " ".join(f"{v:g}" for v in command[1:])
            for command in path["commands"]
        )
        paths.append(f'<path d="{commands}"><title>{html.escape(path["label"])}</title></path>')
    width, height = scene.get("paper_mm", [1000, 600])
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:g} {height:g}" '
        f'width="{width:g}" height="{height:g}"><title>'
        + html.escape(scene["description"])
        + '</title><g fill="none" stroke="#23382e" stroke-width="1.5" '
        'stroke-linecap="round" stroke-linejoin="round">' + "".join(paths) + "</g></svg>"
    ).encode("utf-8")


def to_paper(scene, setup):
    """Place reusable imagery on the current paper without changing its aspect."""
    from writer3.poetry import painting_placement

    result = copy.deepcopy(scene)
    if result["paths"]:
        x, y, scale = painting_placement(result, setup)
        for path in result["paths"]:
            for command in path["commands"]:
                for i in range(1, len(command), 2):
                    command[i] = round(x + command[i] * scale, 6)
                    command[i + 1] = round(y + command[i + 1] * scale, 6)
    result["paper_mm"] = [setup.area_width, setup.area_height]
    result["poem"] = ""
    return result


def scene_from_work(work, setup):
    """Keep the displayed placement and original curves when opening the paper editor."""
    from writer3.poetry import (
        compose,
        check_glyphs,
        layout_parameters,
        poem_text,
        painting_placement,
    )
    from writer3.manual_layout import frame_bounds, layout_state

    scene = copy.deepcopy(work["scene"])
    graphics = work["glyph_source"]
    base = compose(work["input"], scene, setup, graphics)
    layout = (
        layout_parameters(poem_text(work["input"]), setup, check_glyphs(work["title"], graphics))
        if work.get("glyphs")
        else None
    )
    x, y, factor = painting_placement(scene, setup, layout)
    anchor = frame_bounds(base, "painting")
    transform = layout_state(work.get("manual_layout"))["painting"]
    for path in scene["paths"]:
        for command in path["commands"]:
            for i in range(1, len(command), 2):
                for axis, offset in ((0, x), (1, y)):
                    v = (
                        anchor[axis]
                        + transform["offset_mm"][axis]
                        + (offset + command[i + axis] * factor - anchor[axis]) * transform["scale"]
                    )
                    # Legacy composition rounded paths to 0.001 mm before transforming.
                    limit = (setup.area_width, setup.area_height)[axis]
                    if -0.001 <= v <= limit + 0.001:
                        v = min(limit, max(0.0, v))
                    command[i + axis] = round(v, 6)
    scene["schema"] = IMPORTED_SCENE_SCHEMA
    scene["poem"] = ""
    scene["paper_mm"] = [setup.area_width, setup.area_height]
    validate_scene(scene, "")
    return scene


def save(scene, filename):
    target = Path(filename)
    data = svg_bytes(scene) if target.suffix.lower() == ".svg" else dumps(scene)
    temporary = target.with_name(target.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_bytes(data)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
