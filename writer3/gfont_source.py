"""Read-only loader and stroke-order audit for Kenjoy .gfont single-line fonts.

A .gfont file is not an outline font.  Its glyph archive stores, for each
character, one ordered point sequence plus a per-point flag where 0 starts a new
pen stroke.  That means the writing order is already in the file; this module
never guesses it, and never substitutes another source's stroke order.

Layout (verified against real fonts of versions 3/5/6/7; all integers big-endian):

    int32   version (3, 5, 6 or 7 - entry layout is identical)
    int32   body_length
    byte[]  TEA-encrypted metadata   -- skipped, not needed for glyphs
    ZIP     entries named by decimal code point
            glyph = uint16 code, int32 coord_count, float32[coord_count],
                    int32 point_count, uint8[point_count] flags

The private TEA block only carries descriptive metadata.  Reading glyphs never
requires the key, so a damaged metadata block must not block generation.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import lettering

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = 'gfont-store/1'
VERSION = 5
# Versions whose ZIP entry layout was verified identical to v5 (same uint16 code,
# int32 count, float32 pairs, int32 point count, uint8 flags).  Only the header
# metadata block differs in size, and it sits before the ZIP, which Python
# locates from the end of the file - so it never enters glyph decoding.
SUPPORTED_VERSIONS = (3, 5, 6, 7)
UNITS = 900           # same normalised span the rest of the pipeline uses
SEARCH_DIRS = (ROOT / 'user_data/gfont', Path.home() / 'Documents',
               Path.home() / 'Desktop', Path.home() / 'Downloads')

_CONFIG = {'path': ROOT / 'writer_data/gfont.json'}


def config_path():
    return Path(_CONFIG['path'])


def set_config(path):
    """Point the selection file at the runtime data directory.

    A packaged EXE runs from an unpacked temporary folder, so the record must
    live next to the user's other settings rather than beside the source.
    """
    _CONFIG['path'] = Path(path)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _glyph(blob, name):
    """Decode one ZIP entry into (char, strokes, flags) in font units."""
    if len(blob) < 10:
        raise ValueError('字形数据过短')
    code = struct.unpack('>H', blob[:2])[0]
    if name and name.isdigit() and int(name) != code:
        raise ValueError('码点与索引名不符')
    count = struct.unpack('>i', blob[2:6])[0]
    if count <= 0 or count % 2:
        raise ValueError('坐标数无效')
    end = 6 + 4 * count
    if end + 4 > len(blob):
        raise ValueError('坐标数组越界')
    values = struct.unpack('>%df' % count, blob[6:end])
    points = [(values[i], values[i + 1]) for i in range(0, count, 2)]
    declared = struct.unpack('>i', blob[end:end + 4])[0]
    flags = list(blob[end + 4:end + 4 + declared])
    if declared != len(points) or len(flags) != len(points) or end + 4 + declared != len(blob):
        raise ValueError('点数与标记数不符')
    if flags[0] != 0 or any(flag not in (0, 1) for flag in flags):
        raise ValueError('笔画起点标记无效')
    if any(not math.isfinite(v) for pair in points for v in pair):
        raise ValueError('坐标含非有限值')
    return chr(code), points, flags


def split_strokes(points, flags):
    """Turn one point sequence into ordered strokes: flag 0 begins a new stroke."""
    strokes, current = [], []
    for point, flag in zip(points, flags):
        if flag == 0 and current:
            strokes.append(current)
            current = []
        current.append(point)
    if current:
        strokes.append(current)
    return strokes


def normalize(strokes):
    """Centre on the glyph bounding box, as lettering.guides does; y already points down."""
    points = [p for stroke in strokes for p in stroke]
    if not points:
        raise ValueError('字形为空')
    x0 = min(p[0] for p in points); x1 = max(p[0] for p in points)
    y0 = min(p[1] for p in points); y1 = max(p[1] for p in points)
    scale = UNITS / max(x1 - x0, y1 - y0, 1.0)
    cx = (x0 + x1) / 2; cy = (y0 + y1) / 2
    return [[[round(500 + (x - cx) * scale, 3), round(500 + (y - cy) * scale, 3)]
             for x, y in stroke] for stroke in strokes]


@dataclass(frozen=True)
class Store:
    path: str
    name: str
    sha256: str
    version: int
    glyphs: dict          # char -> normalised ordered strokes
    strokes: int
    errors: tuple

    @property
    def characters(self):
        return set(self.glyphs)

    def covers(self, text):
        return {c: c in self.glyphs for c in dict.fromkeys(text)}


@lru_cache(maxsize=8)
def _load(path, mtime_ns, size):
    raw = Path(path).read_bytes()
    if len(raw) < 12:
        raise ValueError('不是有效的 gfont 文件（过短）')
    version = struct.unpack('>i', raw[:4])[0]
    if version not in SUPPORTED_VERSIONS:
        raise ValueError(f'不支持的 gfont 版本 {version}，当前支持 '
                         + '、'.join(str(v) for v in SUPPORTED_VERSIONS))
    glyphs, errors, total = {}, [], 0
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            try:
                char, points, flags = _glyph(archive.read(name), name)
                strokes = split_strokes(points, flags)
                if not strokes:
                    raise ValueError('没有笔画')
                glyphs[char] = normalize(strokes)
                total += len(strokes)
            except Exception as exc:                     # one bad glyph must not hide the rest
                errors.append({'entry': name, 'reason': str(exc)[:80]})
    if not glyphs:
        raise ValueError('字体中没有可读字形')
    return Store(path=str(path), name=Path(path).stem, sha256=digest(raw), version=version,
                 glyphs=glyphs, strokes=total, errors=tuple(errors))


def load(path):
    """Parse a .gfont file; cached by path, mtime and size."""
    target = Path(path)
    if not target.is_file():
        raise ValueError('gfont 字体不存在：' + str(target))
    info = target.stat()
    return _load(str(target), info.st_mtime_ns, info.st_size)


def listing():
    """Cheap listing for menus: paths and names only, without parsing every font."""
    seen, rows = set(), []
    configured = settings().get('path')
    if configured and Path(configured).is_file():
        rows.append({'path': configured, 'name': Path(configured).stem})
        seen.add(str(Path(configured).resolve()).lower())
    for folder in SEARCH_DIRS:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob('*.gfont')):
            key = str(path.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            rows.append({'path': str(path), 'name': path.stem})
    return rows


def discover():
    """List readable .gfont files from the configured and usual folders."""
    seen, rows = set(), []
    for folder in SEARCH_DIRS:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob('*.gfont')):
            key = str(path.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            try:
                store = load(path)
                rows.append({'path': str(path), 'name': store.name,
                             'characters': len(store.glyphs), 'sha256': store.sha256,
                             'ok': True, 'reason': ''})
            except Exception as exc:
                rows.append({'path': str(path), 'name': path.stem, 'characters': 0,
                             'sha256': '', 'ok': False, 'reason': str(exc)[:80]})
    return rows


def selection():
    """The active font, or None.  Absent or disabled means 'use the built-in source'."""
    if not config_path().is_file():
        return None
    try:
        data = json.loads(config_path().read_text('utf-8'))
    except (OSError, json.JSONDecodeError):
        return None
    if data.get('schema') != SCHEMA or data.get('enabled') is not True:
        return None
    path = data.get('path')
    if not isinstance(path, str) or not path:
        return None
    try:
        return load(path)
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        raise ValueError('选中的 gfont 字库无法读取：' + str(exc)) from exc


def _probe(path):
    """Validate version and one decodable glyph without materialising every glyph.

    ``load`` tolerates individual bad entries, so at least one readable glyph is
    the same acceptance rule; parsing all of them belongs to the generation path,
    not to first-run menu setup.
    """
    target = Path(path)
    with target.open('rb') as stream:
        header = stream.read(8)
    if len(header) < 8:
        raise ValueError('不是有效的 gfont 文件（过短）')
    version = struct.unpack('>i', header[:4])[0]
    if version not in SUPPORTED_VERSIONS:
        raise ValueError('不支持的 gfont 版本 ' + str(version))
    with zipfile.ZipFile(target) as archive:
        for name in archive.namelist():
            try:
                _, points, flags = _glyph(archive.read(name), name)
                if split_strokes(points, flags):
                    return version
            except (ValueError, struct.error):
                continue
    raise ValueError('字体中没有可读字形')


def _file_sha256(path):
    digest_value = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest_value.update(chunk)
    return digest_value.hexdigest()


def initialize():
    """Select a local gfont on first use; never copy or fully parse the font."""
    active = settings()
    if active.get('enabled') and active.get('path'):
        return active
    rows = listing()
    rows.sort(key=lambda row: (row['name'] != '毛笔楷书3500', row['name']))
    for row in rows:
        try:
            version = _probe(row['path'])
        except (ValueError, OSError, zipfile.BadZipFile):
            continue
        payload = {'schema': SCHEMA, 'enabled': True, 'path': str(row['path']),
                   'name': Path(row['path']).stem, 'sha256': _file_sha256(row['path']),
                   'fallback': False, 'stroke_detection': None,
                   'note': '个人使用的本地单线字库；不随发布件分发，不复制进安装包。'}
        config_path().parent.mkdir(parents=True, exist_ok=True)
        temporary = config_path().with_suffix('.tmp')
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(config_path())
        return payload
    return active


def settings():
    """The raw selection record, including the fallback policy."""
    if not config_path().is_file():
        return {'schema': SCHEMA, 'enabled': False, 'path': '', 'fallback': False}
    try:
        data = json.loads(config_path().read_text('utf-8'))
    except (OSError, json.JSONDecodeError):
        return {'schema': SCHEMA, 'enabled': False, 'path': '', 'fallback': False}
    return data if isinstance(data, dict) else {'enabled': False, 'fallback': False}


def choose(path, enabled=True, fallback=False, text=''):
    """Record the active font.  The font file itself is never copied or modified.

    ``fallback=False`` keeps the pipeline's "never mix sources" rule: a poem the
    font cannot fully cover is rejected instead of being silently completed from
    another face.  Set it only when the caller accepts a mixed-style result.
    """
    target = Path(path) if path else None
    if target is not None:
        store = load(target)                     # fail early on a broken file
        detection = annotate_text(store, text)
        name, fingerprint = store.name, store.sha256
    else:
        name, fingerprint = '', ''
        detection = None
    config_path().parent.mkdir(parents=True, exist_ok=True)
    payload = {'schema': SCHEMA, 'enabled': bool(enabled) and target is not None,
               'path': str(target) if target else '', 'name': name, 'sha256': fingerprint,
               'fallback': bool(fallback),
               'stroke_detection': detection,
               'note': '个人使用的本地单线字库；不随发布件分发，不复制进安装包。'}
    temporary = config_path().with_suffix('.tmp')
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(config_path())
    return payload


def _hanzi(char):
    return '\u3400' <= char <= '\u9fff' or '\U00020000' <= char <= '\U000323af'


def annotate_text(store, text):
    """Preserve editor order and repeats; only readable Chinese glyphs affect filtering."""
    results=[];missing=[];unreadable=[]
    errors={item['entry'] for item in store.errors}
    for index,char in enumerate(text):
        strokes=store.glyphs.get(char,[])
        required=_hanzi(char)
        valid=bool(strokes) and all(len(s)>=2 and
            all(math.isfinite(v) for p in s for v in p) and
            any(math.dist(a,b)>0 for a,b in zip(s,s[1:])) for s in strokes)
        if not required:
            status='ignored';note='空白或非汉字，不参与字体筛选'
        elif not strokes and str(ord(char)) not in errors:
            status='missing';note='字库缺字';missing.append(char)
        elif not valid:
            status='unreadable';note='笔画数据不可用';unreadable.append(char)
        else:status='readable';note='可读取源笔画与顺序'
        results.append({'index':index,'char':char,'strokes':len(strokes),
                        'points':sum(len(s) for s in strokes),'has_stroke_order':valid,
                        'required':required,'status':status,'note':note})
    missing=list(dict.fromkeys(missing));unreadable=list(dict.fromkeys(unreadable))
    failed=bool(missing or unreadable)
    reason=('缺字：'+''.join(missing)) if missing else ('笔画不可用：'+''.join(unreadable)) if unreadable else ''
    return {'schema':'gfont-editor-annotations/1','font':store.name,'sha256':store.sha256,
            'scope':'editor','text':text,'requested':len(text),'audited':sum(_hanzi(c) for c in text),
            'results':results,'missing':missing,'unreadable':unreadable,'eligible':not failed,
            'reason':reason,'verdict':'fail' if failed else 'pass' if any(_hanzi(c) for c in text) else 'unchecked',
            'automatic_repair':False,'manual_confirmation_required':False}


@lru_cache(maxsize=128)
def _screen_file(path,mtime_ns,size,text):
    """Font menus need only the editor's entries, not every glyph in every font."""
    with open(path,'rb') as stream:header=stream.read(8)
    if len(header)<8:raise ValueError('字库文件过短')
    version=struct.unpack('>i',header[:4])[0]
    if version not in SUPPORTED_VERSIONS:raise ValueError('不支持的 gfont 版本 '+str(version))
    glyphs={};errors=[]
    with zipfile.ZipFile(path) as archive:
        entries=set(archive.namelist())
        for char in dict.fromkeys(text):
            entry=str(ord(char))
            if entry not in entries:continue
            try:
                decoded,points,flags=_glyph(archive.read(entry),entry)
                glyphs[decoded]=normalize(split_strokes(points,flags))
            except (ValueError,struct.error) as exc:errors.append({'entry':entry,'reason':str(exc)})
    store=Store(path,Path(path).stem,'',version,glyphs,sum(len(s) for s in glyphs.values()),tuple(errors))
    return annotate_text(store,text)


