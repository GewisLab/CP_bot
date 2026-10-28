"""Paper-space ordered strokes, generated directly from licensed Hanzi data."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

TEXT = "春江水暖鸭先知"
COUNTS = [9, 6, 4, 13, 10, 6, 8]
CODES = ["111342511", "441121", "2534", "2511344311354", "2511235451", "312135", "31134251"]


def bbox(points):
    return [min(p[0] for p in points), min(p[1] for p in points),
            max(p[0] for p in points), max(p[1] for p in points)]


def path_length(points):
    return sum(math.dist(a[:2], b[:2]) for a, b in zip(points, points[1:]))


def cubic(start, segments, resolution=1.2):
    out = [list(start)]
    current = start
    for c1, c2, end in segments:
        distance = math.dist(current, c1)+math.dist(c1, c2)+math.dist(c2, end)
        steps = max(6, math.ceil(distance/resolution))
        for i in range(1, steps+1):
            t = i/steps; u = 1-t
            out.append([u**3*current[k]+3*u*u*t*c1[k]+3*u*t*t*c2[k]+t**3*end[k] for k in (0, 1)])
        current = end
    return out


def resample(points, spacing=1.2):
    out = [list(points[0])]
    for a, b in zip(points, points[1:]):
        steps = max(1, math.ceil(math.dist(a, b)/spacing))
        out.extend([[a[k]+(b[k]-a[k])*i/steps for k in (0, 1)] for i in range(1, steps+1)])
    return out


def make_artwork(asset_dir, paper=(420., 594.)):
    if tuple(paper) not in ((420., 594.), (594., 420.)):
        raise ValueError("当前训练作品支持 A2 竖幅或横幅")
    portrait = paper[0] < paper[1]
    manifest = json.loads((Path(asset_dir)/"manifest.json").read_text(encoding="utf-8"))
    strokes, glyphs = [], []
    for i, char in enumerate(TEXT):
        file = Path(asset_dir)/(char+".json")
        if hashlib.sha256(file.read_bytes()).hexdigest() != manifest["files"][char]["sha256"]:
            raise ValueError(char+"源数据与已核对版本不同")
        medians = json.loads(file.read_text(encoding="utf-8"))["medians"]
        if len(medians) != COUNTS[i]:
            raise ValueError(char+"笔画数不同")
        box = bbox([p for stroke in medians for p in stroke])
        scale = 70/max(box[2]-box[0], box[3]-box[1])
        cx = (290 if i < 4 else 190) if portrait else (510 if i < 4 else 410)
        cy = 58+(i if i < 4 else i-4)*82
        for j, points in enumerate(medians):
            line = [[cx+(p[0]-(box[0]+box[2])/2)*scale,
                     cy-(p[1]-(box[1]+box[3])/2)*scale] for p in points]
            strokes.append({"phase": "text", "char": char, "char_index": i,
                            "order": j+1, "code": CODES[i][j], "points": resample(line)})
        glyphs.append({"char": char, "strokes": COUNTS[i], "code": CODES[i],
                       "box": bbox([p for s in strokes if s.get("char_index") == i for p in s["points"]])})

    def art(label, points):
        # Painting authored here in paper coordinates; the landscape version
        # translates the entire painting to the left of the two text columns.
        pts = [[x, y] if portrait else [x, y-210] for x, y in points]
        strokes.append({"phase": "painting", "label": label, "points": resample(pts)})

    def duck(cx, cy, size=1., facing=1):
        def tr(points):
            return [[cx+facing*x*size, cy+y*size] for x, y in points]
        def curve(start, curves):
            return tr(cubic(start, curves))
        art("鸭背与头颈", curve((-58, 2), [((-39,-13),(-12,-15),(11,-5)),
            ((22,-1),(17,-21),(28,-32)), ((40,-43),(55,-34),(52,-21)),
            ((49,-13),(41,-12),(43,-6))]))
        art("鸭胸与腹", curve((43,-6), [((53,6),(36,23),(13,25)),
            ((-18,27),(-46,18),(-58,2))]))
        art("尾羽", tr([(-58,2),(-70,-7),(-63,11),(-48,17)]))
        art("鸭喙", tr([(52,-27),(69,-22),(53,-18)]))
        art("鸭翼", curve((-40,1), [((-23,-11),(8,-3),(23,8)),
            ((1,20),(-28,15),(-40,1))]))
        eye = [[47+.65*math.cos(2*math.pi*i/12), -28+.65*math.sin(2*math.pi*i/12)] for i in range(13)]
        art("鸭眼", tr(eye))
        for i in range(3):
            art("羽纹", curve((-29+i*10,2), [((-15+i*8,5),(-8+i*8,8),(3+i*6,10))]))
        art("颈纹", curve((28,-16), [((31,-13),(35,-12),(40,-13))]))

    duck(158, 432)
    duck(285, 508, .8, -1)
    for x, y, width in [(64,462,104),(210,461,55),(97,479,95),(46,499,65),
                         (228,537,109),(262,551,73),(164,548,64),(305,479,50),
                         (101,566,85),(38,528,74),(312,568,55)]:
        art("水纹", cubic((x,y), [((x+width*.3,y-2),(x+width*.7,y-2),(x+width,y))]))
    art("柳枝", cubic((35,363), [((64,367),(98,352),(125,375)), ((143,386),(142,401),(149,410))]))
    for x, y in [(63,363),(83,365),(103,368),(122,376)]:
        art("垂柳", cubic((x,y), [((x-6,y+12),(x+6,y+25),(x-5,y+42))]))
        for j in range(3):
            yy = y+11+j*9; side = 1 if j%2 else -1
            art("柳叶", cubic((x-1,yy), [((x+side*5,yy+2),(x+side*7,yy+7),(x+side*4,yy+12))]))
    for i in range(5):
        x = 49+i*7
        art("岸草", cubic((x,574), [((x-3,554),(x-17+i*6,540),(x-11+i*4,531+i*3))]))
    work = {"schema": "brush-artwork/2", "title": TEXT, "paper_mm": list(paper),
            "glyphs": glyphs, "strokes": strokes,
            "license": "Arphic Public License for Hanzi-derived strokes; painting MIT",
            "source": "https://github.com/chanind/hanzi-writer-data",
            "notice": "2026-10-17: medians scaled, translated and linearly resampled; source order/direction preserved."}
    validate_artwork(work)
    return work


def validate_artwork(work):
    if work.get("schema") != "brush-artwork/2" or work.get("title") != TEXT:
        raise ValueError("作品格式或正文不符")
    width, height = work["paper_mm"]
    for stroke in work["strokes"]:
        points = stroke["points"]
        if len(points) < 2 or any(len(p) != 2 or not all(math.isfinite(v) for v in p) for p in points):
            raise ValueError("笔画坐标无效")
        if any(not (0 <= p[0] <= width and 0 <= p[1] <= height) for p in points):
            raise ValueError("笔画越出纸张")
    for i, char in enumerate(TEXT):
        strokes = [s for s in work["strokes"] if s.get("char_index") == i]
        if len(strokes) != COUNTS[i] or [s["order"] for s in strokes] != list(range(1, COUNTS[i]+1)):
            raise ValueError(char+"笔画顺序错误")
        if "".join(s["code"] for s in strokes) != CODES[i]:
            raise ValueError(char+"笔顺编码错误")
        box = bbox([p for s in strokes for p in s["points"]])
        if min(box[2]-box[0], box[3]-box[1]) < 60:
            raise ValueError(char+"字形小于60×60mm")
    return True


def export_preview(work, directory, marker_width=.8):
    from PIL import Image, ImageDraw
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    width, height = work["paper_mm"]
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}mm" height="{height}mm" viewBox="0 0 {width} {height}">',
           f'<rect width="{width}" height="{height}" fill="#fcfaf4"/>',
           f'<g fill="none" stroke="#252b27" stroke-width="{marker_width}" stroke-linecap="round" stroke-linejoin="round">']
    scale = 2
    image = Image.new("RGB", (round(width*scale), round(height*scale)), "#fcfaf4")
    draw = ImageDraw.Draw(image)
    for stroke in work["strokes"]:
        points = stroke["points"]
        svg.append('<polyline points="'+" ".join(f"{p[0]:.3f},{p[1]:.3f}" for p in points)+'"/>')
        draw.line([(round(p[0]*scale),round(p[1]*scale)) for p in points], fill="#252b27", width=max(1,round(marker_width*scale)))
    svg.extend(["</g>", "</svg>"])
    (directory/"作品预览.svg").write_text("\n".join(svg), encoding="utf-8")
    image.save(directory/"作品预览.png")
    (directory/"artwork.json").write_text(json.dumps(work, ensure_ascii=False, indent=2), encoding="utf-8")
