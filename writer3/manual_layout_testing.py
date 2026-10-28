"""Exercise actual Tk mouse events, persistence, candidates and exported geometry."""
import copy
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch


def capture_window(window, path):
    import ctypes
    import struct
    from ctypes import wintypes
    from PIL import Image
    window.update();window.update_idletasks()
    user=ctypes.windll.user32;gdi=ctypes.windll.gdi32
    user.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT];user.GetAncestor.restype=wintypes.HWND
    user.GetWindowDC.argtypes=[wintypes.HWND];user.GetWindowDC.restype=wintypes.HDC
    user.GetWindowRect.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.RECT)]
    user.PrintWindow.argtypes=[wintypes.HWND,wintypes.HDC,wintypes.UINT]
    user.ReleaseDC.argtypes=[wintypes.HWND,wintypes.HDC]
    gdi.CreateCompatibleDC.argtypes=[wintypes.HDC];gdi.CreateCompatibleDC.restype=wintypes.HDC
    gdi.CreateCompatibleBitmap.argtypes=[wintypes.HDC,ctypes.c_int,ctypes.c_int];gdi.CreateCompatibleBitmap.restype=wintypes.HBITMAP
    gdi.SelectObject.argtypes=[wintypes.HDC,wintypes.HGDIOBJ];gdi.SelectObject.restype=wintypes.HGDIOBJ
    gdi.GetDIBits.argtypes=[wintypes.HDC,wintypes.HBITMAP,wintypes.UINT,wintypes.UINT,ctypes.c_void_p,ctypes.c_void_p,wintypes.UINT]
    gdi.DeleteObject.argtypes=[wintypes.HGDIOBJ];gdi.DeleteDC.argtypes=[wintypes.HDC]
    hwnd=user.GetAncestor(window.winfo_id(),2);rect=wintypes.RECT();user.GetWindowRect(hwnd,ctypes.byref(rect))
    w,h=rect.right-rect.left,rect.bottom-rect.top
    dc=user.GetWindowDC(hwnd);mem=gdi.CreateCompatibleDC(dc);bitmap=gdi.CreateCompatibleBitmap(dc,w,h)
    previous=gdi.SelectObject(mem,bitmap)
    try:
        assert user.PrintWindow(hwnd,mem,2)
        header=ctypes.create_string_buffer(struct.pack('<IiiHHIIiiII',40,w,-h,1,32,0,w*h*4,0,0,0,0))
        pixels=ctypes.create_string_buffer(w*h*4)
        assert gdi.GetDIBits(mem,bitmap,0,h,pixels,header,0)==h
        Image.frombytes('RGB',(w,h),pixels.raw,'raw','BGRX').save(path)
    finally:
        gdi.SelectObject(mem,previous);gdi.DeleteObject(bitmap);gdi.DeleteDC(mem);user.ReleaseDC(hwnd,dc)


