import copy
import json
import math
import tempfile
import threading
import time
import unittest
from pathlib import Path

from calibration_v2.grbl import MachineError,Cancelled
from calibration_v2.writer_protocol import DirectLink,checked_program
from calibration_v2.writer_testing import ProgramWire
from writer3.model import Setup,InkSettings
from writer3.planner import build_program
from writer3.poetry import compose,export_machine_bundle,paths_for,poetry_setup
from writer3.z_reference import ZReference

ROOT=Path(__file__).resolve().parent.parent


class InkTests(unittest.TestCase):
    def fixture(self,xsign=1,zsign=1):
        wire=ProgramWire();wire.xyz=[0.,0.,-4.];wire.parser_xyz=list(wire.xyz)
        link=DirectLink(serial_factory=lambda **kw:wire);link.connect('TEST')
        link.stop_wait=.1;self.addCleanup(link.close)
        state=link.snapshot();z=ZReference();z.record(state,link.generation,zsign,True)
        setup=Setup(x_sign=xsign);setup.record('origin',state,link.generation)
        setup.apply_heights(z.coordinate(.5),z.coordinate(4.2),state,link.generation)
        setup.ink=InkSettings(True,-50*xsign,-30*xsign,-10*xsign,z.coordinate(4),500,1,120,
                             scrape_height_mm=1.2,edge_start_x=-8*xsign,edge_end_x=-7*xsign,edge_height_mm=1.4)
        setup.confirm_ink(state,link.generation,z,True)
        return wire,link,setup,z

    def plan(self,link,setup,z,strokes=(),action='ink'):
        return build_program(setup,link.snapshot(),link.generation,list(strokes),action,z)

    def positions(self,program,start):
        import re
        current=list(start);result=[]
        for index,line in enumerate(program['lines']):
            if line.startswith('G1 '):
                previous=list(current)
                for axis,value in re.findall(r'([XYZ])([-+0-9.]+)',line):current['XYZ'.index(axis)]=float(value)
                result.append((index,previous,list(current),line))
        return result

    def test_full_cycle_holds_y_lifts_between_regions_and_finishes_at_scrape_start(self):
        for xs in (1,-1):
            for zs in (1,-1):
                with self.subTest(xs=xs,zs=zs):
                    wire,link,s,z=self.fixture(xs,zs)
                    p=self.plan(link,s,z);moves=self.positions(p,link.snapshot()['xyz'])
                    self.assertEqual(p['end'],(-30*xs,0.,s.up_z));self.assertEqual(p['ink']['cycles'],1)
                    self.assertTrue(all(a[1]==b[1]==0 for _,a,b,_ in moves))
                    low_horizontal=[(a,b) for _,a,b,_ in moves if a[0]!=b[0] and b[2]!=s.up_z]
                    scrape_z=z.coordinate_from_bottom(1.2)
                    forward=([-30*xs,0.,scrape_z],[-10*xs,0.,scrape_z])
                    self.assertEqual(low_horizontal,[forward,forward[::-1],forward,forward[::-1]])
                    for _,a,b,line in moves:
                        self.assertFalse('X' in line and 'Z' in line)
                        if a[0]!=b[0] and (a,b) not in low_horizontal:self.assertEqual((a[2],b[2]),(s.up_z,s.up_z))
                    self.assertIn('G4P1.000',p['lines'])
                    labels=[c['label'] for c in p['checkpoints']]
                    self.assertFalse(any('回正' in label or '轻蹭' in label for label in labels))
                    self.assertEqual(labels[-1],'刮墨：2次往返完成，已在起点抬笔')
                    self.assertEqual(p['ink']['events'][0]['scrape_round_trips'],2)
                    self.assertEqual(p['ink']['events'][0]['edge_round_trips'],0)
                    self.assertIsNone(p['ink']['events'][0]['edge_z'])

    def test_threshold_counts_only_written_distance_and_never_splits_a_stroke_or_dips_after_final(self):
        wire,link,s,z=self.fixture()
        self.assertEqual(s.ink.redip_mm,500)
        strokes=[[[0,0],[250,0]],[[0,1],[250,1]],[[0,2],[1,2]]]
        self.assertEqual([e['before_stroke'] for e in self.plan(link,s,z,strokes,'write')['ink']['events']],[1,3])
        self.assertEqual(self.plan(link,s,z,strokes[:2],'write')['ink']['cycles'],1)
        s.ink.redip_mm=900
        strokes=[[[0,0],[300,0]],[[300,400],[0,400]],[[0,1],[300,1]],[[0,2],[1,2]]]
        p=self.plan(link,s,z,strokes,'write')
        self.assertEqual([e['before_stroke'] for e in p['ink']['events']],[1,4])
        p=self.plan(link,s,z,strokes[:3],'write');self.assertEqual(p['ink']['cycles'],1)
        s.ink.redip_mm=10
        p=self.plan(link,s,z,[[[0,0],[300,0]],[[0,1],[1,1]]],'write')
        self.assertEqual([e['before_stroke'] for e in p['ink']['events']],[1,2])
        self.assertEqual(sum('已落笔' in c['label'] for c in p['checkpoints']),2)

    def test_ink_preview_is_raised_and_regular_nonwriting_actions_do_not_visit_ink(self):
        wire,link,s,z=self.fixture();p=self.plan(link,s,z,action='ink_dry')
        self.assertEqual(p['ink']['cycles'],0);self.assertTrue(p['ink']['events'][0]['dry'])
        self.assertNotIn('G4P1.000',p['lines'])
        self.assertTrue(all(b[2]==s.up_z for _,a,b,line in self.positions(p,wire.xyz)))
        for action in ('dry','bounds','locate','up','down'):
            p=self.plan(link,s,z,[[[1,1],[20,1]]],action)
            self.assertEqual(p['ink']['events'],[])

    def test_limits_cap_scraping_and_dwell_is_in_the_time_budget(self):
        wire,link,s,z=self.fixture();state=link.snapshot();state['settings']['110']=60;s.ink.scrape_feed=1200
        p=build_program(s,state,link.generation,[],'ink',z)
        self.assertIn('G1 X-10.000 F60.000',p['lines'])
        s.ink.dwell_seconds=0;q=build_program(s,state,link.generation,[],'ink',z)
        self.assertAlmostEqual(p['ideal_seconds']-q['ideal_seconds'],1)
        self.assertFalse(any('X-7.000' in line or 'X-8.000' in line for line in p['lines']))

    def test_missing_invalid_coordinates_and_parameters_are_rejected(self):
        wire,link,s,z=self.fixture()
        for field,value in [('ink_x',None),('scrape_start_x',float('nan')),('scrape_end_x',0),
                            ('scrape_start_x',-9),('ink_z',float('inf')),('redip_mm',0),
                            ('redip_mm',float('nan')),('dwell_seconds',-1),('dwell_seconds',30.001),('scrape_feed',0),
                            ('scrape_height_mm',None),('scrape_height_mm',4.551),('scrape_height_mm',True)]:
            candidate=copy.deepcopy(s);setattr(candidate.ink,field,value)
            with self.subTest(field=field,value=value),self.assertRaises(ValueError):self.plan(link,candidate,z)
        s.ink.scrape_start_x=-10.0001
        with self.assertRaises(ValueError):self.plan(link,s,z)

    def test_top_bounds_clearance_confirmation_and_changed_reference_block_motion(self):
        wire,link,s,z=self.fixture()
        for depth in (0,.5,.54,4.601):
            candidate=copy.deepcopy(s);candidate.ink.ink_z=z.top_z+depth
            with self.subTest(depth=depth),self.assertRaises(ValueError):self.plan(link,candidate,z)
        with self.assertRaises(ValueError):self.plan(link,s,None)
        candidate=copy.deepcopy(s);candidate.confirmed.discard('ink')
        candidate.reuse(link.snapshot(),link.generation)
        with self.assertRaisesRegex(ValueError,'盒沿'):self.plan(link,candidate,z)
        with self.assertRaises(ValueError):candidate.confirm_ink(link.snapshot(),link.generation,z,False)
        for field in ('scrape_height_mm',):
            candidate=copy.deepcopy(s);setattr(candidate.ink,field,4.1)
            with self.subTest(field=field),self.assertRaises(ValueError):self.plan(link,candidate,z)
        for change in ('generation','wco','top'):
            state=copy.deepcopy(link.snapshot());reference=copy.deepcopy(z);gen=link.generation
            if change=='generation':gen='new'
            if change=='wco':state['wco']=(1,2,3)
            if change=='top':reference.invalidate()
            with self.subTest(change=change),self.assertRaises(ValueError):build_program(s,state,gen,[],'ink',reference)

    def test_record_changes_and_up_height_changes_invalidate_ink_but_reuse_never_rearms_it(self):
        wire,link,s,z=self.fixture();state=link.snapshot()
        for kind in ('origin','up','ink_x','scrape_start_x','scrape_end_x','ink_z','edge_start_x','edge_end_x'):
            candidate=copy.deepcopy(s);candidate.record(kind,state,link.generation)
            self.assertNotIn('ink',candidate.confirmed)
        s.apply_heights(s.up_z+.1,s.down_z,state,link.generation)
        self.assertNotIn('ink',s.confirmed)

    def test_old_settings_default_off_and_new_settings_roundtrip_without_confirmation(self):
        wire,link,s,z=self.fixture();cache=ROOT/'output/ink_tests';cache.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as folder:
            path=Path(folder)/'setup.json';s.save(path);loaded=Setup.load(path)
            self.assertEqual(s.ink,loaded.ink);self.assertFalse(loaded.confirmed)
            value=json.loads(path.read_text(encoding='utf-8'));value['schema']='writer-setup/4'
            for key in ('scrape_height_mm','edge_start_x','edge_end_x','edge_height_mm','edge_feed'):value['ink'].pop(key)
            value['ink']['redip_mm']=765
            path.write_text(json.dumps(value),encoding='utf-8');previous=Setup.load(path)
            self.assertEqual(previous.ink.redip_mm,765)
            self.assertIsNone(previous.ink.edge_start_x)
            previous.reuse(link.snapshot(),link.generation)
            with self.assertRaisesRegex(ValueError,'实测'):self.plan(link,previous,z)
            value=json.loads(path.read_text(encoding='utf-8'));value.pop('ink');path.write_text(json.dumps(value),encoding='utf-8')
            old=Setup.load(path);self.assertFalse(old.ink.enabled);self.assertEqual(old.ink.redip_mm,500)

    def test_native_dwell_parser_allows_only_bounded_standalone_dwell(self):
        for text in ('G4P0','G4P0.5','G4P30.000'):
            checked_program(['G21','G94','G90',text,'G4P0'])
        for text in ('G4P31','G4P-1','G4Pnan','G4P1 X2','G4P1;G1 X2','G4P1.0001','G4P1e2'):
            with self.subTest(text=text),self.assertRaises(ValueError):checked_program(['G21','G94','G90',text,'G4P0'])

    def test_stream_waits_for_native_dwell_and_finishes_at_departure_raised(self):
        wire,link,s,z=self.fixture();s.ink.dwell_seconds=.12
        p=self.plan(link,s,z);began=time.monotonic();result=link.stream(p,s.reference())
        self.assertTrue(result['completed']);self.assertGreaterEqual(time.monotonic()-began,.12)
        self.assertEqual(tuple(wire.xyz),p['end'])

    def wait_until(self,predicate,seconds=4):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            if predicate():return
            time.sleep(.003)
        self.fail('simulated stream did not reach expected stage')

    def test_pause_resume_and_stop_during_ink_do_not_send_next_stage(self):
        for stop in (False,True):
            wire,link,s,z=self.fixture();s.ink.dwell_seconds=.4;p=self.plan(link,s,z);errors=[]
            def run():
                try:link.stream(p,s.reference())
                except Exception as exc:errors.append(exc)
            worker=threading.Thread(target=run);worker.start()
            try:
                self.wait_until(lambda:wire.dwell_until is not None)
                link.pause_program();self.wait_until(lambda:link.state.status=='Hold:0')
                time.sleep(.04)
                self.assertFalse(any(line.startswith(b'G1 X-30.') for line in wire.tx))
                if stop:link.stop_program()
                else:link.resume_program()
                worker.join(6);self.assertFalse(worker.is_alive())
                if stop:
                    self.assertTrue(errors and isinstance(errors[0],Cancelled))
                    self.assertIn(b'\x18',wire.tx)
                    self.assertFalse(any(line.startswith(b'G1 X-30.') for line in wire.tx))
                else:self.assertEqual(errors,[]);self.assertEqual(tuple(wire.xyz),p['end'])
            finally:
                if worker.is_alive():link.stop_program();worker.join(3)

    def test_wrong_ink_checkpoint_stops_before_descent(self):
        wire,link,s,z=self.fixture();p=self.plan(link,s,z)
        target=next(c for c in p['checkpoints'] if c['label']=='蘸墨：已定位蓄墨点');target['xyz'][0]+=1
        with self.assertRaises(MachineError):link.stream(p,s.reference())
        self.assertFalse(any(line.startswith(b'G1 Z0.000') for line in wire.tx))

    def test_wrong_final_scrape_checkpoint_blocks_return(self):
        wire,link,s,z=self.fixture();p=self.plan(link,s,z)
        next(c for c in p['checkpoints'] if c['label']=='刮墨：第2轮回程完成')['xyz'][0]+=1
        with self.assertRaises(MachineError):link.stream(p,s.reference())
        self.assertFalse(any(line.startswith(b'G1 X0.') for line in wire.tx))

    def test_retired_edge_values_are_ignored_for_ink_preview_and_writing(self):
        wire,link,s,z=self.fixture()
        for values in ((None,None,None,0),(0,0,4.55,-1)):
            s.ink.edge_start_x,s.ink.edge_end_x,s.ink.edge_height_mm,s.ink.edge_feed=values
            s.confirm_ink(link.snapshot(),link.generation,z,True)
            for action in ('ink','ink_dry','write'):
                p=self.plan(link,s,z,[[[1,1],[2,1]]],action)
                self.assertTrue(p['ink']['events'])
                self.assertTrue(all(e['edge_round_trips']==0 and e['edge_z'] is None for e in p['ink']['events']))
                self.assertFalse(any('回正' in c['label'] or '轻蹭' in c['label'] for c in p['checkpoints']))

    def test_pause_and_stop_at_final_scrape_prevent_return_until_resumed(self):
        for stop in (False,True):
            wire,link,s,z=self.fixture();p=self.plan(link,s,z);arrived=threading.Event();errors=[]
            def emit(kind,value):
                if kind=='phase_complete' and value['label']=='刮墨：第2轮回程完成':
                    link.pause_program();arrived.set()
            link.emit=emit
            def run():
                try:link.stream(p,s.reference())
                except Exception as exc:errors.append(exc)
            worker=threading.Thread(target=run);worker.start()
            try:
                self.wait_until(arrived.is_set);self.wait_until(lambda:link.state.status=='Hold:0')
                self.assertFalse(any(line.startswith(b'G1 X0.') for line in wire.tx))
                if stop:link.stop_program()
                else:link.resume_program()
                worker.join(6);self.assertFalse(worker.is_alive())
                if stop:
                    self.assertTrue(errors and isinstance(errors[0],Cancelled))
                    self.assertFalse(any(line.startswith(b'G1 X0.') for line in wire.tx))
                else:self.assertEqual(errors,[]);self.assertEqual(tuple(wire.xyz),p['end'])
            finally:
                if worker.is_alive():link.stop_program();worker.join(3)

    def test_export_is_identical_to_direct_plan_and_records_cycles_without_sending_motion(self):
        wire,link,s,z=self.fixture();s=poetry_setup(s)
        scene=json.loads((ROOT/'examples/poetry/春江水暖_融合.scene.json').read_text(encoding='utf-8'))
        work=compose(scene['poem'],scene,s,ROOT/'data/graphics.txt')
        state=link.snapshot();direct=build_program(s,state,link.generation,paths_for(work,s,ROOT/'data/graphics.txt'),'write',z,
                                                 [{'phase':p['phase']} for p in work['strokes']])
        cache=ROOT/'output/ink_tests';cache.mkdir(parents=True,exist_ok=True)
        before=list(wire.tx)
        with tempfile.TemporaryDirectory(dir=cache) as folder:
            result=export_machine_bundle(work,s,state,link.generation,ROOT/'data/graphics.txt',folder,z)
            self.assertEqual(result,direct)
            code=(Path(folder)/'书画.gcode').read_text(encoding='ascii')
            self.assertEqual(code,'\n'.join(direct['lines'])+'\n')
            report=json.loads((Path(folder)/'机器导出报告.json').read_text(encoding='utf-8'))
            self.assertEqual(report['ink']['cycles'],direct['ink']['cycles']);self.assertIn('G4P1.000',code)
        self.assertEqual(before,wire.tx)


if __name__=='__main__':unittest.main()
