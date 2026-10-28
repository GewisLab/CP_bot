"""Capture this app's own v5.3 windows with an isolated simulated controller."""
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from PIL import ImageGrab
from writer3.poetry_app import PoetryWorkbench
from calibration_v2.writer_testing import ProgramWire


def main():
    records=ROOT.parent/'核验记录';records.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=records,prefix='z_ui_') as folder:
        root=tk.Tk();wire=ProgramWire()
        app=PoetryWorkbench(root,ROOT/'writer_data/artwork.json',folder,ROOT/'data/graphics.txt',serial_factory=lambda **kw:wire)
        def pump(predicate):
            until=time.monotonic()+8
            while time.monotonic()<until:
                root.update()
                if predicate():return
                time.sleep(.01)
            raise AssertionError(app.status.get())
        app.control.settle_seconds=.01;app.control.connect('TEST');pump(lambda:not app.control.busy and app.z_reference.confirmed)
        app.control.record('origin');pump(lambda:not app.control.busy and 'origin' in app.control.setup.confirmed)
        for key,value in (('ink_x',-50),('scrape_start_x',-30),('scrape_end_x',-10)):
            setattr(app.control.setup.ink,key,value)
        app.sync_fields();app.status.set('界面核验样例 · 模拟控制器；Z 已自动就绪，未连接真实机器。')
        root.geometry('1280x790+30+30');root.update()
        ImageGrab.grab(window=int(root.frame(),0)).save(records/'Z自动落底主界面.png')
        for tab,name in (('ink','Z自动落底蘸墨设置.png'),('z','Z轴设置.png')):
            app.open_settings(tab);window=app.settings_window;window.geometry('720x650+100+60');root.update()
            ImageGrab.grab(window=int(window.frame(),0)).save(records/name)
        app.close_settings();app.close();pump(lambda:app.control.closed)
        try:root.destroy()
        except tk.TclError:pass
        assert not wire.is_open
        assert not any(data.startswith(b'$J') for data in wire.tx)
    print('Captured v5.3 UI with isolated simulation')


if __name__=='__main__':main()