def self_test(report_path, resources):
    import tkinter as tk
    from .poetry_app import PoetryWorkbench
    from .poetry import compose,poetry_setup
    from .poetry_ai import AISettings
    from .moxing2 import convert_scene
    from .moxing2_testing import fixture
    from .manual_layout import group_bounds

    target=Path(report_path).resolve();target.parent.mkdir(parents=True,exist_ok=True)
    checks=[];errors=[];root=tk.Tk()
    root.report_callback_exception=lambda typ,value,tb:errors.append(str(value))
    catalog={'models':[{'model':'fixture','isDefault':True}],'capabilities':{'imageGeneration':True}}
    def no_serial(**kwargs):raise AssertionError('Unexpected hardware access')
    def pump(predicate,timeout=20):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            root.update()
            if predicate():return
            time.sleep(.01)
        raise AssertionError('GUI timeout: '+app.ai_status.get())
    def drag(editor,phase,mode,dx,dy,release=True):
        editor.selected=phase;editor.redraw();root.update()
        x0,y0,x1,y1=editor.boxes[phase];scale=editor.mapping[0]
        x,y=(x1,y1) if mode=='resize' else ((x0+x1)/2,(y0+y1)/2)
        x,y=round(x),round(y);canvas=editor.canvas
        canvas.event_generate('<ButtonPress-1>',x=x,y=y)
        assert editor.drag and editor.drag['mode']==mode,(mode,editor.drag)
        canvas.event_generate('<B1-Motion>',x=round(x+dx*scale),y=round(y+dy*scale),state=256)
        root.update()
        assert editor.draft is not None
        if release:
            canvas.event_generate('<ButtonRelease-1>',x=round(x+dx*scale),y=round(y+dy*scale));root.update()
        return editor
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='layout_gui_') as folder,patch('writer3.codex_provider.list_models',return_value=catalog):
        try:
            app=PoetryWorkbench(root,resources/'writer_data/artwork.json',folder,resources/'data/graphics.txt',serial_factory=no_serial)
            app.last_poll=time.monotonic()+3600
            scene=convert_scene(fixture(),'春');work=compose('春',scene,poetry_setup(),resources/'data/graphics.txt')
            app.install_work(work,{'mode':'layout_fixture'});root.update()
            initial=copy.deepcopy(app.work)
            app.select_layout_group('text');drag(app.layout_editor,'text','move',-20,30)
            moved=copy.deepcopy(app.work)
            assert moved['manual_layout']['text']['offset_mm'][0]<-19
            assert moved['manual_layout']['text']['offset_mm'][1]>29
            assert [s for s in moved['strokes'] if s['phase']=='painting']==[s for s in initial['strokes'] if s['phase']=='painting']
            assert app.paths()==[s['points'] for s in moved['strokes']]
            checks.append('actual mouse drag moves only lettering; execution paths match preview')
            app.undo_revision();assert app.work['strokes']==initial['strokes']
            checks.append('undo restores layout and original ordered paths')
            app.select_layout_group('painting');drag(app.layout_editor,'painting','move',-15,-25)
            box=group_bounds(app.work,'painting');w,h=box[2]-box[0],box[3]-box[1]
            drag(app.layout_editor,'painting','resize',-w*.25,-h*.25)
            assert abs(app.work['manual_layout']['painting']['scale']-.75)<.02
            box=group_bounds(app.work,'text');w,h=box[2]-box[0],box[3]-box[1]
            app.select_layout_group('text');drag(app.layout_editor,'text','resize',-w*.3,-h*.3)
            assert min(app.work['lettering_size']['min_actual_mm'])>=60.
            assert min(app.work['lettering_size']['min_actual_mm'])<=60.1
            assert [len(s['points']) for s in app.work['strokes']]==[len(s['points']) for s in initial['strokes']]
            checks.append('both bottom-right handles resize uniformly without changing stroke vertices or order')
            saved=copy.deepcopy(app.work)
            drag(app.layout_editor,'painting','move',10,10,release=False)
            app.layout_editor.cancel();root.update()
            assert app.work==saved and app.canvas.grab_current()!=app.canvas
            checks.append('cancel discards draft and releases mouse capture')
            drag(app.layout_editor,'painting','move',-10000,-10000)
            box=group_bounds(app.work,'painting');assert box[0]>=0 and box[1]>=0
            checks.append('mouse drag beyond the preview clamps the complete frame to paper')
            capture_window(root,target.parent/('EXE_布局拖拽.png' if getattr(sys,'frozen',False) else '源码_布局拖拽.png'))
            saved=copy.deepcopy(app.work)
            restored_root=tk.Toplevel(root)
            restored=PoetryWorkbench(restored_root,resources/'writer_data/artwork.json',folder,resources/'data/graphics.txt',serial_factory=no_serial)
            restored.last_poll=time.monotonic()+3600;root.update()
            assert restored.work['strokes']==saved['strokes'] and restored.work['manual_layout']==saved['manual_layout']
            restored.control.closing=True
            if restored.profile_timer:restored_root.after_cancel(restored.profile_timer)
            if restored.timer:restored_root.after_cancel(restored.timer)
            restored_root.destroy()
            checks.append('fresh application instance restores exact manual positions and scale')
            output=Path(folder)/'export';output.mkdir()
            with patch('writer3.poetry_app.filedialog.askdirectory',return_value=str(output)):app.export_artwork()
            exported=json.loads((output/'artwork.json').read_text('utf-8'))
            assert exported['strokes']==saved['strokes']
            assert json.loads((output/'手动布局.json').read_text('utf-8'))==saved['manual_layout']
            checks.append('exported artwork and layout use the edited paper coordinates')
            app.load_provider('custom');app.generation_mode.set('墨行矢量')
            source=fixture();source['strokes'][0]['d']='M 60 550 C 200 110 580 110 900 550'
            app.start_generation(settings=AISettings('http://localhost/v1','fixture'),raw='春',transport=lambda *args:json.dumps(source))
            pump(lambda:not app.generating)
            assert app.candidate,app.ai_status.get()
            current=copy.deepcopy(app.work)
            drag(app.candidate_layout_editor,'text','move',-20,20)
            candidate=copy.deepcopy(app.candidate)
            assert app.work==current
            assert candidate['manual_layout']==candidate['report']['manual_layout']
            capture_window(app.candidate_window,target.parent/('EXE_候选拖拽.png' if getattr(sys,'frozen',False) else '源码_候选拖拽.png'))
            app.candidate=None;app.restore_candidate()
            assert app.candidate['manual_layout']==candidate['manual_layout']
            expected=app.candidate_work()['strokes'];app.adopt_candidate()
            assert app.work['strokes']==expected and app.work['manual_layout']==candidate['manual_layout']
            checks.append('candidate drag stays isolated, survives restoration and is preserved on adoption')
            app.reset_manual_layout()
            assert 'manual_layout' not in app.work
            assert app.work['strokes']==compose('春',app.work['scene'],app.control.setup,app.work['glyph_source'])['strokes']
            checks.append('reset removes manual transforms and returns to automatic layout')
            assert not errors,errors
            app.control.closing=True
            if app.profile_timer:root.after_cancel(app.profile_timer)
            if app.timer:root.after_cancel(app.timer)
            root.destroy()
        except BaseException:
            if root.winfo_exists():root.destroy()
            raise
    result={'ok':True,'frozen':bool(getattr(sys,'frozen',False)),'checks':checks,
            'hardware_executed':False,'external_model_requested':False,'artistic_acceptance':False}
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))
