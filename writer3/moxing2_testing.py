"""Source/frozen GUI acceptance of Moxing candidates without network or devices."""
import copy
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch


def fixture():
    return {'title': '春山', 'concept': '山水留白', 'strokes': [
        {'name': '山', 'd': 'M 60 550 C 220 110 580 110 900 550', 'pressure': .65, 'speed': .7},
        {'name': '水', 'd': 'M 60 750 Q 460 680 920 750', 'pressure': .2, 'speed': .8},
        {'name': '岸', 'd': 'M 120 890 L 880 890', 'pressure': .5, 'speed': .8}]}


def self_test(report_path, resources):
    import tkinter as tk
    from PIL import Image
    from .poetry_app import PoetryWorkbench
    from .poetry_ai import AISettings
    from .poetry_workflow_ui import MODES
    from .poetry_media import WorkflowStore
    from . import moxing2_engine

    target = Path(report_path).resolve(); target.parent.mkdir(parents=True, exist_ok=True)
    checks = []; errors = []; root = tk.Tk()
    root.report_callback_exception = lambda typ, value, tb: errors.append(str(value))
    def pump(predicate, timeout=30):
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            root.update()
            if predicate(): return
            time.sleep(.01)
        raise AssertionError('GUI timeout: '+app.ai_status.get())
    def no_serial(**kwargs):
        raise AssertionError('Unexpected hardware access')
    def capture(window, name):
        # Render only this application's HWND, even while another app is in front.
        import ctypes
        import struct
        from ctypes import wintypes
        window.update(); window.update_idletasks()
        user=ctypes.windll.user32; gdi=ctypes.windll.gdi32
        user.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT]; user.GetAncestor.restype=wintypes.HWND
        user.GetWindowDC.argtypes=[wintypes.HWND]; user.GetWindowDC.restype=wintypes.HDC
        user.GetWindowRect.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.RECT)]
        user.PrintWindow.argtypes=[wintypes.HWND,wintypes.HDC,wintypes.UINT]
        user.ReleaseDC.argtypes=[wintypes.HWND,wintypes.HDC]
        gdi.CreateCompatibleDC.argtypes=[wintypes.HDC]; gdi.CreateCompatibleDC.restype=wintypes.HDC
        gdi.CreateCompatibleBitmap.argtypes=[wintypes.HDC,ctypes.c_int,ctypes.c_int]; gdi.CreateCompatibleBitmap.restype=wintypes.HBITMAP
        gdi.SelectObject.argtypes=[wintypes.HDC,wintypes.HGDIOBJ]; gdi.SelectObject.restype=wintypes.HGDIOBJ
        gdi.GetDIBits.argtypes=[wintypes.HDC,wintypes.HBITMAP,wintypes.UINT,wintypes.UINT,ctypes.c_void_p,ctypes.c_void_p,wintypes.UINT]
        gdi.DeleteObject.argtypes=[wintypes.HGDIOBJ]; gdi.DeleteDC.argtypes=[wintypes.HDC]
        hwnd=user.GetAncestor(window.winfo_id(),2); rect=wintypes.RECT()
        user.GetWindowRect(hwnd,ctypes.byref(rect)); w=rect.right-rect.left; h=rect.bottom-rect.top
        dc=user.GetWindowDC(hwnd); mem=gdi.CreateCompatibleDC(dc); bitmap=gdi.CreateCompatibleBitmap(dc,w,h)
        previous=gdi.SelectObject(mem,bitmap)
        try:
            assert user.PrintWindow(hwnd,mem,2),'Unable to render own application window'
            header=ctypes.create_string_buffer(struct.pack('<IiiHHIIiiII',40,w,-h,1,32,0,w*h*4,0,0,0,0))
            pixels=ctypes.create_string_buffer(w*h*4)
            assert gdi.GetDIBits(mem,bitmap,0,h,pixels,header,0)==h
            Image.frombytes('RGB',(w,h),pixels.raw,'raw','BGRX').save(target.parent/name)
        finally:
            gdi.SelectObject(mem,previous);gdi.DeleteObject(bitmap);gdi.DeleteDC(mem);user.ReleaseDC(hwnd,dc)
    catalog = {'models': [{'model': 'test-codex', 'isDefault': True}], 'capabilities': {'imageGeneration': True}}
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='moxing_gui_') as folder, patch('writer3.codex_provider.list_models', return_value=catalog):
        try:
            app = PoetryWorkbench(root, resources/'writer_data/artwork.json', folder, resources/'data/graphics.txt', serial_factory=no_serial)
            app.last_poll = time.monotonic()+3600
            app.load_provider('custom')
            app.generation_mode.set(next(k for k,v in MODES.items() if v=='moxing2'))
            app.mode_box.event_generate('<<ComboboxSelected>>'); root.update()
            app.moxing_complexity.set('细致'); app.moxing_complexity_box.event_generate('<<ComboboxSelected>>'); root.update()
            saved = WorkflowStore(Path(folder)/'创作流程设置.json')
            assert saved.value['mode']=='moxing2' and saved.value['moxing_complexity']=='细致'
            assert app.moxing_options.winfo_manager()=='pack'
            checks.append('mode selector and complexity save/reload')
            settings = AISettings('http://localhost/v1', 'fixture')
            source = fixture(); seen = []
            def transport(settings, messages, left):
                seen.append(messages)
                return json.dumps(source, ensure_ascii=False)
            unchanged = copy.deepcopy(app.work)
            app.start_generation(settings=settings, raw='春', transport=transport)
            pump(lambda: not app.generating)
            assert app.candidate, app.ai_status.get()
            assert app.work==unchanged
            assert app.candidate['report']['moxing_scene']==source
            assert seen[0][0]['content']==moxing2_engine.SYSTEM
            assert app.candidate['report']['complexity']=='细致'
            checks.append('actual GUI generate stages an original Moxing candidate without adopting')
            capture(root, '墨行AI2_主界面.png')
            app.show_candidate(); root.update()
            capture(app.candidate_window, '墨行AI2_候选预览.png')
            assert (Path(app.candidate['folder'])/'整幅预览.png').exists() or app.candidate_images()
            app.candidate_window.destroy(); app.candidate_window=None
            snapshot=copy.deepcopy(app.candidate)
            app.candidate=None; app.restore_candidate()
            assert app.candidate['report']['moxing_scene']==snapshot['report']['moxing_scene']
            checks.append('candidate preview and disk restoration retain source scene')
            app.poem_input.delete('1.0','end'); app.poem_input.insert('1.0','春')
            source['strokes'][0]['d']='M 60 550 C 220 120 580 100 900 550'
            app.start_generation(settings=settings, raw='春', transport=transport, revision=True, instruction='调整山势')
            pump(lambda: not app.generating)
            assert app.candidate['report']['old_scene_sent']
            assert '上一版配画' in seen[-1][1]['content']
            app.adopt_candidate()
            assert app.work['generation']['moxing_scene']==source
            assert app.candidate is None
            checks.append('explicit candidate revision sends source; adoption installs matching machine paths')
            installed=copy.deepcopy(app.work)
            app.start_generation(settings=settings, raw='春', transport=lambda *args:'{}')
            pump(lambda: not app.generating)
            assert app.work==installed and app.candidate is None
            assert not app.ai_button.instate(['disabled'])
            checks.append('invalid reply preserves installed work and restores controls')
            entered=threading.Event(); release=threading.Event()
            def delayed(*args):
                entered.set(); release.wait(5)
                return json.dumps(source)
            app.start_generation(settings=settings, raw='春', transport=delayed)
            pump(entered.is_set); app.ai_cancel.set(); release.set()
            pump(lambda: not app.generating)
            assert app.work==installed and app.candidate is None
            checks.append('cancelled response is never staged or installed')
            assert not errors, errors
            app.control.closing=True
            if app.profile_timer: root.after_cancel(app.profile_timer); app.profile_timer=None
            app.flush_profile()
            root.destroy()
        except BaseException:
            if root.winfo_exists(): root.destroy()
            raise
    result={'ok':True,'frozen':bool(getattr(sys,'frozen',False)),'checks':checks,
            'physical_serial_opened':False,'live_provider_verified':False,'artistic_acceptance':False,
            'prompt_version':'moxing-ai/2.0.0'}
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))
