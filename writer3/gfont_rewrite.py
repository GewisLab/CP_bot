"""Rewrite an artistic .gfont into standard writing order - nothing invented.

An artistic, connected or print face stores its points in *drawing* order:
strokes are merged, split, or run backwards relative to the standard stroke
order.  This module never guesses that order.  It takes the ordered reference
medians as the order of record and re-seats the font's own geometry onto it:

* the stroke count must already match the reference - a merged or split glyph
  is excluded, never cut, padded or re-stitched;
* every font stroke is assigned to exactly one reference stroke by an
  orientation-agnostic geometric cost (best of either end), so a stroke drawn
  backwards is matched rather than lost;
* a matched stroke is reversed when the gate's own measurement says the
  reversed order fits the reference better - the same 17-sample arc-length
  comparison ``lettering.validate`` applies, margin included;
* the font's own point geometry is otherwise untouched, so the face keeps its
  style; only the sequence and the running direction change.

The result is still a Store and must still pass the same audit and the same
generation gate.  The rewrite only removes the ordering defects those checks
measure - it cannot make a bad face good, and it never adds a stroke.
"""
from __future__ import annotations

import hashlib
import json
import math

from . import gfont_source, lettering

ALGORITHM = 'gfont-writing-order/1'
# Orientation is decided by best fit, not by the gate's margin: the reference is
# the authority for direction, so a stroke whose reversed order fits even
# slightly better is reversed.  lettering.validate keeps its own 15-unit margin
# for stability; leaving that margin here let borderline strokes (朋's 7th
# stroke differs by only 11 units before the style transforms and 16 after)
# stay in the face's own direction and then fail the gate.
FLIP_MARGIN = 0.0


def _orient_cost(font_stroke, ref_stroke):
    """Cost of matching one font stroke to one reference stroke, either way round.

    Using the best of either end keeps a backwards stroke matchable: its start
    sits where the reference stroke ends.  Both ends are scored so two strokes
    sharing a junction (十's horizontal and vertical) are not swapped.
    """
    fs, fe = font_stroke[0], font_stroke[-1]
    rs, re = ref_stroke[0], ref_stroke[-1]
    d_start = min(gfont_source.math.dist(fs, rs), gfont_source.math.dist(fe, rs))
    d_end = min(gfont_source.math.dist(fe, re), gfont_source.math.dist(fs, re))
    return d_start + d_end


def _assign(font_strokes, ref_strokes):
    """Font stroke index per reference position: greedy cheapest-first, then 2-opt."""
    count = len(font_strokes)
    costs = [[_orient_cost(f, r) for r in ref_strokes] for f in font_strokes]
    flat = sorted((costs[i][j], i, j) for i in range(count) for j in range(count))
    taken_font, taken_ref, pairs = set(), set(), []
    for _, i, j in flat:
        if i in taken_font or j in taken_ref:
            continue
        pairs.append((j, i))
        taken_font.add(i)
        taken_ref.add(j)
        if len(pairs) == count:
            break
    order = [font_index for _, font_index in sorted(pairs)]
    improved = True
    while improved:                       # local search until no swap helps
        improved = False
        for a in range(count):
            for b in range(a + 1, count):
                before = costs[order[a]][a] + costs[order[b]][b]
                after = costs[order[b]][a] + costs[order[a]][b]
                if before - after > 1e-6:
                    order[a], order[b] = order[b], order[a]
                    improved = True
    return order


def _orient(points, ref_stroke):
    """Orient one stroke the way ``lettering.validate`` measures direction.

    The gate resamples both polylines to 17 arc-length samples and calls a
    stroke reversed when the reversed order fits the reference better by a
    margin.  Measuring the rewrite with the gate's own yardstick - instead of
    an endpoint proxy - catches a backwards stroke that is also displaced
    (its start never gets near the reference start), and leaves a merely
    displaced stroke as drawn when reversing would not actually help.
    """
    if len(points) < 2 or len(ref_stroke) < 2:
        return points, False
    mine = lettering._samples(points)
    guide = lettering._samples(ref_stroke)
    direct = sum(math.dist(p, q) for p, q in zip(mine, guide)) / len(mine)
    reverse = sum(math.dist(p, q) for p, q in zip(reversed(mine), guide)) / len(mine)
    if reverse + FLIP_MARGIN < direct:
        return list(reversed(points)), True
    return points, False


def _digest(store, glyphs):
    payload = {'algorithm': ALGORITHM, 'source': store.sha256,
               'glyphs': {char: glyphs[char] for char in sorted(glyphs)}}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False,
                                     sort_keys=True).encode('utf-8')).hexdigest()


def retrofit(store, graphics=None):
    """Return (rewritten Store, stats) for one .gfont store.

    Characters whose stroke count already matches the reference are re-seated
    onto the reference order; everything else is excluded untouched.  The
    caller must still run the audit - this function only fixes ordering.
    """
    truth = gfont_source._truth(str(graphics or gfont_source.ROOT / 'data/graphics.txt'))
    glyphs, total = {}, 0
    stats = {'source': store.name, 'source_characters': len(store.glyphs),
             'rewritten': 0, 'already_conforming': 0, 'reordered': 0,
             'strokes_flipped': 0, 'excluded_stroke_count': 0,
             'excluded_no_reference': 0, 'excluded_degenerate': 0}
    for char in sorted(store.glyphs):
        strokes = store.glyphs[char]
        raw = truth.get(char)
        if raw is None:
            stats['excluded_no_reference'] += 1
            continue
        ref = gfont_source._normalised_truth(raw)
        if len(ref) != len(strokes):
            stats['excluded_stroke_count'] += 1
            continue
        if any(len(stroke) < 2 for stroke in strokes):
            stats['excluded_degenerate'] += 1
            continue
        order = _assign(strokes, ref)
        seated, flipped, moved = [], 0, False
        for position, font_index in enumerate(order):
            if font_index != position:
                moved = True
            points, turned = _orient(strokes[font_index], ref[position])
            flipped += turned
            seated.append(points)
        glyphs[char] = seated
        total += len(seated)
        stats['rewritten'] += 1
        stats['reordered'] += moved
        stats['strokes_flipped'] += flipped
        if not moved and not flipped:
            stats['already_conforming'] += 1
    rewritten = gfont_source.Store(path=store.path, name=store.name + '·书写化',
                                   sha256=_digest(store, glyphs), version=store.version,
                                   glyphs=glyphs, strokes=total, errors=store.errors)
    return rewritten, stats
