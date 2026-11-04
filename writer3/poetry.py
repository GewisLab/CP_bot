"""Poem text and untrusted vector scenes become checked, editable paper paths.

No network, serial port, firmware values or executable AI code belongs here.
"""

from __future__ import annotations
from writer3.resources import ROOT as RESOURCE_ROOT

import copy
import hashlib
import json
import math
import re
from functools import lru_cache
from pathlib import Path

from calibration_v2.artwork import bbox, export_preview
from writer3.planner import check_bounds

SCHEMA = "poetry-artwork/1"
SCENE_SCHEMA = "poetry-scene/1"
INTEGRATED_SCENE_SCHEMA = "poetry-scene/2"
IMPORTED_SCENE_SCHEMA = "poetry-import-scene/1"
INTEGRATED_CANVAS = (1000.0, 1800.0)
MAX_CHARACTERS = 64
MAX_PATHS = 600
MAX_COMMANDS = 8000
DEFAULT_WIDTH = 280.0
DEFAULT_HEIGHT = 500.0


def poetry_setup(source=None, **values):
    from writer3.model import Setup

    setup = (
        copy.deepcopy(source)
        if source is not None
        else Setup(
            area_width=DEFAULT_WIDTH, area_height=DEFAULT_HEIGHT, inset=10, edge_clearance=10
        )
    )
    for key, value in values.items():
        setattr(setup, key, value)
    return setup


def poem_text(raw):
    if not isinstance(raw, str) or len(raw) > 512:
        raise ValueError("诗句须为文本，最多512个输入字符")
    # Only specified punctuation/whitespace is ignored, never arbitrary content.
    text = re.sub(r"[\s，。！？、；：,.!?;:「」『』“”‘’《》〈〉（）()—…·]", "", raw)
    if not text or len(text) > MAX_CHARACTERS:
        raise ValueError("请输入1–64个汉字；整首长诗需要较大的纸张")
    if any(not ("\u3400" <= c <= "\u9fff" or "\U00020000" <= c <= "\U000323af") for c in text):
        raise ValueError("正文仅支持汉字；数字、拉丁字母或其他符号不会自动删除")
    return text


@lru_cache(maxsize=2)
def glyph_library(path):
    glyphs = {}
    with Path(path).open(encoding="utf-8") as source:
        for line in source:
            row = json.loads(line)
            glyphs[row["character"]] = row["medians"]
    return glyphs


def check_glyphs(text, graphics):
    if str(graphics) == "builtin":
        graphics = RESOURCE_ROOT / "data/graphics.txt"
    if Path(graphics).suffix.lower() == ".gfont":
        from writer3.gfont_source import load, glyphs_for

        return glyphs_for(text, load(graphics))
    glyphs = glyph_library(str(Path(graphics).resolve()))
    missing = "".join(dict.fromkeys(c for c in text if c not in glyphs))
    if missing:
        raise ValueError("字库缺少：" + missing + "。请补入有来源的逐笔数据；不会替字或漏字。")
    return glyphs


def number(value):
    return type(value) in (float, int) and math.isfinite(value)


