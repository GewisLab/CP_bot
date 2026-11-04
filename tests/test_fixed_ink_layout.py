import copy
import tempfile
import time
import unittest
from pathlib import Path

from calibration_v2.writer_testing import ProgramWire
from writer3.controller import Controller
from writer3.model import Setup, InkSettings
from writer3.planner import build_program
from writer3.poetry import compose, export_machine_bundle
from writer3.image_import import convert_file

ROOT=Path(__file__).resolve().parents[1]


class FixedInkLayoutTests(unittest.TestCase):
    def wait(self, predicate):
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            if predicate():return
            time.sleep(.003)
        self.fail('controller timeout')

    def controller(self, sign=1, base=(-23.75,90.125), legacy=None):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        if legacy is not None:legacy.save(Path(folder.name)/'位置与笔高.json')
        wire=ProgramWire();wire.xyz=[*base,0.];wire.parser_xyz=list(wire.xyz)
        control=Controller(folder.name,lambda **kw:wire,auto_z=True)
        control.setup.x_sign=sign;control.settle_seconds=.01;control.link.stop_wait=.1
        self.addCleanup(lambda:(control.close(),self.wait(lambda:control.closed)))
        control.connect('SIMULATED');self.wait(lambda:not control.busy)
        self.assertTrue(control.link.state.ready)
        return wire,control

    def plan(self, control, action='ink', paths=()):
        return build_program(control.setup,control.link.snapshot(),control.link.generation,
                             list(paths),action,control.z_reference)

    def test_both_x_directions_use_current_base_and_connection_sends_no_xy(self):
        for sign in (1,-1):
            with self.subTest(sign=sign):
                wire,c=self.controller(sign)
                self.assertEqual(c.setup.origin,[-23.75+110*sign,90.125])
                ink=c.setup.ink
                self.assertEqual((ink.ink_x,ink.scrape_start_x,ink.scrape_end_x),
                                 (-23.75,-23.75+35*sign,-23.75+80*sign))
                moves=[line for line in wire.tx if line.startswith((b'G1 ',b'$J'))]
                self.assertTrue(moves)
                self.assertFalse(any(b'X' in line or b'Y' in line for line in moves))

    def test_legacy_coordinates_and_confirmation_do_not_affect_fixed_cycle(self):
        wire,c=self.controller();s=c.setup;s.ink.scrape_height_mm=.5
        s.ink.ink_x=999;s.ink.scrape_start_x=float('nan');s.ink.scrape_end_x=None
        s.ink.ink_z=999;s.ink.redip_mm=10;s.confirmed.discard('ink')
        for action in ('ink','ink_dry'):
            program=self.plan(c,action)
            self.assertEqual(program['end'],(11.25,90.125,s.up_z))
            self.assertEqual(program['ink']['settings']['redip_mm'],10)
            self.assertEqual(program['ink']['settings']['ink_z'],c.z_reference.coordinate(0))
            labels={point['label']:point['xyz'] for point in program['checkpoints']}
            self.assertEqual(labels['蘸墨：已定位蓄墨点'][:2],[-23.75,90.125])
            self.assertEqual(labels['刮墨：已定位沟槽起点'][0],11.25)
            self.assertEqual(labels['刮墨：第1轮去程完成'][0],56.25)
            self.assertEqual(labels['刮墨：第2轮回程完成'][0],11.25)
            self.assertTrue(all(point['xyz'][1]==90.125 for point in program['checkpoints']))
            self.assertFalse(any(' Y' in line for line in program['lines']))

    def test_automatic_redip_uses_saved_custom_interval_between_strokes(self):
        _,c=self.controller();c.setup.ink.enabled=True;c.setup.ink.scrape_height_mm=.5
        c.setup.ink.redip_mm=10
        paths=[[[0,0],[250,0]],[[0,1],[250,1]],[[0,2],[1,2]]]
        program=self.plan(c,'write',paths)
        self.assertEqual([e['before_stroke'] for e in program['ink']['events']],[1,2,3])

    def test_remaining_parameters_and_live_z_reference_are_still_checked(self):
        _,c=self.controller();c.setup.ink.scrape_height_mm=.5
        for key,value in (('scrape_height_mm',None),('scrape_height_mm',4.55),
                          ('scrape_feed',0),('dwell_seconds',31)):
            saved=copy.deepcopy(c.setup.ink);setattr(c.setup.ink,key,value)
            with self.subTest(key=key),self.assertRaises(ValueError):self.plan(c)
            c.setup.ink=saved
        c.z_reference.invalidate()
        with self.assertRaises(ValueError):self.plan(c)

    def test_reanchor_records_current_machine_corner_without_motion_or_double_offset(self):
        wire,c=self.controller();before=len(wire.tx)
        for _ in range(2):
            c.record('machine_top_left');self.wait(lambda:not c.busy)
            self.assertEqual(c.setup.origin,[-23.75+110,90.125])
        self.assertFalse(any(line.startswith((b'G1 ',b'$J')) for line in wire.tx[before:]))

    def test_old_settings_keep_three_parameters_and_replace_old_positions_on_connect(self):
        old=Setup(origin=[900,800],ink=InkSettings(True,1,2,3,4,765,2.5,234,scrape_height_mm=.8))
        _,c=self.controller(legacy=old)
        self.assertTrue(c.setup.fixed_ink_layout)
        self.assertEqual(c.setup.origin,[86.25,90.125])
        self.assertEqual((c.setup.ink.scrape_height_mm,c.setup.ink.scrape_feed,c.setup.ink.dwell_seconds),(.8,234,2.5))
        self.assertEqual(c.setup.ink.redip_mm,765)

    def test_export_and_direct_program_share_fixed_ink_positions(self):
        wire,c=self.controller();c.setup.ink.enabled=True;c.setup.ink.scrape_height_mm=.5
        sample=ROOT/'examples/poetry/GAP导入样例.gap';font=ROOT/'data/graphics.txt'
        scene,_=convert_file(sample,'',c.setup,font)
        work=compose('',scene,c.setup,font)
        before=list(wire.tx)
        with tempfile.TemporaryDirectory() as folder:
            exported=export_machine_bundle(work,c.setup,c.link.snapshot(),c.link.generation,font,folder,c.z_reference)
            expected=self.plan(c,'write',[s['points'] for s in work['strokes']])
            self.assertEqual(exported['lines'],expected['lines'])
            self.assertEqual(exported['ink'],expected['ink'])
            self.assertTrue((Path(folder)/'书画.gcode').is_file())
        self.assertEqual(wire.tx,before)

    def test_selected_scrape_count_finishes_raised_at_start_and_is_persisted(self):
        for sign in (1,-1):
            wire,c=self.controller(sign);c.setup.ink.scrape_height_mm=.5
            for count in (1,3,5):
                c.setup.ink.scrape_round_trips=count;c.save_setup()
                self.assertEqual(Setup.load(c.setup_file).ink.scrape_round_trips,count)
                for action in ('ink','ink_dry'):
                    program=self.plan(c,action)
                    self.assertEqual(program['end'],(-23.75+35*sign,90.125,c.setup.up_z))
                    self.assertEqual(program['ink']['events'][0]['scrape_round_trips'],count)
                    legs=[p for p in program['checkpoints'] if '程完成' in p['label']]
                    self.assertEqual(len(legs),count*2)
                    self.assertEqual(legs[-1]['xyz'][0],c.setup.ink.scrape_start_x)
                    result=c.link.stream(program,c.setup.reference())
                    self.assertTrue(result['completed']);self.assertEqual(tuple(wire.xyz),program['end'])

    def test_scrape_count_rejects_nonpositive_and_noninteger_values(self):
        _,c=self.controller();c.setup.ink.scrape_height_mm=.5
        for value in (0,-1,1.5,True,float('inf'),'3'):
            c.setup.ink.scrape_round_trips=value
            with self.subTest(value=value),self.assertRaisesRegex(ValueError,'刮墨次数'):self.plan(c)

    def test_writing_lifts_at_scrape_start_and_returns_to_connection_corner_after_last_stroke(self):
        for sign in (1,-1):
            for y_sign in (1,-1):
                wire,c=self.controller(sign);s=c.setup;s.y_sign=y_sign
                s.ink.enabled=True;s.ink.scrape_height_mm=.5;s.ink.scrape_round_trips=3
                paths=[[[15,30],[100,40]],[[20,50],[60,80]]]
                program=self.plan(c,'write',paths)
                checkpoints=program['checkpoints']
                lift=next(i for i,p in enumerate(checkpoints) if '已在起点抬笔' in p['label'])
                self.assertEqual(checkpoints[lift]['xyz'],[s.ink.scrape_start_x,90.125,s.up_z])
                self.assertEqual(checkpoints[lift+1]['label'],'第1笔起点已定位')
                self.assertEqual(checkpoints[-2]['label'],'书写完成：已抬笔，允许返回机器原点')
                self.assertEqual(checkpoints[-1]['xyz'],[-23.75,90.125,s.up_z])
                result=c.link.stream(program,s.reference())
                self.assertTrue(result['completed']);self.assertEqual(tuple(wire.xyz),program['end'])
                self.assertEqual(program['end'],(-23.75,90.125,s.up_z))
                self.assertFalse(any('Z' in line and ('X' in line or 'Y' in line) for line in program['lines']))

    def test_small_and_off_paper_text_can_export_and_execute_without_changing_paths(self):
        wire,c=self.controller();s=c.setup;font=ROOT/'data/graphics.txt'
        scene,_=convert_file(ROOT/'examples/poetry/GAP导入样例.gap','春',s,font)
        scene['paths']=scene['paths'][:1]
        from writer3.manual_layout import layout_state
        for scale,offset in ((.1,[-500.,600.]),(8.,[0.,0.])):
            state=layout_state();state['text']={'scale':scale,'offset_mm':offset}
            work=compose('春',scene,s,font,state)
            self.assertTrue(work['lettering_size']['outside_paper'])
            with tempfile.TemporaryDirectory() as folder:
                exported=export_machine_bundle(work,s,c.link.snapshot(),c.link.generation,font,folder,c.z_reference)
            self.assertEqual(exported['preview']['paths'],[p['points'] for p in work['strokes']])
            result=c.link.stream(exported,s.reference())
            self.assertTrue(result['completed']);self.assertEqual(tuple(wire.xyz),(-23.75,90.125,s.up_z))


if __name__=='__main__':unittest.main()
