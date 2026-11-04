from __future__ import annotations

import math
from dataclasses import asdict
from calibration_v2.artwork import bbox
from calibration_v2.writer_protocol import checked_program


def strokes_for(work, kind, setup):
    setup.validate_layout()
    if kind == "test":
        result = [
            [[10, 10], [30, 10]],
            [[10, 20], [30, 20]],
            [[40, 10], [40, 30]],
            [[50, 10], [70, 10], [70, 30], [50, 30], [50, 10]],
        ]
        check_bounds(result, setup)
        return result
    strokes = [s for s in work["strokes"] if kind != "single" or s.get("char_index") == 0]
    if kind not in ("single", "full"):
        raise ValueError("任务类型无效")
    if kind == "single":
        box = bbox([p for s in strokes for p in s["points"]])
        scale = setup.char_size / max(box[2] - box[0], box[3] - box[1])
        result = [
            [
                [
                    round((p[0] - box[0]) * scale + setup.inset, 3),
                    round((p[1] - box[1]) * scale + setup.inset, 3),
                ]
                for p in s["points"]
            ]
            for s in strokes
        ]
        check_bounds(result, setup)
        return result
    # Keep the ordered glyphs undistorted; fit the painting separately below.
    # Shrink the old composition's outer rectangle by the requested clearance,
    # and intersect it with the actual writable rectangle and paper margin.
    all_box = bbox([p for s in strokes for p in s["points"]])
    text = [s for s in strokes if s["phase"] == "text"]
    painting = [s for s in strokes if s["phase"] != "text"]
    tb = bbox([p for s in text for p in s["points"]])
    pb = bbox([p for s in painting for p in s["points"]])
    guard = setup.edge_clearance
    pad = max(1.0, setup.inset)
    left = max(pad, all_box[0] + guard)
    top = max(pad, all_box[1] + guard)
    right = min(setup.area_width - pad, all_box[2] - guard)
    bottom = min(setup.area_height - pad, all_box[3] - guard)
    factor = setup.char_size / 70
    tw = (tb[2] - tb[0]) * factor
    th = (tb[3] - tb[1]) * factor
    text_right = min(right, tb[2] - guard)
    text_left = text_right - tw
    gap = max(8, setup.char_size * 0.12)
    art_height = bottom - top - th - gap
    if text_left < left or art_height <= 0 or right <= left:
        raise ValueError("当前可写区放不下完整书画：请增大可写宽高，或减小字号/留白；不会裁剪笔画")
    art_scale = min(factor, (right - left) / (pb[2] - pb[0]), art_height / (pb[3] - pb[1]))
    art_left = (left + right - (pb[2] - pb[0]) * art_scale) / 2
    art_top = bottom - (pb[3] - pb[1]) * art_scale
    result = []
    for s in strokes:
        if s["phase"] == "text":
            result.append(
                [
                    [
                        round(text_left + (p[0] - tb[0]) * factor, 3),
                        round(top + (p[1] - tb[1]) * factor, 3),
                    ]
                    for p in s["points"]
                ]
            )
        else:
            result.append(
                [
                    [
                        round(art_left + (p[0] - pb[0]) * art_scale, 3),
                        round(art_top + (p[1] - pb[1]) * art_scale, 3),
                    ]
                    for p in s["points"]
                ]
            )
    if setup.top_margin is not None:
        # Translate the completed composition so changing the top margin does
        # not refit the painting or alter glyph sizes, X positions or spacing.
        shift = round(setup.top_margin - min(p[1] for line in result for p in line), 3)
        result = [[[p[0], round(p[1] + shift, 3)] for p in line] for line in result]
    check_bounds(result, setup)
    return result


def check_bounds(strokes, setup, phases=None):
    """Keep finite paths; lettering may extend beyond the displayed paper."""
    if not strokes or any(
        len(s) < 2 or any(len(p) != 2 or not all(math.isfinite(v) for v in p) for p in s)
        for s in strokes
    ):
        raise ValueError("轨迹须包含至少两个点，坐标须为有限数字")
    if phases is None:
        phases = [None] * len(strokes)
    if len(phases) != len(strokes):
        raise ValueError("笔画类型与轨迹数量不一致")
    if any(
        phase not in ("text", "connector")
        and any(not 0 <= p[0] <= setup.area_width or not 0 <= p[1] <= setup.area_height for p in s)
        for s, phase in zip(strokes, phases)
    ):
        raise ValueError(
            f"轨迹超出可写区 {setup.area_width:g} × {setup.area_height:g} mm，已拦截任务"
        )


