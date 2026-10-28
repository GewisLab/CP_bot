"""Inspect real Tk controls with a gated AI fixture and simulated controller."""
from pathlib import Path
import json
import sys
import tempfile
import threading
import time
import tkinter as tk
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from PIL import ImageGrab
from calibration_v2.writer_testing import ProgramWire
from writer3.poetry_app import PoetryWorkbench
from writer3.poetry_ai import AISettings
from writer3 import poetry_app


def main():
    records=ROOT.parent/'核验记录';checks=[];gate=threading.Event();entered=threading.Event()
    with tempfile.TemporaryDirectory(dir=records,prefix='interaction_capture_') as folder:
        root=tk.Tk();wire=ProgramWire();closed=[False]
        root.bind('<Destroy>',lambda e:closed.__setitem__(0,True) if e.widget is root else None,add='+')
        app=PoetryWorkbench(root,ROOT/'writer_data/artwork.json',folder,ROOT/'data/graphics.txt',serial_factory=lambda **kw:wire)
        app.last_poll=time.monotonic()+3600
        def pump(predicate):
            until=time.monotonic()+10
            while time.monotonic()<until:
                root.update()
                if predicate():return
                time.sleep(.003)
            raise AssertionError(app.status.get())
        def capture(name):
            root.geometry('1280x790');root.update()
            ImageGrab.grab(window=int(root.frame(),0)).save(records/name)
        scene=json.loads((ROOT/'examples/poetry/春江水暖_融合.scene.json').read_text(encoding='utf-8'))
        def ai_fixture(*args,**kwargs):
            entered.set();gate.wait(10);return scene,{'mode':'fixture'}
        try:
            app.control.connect('TEST');pump(lambda:not app.control.busy and app.state['ready'])
            app.control.record('origin');pump(lambda:not app.control.busy and 'origin' in app.control.setup.confirmed)
            app.control.heights(-1,1);pump(lambda:not app.control.busy)
            with patch.object(poetry_app,'generate_scene',ai_fixture):
                app.start_generation(AISettings('http://localhost:9999/v1','fixture'),scene['poem'])
                pump(entered.is_set)
                assert not app.origin_button.instate(['disabled']) and not app.jog_buttons[0].instate(['disabled'])
                capture('AI生成时设备控制.png')
                app.cancel_generation();gate.set()
            checks.append('AI in flight leaves device controls enabled')
            wire.execution_delay=.025;app.kind.set('完整书画');app.run('write')
            pump(lambda:app.execution is not None and app.execution['phase']=='draw')
            app.pause_button.invoke();pump(lambda:app.state.get('status')=='Hold:0' and not app.resume_button.instate(['disabled']))
            assert app.canvas.find_withtag('pen_cursor') and '已完成' in app.preview_info.get()
            capture('实时笔画预览.png')
            checks.append('paused live preview shows current stroke, checkpoint completion and readback cursor')
            app.stop_button.invoke();pump(lambda:not app.control.busy and app.state['ready'] and not app.jog_buttons[0].instate(['disabled']))
            app.right_scroll.yview_moveto(1);capture('停止后恢复控制.png')
            assert not app.control.link.abort.is_set() and not app.control.link.paused.is_set()
            checks.append('stop restores connection and manual movement controls without a reconnect')
            app.origin_button.invoke();pump(lambda:not app.control.busy and 'origin' in app.control.setup.confirmed and app.execution is None)
            cursor=app.canvas.coords(app.canvas.find_withtag('pen_cursor')[0]);_,ox,oy=app.preview_map
            assert abs((cursor[0]+cursor[2])/2-ox)<.01 and abs((cursor[1]+cursor[3])/2-oy)<.01
            checks.append('recording a new paper origin resets the completed preview and remaps the live cursor')
        finally:
            gate.set();app.close();pump(lambda:closed[0])
    result={'ok':True,'checks':checks,'real_hardware_opened':False,
            'screenshots':['AI生成时设备控制.png','实时笔画预览.png','停止后恢复控制.png']}
    (records/'interaction_visual.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'checks':len(checks)}))


if __name__=='__main__':main()
