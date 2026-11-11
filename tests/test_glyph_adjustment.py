import copy
import json
import tempfile
import unittest
from pathlib import Path

from test_gfont import write_gfont
from writer3.glyph_adjustment import drag,reset
from writer3.lettering_size import LetteringSizeError,assessment,validate
from writer3.manual_layout import apply_layout,drag_state,frame_bounds,layout_state
from writer3.moxing2 import convert_scene
from writer3.moxing2_testing import fixture
from writer3.poetry import compose,paths_for,poetry_setup,save_bundle
from writer3.text_flow import arrange,reset_positions

ROOT=Path(__file__).resolve().parents[1]


def glyph_strokes(work,index):
    return [s for s in work['strokes'] if s['phase']=='text' and s['char_index']==index]


class GlyphAdjustmentTests(unittest.TestCase):
    def setUp(self):
        self.setup=poetry_setup();self.font=ROOT/'data/graphics.txt';self.text='春春春'
        self.scene=convert_scene(fixture(),self.text);self.base=compose(self.text,self.scene,self.setup,self.font)

    def test_repeated_characters_are_indexed_independently(self):
        state=drag(self.base,None,1,'move',(-15,20),self.setup)
        work=apply_layout(self.base,self.setup,state)
        self.assertEqual(glyph_strokes(work,0),glyph_strokes(self.base,0))
        self.assertEqual(glyph_strokes(work,2),glyph_strokes(self.base,2))
        for a,b in zip(glyph_strokes(self.base,1),glyph_strokes(work,1)):
            for p,q in zip(a['points'],b['points']):
                self.assertAlmostEqual(q[0]-p[0],-15);self.assertAlmostEqual(q[1]-p[1],20)
        self.assertEqual([s for s in self.base['strokes'] if s['phase']=='painting'],[s for s in work['strokes'] if s['phase']=='painting'])

    def test_selected_glyph_resizes_uniformly_with_fixed_top_left(self):
        state=drag(self.base,None,1,'resize',(-10000,-10000),self.setup)
        work=apply_layout(self.base,self.setup,state)
        before=self.base['glyphs'][1]['cell_bounds'];after=work['glyphs'][1]['cell_bounds']
        for a,b in zip(before[:2],after[:2]):self.assertAlmostEqual(a,b)
        self.assertGreater(after[2]-after[0],0.);self.assertLess(after[2]-after[0],60.)
        self.assertAlmostEqual(after[2]-after[0],after[3]-after[1])
        self.assertEqual(glyph_strokes(work,0),glyph_strokes(self.base,0))
        self.assertEqual(glyph_strokes(work,2),glyph_strokes(self.base,2))

    def test_global_and_per_glyph_scales_can_both_shrink_below_60(self):
        state=drag_state(self.base,None,'text','resize',(-10000,-10000),self.setup)
        state=drag(self.base,state,1,'resize',(-10000,-10000),self.setup)
        work=apply_layout(self.base,self.setup,state)
        self.assertTrue(assessment(work)['passed'])
        row=assessment(work)['characters'][1]
        self.assertLess(min(row['width_mm'],row['height_mm']),60.)

    def test_glyph_drag_delta_is_in_paper_mm_after_group_scaling(self):
        state=drag_state(self.base,None,'text','resize',(-10000,-10000),self.setup)
        before=apply_layout(self.base,self.setup,state)
        state=drag(self.base,state,1,'move',(-10,15),self.setup)
        after=apply_layout(self.base,self.setup,state)
        a=before['glyphs'][1]['cell_bounds'];b=after['glyphs'][1]['cell_bounds']
        self.assertAlmostEqual(b[0]-a[0],-10);self.assertAlmostEqual(b[1]-a[1],15)
        self.assertEqual(glyph_strokes(before,0),glyph_strokes(after,0))

    def test_glyph_motion_and_enlargement_can_extend_beyond_paper(self):
        state=drag(self.base,None,1,'move',(-10000,-10000),self.setup)
        state=drag(self.base,state,1,'resize',(10000,10000),self.setup)
        work=apply_layout(self.base,self.setup,state);b=work['glyphs'][1]['cell_bounds']
        self.assertLess(b[0],0);self.assertLess(b[1],0)
        self.assertTrue(work['lettering_size']['outside_paper'])
        validate(work,self.setup)

    def test_moving_one_glyph_outside_original_group_does_not_shift_other_glyphs(self):
        state=drag(self.base,None,2,'move',(-100,0),self.setup)
        work=apply_layout(self.base,self.setup,state)
        self.assertEqual(glyph_strokes(work,0),glyph_strokes(self.base,0))
        self.assertEqual(glyph_strokes(work,1),glyph_strokes(self.base,1))
        self.assertLess(frame_bounds(work,'text')[0],frame_bounds(self.base,'text')[0])

    def test_whole_group_move_keeps_individual_offsets(self):
        state=drag(self.base,None,1,'move',(-15,20),self.setup)
        before=apply_layout(self.base,self.setup,state)
        state=drag_state(self.base,state,'text','move',(-10,10),self.setup)
        after=apply_layout(self.base,self.setup,state)
        for a,b in zip(before['strokes'],after['strokes']):
            if a['phase']=='text':
                for p,q in zip(a['points'],b['points']):self.assertAlmostEqual(q[0]-p[0],-10);self.assertAlmostEqual(q[1]-p[1],10)
            else:self.assertEqual(a,b)

    def test_reset_one_keeps_the_other_glyph_adjustment(self):
        state=drag(self.base,None,0,'move',(-10,10),self.setup)
        state=drag(self.base,state,1,'move',(-15,20),self.setup)
        before=apply_layout(self.base,self.setup,state)
        work=reset(self.base,self.setup,state,0)
        self.assertEqual(glyph_strokes(work,0),glyph_strokes(self.base,0))
        self.assertEqual(glyph_strokes(work,1),glyph_strokes(before,1))
        self.assertEqual(reset(self.base,self.setup,state)['strokes'],self.base['strokes'])

    def test_overall_reset_removes_per_character_adjustments(self):
        state=drag(self.base,None,1,'move',(-15,20),self.setup)
        work=apply_layout(self.base,self.setup,state)
        self.assertIsNone(reset_positions(work))

    def test_layout_export_and_recompose_keep_glyph_edits_exactly(self):
        state=drag(self.base,None,1,'move',(-15,20),self.setup)
        state=drag(self.base,state,2,'resize',(-10000,-10000),self.setup)
        work=apply_layout(self.base,self.setup,state)
        with tempfile.TemporaryDirectory() as folder:
            save_bundle(work,folder,{})
            restored=compose(self.text,self.scene,self.setup,self.font,json.loads((Path(folder)/'手动布局.json').read_text('utf-8')))
            self.assertEqual(restored['strokes'],work['strokes'])
            self.assertEqual(paths_for(restored,self.setup,self.font),[s['points'] for s in work['strokes']])

    def test_reflow_preserves_indexed_edits(self):
        state=drag(self.base,None,1,'move',(-15,20),self.setup)
        work=arrange(self.base,self.setup,state,{'orientation':'horizontal','per_line':2,'center':True})
        self.assertEqual(work['manual_layout']['glyph_edits'],state['glyph_edits'])
        self.assertTrue(assessment(work)['passed'])

    def test_group_resize_anchors_the_edited_union_top_left(self):
        state=drag(self.base,None,2,'move',(-100,0),self.setup)
        before=apply_layout(self.base,self.setup,state);box=frame_bounds(before,'text')
        state=drag_state(self.base,state,'text','resize',(-10000,-10000),self.setup)
        after=apply_layout(self.base,self.setup,state);new=frame_bounds(after,'text')
        self.assertAlmostEqual(box[0],new[0]);self.assertAlmostEqual(box[1],new[1])
        self.assertTrue(assessment(after)['passed'])

    def test_reset_at_small_group_scale_keeps_group_size(self):
        state=layout_state();state['text']['scale']=.5
        state['glyph_edits']={str(i):{'offset_mm':[0,0],'scale':2.} for i in range(3)}
        before=apply_layout(self.base,self.setup,state)
        work=reset(self.base,self.setup,state,1)
        self.assertTrue(assessment(work)['passed'])
        self.assertEqual(glyph_strokes(before,0),glyph_strokes(work,0))
        self.assertEqual(glyph_strokes(before,2),glyph_strokes(work,2))
        self.assertEqual(assessment(work)['characters'][1]['width_mm'],35.)

    def test_invalid_indices_are_rejected_and_small_imported_scales_are_allowed(self):
        for edits in ({'x':{}},{'01':{}},{'64':{}},{'1':{'scale':float('nan')}}):
            with self.assertRaises(ValueError):layout_state({'schema':'poetry-manual-layout/1','glyph_edits':edits})
        state=layout_state();state['glyph_edits']={'1':{'offset_mm':[0,0],'scale':.1}}
        work=apply_layout(self.base,self.setup,state)
        self.assertEqual(assessment(work)['characters'][1]['width_mm'],7.)
        state['glyph_edits']={'8':{'offset_mm':[0,0],'scale':1}}
        with self.assertRaises(ValueError):apply_layout(self.base,self.setup,state)

    def test_gfont_vertices_duplicates_and_stroke_order_remain_intact(self):
        source=[[(0,0),(10,10),(10,10),(80,20)],[(40,-20),(40,80)]]
        with tempfile.TemporaryDirectory() as folder:
            font=write_gfont(Path(folder)/'source.gfont',{'中':source});scene=convert_scene(fixture(),'中中中')
            base=compose('中中中',scene,self.setup,font)
            state=drag(base,None,1,'move',(-15,20),self.setup);state=drag(base,state,1,'resize',(-10000,-10000),self.setup)
            work=apply_layout(base,self.setup,state)
            self.assertEqual([s['order'] for s in work['strokes'] if s['phase']=='text'],[1,2]*3)
            self.assertEqual([len(s['points']) for s in work['strokes']],[len(s['points']) for s in base['strokes']])
            self.assertEqual(glyph_strokes(work,1)[0]['points'][1],glyph_strokes(work,1)[0]['points'][2])
            self.assertEqual(work['glyph_source_sha256'],base['glyph_source_sha256'])


if __name__=='__main__':unittest.main()