def validate_scene(scene, text):
    if not isinstance(scene, dict) or set(scene) - {"paper_mm"} != {
        "schema",
        "poem",
        "description",
        "paths",
    }:
        raise ValueError("AI构图字段须为 schema、poem、description、paths")
    imported = scene["schema"] == IMPORTED_SCENE_SCHEMA
    if (
        scene["schema"] not in (SCENE_SCHEMA, INTEGRATED_SCENE_SCHEMA, IMPORTED_SCENE_SCHEMA)
        or scene["poem"] != text
    ):
        raise ValueError("AI返回的诗句或构图版本不符，已拒绝")
    canvas_width, canvas_height = 1000, 1800 if scene["schema"] == INTEGRATED_SCENE_SCHEMA else 600
    if "paper_mm" in scene:
        paper = scene["paper_mm"]
        if (
            not imported
            or not isinstance(paper, list)
            or len(paper) != 2
            or any(not number(v) or v <= 0 for v in paper)
        ):
            raise ValueError("轨迹纸面宽高须为大于0的有限数字")
        canvas_width, canvas_height = paper
    if not isinstance(scene["description"], str) or not 1 <= len(scene["description"]) <= 1200:
        raise ValueError("构图说明无效")
    paths = scene["paths"]
    minimum = 1 if imported else 3
    if not isinstance(paths, list) or not minimum <= len(paths) <= MAX_PATHS:
        raise ValueError(f"配画须有{minimum}–{MAX_PATHS}条独立笔迹；图像过密请降低细节后重新转换")
    count = 0
    cloud = []
    for path in paths:
        if not isinstance(path, dict) or set(path) != {"label", "commands"}:
            raise ValueError("配画笔迹仅允许 label 和 commands")
        if not isinstance(path["label"], str) or not 1 <= len(path["label"]) <= 80:
            raise ValueError("配画笔迹名称无效")
        commands = path["commands"]
        path_limit = MAX_COMMANDS if imported else 200
        if not isinstance(commands, list) or not 2 <= len(commands) <= path_limit:
            raise ValueError(f"每笔须含起点和至少一个线段，最多{path_limit}个命令")
        count += len(commands)
        if count > MAX_COMMANDS:
            raise ValueError("配画过密，超过8000个命令")
        for i, command in enumerate(commands):
            if not isinstance(command, list) or not command or not isinstance(command[0], str):
                raise ValueError("配画命令必须是数组")
            op = command[0]
            if (i == 0 and op != "M") or (i > 0 and op not in ("L", "C")):
                raise ValueError("每条笔迹只允许首个M，以及后续L/C；不接收代码或G-code")
            if len(command) != (7 if op == "C" else 3):
                raise ValueError("配画命令坐标数量错误")
            for x, y in zip(command[1::2], command[2::2]):
                if (
                    not number(x)
                    or not number(y)
                    or (op != "C" or "paper_mm" not in scene)
                    and (not 0 <= x <= canvas_width or not 0 <= y <= canvas_height)
                ):
                    raise ValueError(f"配画坐标须在{canvas_width:g}×{canvas_height:g}画框内")
                cloud.append([x, y])
        if all(command[1:] == commands[0][1:] for command in commands[1:]):
            raise ValueError("配画含零长度笔迹")
    box = bbox(cloud)
    if not imported and (box[2] - box[0] < 250 or box[3] - box[1] < 100):
        raise ValueError("配画范围过小，不能构成完整画面")
    return scene


def flatten_path(commands, scale=1.0):
    """Bezier convex hull stays inside the checked paper area. <=0.35mm sampling."""
    out = [list(commands[0][1:])]
    for command in commands[1:]:
        if command[0] == "L":
            out.append(list(command[1:]))
        else:
            a = out[-1]
            b, c, d = command[1:3], command[3:5], command[5:7]
            length = sum(math.dist(p, q) for p, q in ((a, b), (b, c), (c, d))) * scale
            steps = max(4, math.ceil(length / 0.35))
            if steps > 4096 or len(out) + steps > 30000:
                raise ValueError("单笔曲线过密，请简化AI构图")
            for i in range(1, steps + 1):
                t = i / steps
                u = 1 - t
                out.append(
                    [
                        u**3 * a[k] + 3 * u * u * t * b[k] + 3 * u * t * t * c[k] + t**3 * d[k]
                        for k in (0, 1)
                    ]
                )
    # Drop duplicate endpoints without changing direction or joining strokes.
    return [p for i, p in enumerate(out) if i == 0 or math.dist(p, out[i - 1]) > 0.00001]


