"""gfont single-line source: parsing, stroke splitting, audit and lettering contract."""
import io
import json
import struct
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from pathlib import Path
from unittest import mock

from writer3 import gfont_source

ROOT = Path(__file__).resolve().parent.parent
GRAPHICS = ROOT / 'data/graphics.txt'


def write_gfont(path, glyphs, broken=None, version=5):
    """Build a minimal valid .gfont: 8-byte header + metadata block + ZIP."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        for char, strokes in glyphs.items():
            points, flags = [], []
            for stroke in strokes:
                for index, (x, y) in enumerate(stroke):
                    points.append((x, y))
                    flags.append(0 if index == 0 else 1)
            body = struct.pack('>H', ord(char))
            body += struct.pack('>i', len(points) * 2)
            body += struct.pack('>%df' % (len(points) * 2), *[v for p in points for v in p])
            body += struct.pack('>i', len(points)) + bytes(flags)
            archive.writestr(str(ord(char)), body)
        for name, blob in (broken or {}).items():
            archive.writestr(name, blob)
    path.write_bytes(struct.pack('>ii', version, 48) + bytes(48) + buffer.getvalue())
    return path


def truth_strokes(char):
    with open(GRAPHICS, encoding='utf-8') as stream:
        for line in stream:
            line = line.strip()
            if line:
                row = json.loads(line)
                if row['character'] == char:
                    return row['medians']
    raise AssertionError('字库缺少测试字：' + char)


class GfontParseTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.base = Path(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def test_roundtrip_stroke_split(self):
        path = write_gfont(self.base / 'tiny.gfont', {'一': [[(0, 0), (100, 0)]],
                                                      '中': [[(-20, 0), (0, 0)], [(0, -80), (0, 80)]]})
        store = gfont_source.load(path)
        self.assertEqual(store.version, 5)
        self.assertEqual(len(store.glyphs), 2)
        self.assertEqual(len(store.glyphs['一']), 1)
        self.assertEqual(len(store.glyphs['中']), 2)
        # 归一化后最长边为 900，且围绕 500 居中（此例竖画为最长边）
        points = [p for stroke in store.glyphs['中'] for p in stroke]
        self.assertAlmostEqual(max(p[1] for p in points) - min(p[1] for p in points), 900, places=3)
        self.assertAlmostEqual((max(p[0] for p in points) + min(p[0] for p in points)) / 2, 500, places=3)

    def test_bad_version_is_rejected(self):
        path = self.base / 'bad.gfont'
        path.write_bytes(struct.pack('>ii', 4, 0) + bytes(4))
        with self.assertRaises(ValueError):
            gfont_source.load(path)

    def test_verified_versions_parse(self):
        """v3/v5/v6/v7 的条目布局一致，只是头部元数据不同，都应可读。"""
        for version in gfont_source.SUPPORTED_VERSIONS:
            path = write_gfont(self.base / f'v{version}.gfont',
                               {'一': [[(0, 0), (100, 0)]]}, version=version)
            store = gfont_source.load(path)
            self.assertEqual(store.version, version)
            self.assertIn('一', store.glyphs)

    def test_broken_entry_is_reported_not_fatal(self):
        """单个坏字形只能进 errors，不能拖垮整库。"""
        path = write_gfont(self.base / 'partial.gfont', {'一': [[(0, 0), (100, 0)]]},
                           broken={'20013': b'\x00\x00\x10'})
        store = gfont_source.load(path)
        self.assertIn('一', store.glyphs)
        self.assertEqual(len(store.errors), 1)
        self.assertEqual(store.errors[0]['entry'], '20013')

    def test_audit_matches_native_order(self):
        """把参考中线直接写成单线字库，审核必须判为笔数一致、偏差接近零。"""
        glyphs = {}
        for char in ('一', '中', '春'):
            glyphs[char] = [[(x, -y) for x, y in stroke] for stroke in truth_strokes(char)]
        path = write_gfont(self.base / 'native.gfont', glyphs)
        report = gfont_source.audit(gfont_source.load(path), GRAPHICS)
        self.assertEqual(report['audited'], 3)
        self.assertEqual(report['stroke_count_match'], 3)
        self.assertEqual(report['metrics']['reversed_strokes'], 0)
        self.assertLess(report['metrics']['start_p95'], 30)
        self.assertIn(report['verdict'], ('pass', 'warn'))

    def test_audit_detects_missing_stroke(self):
        strokes = truth_strokes('中')
        path = write_gfont(self.base / 'short.gfont',
                           {'中': [[(x, -y) for x, y in stroke] for stroke in strokes[:-1]]})
        report = gfont_source.audit(gfont_source.load(path), GRAPHICS)
        self.assertEqual(report['metrics'], report['metrics'])          # metrics 仍返回
        self.assertEqual(report['verdict'], 'fail')
        self.assertTrue(any(row['code'] == 'stroke_count' for row in report['issues']))

    def test_selection_roundtrip(self):
        path = write_gfont(self.base / 'pick.gfont', {'一': [[(0, 0), (100, 0)]]})
        config = self.base / 'gfont.json'
        original = gfont_source.config_path()
        gfont_source.set_config(config)
        try:
            self.assertIsNone(gfont_source.selection())
            gfont_source.choose(path, fallback=True)
            self.assertIsNotNone(gfont_source.selection())
            self.assertTrue(gfont_source.settings()['fallback'])
            gfont_source.choose(None, enabled=False)
            self.assertIsNone(gfont_source.selection())
            self.assertFalse(gfont_source.settings()['enabled'])
        finally:
            gfont_source.set_config(original)

    def test_audit_detects_swapped_parallel_strokes(self):
        strokes = truth_strokes('王')
        strokes[0], strokes[2] = strokes[2], strokes[0]
        path = write_gfont(self.base / 'swapped.gfont',
                           {'王': [[(x, -y) for x, y in stroke] for stroke in strokes]})
        report = gfont_source.audit(gfont_source.load(path))
        self.assertEqual(report['verdict'], 'fail')
        self.assertIn('stroke_order', [r['code'] for r in report['issues']])
        self.assertEqual(report['results'][0]['suggested_order'], [3, 2, 1, 4])

    def test_audit_reports_reversed_stroke_number(self):
        strokes = truth_strokes('中')
        strokes[-1] = list(reversed(strokes[-1]))
        path = write_gfont(self.base / 'reverse.gfont',
                           {'中': [[(x, -y) for x, y in stroke] for stroke in strokes]})
        report = gfont_source.audit(gfont_source.load(path))
        reversed_issues = [r for r in report['issues'] if r['code'] == 'reversed']
        self.assertEqual(report['verdict'], 'fail')
        self.assertEqual(reversed_issues[0]['stroke'], len(strokes))

    def test_text_audit_lists_missing_characters_once(self):
        path = write_gfont(self.base / 'tiny.gfont', {'一': [[(0, 0), (100, 0)]]})
        report = gfont_source.audit(gfont_source.load(path), text='一中中')
        self.assertEqual(report['requested'], 2)
        self.assertEqual(report['verdict'], 'fail')
        self.assertEqual(report['counts']['fail'], 1)
        self.assertEqual(report['results'][1]['issues'][0]['code'], 'missing_glyph')

    def test_font_without_reference_is_never_passed(self):
        path = write_gfont(self.base / 'unknown.gfont', {'A': [[(0, 0), (100, 0)]]})
        report = gfont_source.audit(gfont_source.load(path))
        self.assertEqual(report['audited'], 0)
        self.assertEqual(report['verdict'], 'warn')
        self.assertEqual(report['counts']['unverified'], 1)
        self.assertFalse(report['manual_confirmation'])

    def test_report_keeps_all_issues_beyond_sixty(self):
        store = gfont_source.Store('', 'unknown', '', 5,
                {chr(c): [[[0, 0], [100, 0]]] for c in range(32, 100)}, 68, ())
        report = gfont_source.audit(store)
        self.assertEqual(len(report['issues']), 68)
        self.assertEqual(len(report['results']), 68)

    def test_invalid_stroke_flags_are_rejected(self):
        blob = struct.pack('>Hi4fi', ord('中'), 4, 0, 0, 100, 100, 2) + bytes([1, 2])
        path = write_gfont(self.base / 'flags.gfont', {'一': [[(0, 0), (100, 0)]]},
                           broken={str(ord('中')): blob})
        store = gfont_source.load(path)
        self.assertNotIn('中', store.glyphs)
        self.assertIn('标记无效', store.errors[0]['reason'])
        self.assertEqual(gfont_source.audit(store)['verdict'], 'fail')

    def test_initial_selection_is_gfont_without_mixing(self):
        path = write_gfont(self.base / 'first.gfont', {'一': [[(0, 0), (100, 0)]]})
        original = gfont_source.config_path()
        gfont_source.set_config(self.base / 'first.json')
        try:
            with mock.patch.object(gfont_source, 'listing', return_value=[{'path': str(path), 'name': path.stem}]):
                gfont_source.initialize()
            self.assertEqual(gfont_source.selection().path, str(path))
            self.assertFalse(gfont_source.settings()['fallback'])
            path.write_bytes(b'broken')
            with self.assertRaisesRegex(ValueError, '无法读取'):
                gfont_source.selection()
        finally:gfont_source.set_config(original)

    def test_editor_annotations_preserve_repeats_punctuation_and_line_breaks(self):
        path=write_gfont(self.base/'editor.gfont',{'一':[[(0,0),(100,0)]]})
        report=gfont_source.annotate_text(gfont_source.load(path),'一一，\n中')
        self.assertEqual([r['char'] for r in report['results']],list('一一，\n中'))
        self.assertEqual([r['status'] for r in report['results']],['readable','readable','ignored','ignored','missing'])
        self.assertFalse(report['eligible'])
        self.assertEqual(report['missing'],['中'])
        self.assertFalse(report['automatic_repair'])

    def test_font_screen_uses_editor_glyphs_without_loading_the_whole_font(self):
        path=write_gfont(self.base/'screen.gfont',{'一':[[(0,0),(100,0)]],'中':[[(5,5)]]})
        with mock.patch.object(gfont_source,'load',side_effect=AssertionError('菜单不应全库加载')):
            self.assertTrue(gfont_source.screen_file(path,'一，\n')['eligible'])
            self.assertFalse(gfont_source.screen_file(path,'一中')['eligible'])
            self.assertFalse(gfont_source.screen_file(path,'𠮷')['eligible'])

    def test_missing_gfont_is_detected_before_model_request(self):
        from writer3.v12_features import VersionFeatures
        path = write_gfont(self.base / 'short.gfont', {'一': [[(0, 0), (100, 0)]]})
        app = SimpleNamespace(selected_font=str(path))
        with self.assertRaisesRegex(ValueError, '缺字'):
            VersionFeatures.prepare_font(app,'春江水暖')


class GfontLetteringTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        base = Path(cls.folder.name)
        cls.glyphs = {char: [[(x, -y) for x, y in stroke] for stroke in truth_strokes(char)]
                      for char in '春江水暖'}
        cls.path = write_gfont(base / 'letters.gfont', cls.glyphs)
        cls.store = gfont_source.load(cls.path)
        from writer3 import lettering
        from writer3.poetry import check_glyphs
        cls.text = '春江水暖'
        glyphs = check_glyphs(cls.text, GRAPHICS)
        cls.reference = glyphs
        cls.guides = {g['char']: g for g in lettering.guides(cls.text, glyphs)}

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_four_styles_pass_lettering_contract(self):
        from writer3 import gfont_styles, lettering
        for style in ('kaishu', 'xingkai', 'lishu', 'xingshu'):
            rows = [gfont_styles.character(c, style, self.guides[c], store=self.store)[0]
                    for c in self.text]
            font = {'schema': lettering.SCHEMA_V3, 'poem': self.text, 'font_type': style,
                    'characters': rows, 'reviews': {},
                    'reference_glyphs_sha256': lettering.digest(
                        {c: self.reference[c] for c in set(self.text)}),
                    'glyph_basis': {'family': 'gfont: test', 'contains_stroke_order': True,
                                    'sha256': self.store.sha256},
                    'glyph_basis_resolved_sha256': self.store.sha256}
            lettering.validate(font, self.text, self.reference)
            for row in rows:
                self.assertGreaterEqual(len(row['strokes']), 1)
                for stroke in row['strokes']:
                    self.assertGreaterEqual(len(stroke['widths']), 2)
                    self.assertLessEqual(len(stroke['widths']), 32)
                    self.assertGreaterEqual(len(stroke['commands']), 2)

    def test_original_points_preserved_for_all_styles_including_long_stroke(self):
        from writer3 import gfont_styles, lettering
        points=[[50+i*9, 450+(i%3)*20] for i in range(90)]
        store=gfont_source.Store('test','original','long-stroke',5,{'永':[points]},1,())
        guide={'index':0,'char':'永','strokes':[]}
        first=None
        for style in ('kaishu','xingkai','lishu','xingshu'):
            row,_=gfont_styles.character('永',style,guide,store=store)
            self.assertEqual(row['strokes'][0]['commands'],[['M',*points[0]]]+[['L',*p] for p in points[1:]])
            self.assertEqual(lettering.curve(row['strokes'][0]['commands'],None),points)
            self.assertEqual((row['scale'],row['dx'],row['dy']),(1.0,0.0,0.0))
            self.assertIsNone(row['strokes'][0]['connector'])
            if first is None:first=row
            else:self.assertEqual(row,first)

    def test_widths_are_strictly_increasing(self):
        from writer3 import gfont_styles
        for char in self.text:
            row, _ = gfont_styles.character(char, 'kaishu', self.guides[char], store=self.store)
            for stroke in row['strokes']:
                positions = [t for t, _ in stroke['widths']]
                self.assertEqual(positions, sorted(positions))
                self.assertAlmostEqual(positions[0], 0.0, places=6)
                self.assertAlmostEqual(positions[-1], 1.0, places=6)

    def test_inserted_brush_tip_changes_ends_not_body(self):
        """笔锋必须体现在起收笔，而不是把整笔均匀加粗。"""
        from writer3 import gfont_styles
        row, _ = gfont_styles.character('春', 'kaishu', self.guides['春'], store=self.store)
        stroke = max(row['strokes'], key=lambda s: len(s['widths']))
        widths = [w for _, w in stroke['widths']]
        self.assertGreater(max(widths[1:-1]), widths[0])
        self.assertGreater(max(widths[1:-1]), widths[-1])

    def test_missing_character_raises(self):
        from writer3 import gfont_styles
        guide = dict(self.guides['春'])
        guide['char'] = '龍'
        with self.assertRaises(ValueError):
            gfont_styles.character('龍', 'kaishu', guide, store=self.store)

    def test_source_stroke_count_is_used_without_normative_comparison(self):
        from writer3 import gfont_styles
        guide = dict(self.guides['春'])
        guide['strokes'] = guide['strokes'][:-1]
        row, _ = gfont_styles.character('春', 'kaishu', guide, store=self.store)
        self.assertEqual(len(row['strokes']), len(self.store.glyphs['春']))

    def test_cache_key_depends_on_font_fingerprint(self):
        from writer3 import gfont_styles
        first = gfont_styles.cache_key('春', 'kaishu', self.guides['春'], self.store)
        other = gfont_source.Store(path='x', name='other', sha256='0' * 64, version=5,
                                   glyphs=self.store.glyphs, strokes=0, errors=())
        second = gfont_styles.cache_key('春', 'kaishu', self.guides['春'], other)
        self.assertNotEqual(first, second)






if __name__ == '__main__':
    unittest.main()
