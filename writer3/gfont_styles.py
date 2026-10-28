"""Use gfont centre lines unchanged after uniform coordinate normalisation.

Stroke boundaries, point order and every vertex come from the font. No style
transform, simplification, joining, reordering or automatic repair is applied.
The single-line source has no width data, so generic brush widths are supplied.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from . import gfont_source, lettering
from .stroke_shape import classify_stroke as _classify

ROOT = Path(__file__).resolve().parent.parent
ALGORITHM = 'gfont-original-geometry/3'

# 基准笔宽（1000 单位坐标下的垂直宽度）。单线字没有轮廓可测，按笔形给基准；
# 只提供单线字库未包含的笔宽，不叠加书体风格或改变中心线。
BASE = {'1': .048, '2': .062, '3': .050, '4': .064, '5': .055, '': .052}

# 笔锋包络：(t, 系数)，只用于笔形自身的提按。
PROFILE = {
    '1': ((0., .92), (.10, 1.00), (.50, .97), (.90, 1.00), (1., .96)),   # 横：起笔顿、中段提
    '2': ((0., .95), (.10, 1.00), (.60, .99), (.90, 1.00), (1., .90)),   # 竖：垂露/悬针
    '3': ((0., 1.00), (.15, .96), (.55, .85), (.85, .62), (1., .42)),    # 撇：渐细出锋
    '4': ((0., .78), (.30, .94), (.62, 1.06), (.85, .94), (1., .66)),    # 捺：轻起渐重出锋
    '5': ((0., .95), (.25, 1.00), (.75, .97), (1., .72)),                # 折钩：中段实、末端收
}

MIN_WIDTH, MAX_WIDTH = .012, .30
DENSITY_WEIGHT = .35      # 点密度只做轻微调制，不主导笔锋


def _envelope(t, stroke_type):
    knots = PROFILE.get(stroke_type, PROFILE['5'])
    if t <= knots[0][0]:
        return knots[0][1]
    for (t0, v0), (t1, v1) in zip(knots, knots[1:]):
        if t <= t1:
            span = max(t1 - t0, 1e-9)
            return v0 + (v1 - v0) * (t - t0) / span
    return knots[-1][1]


def _density(points):
    """Local sampling density as a proxy for pen speed: dense means slow, hence heavier."""
    if len(points) < 8:
        return [1.0] * len(points)
    gaps = [max(1e-6, math.dist(a, b)) for a, b in zip(points, points[1:])]
    ordered = sorted(gaps)
    median = ordered[len(ordered) // 2]
    window = gaps + [gaps[-1]]
    factors = []
    for i in range(len(points)):
        local = (window[max(0, i - 1)] + window[min(len(window) - 1, i)]) / 2
        factors.append(min(1.10, max(.93, (median / max(local, 1e-6)) ** .5)))
    if len(factors) > 2:
        # 端点受停顿影响，向相邻内点回归，避免端点被夸大
        factors[0] = (factors[0] + factors[1]) / 2
        factors[-1] = (factors[-1] + factors[-2]) / 2
    return factors


def _at(samples, t):
    """Interpolate a [[t, w], ...] width curve."""
    if not samples:
        return None
    if t <= samples[0][0]:
        return samples[0][1]
    for (t0, w0), (t1, w1) in zip(samples, samples[1:]):
        if t <= t1:
            span = max(t1 - t0, 1e-9)
            return w0 + (w1 - w0) * (t - t0) / span
    return samples[-1][1]


def _brush(points, stroke_type, borrowed=None):
    """Brush-tip width samples for one stroke, before the style curve is applied.

    ``t`` follows the unchanged source polyline. Widths never move vertices.
    """
    base = BASE.get(stroke_type, BASE[''])
    dense = _density(points)
    span = sum(math.dist(a, b) for a, b in zip(points, points[1:])) or 1.0
    walked, out = 0.0, []
    for i, point in enumerate(points):
        if i:
            walked += math.dist(points[i - 1], point)
        t = walked / span
        reference = _at(borrowed, t) if borrowed else None
        if reference:
            width = reference * (1 + (_envelope(t, stroke_type) - 1) * .5)
        else:
            width = base * _envelope(t, stroke_type)
        width *= 1 + (dense[i] - 1) * DENSITY_WEIGHT
        # 弧长必须严格递增：重复点会让笔宽控制点非法
        if out:
            t = max(t, out[-1][0] + 1e-4)
        out.append([round(min(1.0, t), 5), round(min(MAX_WIDTH, max(MIN_WIDTH, width)), 5)])
    # 控制点必须与最终几何顶点同密度：几何被简化到 7 个顶点、宽度却有 25 个控制点时，
    # 绘制只能按段取宽度，末端会断成一串圆点。
    count = max(2, min(32, len(points)))
    return [[round(i / (count - 1), 5), round(_at(out, i / (count - 1)), 5)] for i in range(count)]


def cache_key(char, style, guide, store=None):
    store = store or gfont_source.selection()
    payload = {'algorithm': ALGORITHM, 'char': char,
               'gfont_sha256': store.sha256 if store else ''}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def character(char, style, guide, cache_dir=None, store=None):
    """Build one character from the .gfont source; raises when the font cannot serve it."""
    if style not in lettering.FONT_TYPES.values():
        raise ValueError('请选择楷书、行楷、隶书或行书')
    store = store or gfont_source.selection()
    if store is None:
        raise ValueError('未选择 gfont 字库')
    points_list = store.glyphs.get(char)
    if not points_list:
        raise ValueError('gfont 字库“' + store.name + '”缺少“' + char + '”')
    key = cache_key(char, style, guide, store)
    path = Path(cache_dir) / (key + '.json') if cache_dir else None
    cache_error = None
    if path and path.is_file():
        try:
            saved = json.loads(path.read_text('utf-8'))
            if (not isinstance(saved, dict) or saved.get('key') != key
                    or saved.get('review_passed') is not True
                    or not isinstance(saved.get('character'), dict)
                    or not isinstance(saved['character'].get('strokes'), list)
                    or not isinstance(saved.get('metrics'), dict)):
                raise ValueError('缓存结构不完整')
            row = dict(saved['character']); row['index'] = guide['index']
            return row, {**saved['metrics'], 'cached': True}
        except (ValueError, TypeError, KeyError, OSError) as exc:
            # The cache is rebuildable from the source font. Keep the reason in
            # the metrics instead of presenting it as a missing source glyph.
            cache_error = str(exc)[:200]

    output, types = [], []
    for index, points in enumerate(points_list, 1):
        kind = _classify(points)
        types.append(kind)
        commands = [['M', *points[0]]] + [['L', *p] for p in points[1:]]
        output.append({'order': index, 'commands': commands,
                       'widths': _brush(points, kind), 'connector': None})
    result = {'index': guide['index'], 'char': char, 'scale': 1.0,
              'dx': 0.0, 'dy': 0.0, 'strokes': output}
    cloud=[p for stroke in points_list for p in stroke]
    aspect=(max(p[0] for p in cloud)-min(p[0] for p in cloud))/max(1e-9,max(p[1] for p in cloud)-min(p[1] for p in cloud))
    metrics = {'source': 'gfont-single-line', 'algorithm': ALGORITHM,
               'font': store.name, 'font_sha256': store.sha256, 'style': 'original',
               'width_source': 'brush-table',
               'strokes': len(output),
               'connectors': 0, 'touching': 0,
               'body_aspect': round(aspect, 3),
               'width_min': min(w for s in output for _, w in s['widths']),
               'width_max': max(w for s in output for _, w in s['widths']),
               'stroke_types': types, 'cached': False}
    if cache_error:
        metrics.update(cache_rebuilt=True, cache_error=cache_error)
    return result, metrics


def save_verified(cache_dir, char, style, guide, result, metrics, store=None):
    folder = Path(cache_dir)
    folder.mkdir(parents=True, exist_ok=True)
    payload = {'key': cache_key(char, style, guide, store), 'review_passed': True,
               'character': result,
               'metrics': {k: v for k, v in metrics.items() if k != 'cached'}}
    path = folder / (payload['key'] + '.json')
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def reference_image(char, size=400, store=None):
    """Source centre lines as the review sheet's top row (same contract as hanzi_styles)."""
    from PIL import Image, ImageDraw
    store = store or gfont_source.selection()
    if store is None or char not in store.glyphs:
        raise ValueError('gfont 字库缺少“' + char + '”')
    image = Image.new('RGB', (size, size), 'white')
    drawing = ImageDraw.Draw(image)
    scale = size * .9 / 1000
    offset = size * .05
    for stroke in store.glyphs[char]:
        xy = [(offset + x * scale, offset + y * scale) for x, y in stroke]
        drawing.line(xy, fill='black', width=max(2, size // 70), joint='curve')
    return image


def coverage(text, style=None, store=None):
    """Which characters this font can serve, for UI and report only."""
    store = store or gfont_source.selection()
    if store is None:
        return {'font': '', 'requested': len(set(text)), 'available': 0,
                'missing': list(dict.fromkeys(text)), 'characters': 0}
    flags = store.covers(text)
    missing = [c for c, ok in flags.items() if not ok]
    return {'font': store.name, 'requested': len(flags), 'characters': len(store.glyphs),
            'available': len(flags) - len(missing), 'missing': missing}