def layout_parameters(text, setup, glyphs):
    setup.validate_layout()
    pad = max(setup.inset, setup.edge_clearance, 5.0)
    left, right = pad, setup.area_width - pad
    top = setup.top_margin if setup.top_margin is not None else pad
    bottom = setup.area_height - pad
    size = setup.char_size
    if right <= left or bottom <= top:
        raise ValueError("纸面留白过大，无法放置配画")
    gap = max(10.0, size * 0.16)
    # Enlarge the column pitch for narrow glyphs rather than deforming strokes.
    boxes = [bbox([p for line in glyphs[c] for p in line]) for c in text]
    dimensions = []
    for box in boxes:
        w, h = box[2] - box[0], box[3] - box[1]
        factor = size / max(w, h, 1)
        dimensions.append((max(size, w * factor), max(size, h * factor), factor))
    # Prefer two traditional vertical columns, retaining the selected font size.
    preferred = math.ceil(len(text) / 2)
    candidates = sorted(range(1, len(text) + 1), key=lambda r: (abs(r - preferred), r))
    for rows in candidates:
        columns = math.ceil(len(text) / rows)
        column_widths = [
            max(d[0] for d in dimensions[i * rows : (i + 1) * rows]) for i in range(columns)
        ]
        column_heights = [
            sum(d[1] for d in dimensions[i * rows : (i + 1) * rows])
            + (len(dimensions[i * rows : (i + 1) * rows]) - 1) * gap
            for i in range(columns)
        ]
        tw = sum(column_widths) + (columns - 1) * gap
        th = max(column_heights)
        art_top = top + th + gap * 1.5
        if tw <= right - left and bottom - art_top >= 100 and right - left >= 120:
            return {
                "pad": pad,
                "left": left,
                "right": right,
                "top": top,
                "bottom": bottom,
                "rows": rows,
                "columns": columns,
                "gap": gap,
                "column_widths": column_widths,
                "text_left": right - tw,
                "art_top": art_top,
                "boxes": boxes,
                "dimensions": dimensions,
            }
    # An oversized text block remains editable and executable at its chosen size.
    rows = preferred
    columns = math.ceil(len(text) / rows)
    column_widths = [
        max(d[0] for d in dimensions[i * rows : (i + 1) * rows]) for i in range(columns)
    ]
    tw = sum(column_widths) + (columns - 1) * gap
    art_top = max(top, bottom - min(100.0, (bottom - top) * 0.4))
    return {
        "pad": pad,
        "left": left,
        "right": right,
        "top": top,
        "bottom": bottom,
        "rows": rows,
        "columns": columns,
        "gap": gap,
        "column_widths": column_widths,
        "text_left": right - tw,
        "art_top": art_top,
        "boxes": boxes,
        "dimensions": dimensions,
    }


def glyph_placements(text, layout):
    """One source of truth for actual lettering and the AI's reserved rectangles."""
    for i, char in enumerate(text):
        box = layout["boxes"][i]
        factor = layout["dimensions"][i][2]
        col, row = divmod(i, layout["rows"])
        cx = (
            layout["right"]
            - sum(layout["column_widths"][:col])
            - col * layout["gap"]
            - layout["column_widths"][col] / 2
        )
        cy = (
            layout["top"]
            + sum(d[1] for d in layout["dimensions"][col * layout["rows"] : i])
            + row * layout["gap"]
            + layout["dimensions"][i][1] / 2
        )
        width = (box[2] - box[0]) * factor
        height = (box[3] - box[1]) * factor
        yield i, char, box, factor, cx, cy, [
            cx - width / 2,
            cy - height / 2,
            cx + width / 2,
            cy + height / 2,
        ]


def integrated_frame(layout):
    scale = min(
        (layout["right"] - layout["left"]) / INTEGRATED_CANVAS[0],
        (layout["bottom"] - layout["top"]) / INTEGRATED_CANVAS[1],
    )
    return (
        (layout["left"] + layout["right"] - INTEGRATED_CANVAS[0] * scale) / 2,
        layout["top"],
        scale,
    )


def composition_context(text, setup, glyphs):
    """Only abstract design coordinates go to AI, never machine/calibration values."""
    layout = layout_parameters(text, setup, glyphs)
    x0, y0, scale = integrated_frame(layout)
    clearance = max(4.0, setup.char_size * 0.08)
    regions = []
    for i, char, _, _, _, _, box in glyph_placements(text, layout):

        def project(rect):
            return [
                round((value - (x0 if axis % 2 == 0 else y0)) / scale, 4)
                for axis, value in enumerate(rect)
            ]

        regions.append(
            {
                "index": i,
                "char": char,
                "bounds": project(box),
                "keepout": project(
                    [box[0] - clearance, box[1] - clearance, box[2] + clearance, box[3] + clearance]
                ),
            }
        )
    return {
        "schema": "poetry-layout/1",
        "scene_schema": INTEGRATED_SCENE_SCHEMA,
        "canvas": [1000, 1800],
        "poem": text,
        "lettering": {
            "style": "本地固定单线汉字，横竖撇捺清晰；字形等比缩放，笔顺保留",
            "reading_order": "竖排，上到下、右到左",
            "columns": [text[i : i + layout["rows"]] for i in range(0, len(text), layout["rows"])],
        },
        "text_regions": regions,
        "composition_goal": "题字为右上方视觉锚点；主景与字形成对角呼应，利用字旁和下方留白连成一幅竖幅书画。",
    }