def build_program(
    setup,
    state,
    generation,
    strokes,
    action="write",
    z_reference=None,
    stroke_profiles=None,
    brush_profile=None,
):
    writing = action == "write"
    if z_reference is not None:
        z_reference.check_heights(setup.up_z, setup.down_z, state, generation)
    setup.validate(
        state,
        generation,
        needs_origin=action not in ("up", "down"),
        needs_down=writing or action == "down",
    )
    if action not in ("write", "dry", "locate", "bounds", "up", "down", "ink", "ink_dry"):
        raise ValueError("动作无效")
    if state.get("xyz") is None:
        raise ValueError("当前位置未知")
    import copy

    strokes = copy.deepcopy(strokes)
    profiles = (
        copy.deepcopy(stroke_profiles) if stroke_profiles is not None else [{} for _ in strokes]
    )
    if len(profiles) != len(strokes):
        raise ValueError("笔画提按数据与轨迹数量不一致")
    contact_z = [
        (
            setup.paint_z
            if p.get("phase") == "painting" and setup.paint_z is not None
            else setup.down_z
        )
        for p in profiles
    ]
    if writing:
        for height in set(contact_z):
            if z_reference is not None:
                z_reference.check_heights(setup.up_z, height, state, generation)
            elif (
                height is None
                or not math.isfinite(height)
                or not 0.05 <= abs(setup.up_z - height) <= 100
            ):
                raise ValueError("画画落笔高度无效，请应用笔高")
    pressure_heights = [None for _ in strokes]
    pressure_used = False
    for i, (path, profile) in enumerate(zip(strokes, profiles)):
        heights = profile.get("heights_mm")
        if heights is not None:
            if (
                not isinstance(heights, list)
                or len(heights) != len(path)
                or any(
                    type(h) not in (int, float) or not math.isfinite(h) or not 0 <= h <= 4.55
                    for h in heights
                )
            ):
                raise ValueError("笔锋高度与轨迹不匹配")
            if writing:
                if brush_profile is None or z_reference is None:
                    raise ValueError("请先设置低、中、高三档笔锋高度并连接设备")
                brush_profile.require(setup, z_reference, state, generation)
                if any(
                    not brush_profile.low_height <= h <= brush_profile.high_height for h in heights
                ):
                    raise ValueError("轨迹笔锋高度超出已设置的三档范围")
                for j, (a, b, ha, hb) in enumerate(zip(path, path[1:], heights, heights[1:])):
                    # Entry/exit taper gets a 3× slope allowance, not a free
                    # pass: a genuinely abrupt pressure jump is still rejected.
                    endpoint = j == 0 or j == len(path) - 2
                    limit = brush_profile.max_slope * (3.0 if endpoint else 1.0)
                    if abs(hb - ha) > limit * math.dist(a, b) + 1e-8:
                        raise ValueError(f"第{i+1}笔提按变化过急，请重新设计笔锋")
                pressure_heights[i] = heights
                pressure_used = True
        if profile.get("phase") == "calibration" and writing:
            height = profile.get("height_mm")
            if z_reference is None or type(height) not in (int, float) or not math.isfinite(height):
                raise ValueError("试笔高度无效")
            z_reference.validate_values(z_reference.lift_mm, height, z_reference.ink_mm)
            pressure_heights[i] = [height] * len(path)
        if profile.get("continuation"):
            if (
                not i
                or profiles[i - 1].get("phase") not in ("text", "connector")
                or profile.get("phase") not in ("text", "connector")
                or profile.get("char_index") is None
                or profile.get("char_index") != profiles[i - 1].get("char_index")
                or math.dist(strokes[i - 1][-1], path[0]) > 0.002
            ):
                raise ValueError("自然衔接必须属于同一字的相邻笔画并精确相接")
            if (
                writing
                and pressure_heights[i]
                and pressure_heights[i - 1]
                and abs(pressure_heights[i][0] - pressure_heights[i - 1][-1]) > 0.002
            ):
                raise ValueError("自然衔接处提按不连续")
    uses_ink = action in ("ink", "ink_dry") or (writing and setup.ink.enabled)
    if uses_ink:
        setup.validate_ink(state, generation, z_reference)
    lines = ["G21", "G94", "G90"]
    checkpoints = []
    position = list(state["xyz"])
    seconds = []
    ink_events = []
    limits = state["settings"]
    current_stroke = None
    current_phase = "lift"

    def move(target, feed, axes):
        nonlocal position
        target = [round(v, 3) for v in target]
        distance = math.dist(position, target)
        if distance < 0.0001:
            return
        for i, d in enumerate(b - a for a, b in zip(position, target)):
            if d:
                feed = min(feed, limits[str(110 + i)] * distance / abs(d))
        lines.append(
            "G1 " + " ".join(f'{a}{target["XYZ".index(a)]:.3f}' for a in axes) + f" F{feed:.3f}"
        )
        seconds.append(60 * distance / feed)
        position = list(target)

    def sync(label, settle=0):
        lines.append("G4P0")
        checkpoints.append(
            {
                "line": len(lines) - 1,
                "xyz": list(position),
                "label": label,
                "settle": settle,
                "stroke": current_stroke,
                "phase": current_phase,
            }
        )

    def z(value, label):
        move([*position[:2], value], setup.z_feed, "Z")
        sync(label, 0.08)

    def xy(point, label=None, feed=None):
        target = [
            round(setup.origin[0] + setup.x_sign * point[0], 3),
            round(setup.origin[1] + setup.y_sign * point[1], 3),
            position[2],
        ]
        move(target, feed or setup.travel_feed, "XY")
        if label:
            sync(label)

    def ink_move(x, label, feed=None):
        move([x, position[1], position[2]], feed or setup.travel_feed, "X")
        sync(label)

    def dip(before_stroke=None, dry=False):
        nonlocal current_stroke, current_phase
        prior = (current_stroke, current_phase)
        current_stroke = None
        current_phase = "ink"
        departure = list(position)
        ink = setup.ink
        first = len(lines)
        z(setup.up_z, "蘸墨：已抬笔，允许进入墨盒")
        ink_move(ink.ink_x, "蘸墨：已定位蓄墨点")
        if not dry:
            z(ink.ink_z, "蘸墨：已下降至取墨高度")
            # Native dwell belongs to both the streamed and exported program.
            if ink.dwell_seconds:
                lines.append(f"G4P{ink.dwell_seconds:.3f}")
                seconds.append(round(ink.dwell_seconds, 3))
            sync("蘸墨：蓄墨停留完成")
            z(setup.up_z, "蘸墨：离开蓄墨区前抬笔")
        ink_move(ink.scrape_start_x, "刮墨：已定位沟槽起点")
        if not dry:
            z(
                z_reference.coordinate_from_bottom(ink.scrape_height_mm),
                "刮墨：已下降至独立刮墨高度",
            )
        for cycle in range(1, ink.scrape_round_trips + 1):
            ink_move(ink.scrape_end_x, f"刮墨：第{cycle}轮去程完成", ink.scrape_feed)
            ink_move(ink.scrape_start_x, f"刮墨：第{cycle}轮回程完成", ink.scrape_feed)
        z(setup.up_z, f"刮墨：{ink.scrape_round_trips}次往返完成，已在起点抬笔")
        ink_events.append(
            {
                "before_stroke": before_stroke,
                "dry": dry,
                "y": departure[1],
                "start_line": first,
                "end_line": len(lines) - 1,
                "return_xyz": list(position),
                "scrape_round_trips": ink.scrape_round_trips,
                "edge_round_trips": 0,
                "scrape_z": (
                    None if dry else z_reference.coordinate_from_bottom(ink.scrape_height_mm)
                ),
                "edge_z": None,
            }
        )
        current_stroke, current_phase = prior

    if action in ("up", "down"):
        z(
            setup.up_z if action == "up" else setup.down_z,
            "抬笔到位" if action == "up" else "落笔到位",
        )
    elif action in ("ink", "ink_dry"):
        dip(dry=action == "ink_dry")
    else:
        if not strokes:
            raise ValueError("没有书写路径")
        check_bounds(strokes, setup, [p.get("phase") for p in profiles])
        z(setup.up_z, "已抬笔，允许横移")
        if action == "bounds":
            a, b, c, d = bbox([p for s in strokes for p in s])
            strokes = [[[a, b], [c, b], [c, d], [a, d], [a, b]]]
        written_since_dip = 0.0
        for i, stroke in enumerate(strokes):
            continued = profiles[i].get("continuation", False)
            next_continued = i + 1 < len(profiles) and profiles[i + 1].get("continuation", False)
            if (
                uses_ink
                and not continued
                and (i == 0 or written_since_dip + 1e-9 >= setup.ink.redip_mm)
            ):
                dip(before_stroke=i + 1)
                written_since_dip = 0.0
            current_stroke = i + 1
            current_phase = "travel"
            if not continued or not writing:
                xy(stroke[0], f"第{i+1}笔起点已定位")
            if action == "locate":
                break
            current_phase = "lower"
            heights = pressure_heights[i]
            if writing and not continued:
                z(
                    z_reference.coordinate(heights[0]) if heights else contact_z[i],
                    f"第{i+1}笔已落笔",
                )
            current_phase = "draw" if writing else "dry"
            for j, point in enumerate(stroke[1:], 1):
                xy(point, feed=setup.write_feed if writing else setup.travel_feed)
                if writing and heights:
                    height = z_reference.coordinate(heights[j])
                    if abs(height - position[2]) >= 0.0001:
                        # Use the same standalone Z motion as normal pen lifts.
                        # Do not release the next XY segment until Z is read back.
                        current_phase = "pressure"
                        z(height, f"第{i+1}笔第{j}段笔锋高度已到位")
                        current_phase = "draw"
            if not next_continued or not writing:
                sync(f"第{i+1}笔完成")
            current_phase = "lift"
            if writing and not next_continued:
                z(setup.up_z, f"第{i+1}笔已离纸")
            if writing:
                mapped = [
                    [
                        round(setup.origin[0] + setup.x_sign * p[0], 3),
                        round(setup.origin[1] + setup.y_sign * p[1], 3),
                    ]
                    for p in stroke
                ]
                written_since_dip += sum(math.dist(a, b) for a, b in zip(mapped, mapped[1:]))
        if writing:
            current_stroke = None
            current_phase = "return"
            z(setup.up_z, "书写完成：已抬笔，允许返回机器原点")
            home = [
                setup.origin[0] - (110 * setup.x_sign if setup.fixed_ink_layout else 0),
                setup.origin[1],
                setup.up_z,
            ]
            move(home, setup.travel_feed, "XY")
            sync("书写完成：已返回机器左上角原点")
    lines.append("G4P0")
    checked_program(lines)
    return {
        "lines": lines,
        "checkpoints": checkpoints,
        "end": tuple(position),
        "ack_timeout": max(30, sum(sorted(seconds, reverse=True)[:16]) + 10),
        "max_seconds": max(180, sum(seconds) * 3 + len(checkpoints) * 2 + 90),
        "ideal_seconds": sum(seconds),
        "strokes": len(strokes),
        "action": action,
        "brush": {
            "used": pressure_used,
            "profile_sha256": brush_profile.fingerprint if pressure_used else None,
            "execution": "separate_z_then_xy" if pressure_used else "constant_height",
            "height_samples_mm": pressure_heights,
            "calibration": any(p.get("phase") == "calibration" for p in profiles),
        },
        "preview": {
            "paths": strokes[:1] if action == "locate" else strokes,
            "profiles": profiles[:1] if action == "locate" else profiles,
            "origin": setup.origin,
            "contact_ranges": (
                [
                    (
                        [
                            min(z_reference.coordinate(h) for h in values),
                            max(z_reference.coordinate(h) for h in values),
                        ]
                        if values
                        else [contact_z[i], contact_z[i]]
                    )
                    for i, values in enumerate(pressure_heights)
                ]
                if z_reference
                else []
            ),
            "x_sign": setup.x_sign,
            "y_sign": setup.y_sign,
            "up_z": setup.up_z,
            "down_z": setup.down_z,
            "paint_z": setup.paint_z,
            "paper": [setup.area_width, setup.area_height],
        },
        "ink": {
            "settings": asdict(setup.ink),
            "cycles": sum(not e["dry"] for e in ink_events),
            "events": ink_events,
        },
    }
