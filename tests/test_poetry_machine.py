import copy
import unittest
from collections import Counter
from writer3.poetry_machine import machine_issues,image_regions
from writer3.poetry_trace import join_touching_lines,trace_image,prune_terminal_spurs
import numpy as np
from writer3.poetry55_testing import fixture_image
from writer3.poetry import validate_composition


class MachineDrawingTests(unittest.TestCase):
    def test_subscale_spur_cleanup_keeps_main_line_isolated_eye_and_closed_loop(self):
        mask=np.zeros((24,35),bool);mask[10,2:23]=True;mask[8:11,12]=True;mask[18,3]=True
        mask[16,25:31]=True;mask[21,25:31]=True;mask[16:22,25]=True;mask[16:22,30]=True
        cleaned,report=prune_terminal_spurs(mask,3)
        self.assertTrue(cleaned[10,2:23].all());self.assertTrue(cleaned[18,3]);self.assertTrue(np.array_equal(cleaned[16:22,25:31],mask[16:22,25:31]))
        self.assertFalse(cleaned[8,12]);self.assertTrue(mask[8,12]);self.assertGreater(report['removed_skeleton_pixels'],0)
    def test_joining_existing_junctions_preserves_every_edge_and_separate_marks(self):
        lines=[[[0,0],[1,0]],[[1,0],[2,0]],[[1,0],[1,1]],[[10,10],[11,10]]]
        before=copy.deepcopy(lines)
        def edges(paths):
            return Counter(tuple(sorted((tuple(a),tuple(b)))) for p in paths for a,b in zip(p,p[1:]))
        joined=join_touching_lines(lines)
        self.assertEqual(edges(joined),edges(lines));self.assertLess(len(joined),len(lines));self.assertEqual(lines,before)
        self.assertTrue(any(p in ([[10,10],[11,10]],[[11,10],[10,10]]) for p in joined))

    def test_actual_millimetres_flag_tiny_marks_and_sustained_narrow_spacing(self):
        scene={'paths':[{'commands':[['M',0,0],['L',100,0]]},
                        {'commands':[['M',0,2],['L',100,2]]},
                        {'commands':[['M',200,200],['L',201,200]]}]}
        before=copy.deepcopy(scene);issues,metrics=machine_issues(scene,.25,1.2)
        self.assertIn('subscale_spacing',{i['code'] for i in issues});self.assertEqual(metrics['short_strokes'],1)
        self.assertEqual(scene,before)
        _,larger=machine_issues(scene,2,1.2)
        self.assertEqual(larger['short_strokes'],0);self.assertEqual(larger['close_parallel_paths'],0)

    def test_connected_crossings_are_not_reported_as_parallel_density(self):
        scene={'paths':[{'commands':[['M',0,0],['L',100,0]]},
                        {'commands':[['M',50,-50],['L',50,50]]}]}
        issues,_=machine_issues(scene,.25,1.2)
        self.assertNotIn('subscale_spacing',{i['code'] for i in issues})

    def test_whole_sketch_fits_free_region_without_clipping_or_joining_gaps(self):
        context={'canvas':[1000,1800],'scene_schema':'poetry-scene/2','poem':'春',
                 'text_regions':[{'index':0,'char':'春','keepout':[400,0,1000,650]}]}
        plan={'objects':[{'bounds':[100,100,900,1700]}]}
        regions=image_regions(context,plan)
        scene,report,_=trace_image(fixture_image(),'春',context,placement_rects=regions)
        validate_composition(scene,context)
        self.assertEqual(report['deleted_components'],0);self.assertEqual(report['joined_gaps'],0)
        self.assertTrue(report['source_ink_bounds']);self.assertIn(report['target_bounds'],regions)


if __name__=='__main__':unittest.main()
