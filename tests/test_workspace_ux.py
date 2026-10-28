import copy
import json
import tempfile
import unittest
from pathlib import Path

from writer3.line_editor import LineEditor
from writer3.manual_layout import group_bounds
from writer3.poetry import compose, poetry_setup, paths_for, save_bundle
from writer3.text_replacement import replace_text
from writer3.trajectory import empty_scene
from test_font_replacement import font_file

ROOT=Path(__file__).resolve().parents[1]


def drawing():
    value=empty_scene()
    value['paths']=[{'label':'山/1','commands':[['M',100,300],['L',500,300],['L',900,300]]},
                    {'label':'鸟/1','commands':[['M',500,100],['L',500,500]]}]
    return value


class WorkspaceGeometryTests(unittest.TestCase):
    def test_cut_projects_to_line_and_keeps_both_halves_with_undo(self):
        model=LineEditor(drawing());model.cut([350,302],5)
        self.assertEqual(len(model.scene['paths']),3)
        self.assertEqual(model.scene['paths'][0]['commands'][-1],['L',350,300])
        self.assertEqual(model.scene['paths'][1]['commands'][0],['M',350,300])
        self.assertEqual(model.scene['paths'][2],drawing()['paths'][1])
        model.undo();self.assertEqual(model.scene,drawing())
        model.redo();self.assertEqual(len(model.scene['paths']),3)

    def test_erase_removes_only_inside_segments_and_respects_selection(self):
        model=LineEditor(drawing());model.selection={0}
        model.erase_box([400,250,600,350])
        self.assertEqual([p['commands'][-1] for p in model.scene['paths'][:2]], [['L',400,300],['L',900,300]])
        self.assertEqual(model.scene['paths'][1]['commands'][0],['M',600,300])
        self.assertEqual(model.scene['paths'][2],drawing()['paths'][1])

    def test_erase_without_selection_and_erase_all_are_undoable(self):
        model=LineEditor(drawing());model.erase_box([400,250,600,350])
        self.assertEqual(len(model.scene['paths']),4)
        model.erase_box([0,0,1000,600]);self.assertEqual(model.scene['paths'],[])
        model.undo();self.assertEqual(len(model.scene['paths']),4)

    def test_integrate_reverses_endpoints_and_does_not_connect_far_paths(self):
        scene=drawing();scene['paths']=[
            {'label':'山/1','commands':[['M',100,100],['L',200,100]]},
            {'label':'山/2','commands':[['M',300,100],['L',200,100]]},
            {'label':'鸟/1','commands':[['M',500,100],['L',600,100]]}]
        model=LineEditor(scene);model.selection={0,1,2};model.consolidate(0,.6)
        self.assertEqual(len(model.scene['paths']),2)
        self.assertEqual(model.scene['paths'][0]['commands'],[['M',100,100],['L',300,100]])
        model.undo();self.assertEqual(model.scene,scene)

    def test_custom_rotation_rejects_invalid_transform_without_mutation(self):
        model=LineEditor(drawing());model.selection={0,1};model.transform(degrees=12.5)
        self.assertNotEqual(model.scene,drawing())
        before=copy.deepcopy(model.scene)
        with self.assertRaises(ValueError):model.transform(degrees=float('nan'))
        self.assertEqual(model.scene,before)


class TextReplacementTests(unittest.TestCase):
    def setUp(self):
        self.setup=poetry_setup();self.font=ROOT/'data/graphics.txt'
        scene=drawing();scene['poem']='春江'
        self.work=compose('春江',scene,self.setup,self.font)

    def assert_painting_retained(self,old,new):
        for a,b in zip(group_bounds(old,'painting'),group_bounds(new,'painting')):
            self.assertAlmostEqual(a,b,places=2)

    def test_text_replacement_preserves_painting_and_reloads_identical_geometry(self):
        original=copy.deepcopy(self.work)
        result=replace_text(self.work,self.setup,self.font,'江水暖')
        self.assertEqual(result['input'],'江水暖');self.assertEqual(self.work,original)
        self.assert_painting_retained(self.work,result)
        rebuilt=compose(result['input'],result['scene'],self.setup,self.font,result['manual_layout'])
        self.assertEqual(result['strokes'],rebuilt['strokes'])

    def test_clear_then_add_text_retains_drawing_placement(self):
        pure=replace_text(self.work,self.setup,self.font,'')
        self.assertTrue(pure['drawing_only']);self.assertFalse(pure['glyphs'])
        self.assert_painting_retained(self.work,pure)
        restored=replace_text(pure,self.setup,self.font,'春江')
        self.assertEqual(restored['title'],'春江');self.assert_painting_retained(pure,restored)

    def test_integrated_source_normalizes_without_changing_drawing_aspect(self):
        scene=json.loads((ROOT/'examples/poetry/春江水暖_融合.scene.json').read_text('utf-8'))
        old=compose(scene['poem'],scene,self.setup,self.font)
        new=replace_text(old,self.setup,self.font,'春江')
        self.assert_painting_retained(old,new)
        self.assertTrue(new['lettering_size']['passed'])

    def test_missing_glyph_and_invalid_text_preserve_input_work(self):
        old=copy.deepcopy(self.work)
        with tempfile.TemporaryDirectory() as folder:
            font=font_file(Path(folder)/'only-spring.gfont','春')
            with self.assertRaises(ValueError):replace_text(self.work,self.setup,font,'春江')
        with self.assertRaises(ValueError):replace_text(self.work,self.setup,self.font,'abc')
        self.assertEqual(self.work,old)

    def test_painting_only_paths_match_saved_painting_exactly(self):
        paths=paths_for(self.work,self.setup,self.font,painting_only=True)
        self.assertEqual(paths,[p['points'] for p in self.work['strokes'] if p['phase']=='painting'])
        self.assertLess(len(paths),len(paths_for(self.work,self.setup,self.font)))
        with tempfile.TemporaryDirectory() as folder:
            save_bundle(self.work,folder)
            saved=json.loads((Path(folder)/'artwork.json').read_text('utf-8'))
            self.assertEqual(paths_for(saved,self.setup,self.font,painting_only=True),paths)
