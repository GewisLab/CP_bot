import copy
import tempfile
import time
import unittest
from pathlib import Path

from calibration_v2.writer_testing import ProgramWire
from writer3.controller import Controller
from writer3.model import Setup
from writer3.z_reference import ZReference

ROOT=Path(__file__).resolve().parent.parent


class ZReferenceTests(unittest.TestCase):
    def state(self,z=-10):
        return {'ready':True,'status':'Idle','xyz':[20,30,z],'frame':'G54','wco':[7,9,0]}

    def test_idle_and_counts_are_not_evidence_of_physical_top(self):
        reference=ZReference()
        with self.assertRaisesRegex(ValueError,'目视'):reference.record(self.state(),'one',1)
        self.assertIsNone(reference.top_z);self.assertFalse(reference.confirmed)

    def test_mapping_both_axis_directions_and_pressure_bounds(self):
        for direction in (1,-1):
            reference=ZReference();state=self.state()
            reference.record(state,'one',direction,human_confirmed=True)
            self.assertAlmostEqual(reference.coordinate(4.1),-10+direction*4.1)
            reference.set_depths(.5,4.2)
            reference.check_heights(reference.coordinate(.5),reference.coordinate(4.2),state,'one')
            reference.check_heights(reference.coordinate(.5),reference.coordinate(4.6),state,'one')
            with self.assertRaises(ValueError):reference.set_depths(.5,4.65)
            with self.assertRaises(ValueError):reference.set_depths(0,4.2)
            with self.assertRaises(ValueError):reference.set_depths(.5,4.15)
            with self.assertRaises(ValueError):reference.check_heights(reference.coordinate(.5),reference.coordinate(4.15),state,'one')
            with self.assertRaises(ValueError):reference.check_heights(reference.coordinate(.5),-10+direction*4.7,state,'one')

    def test_reference_needs_new_confirmation_after_restart_frame_change_or_stall(self):
        reference=ZReference();state=self.state();reference.record(state,'one',1,True)
        with self.assertRaises(ValueError):reference.require(state,'two')
        changed=copy.deepcopy(state);changed['wco'][2]=1
        with self.assertRaises(ValueError):reference.require(changed,'one')
        cache=ROOT/'output/poetry42/test_cache';cache.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as folder:
            path=Path(folder)/'z.json';reference.save(path);loaded=ZReference.load(path)
            self.assertTrue(loaded.active);self.assertFalse(loaded.confirmed)
            with self.assertRaises(ValueError):loaded.require(state,'one')
        reference.invalidate()
        with self.assertRaises(ValueError):reference.require(state,'one')

    def test_controller_blocks_overpressure_and_stale_reference_before_motion(self):
        cache=ROOT/'output/poetry42/test_cache';cache.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as folder:
            wire=ProgramWire();controller=Controller(folder,serial_factory=lambda **kw:wire)
            def wait():
                until=time.monotonic()+3
                while controller.busy and time.monotonic()<until:time.sleep(.005)
                self.assertFalse(controller.busy)
            try:
                controller.connect('TEST');wait();state=controller.link.snapshot()
                z=ZReference();z.record(state,controller.link.generation,1,True)
                controller.setup.record('origin',state,controller.link.generation)
                controller.setup.apply_heights(z.coordinate(.5),z.coordinate(4.6),state,controller.link.generation)
                controller.height_guard=z.check_heights
                controller.run_guard=lambda s,g,a:z.check_heights(controller.setup.up_z,controller.setup.down_z,s,g)
                controller.reference_invalidated=z.invalidate
                before=list(wire.tx)
                with self.assertRaises(ValueError):controller.trim(.05)
                self.assertEqual(wire.tx,before);self.assertEqual(controller.setup.down_z,z.coordinate(4.6))
                controller.heights(z.coordinate(.5),state['xyz'][2]+4.7);wait()
                self.assertFalse(any(x.startswith(b'G1 ') for x in wire.tx))
                controller.stalled();self.assertFalse(z.confirmed)
                controller.setup.reuse(controller.link.snapshot(),controller.link.generation)
                controller.run([[[10,10],[20,10]]],'write');wait()
                self.assertFalse(any(x.startswith(b'G1 ') for x in wire.tx))
                self.assertFalse(any(x.startswith((b'$H',b'G92',b'$J')) for x in wire.tx))
            finally:
                controller.close()
                until=time.monotonic()+3
                while not controller.closed and time.monotonic()<until:time.sleep(.005)


if __name__=='__main__':unittest.main()
