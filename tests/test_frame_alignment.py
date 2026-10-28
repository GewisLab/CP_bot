import copy
import json
import tempfile
import unittest
from pathlib import Path

from calibration_v2.artwork import bbox
from test_gfont import write_gfont
from writer3.frame_alignment import set_alignment
from writer3.manual_layout import apply_layout,drag_state,frame_bounds,group_bounds,layout_state
from writer3.moxing2 import convert_scene
from writer3.moxing2_testing import fixture
from writer3.poetry import compose,paths_for,poetry_setup,save_bundle
from writer3.text_flow import arrange,center_on_paper,reset_positions
from writer3.lettering_size import cells_box

ROOT=Path(__file__).resolve().parents[1]


def ink(work,indices):
    return bbox([p for s in work['strokes'] if s['phase']=='text' and s['char_index'] in indices for p in s['points']])


class FrameAlignmentTests(unittest.TestCase):
    def setUp(self):
        self.setup=poetry_setup();self.font=ROOT/'data/graphics.txt';self.text='春'*7
        self.scene=convert_scene(fixture(),self.text)
        self.base=compose(self.text,self.scene,self.setup,self.font)
        self.both={'center_x':True,'center_y':True}

    def test_captures_current_frame_without_moving_or_resizing_it(self):
        state=drag_state(self.base,None,'text','move',(-10,10),self.setup)
        before=apply_layout(self.base,self.setup,state)
        after=set_alignment(self.base,self.setup,state,self.both)
        self.assertEqual(frame_bounds(after,'text'),frame_bounds(before,'text'))
        self.assertEqual([s for s in after['strokes'] if s['phase']=='painting'],[s for s in before['strokes'] if s['phase']=='painting'])

    def test_horizontal_short_row_is_centered_on_actual_frame(self):
        flow={'orientation':'horizontal','per_line':3,'center':False}
        old=arrange(self.base,self.setup,None,flow)
        work=set_alignment(self.base,self.setup,old['manual_layout'],self.both)
        frame=frame_bounds(work,'text');last=ink(work,[6])
        self.assertAlmostEqual((last[0]+last[2])/2,(frame[0]+frame[2])/2,places=5)
        self.assertEqual(frame,frame_bounds(old,'text'))

    def test_vertical_short_column_is_centered_on_actual_frame(self):
        flow={'orientation':'vertical','per_line':3,'center':False}
        old=arrange(self.base,self.setup,None,flow)
        work=set_alignment(self.base,self.setup,old['manual_layout'],self.both)
        frame=frame_bounds(work,'text');last=ink(work,[6])
        self.assertAlmostEqual((last[1]+last[3])/2,(frame[1]+frame[3])/2,places=5)
        self.assertEqual(frame,frame_bounds(old,'text'))

    def test_horizontal_reflow_replaces_stale_tall_frame_without_internal_shrink(self):
        work=set_alignment(self.base,self.setup,None,self.both,{'orientation':'horizontal','per_line':3,'center':False})
        frame=frame_bounds(work,'text');box=group_bounds(work,'text')
        self.assertGreater(frame[2]-frame[0],frame_bounds(self.base,'text')[2]-frame_bounds(self.base,'text')[0])
        self.assertEqual(frame,cells_box(work))
        self.assertAlmostEqual((box[0]+box[2])/2,(frame[0]+frame[2])/2,places=5)
        self.assertAlmostEqual((box[1]+box[3])/2,(frame[1]+frame[3])/2,places=5)
        self.assertEqual(work['text_frame_fit'],1.)
        self.assertGreaterEqual(min(work['lettering_size']['min_actual_mm']),60.)

    def test_horizontal_and_vertical_flags_are_independent(self):
        flow={'orientation':'horizontal','per_line':3,'center':False}
        work=set_alignment(self.base,self.setup,None,self.both,flow)
        top=set_alignment(self.base,self.setup,work['manual_layout'],{'center_x':True,'center_y':False},flow)
        self.assertEqual(frame_bounds(top,'text'),frame_bounds(work,'text'))
        self.assertAlmostEqual(group_bounds(top,'text')[1],frame_bounds(top,'text')[1],places=5)

    def test_change_flow_recomputes_container_and_contains_all_strokes(self):
        work=set_alignment(self.base,self.setup,None,self.both)
        updated=arrange(self.base,self.setup,work['manual_layout'],{'orientation':'horizontal','per_line':3,'center':False})
        self.assertNotEqual(frame_bounds(updated,'text'),frame_bounds(work,'text'))
        self.assertEqual(frame_bounds(updated,'text'),cells_box(updated))
        frame=frame_bounds(updated,'text')
        for s in updated['strokes']:
            if s['phase']=='text':
                for p in s['points']:
                    self.assertTrue(frame[0]-1e-5<=p[0]<=frame[2]+1e-5)
                    self.assertTrue(frame[1]-1e-5<=p[1]<=frame[3]+1e-5)

    def test_move_resize_and_paper_center_operate_on_the_container(self):
        work=set_alignment(self.base,self.setup,None,self.both,{'orientation':'horizontal','per_line':3,'center':False})
        frame=frame_bounds(work,'text');w,h=frame[2]-frame[0],frame[3]-frame[1]
        state=drag_state(self.base,work['manual_layout'],'text','resize',(-w*.2,-h*.2),self.setup)
        state=drag_state(self.base,state,'text','move',(-10,10),self.setup)
        moved=apply_layout(self.base,self.setup,state);scaled=frame_bounds(moved,'text')
        self.assertAlmostEqual(scaled[2]-scaled[0],w*state['text']['scale'],places=5)
        centered=center_on_paper(self.base,self.setup,state);box=frame_bounds(centered,'text')
        self.assertAlmostEqual((box[0]+box[2])/2,self.setup.area_width/2,places=5)
        self.assertAlmostEqual((group_bounds(centered,'text')[1]+group_bounds(centered,'text')[3])/2,(box[1]+box[3])/2,places=5)

    def test_export_recompose_and_execution_preserve_actual_frame_and_ink(self):
        work=set_alignment(self.base,self.setup,None,self.both,{'orientation':'horizontal','per_line':3,'center':False})
        with tempfile.TemporaryDirectory() as folder:
            save_bundle(work,folder,{})
            state=json.loads((Path(folder)/'手动布局.json').read_text('utf-8'))
            restored=compose(self.text,self.scene,self.setup,self.font,state)
            self.assertEqual(restored['strokes'],work['strokes'])
            self.assertEqual(restored['text_frame_bounds'],work['text_frame_bounds'])
            self.assertEqual(paths_for(restored,self.setup,self.font),[s['points'] for s in work['strokes']])

    def test_reset_preserves_alignment_and_container_definition(self):
        work=set_alignment(self.base,self.setup,None,self.both)
        state=reset_positions(work)
        self.assertEqual(state['text_frame'],work['manual_layout']['text_frame'])

    def test_new_generation_preferences_capture_valid_bounds_on_first_compose(self):
        state={'schema':'poetry-manual-layout/1','text_frame':self.both}
        work=compose(self.text,self.scene,self.setup,self.font,state)
        self.assertEqual(work['manual_layout']['text_frame']['bounds'],cells_box(self.base))

    def test_invalid_frame_rectangles_and_flags_are_rejected(self):
        for rect in ([0,0,0,10],[0,0,10,-1],[0,0,float('nan'),10]):
            with self.assertRaises(ValueError):layout_state({'schema':'poetry-manual-layout/1','text_frame':{'bounds':rect}})
        with self.assertRaises(ValueError):layout_state({'schema':'poetry-manual-layout/1','text_frame':{'center_x':'yes'}})

    def test_gfont_source_order_duplicate_vertices_and_source_scene_are_preserved(self):
        source=[[(0,0),(10,10),(10,10),(80,20)],[(40,-20),(40,80)]]
        with tempfile.TemporaryDirectory() as folder:
            font=write_gfont(Path(folder)/'ordered.gfont',{'中':source})
            text='中'*7;scene=convert_scene(fixture(),text);base=compose(text,scene,self.setup,font)
            work=set_alignment(base,self.setup,None,self.both,{'orientation':'horizontal','per_line':3,'center':False})
            glyphs=[s for s in work['strokes'] if s['phase']=='text']
            self.assertEqual([s['order'] for s in glyphs],[1,2]*7)
            self.assertEqual([len(s['points']) for s in glyphs],[4,2]*7)
            for s in glyphs[::2]:self.assertEqual(s['points'][1],s['points'][2])
            self.assertEqual(work['glyph_source_sha256'],base['glyph_source_sha256'])
            self.assertEqual(work['scene'],scene)


if __name__=='__main__':unittest.main()
