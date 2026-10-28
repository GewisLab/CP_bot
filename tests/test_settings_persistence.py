import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from calibration_v2.writer_testing import ProgramWire
from writer3.controller import Controller
from writer3.model import Setup
from writer3.poetry import poetry_setup
from writer3.z_reference import ZReference

ROOT=Path(__file__).resolve().parent.parent


class PersistenceTests(unittest.TestCase):
    def test_startup_layout_preserves_saved_smaller_paper_and_other_parameters(self):
        setup=Setup(area_width=240,area_height=440,char_size=65,inset=12,top_margin=25)
        loaded=poetry_setup(setup)
        self.assertEqual((loaded.area_width,loaded.area_height,loaded.char_size,loaded.inset,loaded.top_margin),(240,440,65,12,25))
        legacy=poetry_setup(Setup())
        self.assertEqual((legacy.area_width,legacy.area_height),(420,594))

    def test_custom_paper_and_layout_parameters_have_no_fixed_upper_caps(self):
        setup=Setup(area_width=3200,area_height=2600,char_size=350,inset=140,edge_clearance=150,top_margin=200)
        setup.validate_layout()
        loaded=poetry_setup(setup)
        self.assertEqual(loaded,setup)
        self.assertIsNot(loaded,setup)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'settings.json';loaded.save(path)
            restored=poetry_setup(Setup.load(path))
            self.assertEqual((restored.area_width,restored.area_height,restored.char_size,restored.inset,restored.edge_clearance),(3200,2600,350,140,150))

    def test_paper_rejects_only_invalid_numeric_dimensions(self):
        for value in (0,-1,float('nan'),float('inf')):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):Setup(area_width=value).validate_layout()
        Setup(area_width=1,area_height=2,char_size=1,inset=0,edge_clearance=0).validate_layout()

    def wait(self,controller):
        until=time.monotonic()+3
        while controller.busy and time.monotonic()<until:time.sleep(.003)
        self.assertFalse(controller.busy)

    def test_apply_heights_offline_persists_and_a_new_controller_restores_them(self):
        cache=ROOT/'output/settings_tests';cache.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as folder:
            wire=ProgramWire();controller=Controller(folder,serial_factory=lambda **kw:wire)
            try:
                controller.heights(-2,1.7);self.wait(controller)
                loaded=Setup.load(controller.setup_file)
                self.assertEqual((loaded.up_z,loaded.down_z),(-2,1.7));self.assertFalse(loaded.confirmed)
                self.assertEqual((controller.setup.up_z,controller.setup.down_z),(-2,1.7))
                self.assertEqual(wire.tx,[])
            finally:controller.close();self.wait_closed(controller)
            fresh=Controller(folder,serial_factory=lambda **kw:wire)
            try:self.assertEqual((fresh.setup.up_z,fresh.setup.down_z),(-2,1.7));self.assertFalse(wire.is_open)
            finally:fresh.close();self.wait_closed(fresh)

    def wait_closed(self,controller):
        until=time.monotonic()+3
        while not controller.closed and time.monotonic()<until:time.sleep(.003)
        self.assertTrue(controller.closed)

    def test_offline_top_reference_limits_still_reject_overpressure_before_persistence(self):
        cache=ROOT/'output/settings_tests';cache.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as folder:
            wire=ProgramWire();controller=Controller(folder,serial_factory=lambda **kw:wire)
            controller.z_reference=ZReference(active=True,top_z=0)
            try:
                controller.heights(.5,4.4);self.wait(controller)
                before=controller.setup_file.read_bytes()
                controller.heights(.5,4.7);self.wait(controller)
                self.assertEqual(controller.setup.down_z,4.4);self.assertEqual(before,controller.setup_file.read_bytes())
                self.assertEqual(wire.tx,[])
            finally:controller.close();self.wait_closed(controller)

    def test_failed_disk_write_does_not_apply_unpersisted_heights(self):
        cache=ROOT/'output/settings_tests';cache.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as folder:
            controller=Controller(folder,serial_factory=lambda **kw:ProgramWire())
            try:
                controller.heights(-2,1);self.wait(controller);before=controller.setup_file.read_bytes()
                with patch.object(Setup,'save',side_effect=OSError('fixture disk failure')):
                    controller.heights(-3,2);self.wait(controller)
                self.assertEqual((controller.setup.up_z,controller.setup.down_z),(-2,1))
                self.assertEqual(before,controller.setup_file.read_bytes())
            finally:controller.close();self.wait_closed(controller)

    def test_all_jog_parameters_roundtrip_and_older_settings_get_compatible_defaults(self):
        cache=ROOT/'output/settings_tests';cache.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as folder:
            path=Path(folder)/'setup.json'
            setup=Setup(xy_jog_feed=1234,z_jog_feed=87,xy_step=5,z_step=.02,jog_mode='hold')
            setup.validate_jog();setup.save(path);loaded=Setup.load(path)
            self.assertEqual((loaded.xy_jog_feed,loaded.z_jog_feed,loaded.xy_step,loaded.z_step,loaded.jog_mode),(1234,87,5,.02,'hold'))
            value=json.loads(path.read_text(encoding='utf-8'))
            for key in ('xy_jog_feed','z_jog_feed','xy_step','z_step','jog_mode'):value.pop(key)
            path.write_text(json.dumps(value),encoding='utf-8');old=Setup.load(path)
            self.assertEqual((old.xy_jog_feed,old.z_jog_feed,old.xy_step,old.z_step,old.jog_mode),(2000,60,10,.05,'step'))
            for key,value in [('xy_jog_feed',0),('z_jog_feed',float('nan')),('xy_step',-1),('z_step',0),('jog_mode','invalid')]:
                bad=Setup();setattr(bad,key,value)
                with self.subTest(key=key),self.assertRaises(ValueError):bad.validate_jog()


if __name__=='__main__':unittest.main()
