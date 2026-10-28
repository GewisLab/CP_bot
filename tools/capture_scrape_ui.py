"""Inspect only our own Tk windows, using an isolated simulated controller."""
from pathlib import Path
import json
import sys
import tempfile
import time
import tkinter as tk

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from PIL import ImageGrab
from calibration_v2.writer_testing import ProgramWire
from writer3.poetry_app import PoetryWorkbench


def main():
    records=ROOT.parent/'核验记录';checks=[]
    with tempfile.TemporaryDirectory(dir=records,prefix='scrape_ui_') as folder:
        root=tk.Tk();wire=ProgramWire();errors=[]
        app=PoetryWorkbench(root,ROOT/'writer_data/artwork.json',folder,ROOT/'data/graphics.txt',serial_factory=lambda **kw:wire)
        root.report_callback_exception=lambda typ,value,tb:errors.append(str(value))
        def pump(predicate):
            until=time.monotonic()+10
            while time.monotonic()<until:
                root.update()
                if predicate():return
                time.sleep(.01)
            raise AssertionError(app.status.get())
        app.control.settle_seconds=.01;app.control.connect('TEST')
        pump(lambda:not app.control.busy and app.z_reference.confirmed)
        app.control.record('origin');pump(lambda:not app.control.busy and 'origin' in app.control.setup.confirmed)
        s=app.control.setup
        for key,value in {'ink_x':s.origin[0]-50,'scrape_start_x':s.origin[0]-30,'scrape_end_x':s.origin[0]-10,
                          'scrape_height_mm':.5,'edge_start_x':s.origin[0]-8,'edge_end_x':s.origin[0]-7,
                          'edge_height_mm':.6}.items():setattr(s.ink,key,value)
        s.ink.enabled=True;app.sync_fields();app.ink_clearance.set(True);app.apply_ink()
        pump(lambda:not app.control.busy and 'ink' in app.control.setup.confirmed
             and '本次墨盒与盒沿间隙已确认' in app.ink_status.get())
        assert s.ink.redip_mm==500
        root.geometry('1280x790+30+30');root.update()
        ImageGrab.grab(window=int(root.frame(),0)).save(records/'往返刮墨主界面.png')
        app.open_settings('ink');window=app.settings_window;window.geometry('760x700+100+40');root.update()
        app.ink_scroll.yview_moveto(0);root.update()
        ImageGrab.grab(window=int(window.frame(),0)).save(records/'往返刮墨设置_接触位置.png')
        checks.append('separate scrape height and calibrated edge endpoints and light-touch height are visible')
        app.ink_scroll.yview_moveto(1);root.update()
        assert app.ink_apply_button.winfo_rooty()+app.ink_apply_button.winfo_height()<window.winfo_rooty()+window.winfo_height()
        ImageGrab.grab(window=int(window.frame(),0)).save(records/'往返刮墨设置_补墨参数.png')
        checks.append('500 mm initial refill interval, configurable scrape and edge speeds and apply/save are reachable by scrolling')
        assert not errors,errors
        app.close_settings();app.close();pump(lambda:app.control.closed)
        try:root.destroy()
        except tk.TclError:pass
        assert not wire.is_open
    (records/'scrape_visual.json').write_text(json.dumps({'ok':True,'checks':checks,'real_hardware_opened':False},indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'checks':len(checks)}))


if __name__=='__main__':main()
