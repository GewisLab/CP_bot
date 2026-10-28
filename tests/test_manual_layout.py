import copy
import json
import math
import tempfile
import unittest
from pathlib import Path

from writer3.manual_layout import apply_layout,drag_state,group_bounds,layout_state
from writer3.moxing2 import convert_scene
from writer3.moxing2_testing import fixture
from writer3.poetry import compose,paths_for,poetry_setup,save_bundle
from test_gfont import write_gfont

ROOT=Path(__file__).resolve().parents[1]


class ManualLayoutTests(unittest.TestCase):
    def setUp(self):
        self.setup=poetry_setup();self.font=ROOT/'data/graphics.txt'
        self.scene=convert_scene(fixture(),'春')
        self.base=compose('春',self.scene,self.setup,self.font)

    def test_identity_preserves_every_point_and_source(self):
        result=apply_layout(self.base,self.setup,layout_state())
        self.assertEqual(result['strokes'],self.base['strokes'])
        self.assertEqual(result['scene'],self.scene)

    def test_groups_move_independently_in_paper_millimetres(self):
        state=drag_state(self.base,None,'text','move',(-20,40),self.setup)
        result=apply_layout(self.base,self.setup,state)
        for before,after in zip(self.base['strokes'],result['strokes']):
            if before['phase']=='painting':self.assertEqual(before,after)
            else:
                self.assertEqual(before['order'],after['order'])
                self.assertEqual(len(before['points']),len(after['points']))
                for a,b in zip(before['points'],after['points']):
                    self.assertAlmostEqual(b[0]-a[0],-20)
                    self.assertAlmostEqual(b[1]-a[1],40)

    def test_resize_preserves_aspect_ratio_and_top_left(self):
        box=group_bounds(self.base,'painting');w,h=box[2]-box[0],box[3]-box[1]
        state=drag_state(self.base,None,'painting','resize',(-w*.3,-h*.3),self.setup)
        result=apply_layout(self.base,self.setup,state);after=group_bounds(result,'painting')
        self.assertAlmostEqual(state['painting']['scale'],.7)
        self.assertEqual(box[:2],after[:2])
        self.assertAlmostEqual((after[2]-after[0])/w,(after[3]-after[1])/h)
        self.assertEqual([s for s in result['strokes'] if s['phase']=='text'],[s for s in self.base['strokes'] if s['phase']=='text'])

    def test_large_drag_clamps_to_actual_paper(self):
        for delta in ((-10000,-10000),(10000,10000)):
            state=drag_state(self.base,None,'painting','move',delta,self.setup)
            result=apply_layout(self.base,self.setup,state);box=group_bounds(result,'painting')
            self.assertGreaterEqual(box[0],0);self.assertGreaterEqual(box[1],0)
            self.assertLessEqual(box[2],self.setup.area_width);self.assertLessEqual(box[3],self.setup.area_height)

    def test_huge_resize_clamps_and_negative_resize_stays_positive(self):
        for delta in ((-10000,-10000),(10000,10000)):
            state=drag_state(self.base,None,'text','resize',delta,self.setup)
            self.assertGreater(state['text']['scale'],0)
            result=apply_layout(self.base,self.setup,state);box=group_bounds(result,'text')
            self.assertLessEqual(box[2],self.setup.area_width)
            self.assertLessEqual(box[3],self.setup.area_height)

    def test_repeated_drags_use_one_baseline_without_compound_drift(self):
        state=drag_state(self.base,None,'painting','move',(-10,-10),self.setup)
        state=drag_state(self.base,state,'painting','move',(10,10),self.setup)
        result=apply_layout(self.base,self.setup,state)
        self.assertEqual(result['strokes'],self.base['strokes'])
        with self.assertRaisesRegex(ValueError,'重复缩放'):apply_layout(result,self.setup,state)

    def test_manual_state_round_trips_through_recompose_and_machine_paths(self):
        state=drag_state(self.base,None,'text','move',(-20,40),self.setup)
        work=compose('春',self.scene,self.setup,self.font,state)
        saved=json.loads(json.dumps(work))
        restored=compose(saved['input'],saved['scene'],self.setup,saved['glyph_source'],saved['manual_layout'])
        self.assertEqual(work['strokes'],restored['strokes'])
        self.assertEqual(paths_for(restored,self.setup,self.font),[s['points'] for s in work['strokes']])
        self.assertEqual(paths_for(restored,self.setup,self.font,True),[s['points'] for s in work['strokes'] if s.get('char_index')==0])

    def test_export_includes_layout_and_transformed_preview_artwork(self):
        state=drag_state(self.base,None,'text','move',(-20,40),self.setup)
        work=compose('春',self.scene,self.setup,self.font,state)
        with tempfile.TemporaryDirectory() as folder:
            report=save_bundle(work,folder,{'mode':'test'})
            target=Path(folder)
            self.assertEqual(json.loads((target/'手动布局.json').read_text('utf-8')),state)
            self.assertEqual(report['generation']['manual_layout'],state)
            artifact=json.loads((target/'artwork.json').read_text('utf-8'))
            self.assertEqual(artifact['strokes'],work['strokes'])
            self.assertTrue((target/'作品预览.png').is_file())
            save_bundle(self.base,folder,report['generation'])
            self.assertFalse((target/'手动布局.json').exists())
            self.assertNotIn('manual_layout',self.base['generation'])

    def test_invalid_states_and_out_of_bounds_are_rejected(self):
        for scale in (0,-1,float('inf'),float('nan'),True):
            state=layout_state();state['text']['scale']=scale
            with self.assertRaises(ValueError):apply_layout(self.base,self.setup,state)
        state=layout_state();state['painting']['offset_mm']=[10000,0]
        with self.assertRaisesRegex(ValueError,'超出可写区'):apply_layout(self.base,self.setup,state)

    def test_source_font_vertices_remain_in_order_after_scaling(self):
        box=group_bounds(self.base,'text');w,h=box[2]-box[0],box[3]-box[1]
        state=drag_state(self.base,None,'text','resize',(-w*.4,-h*.4),self.setup)
        result=apply_layout(self.base,self.setup,state)
        ratios=[]
        for before,after in zip(self.base['strokes'],result['strokes']):
            self.assertEqual(len(before['points']),len(after['points']))
            if before['phase']=='text':
                self.assertEqual(before['order'],after['order'])
                for a,b,c,d in zip(before['points'],before['points'][1:],after['points'],after['points'][1:]):
                    if math.dist(a,b):ratios.append(math.dist(c,d)/math.dist(a,b))
        self.assertTrue(all(abs(r-state['text']['scale'])<1e-4 for r in ratios))
        self.assertGreaterEqual(min(result['lettering_size']['min_actual_mm']),60.)

    def test_single_horizontal_glyph_can_move_and_resize(self):
        work=copy.deepcopy(self.base)
        for stroke in work['strokes']:
            if stroke['phase']=='text':
                for p in stroke['points']:p[1]=20.
        state=drag_state(work,None,'text','resize',(-10,0),self.setup)
        result=apply_layout(work,self.setup,state)
        self.assertGreater(state['text']['scale'],0)
        ys=[p[1] for s in result['strokes'] if s['phase']=='text' for p in s['points']]
        self.assertLess(max(ys)-min(ys),1e-5)
        self.assertGreaterEqual(min(result['lettering_size']['min_actual_mm']),60.)

    def test_gfont_duplicate_vertices_and_source_stroke_order_survive_transform(self):
        source=[[(0,0),(10,10),(10,10),(80,20)],[(40,-20),(40,80)]]
        with tempfile.TemporaryDirectory() as folder:
            font=write_gfont(Path(folder)/'ordered.gfont',{'中':source})
            scene=convert_scene(fixture(),'中中');base=compose('中中',scene,self.setup,font)
            box=group_bounds(base,'text');w,h=box[2]-box[0],box[3]-box[1]
            state=drag_state(base,None,'text','resize',(-w*.2,-h*.2),self.setup)
            work=apply_layout(base,self.setup,state)
            text=[s for s in work['strokes'] if s['phase']=='text']
            self.assertEqual([s['order'] for s in text],[1,2,1,2])
            self.assertEqual([len(s['points']) for s in text],[4,2,4,2])
            self.assertEqual(text[0]['points'][1],text[0]['points'][2])
            self.assertEqual(text[2]['points'][1],text[2]['points'][2])
            self.assertEqual(work['glyph_source_sha256'],base['glyph_source_sha256'])


if __name__=='__main__':unittest.main()
