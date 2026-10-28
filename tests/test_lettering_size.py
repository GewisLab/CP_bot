import copy
import json
import tempfile
import unittest
from pathlib import Path

from writer3.frame_alignment import set_alignment
from writer3.lettering_size import LetteringSizeError,assessment,cells_box,compose_saved,validate
from writer3.manual_layout import apply_layout,drag_state,frame_bounds,layout_state
from writer3.moxing2 import convert_scene
from writer3.moxing2_testing import fixture
from writer3.poetry import compose,paths_for,poetry_setup,save_bundle
from writer3.text_flow import arrange

ROOT=Path(__file__).resolve().parents[1]


class LetteringSizeTests(unittest.TestCase):
    def setUp(self):
        self.setup=poetry_setup();self.font=ROOT/'data/graphics.txt';self.text='春'*7
        self.scene=convert_scene(fixture(),self.text);self.base=compose(self.text,self.scene,self.setup,self.font)

    def test_reflow_discards_oversized_cached_frame_without_internal_font_shrink(self):
        state=layout_state();state['text_frame']={'bounds':[0,0,260,480],'center_x':True,'center_y':True}
        work=set_alignment(self.base,self.setup,state,{'center_x':True,'center_y':True},
                           {'orientation':'horizontal','per_line':3,'center':False})
        self.assertEqual(frame_bounds(work,'text'),cells_box(work))
        self.assertLess(frame_bounds(work,'text')[3]-frame_bounds(work,'text')[1],300.)
        self.assertEqual(work['text_frame_fit'],1.)
        self.assertGreaterEqual(min(assessment(work)['min_actual_mm']),60.)

    def test_drag_cannot_shrink_below_60_in_either_orientation(self):
        for orientation in ('horizontal','vertical'):
            work=arrange(self.base,self.setup,None,{'orientation':orientation,'per_line':3,'center':True})
            state=drag_state(self.base,work['manual_layout'],'text','resize',(-10000,-10000),self.setup)
            result=apply_layout(self.base,self.setup,state)
            self.assertTrue(assessment(result)['passed'])
            self.assertAlmostEqual(min(assessment(result)['min_actual_mm']),60.,places=5)

    def test_four_characters_fit_by_reducing_gap_not_font_below_minimum(self):
        work=arrange(self.base,self.setup,None,{'orientation':'horizontal','per_line':4,'center':False})
        self.assertAlmostEqual(min(assessment(work)['min_actual_mm']),60.,places=5)
        frame=frame_bounds(work,'text');self.assertLessEqual(frame[2]-frame[0],260.+1e-5)

    def test_impossible_row_preserves_source_and_reports_required_space(self):
        before=copy.deepcopy(self.base)
        with self.assertRaisesRegex(LetteringSizeError,'420×60'):
            arrange(self.base,self.setup,None,{'orientation':'horizontal','per_line':7,'center':True})
        self.assertEqual(self.base,before)

    def test_imported_direct_scale_cannot_bypass_minimum(self):
        state=layout_state();state['text']['scale']=.1
        with self.assertRaisesRegex(LetteringSizeError,'60×60'):compose(self.text,self.scene,self.setup,self.font,state)

    def test_paths_and_export_reject_tampered_undersized_cells(self):
        work=copy.deepcopy(self.base)
        box=work['glyphs'][0]['cell_bounds'];box[2]=box[0]+59.9
        with self.assertRaises(LetteringSizeError):paths_for(work,self.setup,self.font)
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(LetteringSizeError):save_bundle(work,folder,{})

    def test_legacy_tiny_scale_recovers_valid_cells_and_preserves_painting(self):
        state=layout_state();state['text']['scale']=.2
        state['painting']['offset_mm']=[-10,-10]
        work=compose_saved(self.text,self.scene,self.setup,self.font,state)
        self.assertTrue(work['lettering_size']['passed']);self.assertIn('layout_recovery',work)
        self.assertEqual(work['manual_layout']['painting'],state['painting'])
        self.assertEqual(work['layout_recovery']['previous_manual_layout'],state)

    def test_legacy_impossible_row_is_explicitly_recovered_to_automatic(self):
        state=layout_state();state['text_flow']={'orientation':'horizontal','per_line':7,'center':True}
        work=compose_saved(self.text,self.scene,self.setup,self.font,state)
        self.assertTrue(work['lettering_size']['passed'])
        self.assertIn('自动竖排',work['layout_recovery']['message'])

    def test_export_reports_every_character_cell_and_reimports_exactly(self):
        state=drag_state(self.base,None,'text','resize',(-10000,-10000),self.setup)
        work=apply_layout(self.base,self.setup,state)
        with tempfile.TemporaryDirectory() as folder:
            report=save_bundle(work,folder,{})
            self.assertTrue(report['lettering_size']['passed'])
            self.assertEqual(len(report['lettering_size']['characters']),7)
            saved=json.loads((Path(folder)/'手动布局.json').read_text('utf-8'))
            restored=compose(self.text,self.scene,self.setup,self.font,saved)
            self.assertEqual(work['strokes'],restored['strokes'])

    def test_single_stroke_character_keeps_full_cell_without_deforming_shape(self):
        scene=convert_scene(fixture(),'一');work=compose('一',scene,self.setup,self.font)
        state=drag_state(work,None,'text','resize',(-10000,-10000),self.setup)
        resized=apply_layout(work,self.setup,state)
        self.assertGreaterEqual(min(assessment(resized)['min_actual_mm']),60.)
        self.assertEqual([len(s['points']) for s in work['strokes']],[len(s['points']) for s in resized['strokes']])

    def test_equal_area_thin_cell_fails_both_side_length_requirement(self):
        work=copy.deepcopy(self.base);b=work['glyphs'][-1]['cell_bounds']
        work['glyphs'][-1]['cell_bounds']=[b[0],b[1],b[0]+120.,b[1]+30.]
        with self.assertRaisesRegex(LetteringSizeError,'第7字'):validate(work)


if __name__=='__main__':unittest.main()
