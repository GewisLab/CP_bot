import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from calibration_v2.grbl import MachineError
from calibration_v2.writer_protocol import DirectLink
from calibration_v2.writer_testing import ProgramWire
from writer3.model import Setup
from writer3.planner import build_program, strokes_for
from calibration_v2.artwork import bbox

ROOT=Path(__file__).resolve().parent.parent


class WorkbenchTests(unittest.TestCase):
    def test_independent_top_margin_preserves_every_x_size_and_stroke(self):
        work=self.work();s=Setup(inset=60,edge_clearance=60,area_height=640)
        before=strokes_for(work,'full',s)
        self.assertEqual(min(p[1] for line in before for p in line),83)
        s.top_margin=30;after=strokes_for(work,'full',s)
        self.assertEqual([len(line) for line in before],[len(line) for line in after])
        for old,new in zip(before,after):
            for a,b in zip(old,new):
                self.assertEqual(a[0],b[0]);self.assertAlmostEqual(a[1]-b[1],53,places=3)
        self.assertEqual(min(p[1] for line in after for p in line),30)
        self.assertEqual(strokes_for(work,'single',Setup()),strokes_for(work,'single',Setup(top_margin=30)))

    def test_top_margin_persists_and_out_of_bounds_translation_is_rejected(self):
        root=ROOT/'output/workbench3';root.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            path=Path(folder)/'setup.json';s=Setup(top_margin=30);s.save(path)
            self.assertEqual(Setup.load(path).top_margin,30)
        for value in (-1,float('nan'),float('inf'),600):
            with self.assertRaises(ValueError):strokes_for(self.work(),'full',Setup(top_margin=value))
        with self.assertRaises(ValueError):strokes_for(self.work(),'full',Setup(top_margin=500))

    def work(self):
        return json.loads((ROOT/'writer_data/artwork.json').read_text(encoding='utf-8'))

    def test_full_composition_moves_inside_old_footprint_on_every_edge(self):
        work=self.work();s=Setup()
        old=bbox([p for stroke in work['strokes'] for p in stroke['points']])
        paths=strokes_for(work,'full',s);new=bbox([p for stroke in paths for p in stroke])
        self.assertEqual(len(paths),109)
        self.assertGreaterEqual(new[0],old[0]+29.999)
        self.assertGreaterEqual(new[1],old[1]+29.999)
        self.assertLessEqual(new[2],old[2]-29.999)
        self.assertLessEqual(new[3],old[3]-29.999)
        for i in range(7):
            points=[p for raw,line in zip(work['strokes'],paths) if raw.get('char_index')==i for p in line]
            box=bbox(points)
            self.assertGreaterEqual(min(box[2]-box[0],box[3]-box[1]),59.999)
        self.assertLessEqual(max(p[0] for raw,line in zip(work['strokes'],paths) if raw['phase']=='text' for p in line),295.001)

    def test_full_font_controls_affect_actual_strokes_without_reordering(self):
        work=self.work();a=Setup(char_size=70);b=Setup(char_size=75,inset=40)
        first=strokes_for(work,'full',a);second=strokes_for(work,'full',b)
        self.assertNotEqual(first,second)
        self.assertEqual([len(s) for s in first],[len(s) for s in second])
        for old,new in zip(first[:9],second[:9]):
            for p,q,r,t in zip(old,old[1:],new,new[1:]):
                for axis in (0,1):self.assertAlmostEqual((q[axis]-p[axis])*75/70,t[axis]-r[axis],delta=.002)

    def test_actual_writable_rectangle_replaces_assumed_a2_bounds(self):
        wire,link,s=self.connect();s.area_width=300;s.area_height=550
        paths=strokes_for(self.work(),'full',s)
        self.assertTrue(all(20<=p[0]<=280 and 20<=p[1]<=530 for line in paths for p in line))
        build_program(s,link.snapshot(),link.generation,paths,'bounds')
        with self.assertRaises(ValueError):build_program(s,link.snapshot(),link.generation,[[[10,10],[301,10]]])
        s.area_width=100;s.area_height=100
        with self.assertRaises(ValueError):strokes_for(self.work(),'full',s)

    def test_legacy_profile_keeps_xy_and_heights_and_gains_clearance_defaults(self):
        folder_root=ROOT/'output/workbench3';folder_root.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder_root) as folder:
            p=Path(folder)/'setup.json'
            p.write_text(json.dumps({'schema':'writer-setup/3','origin':[-284.525,124.813],'up_z':-1.052,'down_z':1.056,'inset':30}),encoding='utf-8')
            s=Setup.load(p)
            self.assertEqual(s.origin,[-284.525,124.813]);self.assertEqual((s.up_z,s.down_z),(-1.052,1.056))
            self.assertEqual(s.edge_clearance,30);self.assertEqual((s.area_width,s.area_height),(420,594))
            self.assertFalse(s.confirmed)

    def connect(self):
        wire=ProgramWire();wire.xyz=[10.,-20.,0.]
        link=DirectLink(serial_factory=lambda **kw:wire);link.connect('TEST')
        link.stop_wait=.1;link.response_timeout=1
        self.addCleanup(link.close)
        setup=Setup();setup.record('origin',link.snapshot(),link.generation)
        setup.apply_heights(-4,.4,link.snapshot(),link.generation)
        return wire,link,setup

    def test_xy_does_not_overwrite_separate_heights(self):
        wire,link,s=self.connect();state=link.snapshot();state['xyz']=(20,30,99)
        s.record('origin',state,link.generation)
        self.assertEqual(s.origin,[20,30]);self.assertEqual((s.up_z,s.down_z),(-4,.4))

    def test_saved_height_change_is_used_by_next_program(self):
        wire,link,s=self.connect();s.apply_heights(-4,.8,link.snapshot(),link.generation)
        p=build_program(s,link.snapshot(),link.generation,[[[0,0],[20,0]]])
        self.assertIn('G1 Z0.800 F120.000',p['lines'])
        self.assertNotIn('G1 Z0.400 F120.000',p['lines'])
        self.assertTrue(all(not ('X' in line and 'Z' in line) for line in p['lines']))

    def test_setup_persists_without_silently_rearming(self):
        wire,link,s=self.connect()
        folder_root=ROOT/'output/workbench3';folder_root.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder_root) as folder:
            path=Path(folder)/'setup.json';s.trim(.05);s.save(path);loaded=Setup.load(path)
            self.assertAlmostEqual(loaded.down_z,.45);self.assertFalse(loaded.confirmed)
            with self.assertRaises(ValueError):loaded.validate(link.snapshot(),link.generation)
            loaded.reuse(link.snapshot(),link.generation);loaded.validate(link.snapshot(),link.generation)
            state=link.snapshot();state['wco']=(999,0,0)
            with self.assertRaises(ValueError):loaded.reuse(state,link.generation)

    def test_trim_respects_both_motor_directions(self):
        wire,link,s=self.connect();s.trim(.05);self.assertAlmostEqual(s.down_z,.45)
        s.apply_heights(4,0,link.snapshot(),link.generation);s.trim(.05)
        self.assertAlmostEqual(s.down_z,-.05)

    def test_no_xy_before_verified_pen_lift(self):
        wire,link,s=self.connect();wire.hold_barrier=True
        program=build_program(s,link.snapshot(),link.generation,[[[10,10],[30,10]]])
        errors=[]
        def run():
            try:link.stream(program,s.reference())
            except Exception as exc:errors.append(exc)
        thread=threading.Thread(target=run);thread.start()
        try:
            until=time.monotonic()+2
            while b'G4P0\n' not in wire.tx and time.monotonic()<until:time.sleep(.005)
            time.sleep(.05)
            self.assertIn(b'G4P0\n',wire.tx)
            self.assertFalse(any(x.startswith(b'G1 X') for x in wire.tx))
            wire.hold_barrier=False;thread.join(5)
            self.assertFalse(thread.is_alive());self.assertEqual(errors,[])
            self.assertAlmostEqual(wire.xyz[2],-4)
        finally:
            if thread.is_alive():link.stop_program();thread.join(2)

    def test_full_staged_sequence_executes_and_ends_raised_at_last_stroke(self):
        wire,link,s=self.connect();work=json.loads((ROOT/'writer_data/artwork.json').read_text(encoding='utf-8'))
        strokes=strokes_for(work,'test',s);program=build_program(s,link.snapshot(),link.generation,strokes)
        result=link.stream(program,s.reference())
        self.assertTrue(result['completed']);self.assertEqual(tuple(wire.xyz),(60,-30,-4))
        # Initial origin is (10,-20); final diagnostic square ends at paper(50,10).
        self.assertGreater(len(program['checkpoints']),10)

    def test_dry_run_never_lowers_and_locate_targets_first_ink_point(self):
        wire,link,s=self.connect();strokes=[[[11,12],[31,12]]]
        dry=build_program(s,link.snapshot(),link.generation,strokes,'dry')
        self.assertFalse(any('Z0.400' in line for line in dry['lines']))
        locate=build_program(s,link.snapshot(),link.generation,strokes,'locate')
        self.assertEqual(locate['end'],(21,-32,-4))

    def test_wrong_checkpoint_position_aborts_before_horizontal_move(self):
        wire,link,s=self.connect();p=build_program(s,link.snapshot(),link.generation,[[[10,10],[30,10]]])
        p['checkpoints'][0]['xyz'][2]=999
        with self.assertRaises(MachineError):link.stream(p,s.reference())
        self.assertFalse(any(x.startswith(b'G1 X') for x in wire.tx))
        self.assertIn(b'\x18',wire.tx)

    def test_origin_and_pen_data_required_independently(self):
        wire,link,s=self.connect();s.confirmed={'up'}
        build_program(s,link.snapshot(),link.generation,[],'up')
        with self.assertRaises(ValueError):build_program(s,link.snapshot(),link.generation,[[[10,10],[30,10]]])
        s.confirmed.add('origin')
        build_program(s,link.snapshot(),link.generation,[[[10,10],[30,10]]],'bounds')

    def test_position_scaling_and_axis_mapping(self):
        wire,link,s=self.connect();s.x_sign=-1;s.y_sign=1
        p=build_program(s,link.snapshot(),link.generation,[[[10,20],[30,20]]],'locate')
        self.assertEqual(p['end'],(0,0,-4))
        work=json.loads((ROOT/'writer_data/artwork.json').read_text(encoding='utf-8'))
        paths=strokes_for(work,'single',s);flat=[p for stroke in paths for p in stroke]
        self.assertEqual(min(p[0] for p in flat),20)
        self.assertAlmostEqual(max(max(p[i] for p in flat)-20 for i in (0,1)),70)

    def test_single_character_completes_with_a_check_after_every_pen_change(self):
        wire,link,s=self.connect();work=json.loads((ROOT/'writer_data/artwork.json').read_text(encoding='utf-8'))
        paths=strokes_for(work,'single',s);p=build_program(s,link.snapshot(),link.generation,paths)
        result=link.stream(p,s.reference())
        self.assertTrue(result['completed']);self.assertEqual(len(paths),9)
        self.assertEqual(sum('已落笔' in c['label'] for c in p['checkpoints']),9)
        self.assertEqual(sum('已离纸' in c['label'] for c in p['checkpoints']),9)
        self.assertEqual(wire.xyz[2],s.up_z)


if __name__=='__main__':unittest.main()
