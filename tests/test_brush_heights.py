import copy
import json
import tempfile
import unittest
from pathlib import Path

from calibration_v2.grbl import MachineError
from calibration_v2.writer_protocol import DirectLink
from calibration_v2.writer_testing import ProgramWire
from writer3.brush import BrushProfile
from writer3.model import Setup
from writer3.planner import build_program
from writer3.z_bottom import BottomReference


class BrushHeightTests(unittest.TestCase):
    def profile(self):
        return BrushProfile(low_height=.1,middle_height=.2,high_height=.4)

    def fixture(self,sign=1,wire=None):
        wire=wire or ProgramWire();link=DirectLink(serial_factory=lambda **kw:wire)
        link.connect('TEST');self.addCleanup(link.close)
        state=link.snapshot();reference=BottomReference(down_sign=sign)
        reference.bind_bottom(state,link.generation)
        setup=Setup();setup.record('origin',state,link.generation)
        setup.apply_heights(reference.coordinate(4.1),reference.coordinate(.2),state,link.generation)
        return link,setup,reference

    def test_only_three_heights_are_saved_and_legacy_values_migrate(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'brush.json'
            path.write_text(json.dumps({'schema':'brush-profile/1','brush':'旧笔','paper':'旧纸','ink':'旧墨',
                                       'feed':600,'samples':[[.4,1],[.2,2],[.1,3]],'max_slope':.5}),encoding='utf-8')
            profile=BrushProfile.load(path)
            self.assertEqual(profile,self.profile())
            profile.save(path)
            self.assertEqual(json.loads(path.read_text('utf-8')),{'schema':'brush-profile/2','low_height':.1,
                                                                  'middle_height':.2,'high_height':.4})
            self.assertEqual(BrushProfile.load(path),profile)

    def test_invalid_or_missing_heights_are_rejected(self):
        for key,value in [('low_height',None),('low_height',-.01),('middle_height',float('nan')),
                          ('middle_height',True),('high_height',float('inf')),('high_height',4.551),
                          ('low_height',.2),('middle_height',.5),('high_height',.1)]:
            candidate=self.profile();setattr(candidate,key,value)
            with self.subTest(key=key,value=value),self.assertRaises(ValueError):candidate.validate()

    def test_template_ratios_map_to_high_middle_and_low_heights(self):
        profile=self.profile()
        for ratio,expected in [(.42,.4),(.71,.3),(1,.2),(1.06,.15),(1.12,.1)]:
            self.assertAlmostEqual(profile.height_for_ratio(ratio),expected)

    def test_standalone_z_plan_follows_heights_in_both_z_directions(self):
        for sign in (-1,1):
            link,setup,reference=self.fixture(sign);profile=self.profile()
            program=build_program(setup,link.snapshot(),link.generation,[[[1,1],[11,1],[21,1]]],
                'write',reference,[{'phase':'text','heights_mm':[.4,.2,.1]}],profile)
            self.assertTrue(program['brush']['used'])
            self.assertEqual(program['brush']['height_samples_mm'],[[.4,.2,.1]])
            self.assertEqual(program['brush']['execution'],'separate_z_then_xy')
            self.assertFalse(any('Z' in line and ('X' in line or 'Y' in line) for line in program['lines']))
            checkpoints=[c for c in program['checkpoints'] if c['phase']=='pressure']
            self.assertEqual([c['xyz'][2] for c in checkpoints],[reference.coordinate(.2),reference.coordinate(.1)])
            self.assertEqual([c['xyz'][0] for c in checkpoints],[setup.origin[0]+11,setup.origin[0]+21])
            self.assertEqual(program['end'][2],setup.up_z)

    def test_stream_changes_z_on_controller_accepting_only_standalone_z(self):
        class SeparateZWire(ProgramWire):
            def write(self,data):
                if data.startswith(b'G1 ') and b'Z' in data and (b'X' in data or b'Y' in data):
                    raise AssertionError('controller requires standalone Z commands')
                return super().write(data)
        for sign in (-1,1):
            wire=SeparateZWire();link,setup,reference=self.fixture(sign,wire)
            program=build_program(setup,link.snapshot(),link.generation,[[[1,1],[11,1],[21,1]]],
                'write',reference,[{'phase':'text','heights_mm':[.4,.2,.1]}],self.profile())
            reached=[]
            link.emit=lambda kind,value:reached.append(tuple(wire.xyz)) if kind=='phase_complete' and value.get('phase')=='pressure' else None
            result=link.stream(program,setup.reference())
            self.assertTrue(result['completed'])
            self.assertEqual([p[2] for p in reached],[reference.coordinate(.2),reference.coordinate(.1)])

    def test_wrong_pressure_z_readback_blocks_next_xy_segment(self):
        wire=ProgramWire();link,setup,reference=self.fixture(wire=wire)
        program=build_program(setup,link.snapshot(),link.generation,[[[1,1],[11,1],[21,1]]],
            'write',reference,[{'phase':'text','heights_mm':[.4,.2,.1]}],self.profile())
        next(c for c in program['checkpoints'] if c['phase']=='pressure')['xyz'][2]+=1
        with self.assertRaises(MachineError):link.stream(program,setup.reference())
        next_xy=f'G1 X{setup.origin[0]+21:.3f}'.encode()
        self.assertFalse(any(line.startswith(next_xy) for line in wire.tx))

    def test_reconnect_and_speed_changes_need_no_brush_reconfirmation(self):
        link,setup,reference=self.fixture();profile=self.profile()
        profile.require(setup,reference,link.snapshot(),link.generation)
        setup.write_feed=300
        profile.require(setup,reference,link.snapshot(),link.generation)
        state=copy.deepcopy(link.snapshot());reference.bind_bottom(state,'reconnected')
        profile.require(setup,reference,state,'reconnected')
        reference.invalidate()
        with self.assertRaises(ValueError):profile.require(setup,reference,state,'reconnected')

    def test_heights_outside_profile_and_insufficient_lift_are_blocked(self):
        link,setup,reference=self.fixture();profile=self.profile()
        with self.assertRaisesRegex(ValueError,'三档范围'):
            build_program(setup,link.snapshot(),link.generation,[[[1,1],[11,1]]],'write',reference,
                          [{'phase':'text','heights_mm':[.4,.05]}],profile)
        reference.lift_mm=.44
        with self.assertRaisesRegex(ValueError,'抬笔高度'):profile.require(setup,reference,link.snapshot(),link.generation)


if __name__=='__main__':unittest.main()
