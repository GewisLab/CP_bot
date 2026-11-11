import copy
import json
import math
import tempfile
import unittest
from pathlib import Path

from calibration_v2.artwork import bbox
from test_gfont import write_gfont
from writer3.manual_layout import apply_layout,drag_state,group_bounds
from writer3.moxing2 import convert_scene
from writer3.moxing2_testing import fixture
from writer3.poetry import compose,paths_for,poetry_setup,save_bundle
from writer3.text_flow import DEFAULT,arrange,center_on_paper,reset_positions,settings
from writer3.lettering_size import LetteringSizeError

ROOT=Path(__file__).resolve().parents[1]


def centers(work):
    groups={}
    for stroke in work['strokes']:
        if stroke['phase']=='text':groups.setdefault(stroke['char_index'],[]).extend(stroke['points'])
    boxes={i:bbox(points) for i,points in groups.items()}
    return {i:((b[0]+b[2])/2,(b[1]+b[3])/2) for i,b in boxes.items()}


class TextFlowTests(unittest.TestCase):
    def setUp(self):
        self.setup=poetry_setup();self.font=ROOT/'data/graphics.txt';self.text='春'*7
        self.scene=convert_scene(fixture(),self.text)
        self.base=compose(self.text,self.scene,self.setup,self.font)

    def arrange(self,orientation='horizontal',count=3,center=False,previous=None):
        return arrange(self.base,self.setup,previous,{'orientation':orientation,'per_line':count,'center':center})

    def test_default_vertical_auto_preserves_existing_coordinates(self):
        work=arrange(self.base,self.setup,None,DEFAULT)
        self.assertEqual(work['strokes'],self.base['strokes'])

    def test_horizontal_three_characters_read_left_to_right_then_down(self):
        work=self.arrange();p=centers(work)
        self.assertLess(p[0][0],p[1][0]);self.assertLess(p[1][0],p[2][0])
        self.assertAlmostEqual(p[0][1],p[2][1]);self.assertGreater(p[3][1],p[0][1])
        self.assertAlmostEqual(p[0][0],p[3][0]);self.assertGreater(p[6][1],p[3][1])

    def test_vertical_three_characters_read_down_then_right_to_left(self):
        work=self.arrange('vertical');p=centers(work)
        self.assertLess(p[0][1],p[1][1]);self.assertLess(p[1][1],p[2][1])
        self.assertAlmostEqual(p[0][0],p[2][0]);self.assertLess(p[3][0],p[0][0])
        self.assertAlmostEqual(p[0][1],p[3][1]);self.assertLess(p[6][0],p[3][0])

    def test_horizontal_short_last_row_is_centered(self):
        p=centers(self.arrange(center=True))
        self.assertAlmostEqual(p[6][0],(p[0][0]+p[2][0])/2)
        q=centers(self.arrange(center=False))
        self.assertAlmostEqual(q[6][0],q[0][0])

    def test_vertical_short_last_column_is_centered(self):
        p=centers(self.arrange('vertical',center=True))
        self.assertAlmostEqual(p[6][1],(p[0][1]+p[2][1])/2)
        q=centers(self.arrange('vertical',center=False))
        self.assertAlmostEqual(q[6][1],q[0][1])

    def test_one_and_large_explicit_counts_are_honored(self):
        p=centers(self.arrange(count=1));self.assertTrue(all(abs(c[0]-p[0][0])<1e-5 for c in p.values()))
        self.assertEqual(len(set(round(c[1],3) for c in p.values())),7)
        work=self.arrange(count=64);p=centers(work)
        self.assertTrue(all(abs(c[1]-p[0][1])<1e-5 for c in p.values()))
        self.assertTrue(work['lettering_size']['outside_paper'])

    def test_horizontal_auto_uses_available_paper_width(self):
        work=self.arrange(count=0);p=centers(work)
        self.assertLess(p[0][0],p[1][0]);self.assertGreater(p[6][1],p[0][1])
        box=group_bounds(work,'text')
        self.assertGreaterEqual(box[0],0);self.assertLessEqual(box[2],self.setup.area_width)

    def test_paper_center_moves_only_x_and_only_text(self):
        arranged=self.arrange();box=group_bounds(arranged,'text')
        work=center_on_paper(self.base,self.setup,arranged['manual_layout']);after=group_bounds(work,'text')
        self.assertAlmostEqual((after[0]+after[2])/2,self.setup.area_width/2)
        self.assertEqual(box[1::2],after[1::2])
        self.assertEqual([s for s in work['strokes'] if s['phase']=='painting'],[s for s in self.base['strokes'] if s['phase']=='painting'])

    def test_wide_row_keeps_chosen_size_without_deleting_strokes(self):
        work=self.arrange(count=4)
        self.assertEqual(work['text_flow_scale'],1.)
        self.assertEqual(work['lettering_size']['min_actual_mm'],[70.,70.])
        self.assertEqual([len(s['points']) for s in work['strokes']],[len(s['points']) for s in self.base['strokes']])
        self.assertEqual(work['scene'],self.scene)
        self.assertEqual(paths_for(work,self.setup,self.font),[s['points'] for s in work['strokes']])

    def test_drag_and_resize_keep_the_new_arrangement(self):
        work=self.arrange(center=True);state=work['manual_layout'];box=group_bounds(work,'text')
        w,h=box[2]-box[0],box[3]-box[1]
        state=drag_state(self.base,state,'text','resize',(-w*.2,-h*.2),self.setup)
        state=drag_state(self.base,state,'text','move',(5,5),self.setup)
        result=apply_layout(self.base,self.setup,state);p=centers(result)
        self.assertAlmostEqual(p[6][0],(p[0][0]+p[2][0])/2)
        self.assertEqual(result['manual_layout']['text_flow'],work['manual_layout']['text_flow'])

    def test_settings_export_and_recompose_restore_exact_points(self):
        work=self.arrange('vertical',3,True)
        with tempfile.TemporaryDirectory() as folder:
            report=save_bundle(work,folder,{})
            value=json.loads((Path(folder)/'手动布局.json').read_text('utf-8'))
            restored=compose(self.text,self.scene,self.setup,self.font,value)
            self.assertEqual(restored['strokes'],work['strokes'])
            self.assertEqual(report['generation']['manual_layout']['text_flow'],value['text_flow'])

    def test_reset_keeps_text_direction_and_alignment(self):
        work=self.arrange();state=drag_state(self.base,work['manual_layout'],'painting','move',(-10,-10),self.setup)
        moved=apply_layout(self.base,self.setup,state)
        reset=compose(self.text,self.scene,self.setup,self.font,reset_positions(moved))
        self.assertEqual(reset['manual_layout']['text_flow'],work['manual_layout']['text_flow'])
        self.assertEqual(reset['manual_layout']['painting']['offset_mm'],[0.,0.])

    def test_invalid_count_direction_and_center_are_rejected(self):
        for count in (-1,65,True,1.5,'3',float('nan')):
            with self.assertRaises(ValueError):settings({'per_line':count})
        with self.assertRaises(ValueError):settings({'orientation':'diagonal'})
        with self.assertRaises(ValueError):settings({'center':'yes'})

    def test_gfont_duplicate_vertices_and_original_order_are_preserved(self):
        source=[[(0,0),(10,10),(10,10),(80,20)],[(40,-20),(40,80)]]
        with tempfile.TemporaryDirectory() as folder:
            font=write_gfont(Path(folder)/'ordered.gfont',{'中':source})
            text='中'*7;scene=convert_scene(fixture(),text);base=compose(text,scene,self.setup,font)
            work=arrange(base,self.setup,None,{'orientation':'horizontal','per_line':4,'center':True})
            glyphs=[s for s in work['strokes'] if s['phase']=='text']
            self.assertEqual([s['order'] for s in glyphs],[1,2]*7)
            self.assertEqual([len(s['points']) for s in glyphs],[4,2]*7)
            for stroke in glyphs[::2]:self.assertEqual(stroke['points'][1],stroke['points'][2])
            ratios=[]
            for before,after in zip(base['strokes'],work['strokes']):
                if before['phase']=='text':
                    for a,b,c,d in zip(before['points'],before['points'][1:],after['points'],after['points'][1:]):
                        if math.dist(a,b):ratios.append(math.dist(c,d)/math.dist(a,b))
            self.assertTrue(all(abs(r-work['text_flow_scale'])<1e-4 for r in ratios))
            self.assertEqual(work['glyph_source_sha256'],base['glyph_source_sha256'])


if __name__=='__main__':unittest.main()
