import ast
import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from writer3 import poetry, gfont_source
from writer3.brush import BrushProfile
from writer3.v12_features import pressure_profiles
from test_gfont import write_gfont

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT.parent/'测试v5/源码'


class Version12Tests(unittest.TestCase):
    def scene(self,text='中中'):
        return {'schema':'poetry-scene/1','poem':text,'description':'测试配画',
                'paths':[{'label':'山线','commands':[['M',100,200],['L',300,100],['L',600,300]]},
                         {'label':'水线','commands':[['M',100,450],['L',800,450]]},
                         {'label':'远山','commands':[['M',400,100],['L',800,200]]}]}

    @unittest.skipUnless((BASELINE/'writer3/poetry_workflow.py').is_file(), '需要仓库外测试v5历史原件')
    def test_baseline_image_prompt_trace_and_quality_are_preserved(self):
        for name in ('poetry_trace.py','poetry_machine.py','poetry_quality.py','poetry_outline.py'):
            self.assertEqual((ROOT/'writer3'/name).read_text('utf-8-sig'),(BASELINE/'writer3'/name).read_text('utf-8-sig'),name)
        def nodes(path):
            tree = ast.parse(path.read_text('utf-8-sig'))
            return {n.name:ast.dump(n,include_attributes=False) for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
        before = nodes(BASELINE/'writer3/poetry_workflow.py')
        after = nodes(ROOT/'writer3/poetry_workflow.py')
        for name in before:
            if name != 'generate':
                self.assertEqual(before[name],after[name],name)

    @unittest.skipUnless((BASELINE/'writer3/poetry.py').is_file(), '需要仓库外测试v5历史原件')
    def test_builtin_composition_is_identical_to_553(self):
        spec = importlib.util.spec_from_file_location('writer3.baseline_poetry',BASELINE/'writer3/poetry.py')
        baseline = importlib.util.module_from_spec(spec);spec.loader.exec_module(baseline)
        scene = json.loads((ROOT/'examples/poetry/春江水暖_融合.scene.json').read_text('utf-8'))
        setup = poetry.poetry_setup()
        old = baseline.compose(scene['poem'],scene,setup,ROOT/'data/graphics.txt')
        new = poetry.compose(scene['poem'],scene,setup,ROOT/'data/graphics.txt')
        self.assertEqual(old['strokes'],new['strokes'])
        self.assertEqual(old['composition'],new['composition'])

    def test_gfont_keeps_every_vertex_and_stroke_in_order(self):
        source = [[(0,0),(10,10),(10,10),(80,20)],[(40,-20),(40,80)]]
        with tempfile.TemporaryDirectory() as temp:
            path = write_gfont(Path(temp)/'test.gfont',{'中':source})
            store = gfont_source.load(path)
            work = poetry.compose('中中',self.scene(),poetry.poetry_setup(),path)
            first = [s for s in work['strokes'] if s.get('char_index')==0]
            second = [s for s in work['strokes'] if s.get('char_index')==1]
            self.assertEqual([len(s['points']) for s in first],[4,2])
            self.assertEqual([s['order'] for s in first],[1,2])
            self.assertEqual(first[0]['points'][1],first[0]['points'][2])
            ratios=[]
            for src,dst in zip(store.glyphs['中'],first):
                for a,b,c,d in zip(src,src[1:],dst['points'],dst['points'][1:]):
                    import math
                    if math.dist(a,b)>0:ratios.append(math.dist(c,d)/math.dist(a,b))
            self.assertLess(max(ratios)-min(ratios),.0001)
            self.assertEqual([len(s['points']) for s in second],[4,2])

    def test_brush_profiles_keep_xy_and_painting_constant(self):
        work = poetry.compose('中中',self.scene(),poetry.poetry_setup(),ROOT/'data/graphics.txt')
        before = copy.deepcopy(work)
        profile = BrushProfile(low_height=.2,middle_height=.3,high_height=.4)
        profiles = pressure_profiles(work,profile)
        self.assertEqual(before,work)
        self.assertEqual(len(profiles),len(work['strokes']))
        heights=[]
        for stroke,p in zip(work['strokes'],profiles):
            if stroke['phase']=='painting':self.assertNotIn('heights_mm',p)
            else:
                self.assertEqual(len(p['heights_mm']),len(stroke['points']))
                heights.extend(p['heights_mm'])
        self.assertTrue(all(.2<=h<=.4 for h in heights))
        self.assertGreater(max(heights)-min(heights),.01)
        self.assertEqual(len(pressure_profiles(work,profile,True)),sum(s.get('char_index')==0 for s in work['strokes']))

    def test_unconfigured_brush_is_rejected(self):
        with self.assertRaises(ValueError):pressure_profiles({'strokes':[]},BrushProfile())

    def test_builtin_font_persists_as_portable_key_instead_of_extraction_path(self):
        work=poetry.compose('中中',self.scene(),poetry.poetry_setup(),ROOT/'data/graphics.txt')
        saved=json.loads(json.dumps(work))
        self.assertEqual(saved['glyph_source'],'builtin')
        restored=poetry.compose(saved['input'],saved['scene'],poetry.poetry_setup(),saved['glyph_source'])
        self.assertEqual(restored['strokes'],work['strokes'])


if __name__=='__main__':unittest.main()
