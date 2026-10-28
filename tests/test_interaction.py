import tempfile
import threading
import time
import unittest
from contextlib import nullcontext
from pathlib import Path

from calibration_v2.writer_testing import ProgramWire
from writer3.controller import Controller
from writer3.planner import build_program
from writer3.live_preview import ExecutionPreview

ROOT=Path(__file__).resolve().parent.parent


class InteractionTests(unittest.TestCase):
    def test_manual_action_completion_cannot_mark_a_stopped_drawing_complete(self):
        preview=ExecutionPreview()
        preview.execution={'running':False,'status':'已停止','completed':1,'action':'write',
                           'data':{'paths':[[[0,0],[1,0]]]*3}}
        preview.finish_execution_preview(True)
        self.assertEqual(preview.execution['completed'],1)
        self.assertEqual(preview.execution['status'],'已停止')

    def wait(self,predicate,timeout=5):
        until=time.monotonic()+timeout
        while time.monotonic()<until:
            if predicate():return
            time.sleep(.003)
        self.fail('controller state did not settle')

    def fixture(self,folder):
        wire=ProgramWire();control=Controller(folder,serial_factory=lambda **kw:wire)
        control.link.stop_wait=.1
        self.addCleanup(lambda:(control.close(),self.wait(lambda:control.closed)))
        control.connect('TEST');self.wait(lambda:not control.busy)
        control.record('origin');self.wait(lambda:not control.busy)
        control.heights(-1,1);self.wait(lambda:not control.busy)
        return wire,control

    def temporary(self):
        root=ROOT/'output/interaction_tests';root.mkdir(parents=True,exist_ok=True)
        temporary=tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(temporary.cleanup)
        return nullcontext(temporary.name)

    def test_idle_stop_is_noop_and_does_not_poison_the_next_jog(self):
        with self.temporary() as folder:
            wire,c=self.fixture(folder);before=list(wire.tx);generation=c.link.generation
            for _ in range(3):self.assertEqual(c.stop(),'idle')
            self.assertEqual(wire.tx,before);self.assertFalse(c.link.abort.is_set());self.assertFalse(c.link.paused.is_set())
            self.assertEqual(c.link.generation,generation);start=wire.xyz[0]
            c.jog('X',1,1,300);self.wait(lambda:not c.busy)
            self.assertAlmostEqual(wire.xyz[0],start+1);self.assertTrue(c.link.state.ready)

    def test_stop_recovers_connection_without_resuming_old_motion_then_can_jog_configure_and_write(self):
        with self.temporary() as folder:
            wire,c=self.fixture(folder);wire.hold_barrier=True;generation=c.link.generation
            c.run([[[0,0],[20,0]]],'write');self.wait(lambda:c.link.program_running)
            c.stop();self.wait(lambda:not c.busy)
            self.assertTrue(c.link.state.ready);self.assertNotEqual(c.link.generation,generation)
            self.assertFalse(c.link.abort.is_set());self.assertFalse(c.link.paused.is_set());self.assertFalse(c.setup.confirmed)
            self.assertFalse(wire.inputs);self.assertFalse(wire.planner)
            before=len(wire.tx);wire.hold_barrier=False;start=wire.xyz[0]
            c.jog('X',1,1,300);self.wait(lambda:not c.busy)
            self.assertAlmostEqual(wire.xyz[0],start+1)
            self.assertFalse(any(line.startswith(b'G1 ') for line in wire.tx[before:]))
            c.record('origin');self.wait(lambda:not c.busy)
            c.heights(-1,1);self.wait(lambda:not c.busy)
            c.run([[[0,0],[1,0]]],'write');self.wait(lambda:not c.busy)
            self.assertTrue(c.last_result['completed'])

    def test_stop_while_start_capture_is_pending_recovers_instead_of_sticking_in_hold(self):
        with self.temporary() as folder:
            wire,c=self.fixture(folder);entered=threading.Event();release=threading.Event();original=c.link.capture
            def capture():
                entered.set();release.wait(3);return original()
            c.link.capture=capture
            c.run([[[0,0],[20,0]]],'write');self.wait(entered.is_set)
            c.stop();release.set();self.wait(lambda:not c.busy)
            self.assertTrue(c.link.state.ready);self.assertFalse(c.link.paused.is_set());self.assertFalse(c.link.abort.is_set())
            self.assertFalse(any(line.startswith(b'G1 ') for line in wire.tx))

    def test_pause_resume_twice_keeps_job_and_connection_usable(self):
        with self.temporary() as folder:
            wire,c=self.fixture(folder);wire.hold_barrier=True
            c.run([[[0,0],[10,0]]],'write');self.wait(lambda:c.link.program_running)
            for _ in range(2):
                c.link.pause_program();self.wait(lambda:c.link.state.status=='Hold:0')
                self.assertTrue(c.link.state.ready)
                c.link.resume_program();self.assertFalse(c.link.paused.is_set())
            wire.hold_barrier=False;self.wait(lambda:not c.busy)
            self.assertTrue(c.last_result['completed']);self.assertTrue(c.link.state.ready)
            self.assertFalse(c.link.paused.is_set())

    def test_repeated_stop_during_recovery_does_not_send_new_holds(self):
        with self.temporary() as folder:
            wire,c=self.fixture(folder);wire.hold_barrier=True
            entered=threading.Event();release=threading.Event();original=c.link.recover_after_stop
            def recover():
                entered.set();release.wait(3);return original()
            c.link.recover_after_stop=recover
            c.run([[[0,0],[10,0]]],'write');self.wait(lambda:c.link.program_running)
            c.stop();self.wait(entered.is_set);before=list(wire.tx)
            for _ in range(3):self.assertEqual(c.stop(),'recovering')
            self.assertEqual(before,wire.tx);release.set();self.wait(lambda:not c.busy)
            self.assertTrue(c.link.state.ready);self.assertFalse(c.link.abort.is_set())

    def test_preview_metadata_and_phase_events_use_idle_checkpoints_not_acknowledgements(self):
        with self.temporary() as folder:
            wire,c=self.fixture(folder);paths=[[[1,1],[10,1]],[[2,2],[12,2]]]
            program=build_program(c.setup,c.link.snapshot(),c.link.generation,paths,'write')
            self.assertEqual(program['preview']['paths'],paths)
            draw=[p for p in program['checkpoints'] if p['phase']=='draw']
            self.assertEqual([p['stroke'] for p in draw],[1,2])
            events=[];c.link.emit=lambda kind,value:events.append((kind,value))
            c.link.stream(program,c.setup.reference())
            self.assertTrue(any(kind=='phase_started' and value['phase']=='draw' for kind,value in events))
            done=[value['stroke'] for kind,value in events if kind=='phase_complete' and value['phase']=='draw']
            self.assertEqual(done,[1,2])


if __name__=='__main__':unittest.main()
