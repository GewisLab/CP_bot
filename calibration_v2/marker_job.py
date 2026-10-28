"""Standalone, constant-Z marker G-code. All moves start from physical paper origin."""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from .artwork import bbox, export_preview, validate_artwork


@dataclass
class MarkerSettings:
    x_sign: int
    y_sign: int
    write_feed: float = 1000
    travel_feed: float = 2000
    z_feed: float = 300


def marker_calibration(file):
    path = Path(file)
    source = json.loads(path.read_text(encoding="utf-8"))
    if source.get("schema") != "brush-calibration/2" or not source.get("reference_valid"):
        raise ValueError("标定格式不符或位置基准已经失效")
    records = source.get("records", {})
    for key in ("safe", "contact", "paper"):
        r = records.get(key)
        if r is None or r.get("session") != source["session"] or r.get("frame") != source["device"]["frame"]:
            raise ValueError("缺少同一次连接的标定位置："+key)
        if len(r["xyz"]) != 3 or not all(math.isfinite(v) for v in r["xyz"]):
            raise ValueError("标定坐标无效")
    contact = records["contact"]["xyz"][2]
    safe = records["safe"]["xyz"][2]
    if not .05 <= abs(safe-contact) <= 100:
        raise ValueError("触纸与抬笔高度差无效")
    for key in ("110", "111", "112"):
        v = source["device"]["settings"].get(key)
        if v is None or not math.isfinite(v) or v <= 0:
            raise ValueError("缺少固件速度上限")
    return {"source": source, "source_path": str(path.resolve()),
            "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "contact_z": contact, "safe_z": safe, "lift_delta": safe-contact,
            "safe_um": round((safe-contact)*1000)}


class MarkerPlan:
    def __init__(self, calibration, settings):
        self.c = calibration
        self.s = settings
        if settings.x_sign not in (-1, 1) or settings.y_sign not in (-1, 1):
            raise ValueError("需要确认纸面X/Y轴向，只能为+1或-1")
        if any(not math.isfinite(v) or v <= 0 for v in (settings.write_feed, settings.travel_feed, settings.z_feed)):
            raise ValueError("速度必须为大于0的有限数值")
        self.position = (0, 0, 0)  # Paper top-left, physically at contact height.
        self.moves = []
        self.stroke_index = 0

    def move(self, xyz_um, requested_feed, kind, phase):
        target = tuple(int(v) for v in xyz_um)
        delta = [b-a for a, b in zip(self.position, target)]
        if not any(delta):
            return
        distance = math.sqrt(sum(v*v for v in delta))/1000
        limits = self.c["source"]["device"]["settings"]
        feed = requested_feed
        for i, d in enumerate(delta):
            if d:
                feed = min(feed, limits[str(110+i)]*distance/(abs(d)/1000))
        self.moves.append({"xyz_um": target, "feed": round(feed, 3), "kind": kind,
                           "phase": phase, "stroke": self.stroke_index})
        self.position = target

    def lift(self, phase):
        self.move((*self.position[:2], self.c["safe_um"]), self.s.z_feed, "lift", phase)

    def travel(self, xy_um, phase):
        if self.position[2] != self.c["safe_um"]:
            raise ValueError("空移前必须抬笔")
        self.move((*xy_um, self.c["safe_um"]), self.s.travel_feed, "travel", phase)

    def stroke(self, stroke, dry=False):
        self.stroke_index += 1
        phase = stroke["phase"]
        points = [(round(p[0]*self.s.x_sign*1000), round(p[1]*self.s.y_sign*1000)) for p in stroke["points"]]
        self.lift(phase)
        self.travel(points[0], phase)
        if not dry:
            self.move((*points[0], 0), self.s.z_feed, "lower", phase)
        for point in points[1:]:
            self.move((*point, self.c["safe_um"] if dry else 0), self.s.write_feed, "dry" if dry else "draw", phase)
        self.lift(phase)


def make_plan(work, calibration, settings, kind="full"):
    validate_artwork(work)
    plan = MarkerPlan(calibration, settings)
    strokes = work["strokes"]
    if kind == "single":
        strokes = [s for s in strokes if s.get("char_index") == 0]
        box = bbox([p for s in strokes for p in s["points"]])
        strokes = [{**s, "points": [[p[0]-box[0]+20, p[1]-box[1]+20] for p in s["points"]]} for s in strokes]
    elif kind not in ("full", "dry"):
        raise ValueError("输出类型应为 single/full/dry")
    plan.lift("setup")
    for stroke in strokes:
        plan.stroke(stroke, dry=(kind == "dry"))
    plan.lift("finish")
    plan.travel((0, 0), "finish")
    validate_plan(plan)
    return plan


def validate_plan(plan):
    prev = (0, 0, 0)
    safe = plan.c["safe_um"]
    if not plan.moves or plan.moves[0]["xyz_um"] != (0, 0, safe):
        raise ValueError("第一段必须只抬笔")
    for move in plan.moves:
        target = move["xyz_um"]
        if target[2] not in (0, safe):
            raise ValueError("马克笔版只允许恒定落笔和安全抬笔两个高度")
        if move["kind"] in ("lift", "lower") and target[:2] != prev[:2]:
            raise ValueError("升降笔不能同时移动XY")
        if move["kind"] in ("travel", "dry") and (prev[2] != safe or target[2] != safe):
            raise ValueError("空移没有保持安全高度")
        if move["kind"] == "draw" and (prev[2] != 0 or target[2] != 0):
            raise ValueError("落笔轨迹不在恒定触纸高度")
        if move["feed"] <= 0:
            raise ValueError("进给速度无效")
        prev = target
    if prev != (0, 0, safe):
        raise ValueError("结束时应回到纸张左上角并抬笔")
    return True