def _segment_hits_rect(a, b, rect):
    """Slab clipping also detects a line crossing a box with both endpoints outside."""
    low, high = 0.0, 1.0
    for axis in (0, 1):
        delta = b[axis] - a[axis]
        if abs(delta) < 1e-12:
            if not rect[axis] <= a[axis] <= rect[axis + 2]:
                return False
        else:
            near = (rect[axis] - a[axis]) / delta
            far = (rect[axis + 2] - a[axis]) / delta
            low = max(low, min(near, far))
            high = min(high, max(near, far))
            if low > high:
                return False
    return True


def _curve_hits_rect(points, rect, depth=0):
    hull = bbox(points)
    if hull[2] < rect[0] or hull[0] > rect[2] or hull[3] < rect[1] or hull[1] > rect[3]:
        return False
    if depth >= 16 or max(hull[2] - hull[0], hull[3] - hull[1]) <= 0.1:
        return True
    if any(
        rect[0] <= p[0] <= rect[2] and rect[1] <= p[1] <= rect[3] for p in (points[0], points[3])
    ):
        return True
    a, b, c, d = points
    ab = [(x + y) / 2 for x, y in zip(a, b)]
    bc = [(x + y) / 2 for x, y in zip(b, c)]
    cd = [(x + y) / 2 for x, y in zip(c, d)]
    abc = [(x + y) / 2 for x, y in zip(ab, bc)]
    bcd = [(x + y) / 2 for x, y in zip(bc, cd)]
    middle = [(x + y) / 2 for x, y in zip(abc, bcd)]
    return _curve_hits_rect([a, ab, abc, middle], rect, depth + 1) or _curve_hits_rect(
        [middle, bcd, cd, d], rect, depth + 1
    )


def validate_composition(scene, context):
    validate_scene(scene, context["poem"])
    if scene["schema"] != context["scene_schema"]:
        raise ValueError("整幅融合构图必须返回 poetry-scene/2，使用1000×1800画框")
    for path in scene["paths"]:
        start = path["commands"][0][1:]
        for command in path["commands"][1:]:
            end = command[-2:]
            for region in context["text_regions"]:
                rect = region["keepout"]
                hits = (
                    _segment_hits_rect(start, end, rect)
                    if command[0] == "L"
                    else _curve_hits_rect([start, command[1:3], command[3:5], end], rect)
                )
                if hits:
                    raise ValueError(
                        f'配画笔迹“{path["label"]}”侵入第{region["index"]+1}字“{region["char"]}”的题字留白区；须移开整段线条'
                    )
            start = end
    return scene


def painting_placement(scene, setup, layout=None):
    """Return one uniform source-to-paper transform, independent of text for paper scenes."""
    from writer3.image_import import fit_frame

    if "paper_mm" in scene:
        width, height = scene["paper_mm"]
        scale = min(setup.area_width / width, setup.area_height / height)
        return (
            (setup.area_width - width * scale) / 2,
            (setup.area_height - height * scale) / 2,
            scale,
        )
    if layout is None:
        pad = max(5.0, setup.inset, setup.edge_clearance)
        top = setup.top_margin if setup.top_margin is not None else pad
        return fit_frame(scene, [pad, top, setup.area_width - pad, setup.area_height - pad])
    if scene["schema"] == IMPORTED_SCENE_SCHEMA:
        return fit_frame(
            scene, [layout["left"], layout["art_top"], layout["right"], layout["bottom"]]
        )
    if scene["schema"] == INTEGRATED_SCENE_SCHEMA:
        return integrated_frame(layout)
    scale = min(
        (layout["right"] - layout["left"]) / 1000, (layout["bottom"] - layout["art_top"]) / 600
    )
    return (
        (layout["left"] + layout["right"] - 1000 * scale) / 2,
        (layout["art_top"] + layout["bottom"] - 600 * scale) / 2,
        scale,
    )