def screen_file(path,text):
    try:
        target=Path(path);info=target.stat()
        return _screen_file(str(target),info.st_mtime_ns,info.st_size,text)
    except (ValueError,OSError,zipfile.BadZipFile) as exc:
        return {'eligible':False,'reason':'无法读取：'+str(exc),'results':[],
                'scope':'editor','text':text,'automatic_repair':False}


def detect_samples(store, limit=6):
    """Detect ordered pen strokes in a few representative glyphs, without a reference."""
    preferred = [c for c in '一十中水永春国心' if c in store.glyphs]
    chars = (preferred + [c for c in sorted(store.glyphs) if c not in preferred])[:max(1, min(6, limit))]
    results = []
    for char in chars:
        strokes = store.glyphs[char]
        ordered = bool(strokes) and all(len(s) >= 2 and
            all(math.isfinite(v) for p in s for v in p) and
            any(math.dist(a, b) > 0 for a, b in zip(s, s[1:])) for s in strokes)
        results.append({'char': char, 'strokes': len(strokes), 'has_stroke_order': ordered,
                        'verdict': 'pass' if ordered else 'fail'})
    passed = sum(r['has_stroke_order'] for r in results)
    return {'schema': 'gfont-stroke-samples/1', 'font': store.name, 'sha256': store.sha256,
            'scope': 'samples', 'characters': len(store.glyphs), 'audited': len(results),
            'requested': len(results), 'results': results,
            'counts': {'pass': passed, 'fail': len(results)-passed},
            'verdict': 'pass' if results and passed == len(results) else 'fail',
            'basis': 'source_pen_stroke_sequence', 'annotation_only': True,
            'blocks_use': False, 'automatic_repair': False,
            'manual_confirmation_required': False}


