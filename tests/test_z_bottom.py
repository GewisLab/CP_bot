import copy
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from calibration_v2.writer_testing import ProgramWire
from writer3.controller import Controller
from writer3.model import Setup, InkSettings
from writer3.planner import build_program
from writer3.z_bottom import BottomReference

ROOT=Path(__file__).resolve().parent.parent


class BottomTests(unittest.TestCase):
    def folder(self):
        cache=ROOT/'output/z_bottom_tests';cache.mkdir(parents=True,exist_ok=True)
        temporary=tempfile.TemporaryDirectory(dir=cache);self.addCleanup(temporary.cleanup)
        return Path(temporary.name)

    def wait(self,predicate,timeout=8):
        until=time.monotonic()+timeout
        while time.monotonic()<until:
            if predicate():return
            time.sleep(.003)
        self.fail('controller did not settle')

    def controller(self,wire=None,folder=None):
        wire=wire or ProgramWire();c=Controller(folder or self.folder(),lambda **kw:wire,auto_z=True)
        c.settle_seconds=.01;c.link.stop_wait=.1
        self.addCleanup(lambda:(c.close(),self.wait(lambda:c.closed)))
        return wire,c

    def connect(self,c):
        c.connect('TEST');self.wait(lambda:not c.busy)

    def errors(self,c):
        events=[]
        while not c.events.empty():events.append(c.events.get())
        return [value['message'] for kind,value in events if kind in ('error','cancelled')]

    def test_full_handshake_lifts_only_z_and_derives_fixed_xy_without_motion(self):
        w,c=self.controller();c.settle_seconds=2
        before=time.monotonic();self.connect(c)
        self.assertGreaterEqual(time.monotonic()-before,2)
        self.assertTrue(c.link.state.ready,self.errors(c));self.assertTrue(c.z_reference.confirmed)
        self.assertEqual(c.setup.confirmed,{'up','down','origin'})
        self.assertEqual(c.setup.origin,[120.,20.])
        self.assertEqual((c.setup.ink.ink_x,c.setup.ink.scrape_start_x,c.setup.ink.scrape_end_x),(10.,45.,90.))
        self.assertEqual(w.xyz,[10.,20.,-4.1]);self.assertEqual(c.setup.down_z,-.2)
        self.assertEqual(c.setup.ink.ink_z,0)
        self.assertLess(w.tx.index(b'$SLP\n'),w.tx.index(b'\x18'))
        self.assertLess(w.tx.index(b'\x18'),w.tx.index(b'$X\n'))
        moves=[p for p in w.tx if p.startswith((b'G1 ',b'$J'))]
        self.assertTrue(moves);self.assertTrue(all(b' X' not in p and b' Y' not in p for p in moves))
        self.assertFalse(any(p.startswith((b'G92',b'$H',b'$1=')) for p in w.tx))

    def test_arbitrary_counter_origins_and_both_z_directions(self):
        for bottom in (-52.125,19.25):
            for sign in (-1,1):
                with self.subTest(bottom=bottom,sign=sign):
                    w,c=self.controller();w.xyz[2]=bottom;w.parser_xyz[2]=bottom;c.z_reference.down_sign=sign
                    self.connect(c);self.assertTrue(c.link.state.ready,self.errors(c))
                    self.assertEqual(c.z_reference.bottom_z,bottom)
                    self.assertAlmostEqual(w.xyz[2],bottom-sign*4.1)
                    c.run([],'down');self.wait(lambda:not c.busy)
                    self.assertTrue(c.last_result['completed']);self.assertAlmostEqual(w.xyz[2],bottom-sign*.2)

    def test_migration_uses_actual_values_not_stale_top_depth_and_preserves_sources(self):
        folder=self.folder();setup=Setup(up_z=-4.1,down_z=-.2,ink=InkSettings(ink_z=0),frame='G54',wco=[370,20,0],origin=[-617,361])
        setup.save(folder/'位置与笔高.json')
        old={'schema':'writer-z-reference/1','active':True,'top_z':-4.6,'down_sign':1,'lift_depth':.5,'write_depth':4.2}
        (folder/'Z顶部参考.json').write_text(json.dumps(old),encoding='utf-8')
        before={p.name:p.read_bytes() for p in folder.iterdir()}
        w,c=self.controller(folder=folder);z=c.z_reference
        self.assertEqual((z.lift_mm,z.write_mm,z.ink_mm),(4.1,.2,0))
        self.assertFalse(w.tx);self.assertFalse(z.confirmed)
        self.assertEqual(before,{p.name:p.read_bytes() for p in folder.iterdir()})

    def test_bad_legacy_heights_are_not_silently_replaced(self):
        folder=self.folder();old=folder/'Z顶部参考.json'
        old.write_text(json.dumps({'schema':'writer-z-reference/1','top_z':-4.6,'down_sign':1}))
        with self.assertRaises(ValueError):BottomReference.load_or_migrate(folder/'Z轴设置.json',Setup(up_z=-40,down_z=-20),old)

    def test_offline_edits_persist_and_load_without_rearming_or_opening_port(self):
        folder=self.folder();w,c=self.controller(folder=folder)
        c.heights(3.7,.3,.1);self.wait(lambda:not c.busy)
        self.assertFalse(self.errors(c));self.assertFalse(w.tx)
        c2=Controller(folder,lambda **kw:w,auto_z=True)
        self.addCleanup(lambda:(c2.close(),self.wait(lambda:c2.closed)))
        self.assertEqual((c2.z_reference.lift_mm,c2.z_reference.write_mm,c2.z_reference.ink_mm),(3.7,.3,.1))
        self.assertFalse(c2.z_reference.confirmed)
        self.connect(c2);self.assertAlmostEqual(w.xyz[2],-3.7)

    def test_relative_limits_trim_and_failed_edit_leave_saved_settings_unchanged(self):
        w,c=self.controller();c.heights(4.1,.2,0);self.wait(lambda:not c.busy)
        saved=c.z_file.read_bytes()
        for lift,down,ink in ((4.56,.2,0),(4.1,-.01,0),(4.1,.2,4.1),(float('nan'),.2,0),(4.1,4.06,0)):
            c.heights(lift,down,ink);self.wait(lambda:not c.busy)
            self.assertEqual(c.z_file.read_bytes(),saved)
        c.trim(.05);self.wait(lambda:not c.busy);self.assertEqual(c.z_reference.write_mm,.15)
        c.trim(-.05);self.wait(lambda:not c.busy);self.assertEqual(c.z_reference.write_mm,.2)
        c.heights(4.55,0,0);self.wait(lambda:not c.busy)
        c.trim(.05);self.wait(lambda:not c.busy);self.assertEqual(c.z_reference.write_mm,0)
        self.assertFalse(w.tx)

    def test_missing_sleep_support_or_hold_setting_or_parking_fails_before_release(self):
        for field,value in (('sleep_supported',False),('lock_time',25),('build_options','VP')):
            w=ProgramWire();setattr(w,field,value);w,c=self.controller(w)
            self.connect(c);self.assertFalse(c.link.state.ready);self.assertFalse(c.z_reference.confirmed)
            self.assertTrue(self.errors(c));self.assertNotIn(b'$SLP\n',w.tx)
            self.assertFalse(any(p.startswith((b'G1 ',b'$J',b'$X')) for p in w.tx))

    def test_cancel_during_settle_sends_no_lift_and_explicit_reconnect_recovers(self):
        w,c=self.controller();c.settle_seconds=2
        c.connect('TEST');self.wait(lambda:w.sleeping)
        self.assertEqual(c.stop(),'initializing');self.wait(lambda:not c.busy)
        self.assertFalse(c.link.state.ready);self.assertFalse(c.z_reference.confirmed)
        self.assertFalse(any(p.startswith(b'G1 ') for p in w.tx))
        self.assertNotIn(b'$X\n',w.tx)
        c.settle_seconds=.01;self.connect(c)
        self.assertTrue(c.link.state.ready,self.errors(c));self.assertEqual(c.setup.confirmed,{'up','down','origin'})

    def test_stop_during_initial_lift_invalidates_reference_and_finishes_task(self):
        w,c=self.controller();w.hold_barrier=True
        c.connect('TEST');self.wait(lambda:c.link.program_running)
        c.stop();self.wait(lambda:not c.busy)
        self.assertFalse(c.z_reference.confirmed);self.assertFalse(c.link.state.ready)
        self.assertFalse(any(b' X' in p or b' Y' in p for p in w.tx if p.startswith(b'G1 ')))

    def test_non_expected_post_sleep_state_is_never_unlocked(self):
        w,c=self.controller();w.reset_status='Idle'
        self.connect(c);self.assertFalse(c.link.state.ready);self.assertNotIn(b'$X\n',w.tx)
        self.assertFalse(any(p.startswith(b'G1 ') for p in w.tx))

    def test_sleep_timeout_or_alarm_or_port_loss_never_sends_lift(self):
        class FaultWire(ProgramWire):
            fault=''
            def write(self,data):
                result=super().write(data)
                if data==b'$SLP\n':
                    if self.fault=='alarm':self.out('ALARM:1')
                    if self.fault=='loss':self.is_open=False
                return result
        for fault in ('timeout','alarm','loss'):
            w=FaultWire();w.fault=fault;w.sleep_status=fault!='timeout';w,c=self.controller(w)
            self.connect(c);self.assertFalse(c.link.state.ready);self.assertFalse(c.z_reference.confirmed)
            self.assertTrue(self.errors(c));self.assertNotIn(b'$X\n',w.tx)
            self.assertFalse(any(p.startswith(b'G1 ') for p in w.tx))

    def test_connection_replaces_old_xy_with_current_top_left_in_new_basis(self):
        folder=self.folder();Setup(origin=[10,20],frame='G54',wco=[7,9,0],origin_frame='G54',origin_wco_xy=[7,9]).save(folder/'位置与笔高.json')
        w,c=self.controller(folder=folder);w.reset_wco=[8,9,12]
        self.connect(c);self.assertTrue(c.link.state.ready,self.errors(c))
        self.assertEqual(c.setup.origin_wco_xy,[8,9]);self.assertIn('origin',c.setup.confirmed)
        self.assertEqual(c.setup.origin,[w.xyz[0]+110,w.xyz[1]])
        self.assertIn('origin',c.setup.confirmed)

    def test_z_only_wco_change_does_not_prevent_xy_reuse_and_reconnect_keeps_relative_values(self):
        folder=self.folder();Setup(origin=[10,20],frame='G54',wco=[7,9,0],origin_frame='G54',origin_wco_xy=[7,9]).save(folder/'位置与笔高.json')
        w,c=self.controller(folder=folder);w.reset_wco=[7,9,12]
        self.connect(c);c.reuse();self.wait(lambda:not c.busy)
        self.assertIn('origin',c.setup.confirmed)
        c.heights(3.8,.1,0);self.wait(lambda:not c.busy);old_generation=c.link.generation
        self.connect(c);self.assertTrue(c.link.state.ready,self.errors(c))
        self.assertNotEqual(old_generation,c.link.generation);self.assertIn('origin',c.setup.confirmed)
        self.assertEqual(c.z_reference.lift_mm,3.8)
        self.assertAlmostEqual(abs(w.xyz[2]-c.z_reference.bottom_z),3.8)

    def test_z_step_rejects_overtravel_and_held_jog_stops_at_bound_in_both_directions(self):
        for sign in (-1,1):
            w,c=self.controller();c.z_reference.down_sign=sign;self.connect(c)
            before=len(w.tx);c.jog('Z',-sign,1,100);self.wait(lambda:not c.busy)
            self.assertFalse(any(p.startswith(b'$J') for p in w.tx[before:]))
            c.jog('Z',sign,.1,100);self.wait(lambda:not c.busy)
            self.assertAlmostEqual(c.z_reference.height(w.xyz[2]),4.)
            c.jog('Z',-sign,.1,100,True);self.wait(lambda:not c.busy)
            self.assertAlmostEqual(c.z_reference.height(w.xyz[2]),4.55)

    def test_auto_bottom_ink_write_and_export_use_fixed_xy_without_manual_calibration(self):
        w,c=self.controller();self.connect(c)
        c.run([[[1,1],[10,1]]],'write');self.wait(lambda:not c.busy)
        self.assertTrue(c.last_result['completed'])
        c.record('origin');self.wait(lambda:not c.busy)
        c.setup.ink=InkSettings(True,-40,-20,0,c.z_reference.coordinate(0),5,.01,120,
                              scrape_height_mm=.5,edge_start_x=-5,edge_end_x=-4,edge_height_mm=.6)
        c.setup.confirm_ink(c.link.snapshot(),c.link.generation,c.z_reference,True);c.save_setup()
        before=list(w.tx);paths=[[[1,1],[10,1]],[[1,2],[10,2]]]
        expected=build_program(c.setup,c.link.snapshot(),c.link.generation,paths,'write',c.z_reference)
        self.assertEqual(w.tx,before)
        c.run(paths,'write');self.wait(lambda:not c.busy)
        self.assertTrue(c.last_result['completed'],self.errors(c))
        self.assertEqual(c.last_program['lines'],expected['lines']);self.assertEqual(c.last_program['ink']['cycles'],2)
        self.assertEqual(w.xyz[2],c.z_reference.coordinate(4.1))
        c.z_reference.invalidate();before=len(w.tx)
        c.run(paths,'write');self.wait(lambda:not c.busy)
        self.assertFalse(any(p.startswith(b'G1 ') for p in w.tx[before:]))

    def test_record_separate_scrape_and_edge_heights_saves_without_motion_in_both_z_directions(self):
        for sign in (1,-1):
            w,c=self.controller();c.z_reference.down_sign=sign;self.connect(c)
            before=len(w.tx)
            for key,height in (('scrape_height_mm',.7),('edge_height_mm',.9)):
                w.xyz[2]=c.z_reference.coordinate(height);w.parser_xyz=list(w.xyz)
                c.record(key);self.wait(lambda:not c.busy)
                self.assertEqual(getattr(c.setup.ink,key),height,self.errors(c))
            loaded=Setup.load(c.setup_file)
            self.assertEqual((loaded.ink.scrape_height_mm,loaded.ink.edge_height_mm),(.7,.9))
            self.assertNotIn('ink',c.setup.confirmed)
            self.assertFalse(any(p.startswith((b'G1 ',b'$J')) for p in w.tx[before:]))

    def test_close_and_restart_after_cancel_can_recover_our_own_sleep_without_manual_unlock(self):
        folder=self.folder();w,c=self.controller(folder=folder);c.settle_seconds=2
        c.connect('TEST');self.wait(lambda:w.sleeping);c.stop();self.wait(lambda:not c.busy)
        self.assertTrue((folder/'Z初始化恢复.json').exists())
        c.close();self.wait(lambda:c.closed)
        w,c2=self.controller(w,folder);self.connect(c2)
        self.assertTrue(c2.link.state.ready,self.errors(c2));self.assertTrue(c2.z_reference.confirmed)
        self.assertFalse((folder/'Z初始化恢复.json').exists())

    def test_restart_recovery_refuses_unlock_when_firmware_identity_changes(self):
        folder=self.folder();w,c=self.controller(folder=folder);c.settle_seconds=2
        c.connect('TEST');self.wait(lambda:w.sleeping);c.stop();self.wait(lambda:not c.busy)
        c.close();self.wait(lambda:c.closed);before=len(w.tx);w.build_options='VCD'
        w,c2=self.controller(w,folder);self.connect(c2)
        self.assertFalse(c2.link.state.ready);self.assertNotIn(b'$X\n',w.tx[before:])
        self.assertFalse(any(p.startswith(b'G1 ') for p in w.tx[before:]))

    def test_stop_between_building_the_initial_lift_and_sending_it_fences_all_motion(self):
        from unittest.mock import patch
        import writer3.controller as module
        w,c=self.controller();entered=threading.Event();release=threading.Event();original=module.build_program
        def build(*args,**kwargs):
            result=original(*args,**kwargs);entered.set();release.wait(3);return result
        with patch.object(module,'build_program',build):
            c.connect('TEST');self.wait(entered.is_set);c.stop();release.set();self.wait(lambda:not c.busy)
        self.assertFalse(c.z_reference.confirmed);self.assertFalse(c.link.state.ready)
        self.assertFalse(any(p.startswith(b'G1 ') for p in w.tx))

    def test_failed_relative_settings_write_keeps_previous_values_in_memory_and_on_disk(self):
        from unittest.mock import patch
        w,c=self.controller();c.heights(4.1,.2,0);self.wait(lambda:not c.busy);before=c.z_file.read_bytes()
        with patch.object(BottomReference,'save',side_effect=OSError('fixture disk failure')):
            c.heights(3.8,.1,0);self.wait(lambda:not c.busy)
        self.assertEqual(c.z_file.read_bytes(),before)
        self.assertEqual((c.z_reference.lift_mm,c.z_reference.write_mm),(4.1,.2));self.assertFalse(w.tx)

    def test_alarm_queued_behind_sleep_status_is_not_discarded_before_reset(self):
        class QueuedAlarmWire(ProgramWire):
            def write(self,data):
                result=super().write(data)
                if data==b'?' and self.sleeping:self.out('ALARM:1')
                return result
        w,c=self.controller(QueuedAlarmWire());self.connect(c)
        self.assertFalse(c.link.state.ready);self.assertFalse(c.z_reference.confirmed)
        self.assertNotIn(b'$X\n',w.tx);self.assertFalse(any(p.startswith(b'G1 ') for p in w.tx))


if __name__=='__main__':unittest.main()