def compose(raw, scene, setup, graphics, manual_layout=None):
    if scene.get("schema") == IMPORTED_SCENE_SCHEMA and not raw.strip():
        from writer3.image_import import compose_drawing

        return compose_drawing(scene, setup, manual_layout)
    text = poem_text(raw)
    validate_scene(scene, text)
    glyphs = check_glyphs(text, graphics)
    layout = layout_parameters(text, setup, glyphs)
    integrated = scene["schema"] == INTEGRATED_SCENE_SCHEMA
    context = composition_context(text, setup, glyphs) if integrated else None
    if integrated:
        validate_composition(scene, context)
    strokes, metadata = [], []
    for i, char, box, factor, cx, cy, _ in glyph_placements(text, layout):
        for order, median in enumerate(glyphs[char], 1):
            points = [
                [
                    round(cx + (p[0] - (box[0] + box[2]) / 2) * factor, 3),
                    round(cy - (p[1] - (box[1] + box[3]) / 2) * factor, 3),
                ]
                for p in median
            ]
            if len(points) < 2:
                raise ValueError(char + "源笔画数据不完整")
            strokes.append(
                {"phase": "text", "char": char, "char_index": i, "order": order, "points": points}
            )
        cw, ch = layout["dimensions"][i][:2]
        metadata.append(
            {
                "char": char,
                "strokes": len(glyphs[char]),
                "source_order_verified_against_GB": False,
                "cell_bounds": [cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2],
            }
        )
    x0, y0, scale = painting_placement(scene, setup, layout)
    for path in scene["paths"]:
        points = [
            [round(x0 + x * scale, 3), round(y0 + y * scale, 3)]
            for x, y in flatten_path(path["commands"], scale)
        ]
        if len(points) < 2:
            raise ValueError("配画存在退化笔迹")
        strokes.append({"phase": "painting", "label": path["label"], "points": points})
        if sum(len(s["points"]) for s in strokes) > 80000:
            raise ValueError("配画采样点过多，请简化构图")
    check_bounds([s["points"] for s in strokes], setup, [s["phase"] for s in strokes])
    signature = layout_signature(setup)
    is_gfont = Path(graphics).suffix.lower() == ".gfont"
    source_hash = None
    if is_gfont:
        from writer3.gfont_source import load

        source_hash = load(graphics).sha256
    work = {
        "schema": SCHEMA,
        "title": text,
        "input": raw,
        "paper_mm": [setup.area_width, setup.area_height],
        "glyph_source_sha256": source_hash,
        "glyph_source": (
            "builtin"
            if str(graphics) == "builtin"
            or Path(graphics).resolve() == RESOURCE_ROOT / "data/graphics.txt"
            else str(Path(graphics).resolve())
        ),
        "scene": copy.deepcopy(scene),
        "glyphs": metadata,
        "strokes": strokes,
        "layout_signature": signature,
        "composition": context if integrated else {"mode": "stacked_legacy"},
        "source": (
            str(Path(graphics).resolve())
            if is_gfont
            else "https://github.com/skishore/makemeahanzi"
        ),
        "license": (
            "Local user-selected gfont; not redistributed"
            if is_gfont
            else "Arphic Public License for glyphs; generated painting belongs to its applicable provider terms"
        ),
        "notice": "字库源顺序与方向保留；笔顺请逐字人工核验。默认恒高，字体提按由操作者选择并实测标定。",
    }
    if "paper_mm" in scene:
        work["painting_frame_bounds"] = [0.0, 0.0, setup.area_width, setup.area_height]
    if manual_layout is not None:
        from writer3.manual_layout import apply_layout

        work = apply_layout(work, setup, manual_layout)
    from writer3.lettering_size import cells_box, validate

    work["text_frame_bounds"] = cells_box(work)
    validate(work, setup)
    return work


def layout_signature(setup):
    return {
        k: getattr(setup, k)
        for k in ("char_size", "inset", "area_width", "area_height", "edge_clearance", "top_margin")
    }


def paths_for(work, setup, graphics, single=False, painting_only=False):
    if work.get("layout_signature") != layout_signature(setup) or "lettering_size" not in work:
        work = compose(
            work["input"],
            work["scene"],
            setup,
            work.get("glyph_source", graphics),
            work.get("manual_layout"),
        )
    selected = [
        s
        for s in work["strokes"]
        if (s["phase"] == "painting" if painting_only else not single or s.get("char_index") == 0)
    ]
    strokes = [s["points"] for s in selected]
    if painting_only:
        if not strokes:
            raise ValueError("当前作品没有可执行的画图轨迹")
        check_bounds(strokes, setup)
        return strokes
    if single and work.get("drawing_only"):
        raise ValueError("当前是纯画作，请选择“完整书画”执行或先添加正文")
    check_bounds(strokes, setup, [s["phase"] for s in selected])
    from writer3.lettering_size import validate

    validate(work, setup)
    return strokes


