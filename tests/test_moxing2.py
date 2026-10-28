import ast
import copy
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

from writer3 import moxing2, moxing2_engine as engine
from writer3.poetry import compose, poetry_setup
from writer3.poetry_ai import AISettings, generate_scene
from writer3.poetry_media import ImageSettings, WorkflowStore

ROOT = Path(__file__).resolve().parents[1]


def fixture():
    return {'title': '春山', 'concept': '山水留白', 'strokes': [
        {'name': '山', 'd': 'M 60 550 C 220 110 580 110 900 550', 'pressure': .65, 'speed': .7},
        {'name': '水', 'd': 'M 60 750 Q 460 680 920 750', 'pressure': .2, 'speed': .8},
        {'name': '岸', 'd': 'M 120 890 L 880 890', 'pressure': .5, 'speed': .8}]}


class Moxing2Tests(unittest.TestCase):
    def setUp(self):
        self.settings = AISettings('http://localhost/v1', 'fixture')
        self.source = fixture()

    def generate(self, **kwargs):
        kwargs.setdefault('transport', lambda *a: json.dumps(self.source, ensure_ascii=False))
        return generate_scene('春', self.settings, mode='moxing2', **kwargs)

    @unittest.skipUnless((ROOT.parent/'版本来源/墨行AI2.0/design.py.original').is_file(), '缺少仓库外墨行AI2.0历史原件，未执行逐字比对')
    def test_original_prompt_schema_and_generation_functions_are_verbatim(self):
        def nodes(path):
            tree = ast.parse(path.read_text('utf-8'))
            result = {}
            for n in tree.body:
                key = n.name if isinstance(n, ast.FunctionDef) else n.targets[0].id if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) else ''
                if key in ('SYSTEM', 'SCHEMA', 'parse_scene', 'flatten', 'validate_scene', 'design'):
                    result[key] = ast.dump(n, include_attributes=False)
            return result
        original = ROOT.parent/'版本来源/墨行AI2.0/design.py.original'
        self.assertEqual(nodes(original), nodes(ROOT/'writer3/moxing2_engine.py'))
        self.assertEqual(nodes(original), nodes(ROOT.parent/'moxing_ai/design.py'))

    def test_q_and_c_convert_exactly_with_uniform_scale(self):
        scene = moxing2.convert_scene(self.source, '春')
        self.assertEqual([p['label'] for p in scene['paths']], ['山', '水', '岸'])
        self.assertEqual(scene['paths'][0]['commands'][0], ['M', 258, 327.5])
        cubic = scene['paths'][1]['commands'][1]
        for t in (0, .2, .5, .8, 1):
            a = (60, 750); q = (460, 680); end = (920, 750)
            source = [(1-t)**2*a[k]+2*(1-t)*t*q[k]+t*t*end[k] for k in (0, 1)]
            start = scene['paths'][1]['commands'][0][1:]
            converted = [(1-t)**3*start[k]+3*(1-t)**2*t*cubic[1+k]+3*(1-t)*t*t*cubic[3+k]+t**3*cubic[5+k] for k in (0, 1)]
            for k in (0, 1): self.assertAlmostEqual(converted[k], source[k]*.55+(225 if k==0 else 25))

    def test_closed_path_gets_one_explicit_closing_segment(self):
        self.source['strokes'][2]['d'] = 'M 120 890 L 500 800 L 880 890 Z'
        scene = moxing2.convert_scene(self.source, '春')
        commands = scene['paths'][2]['commands']
        self.assertEqual(commands[-1], ['L', *commands[0][1:]])
        self.assertEqual(len(commands), 4)

    def test_direct_generation_keeps_source_and_original_prompt(self):
        transport = Mock(return_value=json.dumps(self.source))
        scene, report = self.generate(transport=transport, moxing_complexity='细致')
        self.assertEqual(transport.call_count, 1)
        messages = transport.call_args.args[1]
        self.assertEqual(messages[0]['content'], engine.SYSTEM)
        self.assertIn('70–110', messages[1]['content'])
        self.assertEqual(report['moxing_scene'], self.source)
        self.assertFalse(report['brush_parameters']['applied_to_machine'])
        self.assertEqual(report['generation_mode'], 'moxing2')
        self.assertEqual(report['scene_sha256'], moxing2.scene_fingerprint(scene))
        self.assertTrue(report['quality']['adoptable'])

    def test_fresh_generation_does_not_send_old_source_or_revision(self):
        old, previous_report = self.generate()
        seen = []
        def transport(settings, messages, left):
            seen.extend(messages)
            return json.dumps(self.source)
        _, report = self.generate(transport=transport, avoid_scene=old, previous_report=previous_report)
        self.assertNotIn('上一版配画', seen[1]['content'])
        self.assertFalse(report['old_scene_sent'])
        self.assertFalse(report['quality']['adoptable'])
        self.assertIn('recycled', [i['code'] for i in report['quality']['issues']])

    def test_format_repair_uses_original_single_repair_flow(self):
        transport = Mock(side_effect=['not json', json.dumps(self.source)])
        _, report = self.generate(transport=transport)
        self.assertEqual(report['attempts'], 2)
        self.assertIn('上次方案存在以下问题', transport.call_args.args[1][1]['content'])
        self.assertEqual(transport.call_args.args[1][0]['content'], engine.SYSTEM)

    def test_revision_carries_original_source_only_when_explicit(self):
        old, report = self.generate()
        transport = Mock(return_value=json.dumps(self.source))
        _, revised = self.generate(transport=transport, previous_scene=old, previous_report=report, instruction='减少水纹')
        prompt = transport.call_args.args[1][1]['content']
        self.assertIn('减少水纹', prompt)
        self.assertIn('上一版配画', prompt)
        self.assertIn(self.source['strokes'][1]['d'], prompt)
        self.assertTrue(revised['old_scene_sent'])

    def test_revision_requires_matching_original_source(self):
        old, report = self.generate()
        transport = Mock()
        with self.assertRaisesRegex(ValueError, '原始墨行配画'):
            self.generate(transport=transport, previous_scene=old, instruction='减少水纹')
        changed = copy.deepcopy(report)
        changed['moxing_scene']['strokes'][0]['d'] = 'M 60 550 L 900 500'
        with self.assertRaisesRegex(ValueError, '不一致'):
            self.generate(transport=transport, previous_scene=old, previous_report=changed, instruction='减少水纹')
        transport.assert_not_called()

    def test_cancel_before_call_sends_nothing(self):
        cancel = threading.Event(); cancel.set(); transport = Mock()
        with self.assertRaisesRegex(ValueError, '取消'): self.generate(cancel=cancel, transport=transport)
        transport.assert_not_called()

    def test_cancel_during_call_does_not_return_late_result(self):
        cancel = threading.Event()
        def transport(*args):
            cancel.set()
            return json.dumps(self.source)
        with self.assertRaisesRegex(ValueError, '取消'): self.generate(cancel=cancel, transport=transport)

    def test_timeout_does_not_return_late_result(self):
        def transport(*args):
            time.sleep(.15)
            return json.dumps(self.source)
        with self.assertRaisesRegex(ValueError, '时间|超时'): self.generate(budget=.02, transport=transport)

    def test_invalid_paths_are_rejected_after_one_repair(self):
        self.source['strokes'][0]['d'] = 'M 60 550 A 10 20 0 0 1 300 600'
        transport = Mock(return_value=json.dumps(self.source))
        with self.assertRaisesRegex(ValueError, '仅包含'): self.generate(transport=transport)
        self.assertEqual(transport.call_count, 2)

    def test_workbench_limits_reject_nonfinite_pressure_and_overlong_path(self):
        self.source['strokes'][0]['pressure'] = float('nan')
        with self.assertRaises(ValueError): moxing2.convert_scene(self.source, '春')
        self.source = fixture()
        self.source['strokes'][0]['d'] = 'M 60 550 '+'L 900 550 '*201
        with self.assertRaisesRegex(ValueError, '200'): moxing2.convert_scene(self.source, '春')

    def test_mode_and_complexity_persist_without_changing_old_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'workflow.json'
            store = WorkflowStore(path)
            self.assertEqual(store.value['mode'], 'text')
            store.save('moxing2', ImageSettings(), AISettings(), 1.2, '简练')
            restored = WorkflowStore(path)
            self.assertEqual(restored.value['mode'], 'moxing2')
            self.assertEqual(restored.value['moxing_complexity'], '简练')

    def test_workbench_composition_keeps_original_glyph_strokes(self):
        scene, report = self.generate()
        setup = poetry_setup(); font = ROOT/'data/graphics.txt'
        before = compose('春', scene, setup, font)
        source = copy.deepcopy(self.source)
        self.source['strokes'][0]['d'] = 'M 60 550 C 220 100 580 120 900 550'
        revised, _ = self.generate(previous_scene=scene, previous_report=report, instruction='调整山势')
        after = compose('春', revised, setup, font)
        self.assertEqual([s for s in before['strokes'] if s['phase']=='text'],
                         [s for s in after['strokes'] if s['phase']=='text'])
        self.assertEqual([s['label'] for s in after['strokes'] if s['phase']=='painting'], [s['name'] for s in source['strokes']])


if __name__ == '__main__': unittest.main()
