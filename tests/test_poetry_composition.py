from writer3.poetry55_testing import fixture_transport
import copy
import json
import unittest
from pathlib import Path

from calibration_v2.artwork import bbox
from writer3.poetry import (check_glyphs,compose,composition_context,integrated_frame,
                           layout_parameters,poetry_setup,validate_composition,validate_scene)
from writer3.poetry_ai import AISettings,generate_scene

ROOT=Path(__file__).resolve().parent.parent
GRAPHICS=ROOT/'data/graphics.txt'


class CompositionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.make_poetry_fusion_preview import fusion_ducks
        cls.scene=fusion_ducks();cls.setup=poetry_setup()
        cls.glyphs=check_glyphs(cls.scene['poem'],GRAPHICS)
        cls.context=composition_context(cls.scene['poem'],cls.setup,cls.glyphs)

    def test_reserved_rectangles_match_every_written_character_and_send_no_machine_values(self):
        work=compose(self.scene['poem'],self.scene,self.setup,GRAPHICS)
        x0,y0,scale=integrated_frame(layout_parameters(self.scene['poem'],self.setup,self.glyphs))
        for region in self.context['text_regions']:
            written=bbox([p for stroke in work['strokes'] if stroke.get('char_index')==region['index'] for p in stroke['points']])
            projected=[x0+region['bounds'][0]*scale,y0+region['bounds'][1]*scale,
                       x0+region['bounds'][2]*scale,y0+region['bounds'][3]*scale]
            for a,b in zip(written,projected):self.assertAlmostEqual(a,b,delta=.001)
        encoded=json.dumps(self.context)
        for forbidden in ('origin','up_z','down_z','write_feed','wco','api_key'):
            self.assertNotIn(forbidden,encoded)

    def test_fusion_uses_space_beside_text_and_keeps_glyphs_identical_to_legacy(self):
        old=json.loads((ROOT/'examples/poetry/春江水暖.scene.json').read_text(encoding='utf-8'))
        legacy=compose(old['poem'],old,self.setup,GRAPHICS)
        new=compose(self.scene['poem'],self.scene,self.setup,GRAPHICS)
        self.assertEqual([s for s in legacy['strokes'] if s['phase']=='text'],[s for s in new['strokes'] if s['phase']=='text'])
        text_bottom=max(p[1] for s in new['strokes'] if s['phase']=='text' for p in s['points'])
        self.assertTrue(any(p[1]<text_bottom-100 for s in new['strokes'] if s['phase']=='painting' for p in s['points']))
        self.assertTrue(all(0<=p[0]<=280 and 0<=p[1]<=500 for s in new['strokes'] for p in s['points']))

    def test_crossing_lines_and_curves_are_rejected_even_with_endpoints_outside_title(self):
        for commands in ([['M',350,450],['L',750,450]],
                         [['M',300,680],['C',430,320,650,320,800,680]]):
            bad=copy.deepcopy(self.scene);bad['paths'][0]['commands']=commands
            with self.assertRaisesRegex(ValueError,'题字留白区'):
                validate_composition(bad,self.context)
            with self.assertRaisesRegex(ValueError,'题字留白区'):
                compose(bad['poem'],bad,self.setup,GRAPHICS)

    def test_legacy_coordinate_limits_and_invalid_schema_still_rejected(self):
        scene=copy.deepcopy(self.scene);scene['schema']='poetry-scene/1'
        with self.assertRaisesRegex(ValueError,'1000×600'):validate_scene(scene,scene['poem'])
        scene['schema']='poetry-scene/3'
        with self.assertRaises(ValueError):validate_scene(scene,scene['poem'])

    def test_new_text_uses_42_frame_and_retries_without_replaying_rejected_draft(self):
        cfg=AISettings('http://localhost:9999/v1','fixture')
        scene=json.loads((ROOT/'examples/poetry/春江水暖.scene.json').read_text('utf-8'))
        bad=copy.deepcopy(scene);bad['description']='REJECTED_DRAFT_MARKER'
        bad['paths'][0]['commands'][0][1]=10
        calls=[]
        def response(settings,messages,left):
            calls.append(copy.deepcopy(messages))
            return json.dumps(bad if len(calls)==1 else scene)
        result,report=generate_scene(self.scene['poem'],cfg,design_context=self.context,transport=response)
        self.assertEqual(result,scene);self.assertEqual(report['attempts'],2)
        self.assertEqual(report['text_regions_sent'],0);self.assertEqual(report['composition_mode'],'stacked_legacy')
        for messages in calls:
            self.assertNotIn('layout_context',json.loads(messages[1]['content']))
            self.assertFalse(any(m['role']=='assistant' for m in messages))
        self.assertFalse(any(m['role']=='assistant' for m in calls[-1]))
        self.assertNotIn('REJECTED_DRAFT_MARKER',json.dumps(calls[-1]))

    def test_revision_preserves_canvas_and_rechecks_title_clearance(self):
        cfg=AISettings('http://localhost:9999/v1','fixture')
        revised=copy.deepcopy(self.scene);revised['description']='保留题字与柳枝布局，疏密呼应'
        result,report=generate_scene(self.scene['poem'],cfg,previous_scene=self.scene,
                                     instruction='减少水纹，保持字旁留白',design_context=self.context,
                                     transport=fixture_transport(revised))
        self.assertEqual(result,revised);self.assertTrue(report['old_scene_sent'])
        old=json.loads((ROOT/'examples/poetry/春江水暖.scene.json').read_text(encoding='utf-8'))
        with self.assertRaisesRegex(ValueError,'画框与schema'):
            generate_scene(self.scene['poem'],cfg,previous_scene=self.scene,instruction='调整水纹',
                           design_context=self.context,transport=fixture_transport(old))


if __name__=='__main__':unittest.main()
