"""Offline vector and common raster image import with adjustable denoising."""

from __future__ import annotations

import copy
import hashlib
import io
import math
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from calibration_v2.artwork import bbox
from writer3.poetry import IMPORTED_SCENE_SCHEMA, SCHEMA, flatten_path, validate_scene

RASTER_EXTENSIONS = (".png", ".jpg", ".jpeg", ".jpe", ".bmp", ".webp", ".gif", ".tif", ".tiff")
RASTER_FORMATS = ("PNG", "JPEG", "BMP", "WEBP", "GIF", "TIFF")
IMAGE_PATTERNS = " ".join("*" + ext for ext in (*RASTER_EXTENSIONS, ".svg", ".gap"))


def asset_filename(kind):
    if kind.startswith("original_") and "." + kind[9:] in RASTER_EXTENSIONS:
        return "导入原图." + kind[9:]
    return {
        "source": "画稿.png",
        "traced": "轨迹回绘.png",
        "original_svg": "导入原图.svg",
        "original_png": "导入原图.png",
        "original_gap": "导入原图.gap",
        "binary": "转换黑白图.png",
        "binary_before": "去杂点前黑白图.png",
    }.get(kind, "轨迹回绘.png")


def png_bytes(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def scene_box(scene):
    return bbox(
        [c[i : i + 2] for p in scene["paths"] for c in p["commands"] for i in range(1, len(c), 2)]
    )


def fit_frame(scene, rect):
    b = scene_box(scene)
    w, h = b[2] - b[0], b[3] - b[1]
    scale = min(
        (rect[2] - rect[0]) / w if w > 1e-9 else float("inf"),
        (rect[3] - rect[1]) / h if h > 1e-9 else float("inf"),
    )
    if not math.isfinite(scale):
        raise ValueError("图中没有有效线段")
    return (
        (rect[0] + rect[2] - w * scale) / 2 - b[0] * scale,
        (rect[1] + rect[3] - h * scale) / 2 - b[1] * scale,
        scale,
    )


def compose_drawing(scene, setup, manual=None):
    from writer3.poetry import layout_signature, painting_placement
    from writer3.planner import check_bounds
    from writer3.lettering_size import validate

    validate_scene(scene, "")
    setup.validate_layout()
    pad = max(5.0, setup.inset, setup.edge_clearance)
    top = setup.top_margin if setup.top_margin is not None else pad
    if setup.area_width <= 2 * pad or setup.area_height <= top + pad:
        raise ValueError("纸面留白过大，无法放置图像")
    x, y, s = painting_placement(scene, setup)
    strokes = [
        {
            "phase": "painting",
            "label": p["label"],
            "points": [
                [round(x + a * s, 5), round(y + b * s, 5)]
                for a, b in flatten_path(p["commands"], s)
            ],
        }
        for p in scene["paths"]
    ]
    if sum(len(p["points"]) for p in strokes) > 80000:
        raise ValueError("图像采样点超过80000，请简化图像后导入")
    check_bounds([p["points"] for p in strokes], setup)
    work = {
        "schema": SCHEMA,
        "title": "",
        "input": "",
        "drawing_only": True,
        "paper_mm": [setup.area_width, setup.area_height],
        "glyph_source": "builtin",
        "glyph_source_sha256": None,
        "scene": copy.deepcopy(scene),
        "glyphs": [],
        "strokes": strokes,
        "layout_signature": layout_signature(setup),
        "composition": {"mode": "imported_drawing"},
        "source": "local_image",
        "license": "User supplied image; original rights apply",
        "notice": "本地导入的单色线描轨迹；无正文，字格要求不适用。请检查转换效果并先试画。",
    }
    if "paper_mm" in scene:
        work["painting_frame_bounds"] = [0.0, 0.0, setup.area_width, setup.area_height]
    if manual is not None:
        from writer3.manual_layout import apply_layout

        work = apply_layout(work, setup, manual)
    validate(work, setup)
    return work


def svg_scene(data, poem):
    from svgelements import (
        SVG,
        Shape,
        Path as SVGPath,
        Move,
        Line,
        Close,
        CubicBezier,
        QuadraticBezier,
    )

    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise ValueError("SVG 文件格式错误，无法解析") from None
    if root.tag.split("}")[-1] != "svg":
        raise ValueError("请选择 SVG 图像文件")
    # These visual features cannot be represented faithfully by bare pen paths.
    # Refuse rather than silently producing an incomplete machine drawing.
    for node in root.iter():
        tag = node.tag.split("}")[-1]
        if tag in (
            "text",
            "image",
            "foreignObject",
            "clipPath",
            "mask",
            "filter",
            "pattern",
            "marker",
        ):
            raise ValueError(f"SVG 含不支持的 {tag}；文字请先转路径，复杂效果请导出 PNG 后导入")
        if tag == "use":
            href = node.get("href", node.get("{http://www.w3.org/1999/xlink}href", ""))
            if not href.startswith("#"):
                raise ValueError("SVG 外部引用无法转换，请先嵌入为路径")
        if any(
            node.get(key) not in (None, "none")
            for key in ("clip-path", "mask", "filter", "marker-start", "marker-mid", "marker-end")
        ):
            raise ValueError("SVG 含裁剪、滤镜或箭头效果，请先展开为路径或导出 PNG")
        style = node.get("style", "")
        if any(
            key + ":" in style.replace(" ", "")
            for key in ("clip-path", "mask", "filter", "marker-start", "marker-mid", "marker-end")
        ):
            raise ValueError("SVG 含裁剪、滤镜或箭头效果，请先展开为路径或导出 PNG")
    try:
        svg = SVG.parse(io.BytesIO(data), on_error="raise")
    except (ValueError, TypeError, IndexError, ZeroDivisionError) as exc:
        raise ValueError("SVG 路径无法解析：" + str(exc)) from None
    paths = []
    filled = 0
    hidden = 0

    def visible(color):
        return (
            color is not None
            and color.value is not None
            and color.alpha > 0
            and min(color.red, color.green, color.blue) < 250
        )

    for element in svg.elements():
        if not isinstance(element, Shape):
            continue
        if (
            element.values.get("visibility") in ("hidden", "collapse")
            or float(element.values.get("opacity", 1)) <= 0
        ):
            hidden += 1
            continue
        stroke = visible(element.stroke) and element.stroke_width > 0
        fill = visible(element.fill) or str(element.values.get("fill", "")).startswith("url(")
        if not stroke and not fill:
            hidden += 1
            continue
        if fill:
            filled += 1
        path = SVGPath(element)
        path.reify()
        path.approximate_arcs_with_cubics(error=0.1)
        for sub in path.as_subpaths():
            commands = []
            for segment in sub:
                if isinstance(segment, Move):
                    commands.append(["M", segment.end.x, segment.end.y])
                elif isinstance(segment, (Line, Close)):
                    if not commands:
                        commands.append(["M", segment.start.x, segment.start.y])
                    if segment.end != segment.start:
                        commands.append(["L", segment.end.x, segment.end.y])
                elif isinstance(segment, CubicBezier):
                    commands.append(
                        [
                            "C",
                            segment.control1.x,
                            segment.control1.y,
                            segment.control2.x,
                            segment.control2.y,
                            segment.end.x,
                            segment.end.y,
                        ]
                    )
                elif isinstance(segment, QuadraticBezier):
                    a, b, c = segment.start, segment.control, segment.end
                    commands.append(
                        [
                            "C",
                            a.x + 2 * (b.x - a.x) / 3,
                            a.y + 2 * (b.y - a.y) / 3,
                            c.x + 2 * (b.x - c.x) / 3,
                            c.y + 2 * (b.y - c.y) / 3,
                            c.x,
                            c.y,
                        ]
                    )
                else:
                    raise ValueError("SVG 存在无法转换的路径命令")
            if len(commands) < 2:
                continue
            if (
                fill
                and commands[-1][-2:] != commands[0][-2:]
                and (len(commands) > 2 or any(c[0] == "C" for c in commands))
            ):
                commands.append(["L", *commands[0][-2:]])
            # Long paths split at existing endpoints; never bridge subpaths.
            for i in range(1, len(commands), 199):
                part = [
                    commands[0] if i == 1 else ["M", *commands[i - 1][-2:]],
                    *commands[i : i + 199],
                ]
                if any(c[-2:] != part[0][-2:] or c[0] == "C" for c in part[1:]):
                    paths.append({"label": f"SVG路径/{len(paths)+1}", "commands": part})
            if len(paths) > 600 or sum(len(p["commands"]) for p in paths) > 8000:
                raise ValueError("SVG 路径过密（最多600笔、8000命令），请先简化路径")
    if not paths:
        raise ValueError("SVG 没有可转换的可见路径（白色及隐藏对象不参与）")
    scene = {
        "schema": IMPORTED_SCENE_SCHEMA,
        "poem": poem,
        "description": "本地 SVG 转单色路径：保留描边中心路径；填色图形沿边界描线，不填充。",
        "paths": paths,
    }
    x, y, s = fit_frame(scene, [25, 25, 975, 575])
    for p in paths:
        for c in p["commands"]:
            for i in range(1, len(c), 2):
                c[i] = round(x + c[i] * s, 6)
                c[i + 1] = round(y + c[i + 1] * s, 6)
    return scene, {
        "algorithm": "svgelements/1.9.6",
        "filled_shapes_outlined": filled,
        "hidden_or_white_shapes_skipped": hidden,
        "arc_conversion": "cubic_bezier",
        "path_order_preserved": True,
        "joined_gaps": 0,
    }


def decode_raster(data):
    try:
        with Image.open(io.BytesIO(data)) as source:
            decoded_format = source.format
            if decoded_format not in RASTER_FORMATS:
                raise ValueError("请选择 PNG、JPG、BMP、WebP、GIF 或 TIFF 图像")
            if source.width * source.height > 16_000_000:
                raise ValueError("图片超过1600万像素，请先缩小图片")
            frame_count = getattr(source, "n_frames", 1)
            source.seek(0)
            rgba = ImageOps.exif_transpose(source).convert("RGBA")
            image = Image.new("RGBA", rgba.size, "white")
            image.alpha_composite(rgba)
            image = image.convert("RGB")
    except (OSError, Image.DecompressionBombError):
        raise ValueError("图像损坏或无法解码") from None
    return image, {"decoded_format": decoded_format, "frame_count": frame_count}, png_bytes(image)


def validate_raster_options(mode, threshold, smoothing, resolution, remove_noise, noise_area):
    if mode not in ("centerline", "edges"):
        raise ValueError("请选择中心线或轮廓转换方式")
    if type(threshold) != int or not 1 <= threshold <= 255:
        raise ValueError("阈值须为1–255整数")
    if not math.isfinite(smoothing) or not 0 <= smoothing <= 4:
        raise ValueError("平滑程度须为0–4像素")
    if resolution not in (512, 1024, 1536, 2048):
        raise ValueError("转换精度须为512、1024、1536或2048")
    if type(remove_noise) != bool:
        raise ValueError("去杂点开关须为开启或关闭")
    if type(noise_area) != int or not 1 <= noise_area <= 1_000_000:
        raise ValueError("杂点面积阈值须为1–1000000的整数（转换后像素）")


def raster_scene(
    data,
    poem,
    mode,
    threshold,
    smoothing,
    resolution,
    remove_noise=False,
    noise_area=8,
    decoded=None,
):
    import numpy as np
    from scipy import ndimage as ndi
    from writer3.poetry_trace import trace_image

    validate_raster_options(mode, threshold, smoothing, resolution, remove_noise, noise_area)
    original, info, original_png = decoded if decoded is not None else decode_raster(data)
    image = original.copy()
    image.thumbnail((resolution, resolution), Image.Resampling.LANCZOS)
    gray = np.asarray(image.convert("L"), dtype=float)
    if smoothing:
        gray = ndi.gaussian_filter(gray, smoothing)
    if mode == "edges":
        # Hysteresis retains connected weaker edges; no gap stitching.
        gx = ndi.sobel(gray, axis=1)
        gy = ndi.sobel(gray, axis=0)
        strength = np.hypot(gx, gy)
        high = (256 - threshold) * 2
        ink = ndi.binary_propagation(strength >= high, mask=strength >= high * 0.45)
        ink[[0, -1], :] = False
        ink[:, [0, -1]] = False
    else:
        ink = gray < threshold
    if not ink.any():
        raise ValueError("没有提取到线条，请提高阈值或改用另一种转换方式")
    before = (
        png_bytes(Image.fromarray(np.where(ink, 0, 255).astype("uint8"))) if remove_noise else None
    )
    denoise = {
        "enabled": remove_noise,
        "area_threshold_pixels": noise_area,
        "connectivity": 8,
        "components_removed": 0,
        "pixels_removed": 0,
    }
    if remove_noise:
        labels, count = ndi.label(ink, np.ones((3, 3), dtype=bool))
        sizes = np.bincount(labels.ravel())
        small = sizes <= noise_area
        small[0] = False
        remove = small[labels]
        denoise.update(
            components_before=count,
            components_removed=int(small.sum()),
            pixels_removed=int(remove.sum()),
            components_after=count - int(small.sum()),
        )
        ink = ink & ~remove
        if not ink.any():
            raise ValueError("去杂点后没有剩余线条，请降低杂点面积阈值或关闭去除杂点")
    if ink.mean() > 0.8:
        raise ValueError("大部分图片为实心黑块，请选择“照片/彩图提取轮廓”或降低阈值")
    binary = Image.fromarray(np.where(ink, 0, 255).astype("uint8"))
    scene, trace, line = trace_image(
        png_bytes(binary),
        poem,
        paper_scale=1.0,
        threshold=128,
        placement_rects=[[25, 25, 975, 575]],
    )
    scene["schema"] = IMPORTED_SCENE_SCHEMA
    scene["description"] = "本地图像转单色线描：" + (
        "提取明暗边缘后转单线轨迹。" if mode == "edges" else "黑色笔迹骨架化为单线中心轨迹。"
    )
    trace.update(
        import_mode=mode,
        input_threshold=threshold,
        smoothing_pixels=smoothing,
        resolution=resolution,
        original_size=list(original.size),
        alpha_background="white",
        **info,
        imported_frame=0,
        denoise=denoise,
        deleted_components=denoise["components_removed"],
    )
    assets = {"source": original_png, "binary": png_bytes(binary), "traced": line}
    if before is not None:
        assets["binary_before"] = before
    return scene, trace, assets


def convert_file(
    path,
    raw,
    setup,
    graphics,
    mode="centerline",
    threshold=180,
    smoothing=0.6,
    resolution=1024,
    cancel=None,
    remove_noise=False,
    noise_area=8,
    edited_scene=None,
):
    from writer3.poetry import compose, poem_text
    from writer3.poetry_quality import inspect_scene
    from writer3.poetry_machine import check_machine_quality

    began = time.monotonic()
    path = Path(path)
    validate_raster_options(mode, threshold, smoothing, resolution, remove_noise, noise_area)
    if path.suffix.lower() not in (*RASTER_EXTENSIONS, ".svg", ".gap"):
        raise ValueError("支持 PNG、JPG、BMP、WebP、GIF、TIFF、SVG 和奎享 GAP 图像")
    if path.stat().st_size > 20_000_000:
        raise ValueError("图像文件超过20MB，请先缩小或简化")
    data = path.read_bytes()
    text = poem_text(raw) if raw.strip() else ""

    def check_cancel():
        if cancel is not None and cancel.is_set():
            raise ValueError("已取消图像转换")

    check_cancel()
    assets = {"original_" + path.suffix.lower()[1:]: data}
    if path.suffix.lower() == ".svg":
        scene, conversion = svg_scene(data, text)
    elif path.suffix.lower() == ".gap":
        from writer3.gap_import import gap_scene

        scene, conversion = gap_scene(data, text)
    else:
        scene, conversion, raster_assets = raster_scene(
            data, text, mode, threshold, smoothing, resolution, remove_noise, noise_area
        )
        assets.update(raster_assets)
    if edited_scene is not None:
        scene = copy.deepcopy(edited_scene)
        scene["poem"] = text
        scene["description"] = "用户在实时预览中手动编辑的线条；原图与识别参数保留。"
        conversion.update(
            manual_line_edits=True,
            trace_metrics_exclude_manual_edits=True,
            paths=len(scene["paths"]),
            commands=sum(len(p["commands"]) for p in scene["paths"]),
        )
    check_cancel()
    validate_scene(scene, text)
    work = compose(text, scene, setup, graphics)
    b = scene_box(scene)
    paper = bbox([p for s in work["strokes"] if s["phase"] == "painting" for p in s["points"]])
    scale = max(
        (paper[2] - paper[0]) / max(1e-9, b[2] - b[0]),
        (paper[3] - paper[1]) / max(1e-9, b[3] - b[1]),
    )
    quality = check_machine_quality(inspect_scene(scene), scene, {"paper_scale": scale}, 1.2)
    notes = ["转换在本机完成；预览、采用后才进入当前作品。"]
    if edited_scene is not None:
        notes.append("候选使用手动编辑后的线条；原图与识别参数保留。")
    if conversion.get("filled_shapes_outlined"):
        notes.append("SVG 的填色图形已转边界轮廓，不作填充，也不将填色区域推断为中心笔画。")
    if mode == "edges" and path.suffix.lower() in RASTER_EXTENSIONS:
        notes.append(
            "照片轮廓由明暗边缘提取，复杂背景可能产生碎线，可调整识别阈值、平滑或杂点面积阈值。"
        )
    if conversion.get("frame_count", 1) > 1:
        notes.append("动态或多页图片仅导入第一帧 / 第一页。")
    if conversion.get("denoise", {}).get("enabled"):
        denoise = conversion["denoise"]
        notes.append(
            f'已去除 {denoise["components_removed"]} 个杂点（共 {denoise["pixels_removed"]} 像素）；可在检查详情中对照去杂点前后黑白图。'
        )
    for note in notes:
        quality["issues"].append(
            {
                "code": "import_note",
                "severity": "info",
                "message": note,
                "bounds": None,
                "paths": [],
            }
        )
    preview = Image.new("L", (1000, 600), "white")
    draw = ImageDraw.Draw(preview)
    for p in scene["paths"]:
        draw.line([tuple(pt) for pt in flatten_path(p["commands"], 0.1)], fill=0, width=1)
    assets["traced"] = png_bytes(preview)
    if "source" not in assets:
        assets["source"] = assets["traced"]
    report = {
        "mode": "local_image_import",
        "generation_mode": "local_image_import",
        "online_ai_verified": False,
        "manual_line_edits": edited_scene is not None,
        "source_name": path.name,
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "source_format": path.suffix.lower()[1:],
        "conversion": conversion,
        "quality": quality,
        "glyph_source": str(graphics),
        "_assets_bytes": assets,
        "generation_seconds": round(time.monotonic() - began, 3),
        "network_used": False,
        "hardware_executed": False,
        "import_options": {
            "mode": mode,
            "threshold": threshold,
            "smoothing": smoothing,
            "resolution": resolution,
            "remove_noise": remove_noise,
            "noise_area": noise_area,
        },
    }
    return scene, report
