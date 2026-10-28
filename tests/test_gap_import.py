import gzip
import hashlib
import struct
import tempfile
import unittest
from pathlib import Path

from writer3.gap_import import gap_scene
from writer3.image_import import convert_file
from writer3.poetry import compose, poetry_setup, save_bundle, validate_scene

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / 'examples/poetry/GAP导入样例.gap'


def fixture(records, version=2, name='测试画稿', extra=b'', reserved=b'\x00\x00'):
    data = struct.pack('>i', version)
    for value in ('id', name, '未命名'):
        # Java writeUTF encodes surrogate pairs separately and NUL as C0 80.
        units = value.encode('utf-16-be')
        value = ''.join(chr(struct.unpack_from('>H', units, i)[0]) for i in range(0, len(units), 2))
        value = value.encode('utf-8', errors='surrogatepass').replace(b'\x00', b'\xc0\x80')
        data += struct.pack('>H', len(value)) + value
    data += reserved + struct.pack('>i', len(records))
    for coords, flags in records:
        data += struct.pack('>i', len(coords)) + struct.pack(f'>{len(coords)}f', *coords)
        data += struct.pack('>i', len(flags)) + bytes(flags)
    return gzip.compress(data + extra)


class GapImportTests(unittest.TestCase):
    def test_real_gap_retains_every_record_curve_and_independent_start(self):
        scene, report = gap_scene(SAMPLE.read_bytes(), '')
        validate_scene(scene, '')
        self.assertEqual(report['original_records'], 45)
        self.assertEqual(report['original_subpaths'], 62)
        self.assertEqual(report['cubic_curves'], 1207)
        self.assertEqual(len(scene['paths']), 63)  # One long subpath needs an endpoint split.
        self.assertEqual(sum(c[0] == 'C' for p in scene['paths'] for c in p['commands']), 1207)
        self.assertEqual(sum(len(p['commands']) for p in scene['paths']), 1400)
        self.assertEqual(report['joined_gaps'], 0)

    def test_curves_and_disconnected_subpaths_keep_order_and_orientation(self):
        data = fixture([([0, 0, 1, 0, 2, 0, 3, 0, 10, 10, 13, 10], [0, 2, 0, 1])])
        scene, report = gap_scene(data, '')
        a, b = scene['paths']
        self.assertEqual([c[0] for c in a['commands']], ['M', 'C'])
        self.assertEqual([c[0] for c in b['commands']], ['M', 'L'])
        self.assertLess(a['commands'][1][-1], b['commands'][0][-1])
        delta = a['commands'][1][-2] - a['commands'][0][-2]
        self.assertAlmostEqual(a['commands'][1][1] - a['commands'][0][1], delta / 3, places=5)
        self.assertAlmostEqual(b['commands'][1][1] - b['commands'][0][1], delta, places=5)
        self.assertEqual(report['original_subpaths'], 2)

    def test_long_paths_split_at_existing_endpoints(self):
        points = [v for i in range(250) for v in (i, i % 2)]
        scene, _ = gap_scene(fixture([(points, [0] + [1] * 249)]), '')
        self.assertEqual(len(scene['paths']), 2)
        a, b = scene['paths']
        self.assertEqual(a['commands'][-1][-2:], b['commands'][0][-2:])
        self.assertEqual(sum(len(p['commands']) - 1 for p in scene['paths']), 249)
        validate_scene(scene, '')

    def test_real_import_exports_original_and_reimports_identical_paths(self):
        setup = poetry_setup(area_width=450, area_height=700)
        font = ROOT / 'data/graphics.txt'
        scene, report = convert_file(SAMPLE, '', setup, font)
        self.assertEqual(report['source_format'], 'gap')
        self.assertFalse(report['network_used'])
        self.assertTrue(report['quality']['adoptable'])
        work = compose('', scene, setup, font)
        self.assertEqual(work['paper_mm'], [450, 700])
        self.assertTrue(work['drawing_only'])
        with tempfile.TemporaryDirectory() as folder:
            one, two = Path(folder) / 'one', Path(folder) / 'two'
            save_bundle(work, one, report)
            save_bundle(work, two)
            self.assertEqual((two / '导入原图.gap').read_bytes(), SAMPLE.read_bytes())
            self.assertNotEqual(work['generation']['assets']['original_gap'], work['generation']['assets']['traced'])
            restored, _ = convert_file(two / '导入原图.gap', '', setup, font)
            self.assertEqual(scene, restored)
            self.assertEqual(report['source_sha256'], hashlib.sha256(SAMPLE.read_bytes()).hexdigest())

    def test_gap_can_keep_lettering(self):
        setup = poetry_setup()
        scene, report = convert_file(SAMPLE, '春', setup, ROOT / 'data/graphics.txt')
        work = compose('春', scene, setup, ROOT / 'data/graphics.txt')
        self.assertEqual(len(work['glyphs']), 1)
        self.assertEqual(scene['poem'], '春')
        self.assertTrue(report['quality']['adoptable'])

    def test_invalid_compression_version_header_and_trailing_data_are_errors(self):
        simple = [([0, 0, 10, 10], [0, 1])]
        for data in (b'not gap', gzip.compress(b'abc'), fixture(simple, version=99),
                     fixture(simple, reserved=b'\x00\x01'), fixture(simple, extra=b'extra'),
                     fixture(simple)[:-5]):
            with self.subTest(data=data[:12]), self.assertRaises(ValueError):
                gap_scene(data, '')

    def test_bad_coordinates_commands_and_empty_drawing_are_errors(self):
        for records in ([], [([0, 0, 10, 10], [0, 3])], [([0, 0, 10, 10], [1, 1])],
                        [([0, 0, 10, 10], [0, 2])], [([0, 0, float('nan'), 1], [0, 1])],
                        [([0, 0, 0, 0], [0, 1])], [([0, 0, 10], [0, 1])]):
            with self.subTest(records=records), self.assertRaises(ValueError):
                gap_scene(fixture(records), '')

    def test_modified_utf8_and_supplementary_names(self):
        for name in ('中文😀画稿', 'x\x00y'):
            data = fixture([([0, 0, 10, 10], [0, 1])], name=name)
            _, report = gap_scene(data, '')
            self.assertEqual(report['drawing_name'], name)


if __name__ == '__main__':
    unittest.main()