def glyphs_for(text, store):
    missing = ''.join(dict.fromkeys(c for c in text if c not in store.glyphs))
    if missing:raise ValueError('gfont 字库“' + store.name + '”缺字：' + missing)
    return {c: [[[x, -y] for x, y in s] for s in store.glyphs[c]] for c in set(text)}


# --------------------------------------------------------------------------- audit

def _normalised_truth(strokes):
    """makemeahanzi medians are y-up; flip so both sources share screen coordinates."""
    points = [p for stroke in strokes for p in stroke]
    x0 = min(p[0] for p in points); x1 = max(p[0] for p in points)
    y0 = min(p[1] for p in points); y1 = max(p[1] for p in points)
    scale = UNITS / max(x1 - x0, y1 - y0, 1.0)
    cx = (x0 + x1) / 2; cy = (y0 + y1) / 2
    return [[[500 + (x - cx) * scale, 500 - (y - cy) * scale] for x, y in stroke]
            for stroke in strokes]


def _reversed(stroke, guide):
    """Is this stroke drawn backwards, measured the way the generation gate does.

    ``lettering.validate`` resamples both polylines to 17 arc-length samples
    and calls a stroke reversed when the reversed order fits the reference
    better by 15 units.  The audit used to screen with a start-point proxy,
    which also flagged strokes that are merely displaced off the reference
    line - a font can fail the screen for strokes the gate would accept.  One
    measurement, one answer.
    """
    if len(stroke) < 2 or len(guide) < 2:
        return False
    mine = lettering._samples(stroke)
    ref = lettering._samples(guide)
    direct = sum(math.dist(p, q) for p, q in zip(mine, ref)) / len(mine)
    reverse = sum(math.dist(p, q) for p, q in zip(reversed(mine), ref)) / len(mine)
    return reverse + 15 < direct


