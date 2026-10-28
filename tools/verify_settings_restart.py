"""Open, apply, close and reopen the real Tk app using isolated fixture data."""
import json
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from calibration_v2.writer_testing import ProgramWire
from writer3.model import Setup
from writer3.poetry_app import PoetryWorkbench


def main():
    records=ROOT.parent/'核验记录';checks=[]
    with tempfile.TemporaryDirectory(dir=records,prefix='settings_restart_') as folder:
        Setup(origin=[0,0],up_z=-1,down_z=1,frame='G54',wco=[7,9,0],area_width=280,area_height=500).save(Path(folder)/'位置与笔高.json')
        expected={'write_feed':'741','travel_feed':'1345','z_feed':'220','xy_jog_feed':'1234',
                  'z_jog_feed':'87','xy_step':'5','z_step':'0.02','area_width':'240','area_height':'440',
                  'size':'65','inset':'12','top_margin':'25','mode':'hold'}
        ink={'ink_x':'-50','scrape_start_x':'-30','scrape_end_x':'-10','ink_z':'1','redip_mm':'765',
             'dwell_seconds':'1.5','scrape_feed':'135'}
        for turn in (0,1):
            root=tk.Tk();wire=ProgramWire();closed=[False];errors=[]
            root.bind('<Destroy>',lambda e:closed.__setitem__(0,True) if e.widget is root else None,add='+')
            root.report_callback_exception=lambda typ,value,tb:errors.append(str(value))
            app=PoetryWorkbench(root,ROOT/'writer_data/artwork.json',folder,ROOT/'data/graphics.txt',serial_factory=lambda **kw:wire)
            app.last_poll=time.monotonic()+3600
            def pump(predicate):
                until=time.monotonic()+5
                while time.monotonic()<until:
                    root.update()
                    if predicate():return
                    time.sleep(.003)
                raise AssertionError(app.status.get())
            try:
                root.update()
                if turn==0:
                    for key,value in expected.items():getattr(app,key).set(value)
                    app.apply_settings()
                    app.up.set('-2');app.down.set('1.5');app.apply_heights()
                    pump(lambda:not app.control.busy and not app.dirty)
                    for key,value in ink.items():app.ink_vars[key].set(value)
                    app.ink_enabled.set(True);app.apply_ink()
                    pump(lambda:not app.control.busy and not app.dirty)
                    app.open_settings('z');root.update();app.depth_basis_confirm.set(True)
                    app.z_lift_depth.set('.8');app.z_write_depth.set('4.4');app.apply_z_depth()
                    pump(lambda:not app.control.busy);app.close_settings()
                    checks.append('single apply persists each parameter group while disconnected')
                else:
                    assert all(getattr(app,key).get()==value for key,value in expected.items())
                    assert app.up.get()=='-2.000' and app.down.get()=='1.500'
                    assert all(app.ink_vars[key].get()==value for key,value in ink.items())
                    assert app.ink_enabled.get() and not app.dirty
                    assert (app.z_reference.lift_depth,app.z_reference.write_depth)==(.8,4.4)
                    assert not app.control.setup.confirmed
                    checks.extend(['fresh application restores every displayed parameter without reapplying',
                                   'saved smaller paper size survives startup migration',
                                   'saved Z depth preferences restore on the next launch'])
                assert not wire.is_open and not wire.tx and not errors
            finally:
                app.close();pump(lambda:closed[0])
        checks.append('both launches apply and reload without opening serial hardware or sending motion')
    result={'ok':True,'checks':checks,'real_hardware_opened':False}
    (records/'settings_restart.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'checks':len(checks)}))


if __name__=='__main__':main()
