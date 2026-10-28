"""Check Tk's actual widget geometry at three font scales and four viewports."""
from __future__ import annotations

import json
import sys
import tempfile
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from writer3.poetry_app import PoetryWorkbench
from calibration_v2.writer_testing import ProgramWire


def main():
    records=ROOT.parent/'核验记录';checks=[];failures=[]
    for percent in (100,125,150):
        root=tk.Tk();root.tk.call('tk','scaling',percent/100*96/72)
        destroyed=[False]
        root.bind('<Destroy>',lambda e:destroyed.__setitem__(0,True) if e.widget is root else None,add='+')
        root.report_callback_exception=lambda typ,value,tb:failures.append(str(value))
        wire=ProgramWire()
        with tempfile.TemporaryDirectory(dir=records,prefix='layout_') as folder:
            app=PoetryWorkbench(root,ROOT/'writer_data/artwork.json',folder,ROOT/'data/graphics.txt',serial_factory=lambda **kw:wire)
            for width,height in ((1100,660),(1280,790),(1366,700),(1800,940)):
                root.geometry(f'{width}x{height}');root.update()
                actual=[root.winfo_width(),root.winfo_height()]
                for button in (app.stop_button,app.start_button,app.pause_button,app.resume_button,app.kind_box):
                    assert button.winfo_ismapped(),(percent,actual,'unmapped')
                    assert button.winfo_rootx()>=root.winfo_rootx(),(percent,actual,'left overflow')
                    assert button.winfo_rootx()+button.winfo_width()<=root.winfo_rootx()+root.winfo_width(),(percent,actual,'right overflow')
                    assert button.winfo_rooty()+button.winfo_height()<=root.winfo_rooty()+root.winfo_height(),(percent,actual,'bottom overflow')
                assert app.canvas.winfo_width()>=280,(percent,actual,'preview too small')
                for button in (app.ai_button,app.modify_button,app.undo_button,app.origin_button,app.stop_button,app.ink_button,app.ink_dry_button):
                    font=tkfont.Font(root=root,font=('Microsoft YaHei UI',10))
                    assert button.winfo_width()>=font.measure(button.cget('text'))+10,(percent,actual,button.cget('text'),'text clipped')
                checks.append({'font_scale_percent':percent,'viewport':actual,'preview_width':app.canvas.winfo_width(),'fixed_controls_visible':True})
            app.open_settings('layout');root.update()
            assert app.settings_window.winfo_width()>=630
            app.open_settings('ink');root.update()
            app.settings_window.geometry('630x500');root.update()
            app.ink_scroll.yview_moveto(1);root.update()
            assert app.ink_apply_button.winfo_ismapped()
            assert app.ink_apply_button.winfo_rootx()+app.ink_apply_button.winfo_width()<=app.settings_window.winfo_rootx()+app.settings_window.winfo_width()
            assert app.ink_apply_button.winfo_rooty()+app.ink_apply_button.winfo_height()<=app.settings_window.winfo_rooty()+app.settings_window.winfo_height()
            app.close_settings();app.close()
            import time
            until=time.monotonic()+5
            while not destroyed[0] and time.monotonic()<until:root.update();time.sleep(.01)
            try:root.destroy()
            except tk.TclError:pass
            assert not wire.is_open and not wire.tx
    report={'ok':not failures,'checks':checks,'callback_errors':failures,'real_hardware_opened':False,
            'method':'fresh Tk root at explicit font DPI; physical display settings were not changed'}
    (records/'layout.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({'ok':not failures,'viewports':len(checks)}))
    assert not failures


if __name__=='__main__':main()
