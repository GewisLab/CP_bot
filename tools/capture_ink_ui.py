"""Capture this application's own windows with DPI-correct HWND screenshots."""
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from PIL import ImageGrab
from writer3.poetry_app import PoetryWorkbench
from writer3.model import InkSettings
from calibration_v2.writer_testing import ProgramWire


def main():
    records=ROOT.parent/'核验记录'
    with tempfile.TemporaryDirectory(dir=records,prefix='ink_capture_') as folder:
        root=tk.Tk();wire=ProgramWire()
        app=PoetryWorkbench(root,ROOT/'writer_data/artwork.json',folder,ROOT/'data/graphics.txt',serial_factory=lambda **kw:wire)
        app.control.setup.ink=InkSettings(False,-50,-30,-10,0,900,1,120)
        app.sync_fields(('ink',));app.status.set('界面核验样例：坐标为模拟值，未连接真实机器。')
        root.geometry('1280x790+30+30');root.update()
        ImageGrab.grab(window=int(root.frame(),0)).save(records/'蘸墨主界面.png')
        app.open_settings('ink');window=app.settings_window
        window.geometry('720x760+100+60');root.update()
        ImageGrab.grab(window=int(window.frame(),0)).save(records/'蘸墨设置.png')
        app.close_settings();app.close()
        until=time.monotonic()+5
        while not app.control.closed and time.monotonic()<until:root.update();time.sleep(.01)
        try:root.destroy()
        except tk.TclError:pass
        assert not wire.tx and not wire.is_open
    print('Captured ink UI without opening hardware')


if __name__=='__main__':main()
