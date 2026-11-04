"""Compare displayed values with committed settings and explain action-specific changes."""

import math


def changes(app):
    setup = app.control.setup
    z = app.control.z_reference
    specs = [
        ("heights", "up", "抬笔高度", z.lift_mm, "mm"),
        ("heights", "down", "写字落笔高度", z.write_mm, "mm"),
        ("heights", "paint", "画画落笔高度", z.painting_mm, "mm"),
        ("heights", "ink_height", "取墨高度", z.ink_mm, "mm"),
        ("settings", "write_feed", "落笔速度", setup.write_feed, "mm/min"),
        ("settings", "travel_feed", "离纸速度", setup.travel_feed, "mm/min"),
        ("settings", "z_feed", "升降笔速度", setup.z_feed, "mm/min"),
        ("settings", "size", "字号", setup.char_size, "mm"),
        ("settings", "inset", "纸边留白", setup.inset, "mm"),
        ("settings", "area_width", "纸面宽度", setup.area_width, "mm"),
        ("settings", "area_height", "纸面高度", setup.area_height, "mm"),
        ("settings", "edge_clearance", "作品收边", setup.edge_clearance, "mm"),
        ("settings", "top_margin", "上边距", setup.top_margin, "mm"),
        ("settings", "xmap", "X轴方向", "X+" if setup.x_sign == 1 else "X−", ""),
        ("settings", "ymap", "Y轴方向", "Y−" if setup.y_sign == -1 else "Y+", ""),
        ("jog", "xy_step", "XY点动步长", setup.xy_step, "mm"),
        ("jog", "z_step", "Z点动步长", setup.z_step, "mm"),
        ("jog", "xy_jog_feed", "XY点动速度", setup.xy_jog_feed, "mm/min"),
        ("jog", "z_jog_feed", "Z点动速度", setup.z_jog_feed, "mm/min"),
        ("jog", "mode", "点动模式", setup.jog_mode, ""),
    ]
    values = [
        (group, key, label, getattr(app, key).get(), applied, unit)
        for group, key, label, applied, unit in specs
    ]
    values.append(
        ("ink", "ink_enabled", "自动补墨开关", app.ink_enabled.get(), setup.ink.enabled, "")
    )
    from .inking import INK_LABELS

    for key, variable in app.ink_vars.items():
        values.append(("ink", key, INK_LABELS[key], variable.get(), getattr(setup.ink, key), ""))
    pending = []
    for group, key, label, raw, applied, unit in values:
        try:
            if isinstance(applied, bool):
                equal = bool(raw) == applied
            elif isinstance(applied, str):
                equal = raw == applied
            elif applied is None:
                equal = str(raw).strip() == ""
            else:
                number = float(raw)
                equal = math.isfinite(number) and abs(number - applied) < 1e-9
        except (ValueError, TypeError):
            equal = False
        if not equal:

            def display(value):
                if value is None or str(value).strip() == "":
                    return "未填"
                if isinstance(value, bool):
                    return "开启" if value else "关闭"
                if isinstance(value, (int, float)):
                    return f"{value:g}"
                return str(value).strip()

            pending.append(
                {
                    "group": group,
                    "key": key,
                    "label": label,
                    "before": display(applied),
                    "after": display(raw),
                    "unit": unit,
                }
            )
    return pending


def relevant(app, pending, action):
    writing = action == "write"
    ink = (
        action in ("ink", "ink_dry")
        or writing
        and (app.control.setup.ink.enabled or app.ink_enabled.get())
    )
    kind = app.kind.get()
    phases = {s.get("phase") for s in app.work.get("strokes", [])}
    if kind == "仅画图":
        phases = {"painting"}
    elif kind in ("首字试写", "单字春") or kind.startswith("短线"):
        phases = {"text"}
    heights = {"up"}
    if action == "down" or writing and ("text" in phases or "connector" in phases or not phases):
        heights.add("down")
    if writing and "painting" in phases:
        heights.add("paint")
    if ink:
        heights.add("ink_height")
    return [
        p
        for p in pending
        if p["group"] == "heights"
        and p["key"] in heights
        or p["group"] == "settings"
        and action not in ("up", "down", "ink", "ink_dry")
        or p["group"] == "ink"
        and ink
    ]


def describe(pending):
    return "；".join(
        f'{p["label"]} {p["before"]} → {p["after"]} {p["unit"]}'.rstrip() for p in pending
    )


def application_locations(pending):
    locations = {
        "heights": "机器书写 → 笔高与试写 → 应用笔高",
        "settings": "设置 → 速度与排版 → 应用并保存",
        "ink": "自动补墨 → 应用并保存",
    }
    return "；".join(
        dict.fromkeys(locations[p["group"]] for p in pending if p["group"] in locations)
    )