def save_bundle(work, folder, generation=None):
    from writer3.lettering_size import validate

    validate(work)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    generation = generation if generation is not None else copy.deepcopy(work.get("generation", {}))
    if work.get("manual_layout"):
        generation["manual_layout"] = copy.deepcopy(work["manual_layout"])
    else:
        generation.pop("manual_layout", None)
    assets = generation.pop("_assets_bytes", {})
    for kind, path in generation.get("assets", {}).items():
        if kind not in assets and Path(path).is_file():
            assets[kind] = Path(path).read_bytes()
    if assets:
        generation["assets"] = {}
        for kind, data in assets.items():
            from writer3.image_import import asset_filename

            target = folder / asset_filename(kind)
            target.write_bytes(data)
            generation["assets"][kind] = str(target.resolve())
            generation.setdefault("asset_sha256", {})[kind] = hashlib.sha256(data).hexdigest()
    work["generation"] = copy.deepcopy(generation)
    export_preview(work, folder)
    (folder / "AI构图.json").write_text(
        json.dumps(work["scene"], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    layout_file = folder / "手动布局.json"
    if work.get("manual_layout"):
        layout_file.write_text(
            json.dumps(work["manual_layout"], ensure_ascii=False, indent=2), encoding="utf-8"
        )
    elif layout_file.exists():
        layout_file.unlink()
    report = {
        "schema": "poetry-generation/1",
        "poem": work["title"],
        "characters": len(work["title"]),
        "composition_mode": (
            "integrated" if work["scene"]["schema"] == INTEGRATED_SCENE_SCHEMA else "stacked_legacy"
        ),
        "text_strokes": sum(s["phase"] == "text" for s in work["strokes"]),
        "painting_strokes": sum(s["phase"] == "painting" for s in work["strokes"]),
        "source_stroke_order_preserved": True,
        "GB_stroke_order_reviewed": False,
        "hardware_executed": False,
        "machine_gcode_exported": False,
        "generation": generation or {},
        "notice": work["notice"],
        "lettering_size": copy.deepcopy(work["lettering_size"]),
    }
    if work.get("manual_layout"):
        report["manual_layout"] = copy.deepcopy(work["manual_layout"])
    (folder / "生成报告.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def export_machine_bundle(
    work,
    setup,
    state,
    generation,
    graphics,
    folder,
    z_reference=None,
    stroke_profiles=None,
    brush_profile=None,
):
    from writer3.planner import build_program
    from dataclasses import asdict

    paths = paths_for(work, setup, graphics)
    if stroke_profiles is None:
        stroke_profiles = [{"phase": s["phase"]} for s in work["strokes"]]
    from writer3.lettering_size import validate

    size_report = validate(work, setup)
    program = build_program(
        setup, state, generation, paths, "write", z_reference, stroke_profiles, brush_profile
    )
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    # This JSON is also directly runnable by DirectLink, preserving checkpoints.
    (folder / "执行轨迹.json").write_text(
        json.dumps(program, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    code = "\n".join(program["lines"]) + "\n"
    (folder / "书画.gcode").write_text(code, encoding="ascii")
    (folder / "机器导出报告.json").write_text(
        json.dumps(
            {
                "schema": "poetry-machine-export/1",
                "poem": work["title"],
                "setup": {k: v for k, v in asdict(setup).items() if k != "confirmed"},
                "ink": program["ink"],
                "brush": program.get("brush", {}),
                "z_bottom": (
                    None
                    if z_reference is None or not hasattr(z_reference, "bottom_z")
                    else {
                        "bottom_z": z_reference.bottom_z,
                        "lift_mm": z_reference.lift_mm,
                        "write_mm": z_reference.write_mm,
                        "ink_mm": z_reference.ink_mm,
                        "down_sign": z_reference.down_sign,
                    }
                ),
                "reference": setup.reference(),
                "start": state,
                "ideal_execution_seconds": program["ideal_seconds"],
                "gcode_sha256": hashlib.sha256(code.encode("ascii")).hexdigest(),
                "hardware_executed": False,
                "lettering_size": size_report,
                "notice": "实写时间另计；独立G-code发送器不会执行工作台的逐段位置回读。",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return program