def encode(plan):
    # Quantize absolute logical targets first, then encode integer deltas.
    # This prevents accumulation of rounding errors in thousands of G91 lines.
    lines = ["; MARKER ONLY - NO INK DIPPING / NO BRUSH PRESSURE",
             "; START: physical paper top-left, tip JUST TOUCHING paper",
             "; END: paper top-left, pen lifted; lower to contact before re-run",
             f"; lift relative to contact = {plan.c['safe_um']/1000:.3f} mm",
             "G21", "G94", "G91"]
    previous = (0, 0, 0)
    last_stroke = None
    for move in plan.moves:
        if move["stroke"] != last_stroke:
            lines.append(f"; STROKE {move['stroke']} PHASE {move['phase']}")
            last_stroke = move["stroke"]
        target = move["xyz_um"]
        delta = [b-a for a, b in zip(previous, target)]
        words = [f"{axis}{amount/1000:.3f}" for axis, amount in zip("XYZ", delta) if amount]
        lines.append("G1 "+" ".join(words)+f" F{move['feed']:.3f}")
        previous = target
    lines.extend(["G90", "; FINISHED - PEN UP"])
    code = "\n".join(lines)+"\n"
    decoded = decode(code)
    if len(decoded) != len(plan.moves) or any(row[0] != m["xyz_um"] or abs(row[1]-m["feed"]) > .0001 for row, m in zip(decoded, plan.moves)):
        raise ValueError("G-code回读与规划路径不一致")
    return code


def decode(code):
    xyz = [0, 0, 0]
    mode = "G90"
    result = []
    for raw in code.splitlines():
        line = raw.split(";", 1)[0].strip()
        if not line:
            continue
        if line in ("G21", "G94"):
            continue
        if line in ("G90", "G91"):
            mode = line
            continue
        if not line.startswith("G1 "):
            raise ValueError("文件包含不支持的命令："+line)
        tokens = line[3:].split()
        feed = None
        seen = set()
        for token in tokens:
            if not re.fullmatch(r"[XYZF][-+]?(?:\d+(?:\.\d*)?|\.\d+)", token):
                raise ValueError("非法G-code字段")
            axis, amount = token[0], float(token[1:])
            if axis in seen or not math.isfinite(amount):
                raise ValueError("G-code字段重复或数值无效")
            seen.add(axis)
            if axis == "F":
                feed = amount
            else:
                i = "XYZ".index(axis)
                value = round(amount*1000)
                xyz[i] = xyz[i]+value if mode == "G91" else value
        if feed is None or not math.isfinite(feed) or feed <= 0:
            raise ValueError("每个移动都必须明确进给")
        result.append((tuple(xyz), feed))
    if mode != "G90":
        raise ValueError("结束时必须恢复绝对模式")
    return result


def statistics(plan):
    previous = (0, 0, 0)
    ideal = 0
    draw_mm = travel_mm = 0
    for move in plan.moves:
        distance = math.dist(previous, move["xyz_um"])/1000
        ideal += 60*distance/move["feed"]
        if move["kind"] == "draw":
            draw_mm += distance
        else:
            travel_mm += distance
        previous = move["xyz_um"]
    return {"moves": len(plan.moves), "strokes": plan.stroke_index,
            "draw_mm": round(draw_mm, 2), "non_draw_mm": round(travel_mm, 2),
            "ideal_seconds": round(ideal, 2), "planning_seconds": round(ideal*1.5+20, 2),
            "timing_basis": "feed-distance model plus 50% and 20s; actual motion not timed"}


def export_bundle(work, calibration, settings, directory):
    directory = Path(directory)
    plans = {kind: make_plan(work, calibration, settings, kind) for kind in ("single", "full", "dry")}
    stats = {kind: statistics(plan) for kind, plan in plans.items()}
    if stats["full"]["planning_seconds"] > 1080:
        raise ValueError("规划时间超过18分钟，请调整排版或合理进给速度")
    codes = {kind: encode(plan) for kind, plan in plans.items()}
    directory.mkdir(parents=True, exist_ok=True)
    names = {"single": "01_单字春_马克笔试写.gcode", "full": "02_完整书画_马克笔.gcode", "dry": "03_完整路线_离纸预演.gcode"}
    hashes = {}
    for kind, code in codes.items():
        file = directory/names[kind]
        file.write_text(code, encoding="ascii")
        hashes[file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
    export_preview(work, directory)
    report = {"schema": "marker-job/2", "title": work["title"], "paper_mm": work["paper_mm"],
              "settings": asdict(settings), "calibration_source": calibration["source_path"],
              "calibration_sha256": calibration["source_sha256"],
              "contact_z_recorded": calibration["contact_z"], "safe_z_recorded": calibration["safe_z"],
              "lift_delta": calibration["lift_delta"], "tool": "marker", "pressure_mm": 0,
              "ink_dips": 0, "competition_ready": False,
              "reason": "Marker practice requested by user; brush calibration pending",
              "start": "physically place tip at paper top-left at contact height after connecting sender",
              "coordinate_mode": "all XYZ incremental; restores G90; invariant to coordinate zero offsets",
              "physical_motion_verified": False, "gcode_roundtrip_verified": True,
              "statistics": stats, "sha256": hashes, "glyphs": work["glyphs"]}
    (directory/"检查报告.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (directory/"标定输入快照.json").write_text(json.dumps(calibration["source"], ensure_ascii=False, indent=2), encoding="utf-8")
    return report
