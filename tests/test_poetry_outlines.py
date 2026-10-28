"""Regression checks for direct text drawings; contours are never patched locally."""
import copy,json,unittest
from writer3.poetry_ai import AISettings,generate_scene

class OutlineFixTests(unittest.TestCase):
    def scene(self):
        return {'schema':'poetry-scene/1','poem':'春','description':'整幅线描',
                'paths':[{'label':'山','commands':[['M',100,400],['C',300,80,500,100,800,400]]},
                         {'label':'水','commands':[['M',100,450],['L',900,450]]},
                         {'label':'岸','commands':[['M',200,500],['L',800,500]]}]}

    def generate(self,first,second=None):
        calls=[]
        def transport(settings,messages,left):
            calls.append(copy.deepcopy(messages))
            return json.dumps(first if len(calls)==1 or second is None else second)
        scene,report=generate_scene('春',AISettings('http://localhost/v1','fixture'),transport=transport)
        return scene,report,calls

    def test_whole_scene_is_one_unified_drawing_request(self):
        source=self.scene();result,report,calls=self.generate(source)
        self.assertEqual([json.loads(c[-1]['content'])['operation'] for c in calls],['new_artwork'])
        self.assertEqual(result,source);self.assertTrue(report['quality']['passed'])

    def test_invalid_curve_is_replaced_by_model_not_patched_locally(self):
        bad=self.scene();bad['paths'][0]['commands'][1][1]=1001
        good=self.scene();result,report,calls=self.generate(bad,good)
        self.assertEqual(result,good);self.assertEqual(len(calls),2)
        self.assertEqual(bad['paths'][0]['commands'][1][1],1001)
        self.assertFalse(any(m['role']=='assistant' for c in calls for m in c))

    def test_persistent_duplicate_paths_stay_blocked_candidate(self):
        bad=self.scene();bad['paths'].append(copy.deepcopy(bad['paths'][0]))
        _,report,calls=self.generate(bad)
        self.assertFalse(report['quality']['adoptable']);self.assertEqual(len(calls),2)
        self.assertIn('duplicate',[i['code'] for i in report['quality']['issues']])

    def test_water_lines_remain_open(self):
        source=self.scene();result,report,_=self.generate(source)
        self.assertEqual(result['paths'][1],source['paths'][1])
        self.assertNotEqual(result['paths'][1]['commands'][0][1:],result['paths'][1]['commands'][-1][1:])
        self.assertTrue(report['quality']['passed'])

    def test_degenerate_bezier_is_not_accepted_as_a_real_stroke(self):
        bad=self.scene();bad['paths'].append({'label':'零长曲线','commands':[['M',300,300],['C',300,300,300,300,300,300]]})
        _,report,calls=self.generate(bad)
        self.assertFalse(report['quality']['adoptable']);self.assertEqual(len(calls),2)
        self.assertIn('degenerate',[i['code'] for i in report['quality']['issues']])

if __name__=='__main__':unittest.main()
