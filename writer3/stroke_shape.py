"""Pure stroke-shape rules shared by the gfont and legacy lettering paths.

Nothing here reads a font, rasterises a glyph or imports numpy/scipy.  The
legacy raster route and the gfont single-line route must classify a stroke the
same way, but only this small module should be on the gfont import path.
"""
from __future__ import annotations

import math

# Entry/exit width multipliers by logical stroke type. They are applied only
# when the source tip is still blunt (wider than 55% of the stroke median), so a
# font that already draws a sharp tip is not thinned twice.
#   1 横  2 竖  3 撇  4 点/捺  5 折/钩
TAPER = {
    'kaishu':  {'1': (0.94, 1.00), '2': (0.94, 0.90), '3': (1.00, 0.58), '4': (0.90, 0.70), '5': (1.00, 0.62)},
    'xingkai': {'1': (0.96, 1.00), '2': (0.96, 0.92), '3': (1.00, 0.62), '4': (0.92, 0.75), '5': (1.00, 0.68)},
    'xingshu': {'1': (1.00, 1.00), '2': (1.00, 1.00), '3': (1.00, 0.68), '4': (1.00, 0.85), '5': (1.00, 0.78)},
    'lishu':   {'1': (0.92, 1.00), '2': (0.94, 0.92), '3': (1.00, 0.60), '4': (1.00, 1.00), '5': (1.00, 0.65)},
}

STROKE_TYPES = ('1', '2', '3', '4', '5')


def classify_stroke(points):
    """Infer 横/竖/撇/点捺/折钩 from the ordered median when no code exists."""
    pts = [(float(p[0]), float(p[1])) for p in points]
    if len(pts) < 2:
        return ''
    length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    if length <= 0:
        return ''
    dx = pts[-1][0] - pts[0][0]; dy = pts[-1][1] - pts[0][1]
    turn = 0.
    for a, b, c in zip(pts, pts[1:], pts[2:]):
        u = (b[0]-a[0], b[1]-a[1]); v = (c[0]-b[0], c[1]-b[1])
        nu = math.hypot(*u); nv = math.hypot(*v)
        if nu < 1e-6 or nv < 1e-6:
            continue
        cosine = max(-1., min(1., (u[0]*v[0]+u[1]*v[1])/(nu*nv)))
        turn = max(turn, math.degrees(math.acos(cosine)))
    if length < 200:
        return '4'
    if turn >= 65:
        return '5'
    if abs(dx) >= 1.5*abs(dy):
        return '1'
    if abs(dy) >= 1.5*abs(dx):
        return '2'
    if dy > 0 and dx < 0:
        return '3'
    if dy > 0 and dx > 0:
        return '4'
    return ''