@lru_cache(maxsize=1)
def _truth(graphics):
    rows = {}
    with open(graphics, encoding='utf-8') as stream:
        for line in stream:
            line = line.strip()
            if line:
                row = json.loads(line)
                rows[row['character']] = row['medians']
    return rows


def _percentile(values, q):
    if not values:
        return 0.0
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(len(ordered) * q))], 2)


def audit(store, graphics=None, limit=None, text=None):
    """Screen the original font geometry, returning every character and issue.

    ``text`` restricts the check to the requested characters, including missing
    glyphs. Without it all font glyphs are reported, including those without a
    reference. A geometric pass is not a manual confirmation of GF0023-2020.
    """
    from .gfont_rewrite import _assign, _orient_cost
    reference = str(graphics or ROOT / 'data/graphics.txt')
    truth = _truth(reference)
    chars = list(dict.fromkeys(text)) if text is not None else sorted(store.characters)
    if limit is not None:
        if limit <= 0:
            raise ValueError('抽样字数必须大于 0')
        chars = chars[:limit]
    starts, ends, order_cost, rows, issues = [], [], [], [], []
    reverses = point_over = audited = count_match = 0
    for char in chars:
        mine = store.glyphs.get(char)
        raw_ref = truth.get(char)
        row = {'char': char, 'strokes': len(mine) if mine else 0,
               'reference_strokes': len(raw_ref) if raw_ref else None,
               'verdict': 'pass', 'issues': [], 'mean_start': 0.0}

        def issue(code, reason, severity='fail', stroke=None):
            item = {'char': char, 'code': code, 'reason': reason, 'severity': severity}
            if stroke is not None:
                item['stroke'] = stroke
            row['issues'].append(item); issues.append(item)
            if severity == 'fail' or row['verdict'] == 'pass':
                row['verdict'] = severity

        if mine is None:
            issue('missing_glyph', '所选 gfont 字库缺字')
        elif raw_ref is None:
            issue('no_reference', '没有有序参考，笔顺待人工核对', 'unverified')
        else:
            audited += 1
            ref = _normalised_truth(raw_ref)
            if len(mine) != len(ref):
                issue('stroke_count', f'笔数不符：字体{len(mine)}，参考{len(ref)}')
            else:
                count_match += 1
                devs, end_devs = [], []
                for index, (stroke, guide) in enumerate(zip(mine, ref), 1):
                    if len(stroke) < 2 or any(not math.isfinite(v) for p in stroke for v in p):
                        issue('invalid_points', f'第{index}笔点列无效', stroke=index)
                        continue
                    if len(stroke) > 24:
                        point_over += 1
                        issue('point_budget', f'第{index}笔有{len(stroke)}点，生成时需简化至24点', 'warn', index)
                    start = math.dist(stroke[0], guide[0])
                    end = math.dist(stroke[-1], guide[-1])
                    devs.append(start); starts.append(start)
                    end_devs.append(end); ends.append(end)
                    if _reversed(stroke, guide):
                        reverses += 1
                        issue('reversed', f'第{index}笔方向疑似反向', stroke=index)
                if devs:
                    row['mean_start'] = round(sum(devs) / len(devs), 2)
                    order_cost.append(row['mean_start'])
                    row['start_p95'] = _percentile(devs, .95)
                    row['end_p95'] = _percentile(end_devs, .95)
                    for label, value in (('起笔', row['start_p95']), ('收笔', row['end_p95'])):
                        if value > 100:
                            issue('endpoint', f'{label}位置偏差 p95={value}，需逐笔复核',
                                  'fail' if value > 150 else 'warn')
                if all(len(s) >= 2 for s in mine):
                    order = _assign(mine, ref)
                    direct = sum(_orient_cost(s, r) for s, r in zip(mine, ref))
                    matched = sum(_orient_cost(mine[i], ref[j]) for j, i in enumerate(order))
                    changed = [j for j, i in enumerate(order) if i != j]
                    # A small alternate fit can be a style difference. Report a
                    # permutation only when it materially improves both endpoints.
                    if changed and direct - matched > 30 * len(changed):
                        row['suggested_order'] = [i + 1 for i in order]
                        issue('stroke_order', '疑似次序错位；参考位置对应原笔号：' +
                              '、'.join(str(i + 1) for i in order))
        rows.append(row)

    counts = {name: sum(r['verdict'] == name for r in rows)
              for name in ('pass', 'warn', 'fail', 'unverified')}
    verdict = ('fail' if counts['fail'] or (store.errors and text is None) else
               'warn' if counts['warn'] or counts['unverified'] or not audited else 'pass')
    return {
        'schema': 'gfont-audit/2', 'font': store.name, 'path': store.path, 'sha256': store.sha256,
        'scope': 'text' if text is not None else 'font', 'requested': len(chars),
        'characters': len(store.glyphs), 'audited': audited, 'reference': reference,
        'coverage_vs_reference': round(len(store.characters & set(truth)) / max(1, len(truth)), 4),
        'stroke_count_match': count_match, 'counts': counts, 'verdict': verdict,
        'metrics': {
            'start_p50': _percentile(starts, .5), 'start_p95': _percentile(starts, .95),
            'start_max': round(max(starts), 2) if starts else 0.0,
            'end_p50': _percentile(ends, .5), 'end_p95': _percentile(ends, .95),
            'order_cost_p50': _percentile(order_cost, .5), 'order_cost_p95': _percentile(order_cost, .95),
            'reversed_strokes': reverses, 'points_over_24': point_over,
            'start_over_150_ratio': round(sum(v > 150 for v in starts) / max(1, len(starts)), 4),
        },
        'results': rows, 'issues': issues, 'issue_count': len(issues),
        'parse_errors': list(store.errors),
        'worst': sorted(rows, key=lambda r: -r['mean_start'])[:10],
        'manual_confirmation': False,
    }
