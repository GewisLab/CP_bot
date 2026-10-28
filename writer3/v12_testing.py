"""GUI and compiler acceptance using a serial simulator, without network calls."""
import copy
import io
import json
import struct
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from unittest.mock import patch


def self_test(report_path,resources):
    import tkinter as tk
    from tkinter import ttk
    from PIL import ImageGrab
    from .poetry_app import PoetryWorkbench
    from .poetry import glyph_library,compose,poetry_setup
    from .poetry55_testing import fixture_image,fixture_transport
    from .poetry_ai import AISettings
    from .poetry_media import ImageSettings
    from . import gfont_source,poetry_app
    from .gfont_ui import open_preview
    from .brush import BrushProfile
    from calibration_v2.writer_testing import ProgramWire

    target=Path(report_path).resolve();target.parent.mkdir(parents=True,exist_ok=True)
    checks=[];errors=[];root=tk.Tk();wire=ProgramWire()
    root.report_callback_exception=lambda typ,value,tb:errors.append(str(value))
    def pump(predicate,timeout=35):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            root.update()
            if predicate():return
            time.sleep(.01)
        raise AssertionError('GUI timeout: '+app.status.get())
    def capture(window,name):
        window.update();window.lift();window.attributes('-topmost',True);window.update_idletasks()
        time.sleep(.3);window.update()
        box=(window.winfo_rootx(),window.winfo_rooty(),window.winfo_rootx()+window.winfo_width(),window.winfo_rooty()+window.winfo_height())
        if sys.platform=='win32':
            import ctypes
            from ctypes import wintypes
            rect=wintypes.RECT()
            user=ctypes.windll.user32
            user.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT]
            user.GetAncestor.restype=wintypes.HWND
            hwnd=user.GetAncestor(window.winfo_id(),2)
            if ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd,9,ctypes.byref(rect),ctypes.sizeof(rect))==0:
                box=(rect.left,rect.top,rect.right,rect.bottom)
        ImageGrab.grab(bbox=box).save(target.parent/name)
        window.attributes('-topmost',False)
    catalog={'models':[{'model':'test-codex','isDefault':True}],'capabilities':{'imageGeneration':True}}
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='v12_gui_') as folder,patch('writer3.codex_provider.list_models',return_value=catalog):
        try:
            initial_scene=json.loads((resources/'examples/poetry/春江水暖_融合.scene.json').read_text('utf-8'))
            initial=compose(initial_scene['poem'],initial_scene,poetry_setup(),resources/'data/graphics.txt')
            assert initial['glyph_source']=='builtin'
            initial['generation']={'resume_probe':True}
            (Path(folder)/'生成作品.json').write_text(json.dumps(initial,ensure_ascii=False),encoding='utf-8')
            app=PoetryWorkbench(root,resources/'writer_data/artwork.json',folder,resources/'data/graphics.txt',serial_factory=lambda **kw:wire)
            assert app.work['generation']['resume_probe']
            checks.append('built-in font work restores without depending on an EXE extraction directory')
            app.last_poll=time.monotonic()+3600
            pump(lambda:app.api_model.get()=='test-codex')
            assert not wire.tx and not wire.is_open
            app.open_settings('model');root.update()
            assert not app.provider_api_frame.winfo_manager()
            assert not app.role_api_box.winfo_manager()
            assert app.current_ai_settings().auth_mode=='codex_cli'
            capture(app.settings_window,'v1.2_Codex模型设置.png')
            app.close_settings();checks.append('subscription selector and unified text/image/vision settings')

            raw='春春，江\n水暖鸭先知'
            glyphs=glyph_library(str(resources/'data/graphics.txt'))
            buffer=io.BytesIO()
            with zipfile.ZipFile(buffer,'w') as archive:
                for char in set(raw)-set('，\n'):
                    points=[];flags=[]
                    for stroke in glyphs[char]:
                        for index,(x,y) in enumerate(stroke):points.extend([x,-y]);flags.append(0 if index==0 else 1)
                    body=struct.pack('>Hi',ord(char),len(points))+struct.pack('>%df'%len(points),*points)+struct.pack('>i',len(flags))+bytes(flags)
                    archive.writestr(str(ord(char)),body)
            font=Path(folder)/'核验用原形字库.gfont';font.write_bytes(struct.pack('>ii',5,48)+bytes(48)+buffer.getvalue())
            app.poem_input.delete('1.0','end');app.poem_input.insert('1.0',raw)
            app.gfont_extra_paths.append(str(font));app.select_glyph_source(str(font));root.update()
            audit=app.audit_gfont();root.update()
            rows=audit.result_tree.get_children()
            assert len(rows)==len(raw)
            assert audit.audit_state['report']['text']==raw
            assert audit.result_tree.item(rows[0],'values')[1]==audit.result_tree.item(rows[1],'values')[1]=='春'
            audit.destroy()
            store=app.require_gfont()
            preview=open_preview(root,store,raw,on_confirm=lambda text,index:app.record_source_review(store,text,index))
            root.update();assert len(preview.preview_canvases)==1
            buttons=[w for w in preview.winfo_children() if isinstance(w,ttk.Button)]
            buttons[-1].invoke();assert app.source_reviews[store.sha256+':春']['manually_confirmed']
            capture(preview,'v1.2_字体笔顺核验.png');preview.destroy()
            app.poem_input.insert('end','龘');app.refresh_gfont_choices()
            index=next(i for i in range(app.glyph_menu.index('end')+1) if '核验用原形字库' in app.glyph_menu.entrycget(i,'label'))
            assert app.glyph_menu.entrycget(index,'state')=='disabled'
            try:app.prepare_font(app.editor_text())
            except ValueError:pass
            else:raise AssertionError('Missing character was not rejected')
            assert app.selected_font==str(font)
            checks.append('editor repeats/punctuation/newlines, source playback, persistent manual review and disabled missing fonts')

            app.poem_input.delete('1.0','end');app.poem_input.insert('1.0','春江水暖鸭先知')
            app.prepare_font(app.editor_text())
            scene=json.loads((resources/'examples/poetry/春江水暖_融合.scene.json').read_text('utf-8'))
            original=poetry_app.generate_scene
            seen=[]
            def fixture(*args,**kwargs):
                kwargs['transport']=fixture_transport(scene,seen)
                kwargs['image_transport']=lambda *a,**kw:fixture_image()
                return original(*args,**kwargs)
            text_scene=json.loads((resources/'examples/poetry/春江水暖.scene.json').read_text('utf-8'))
            unchanged=copy.deepcopy(app.work)
            with patch('writer3.poetry_app.generate_scene',side_effect=lambda *a,**kw:original(*a,**{**kw,'transport':fixture_transport(text_scene)})):
                app.start_generation(raw=scene['poem']);pump(lambda:not app.generating)
            assert app.candidate and app.work==unchanged,app.ai_status.get()
            assert app.candidate['scene']['schema']=='poetry-scene/1'
            assert app.candidate['report']['strategy_source']=='4.2'
            app.adopt_candidate();assert app.work['glyph_source']==str(font.resolve())
            unchanged=copy.deepcopy(app.work)
            with patch('writer3.poetry_app.generate_scene',side_effect=lambda *a,**kw:original(*a,**{**kw,'transport':lambda *a:'{}'})):
                app.start_generation(raw=scene['poem']);pump(lambda:not app.generating)
            assert app.work==unchanged and app.candidate is None
            assert not app.ai_button.instate(['disabled'])
            checks.append('4.2 direct text route keeps gfont and staged adoption; invalid replies preserve work and allow retry')
            app.generation_mode.set('图像转线')
            with patch('writer3.poetry_app.generate_scene',side_effect=fixture):
                app.start_generation(raw=scene['poem'])
                pump(lambda:not app.generating)
            assert app.candidate,app.ai_status.get()
            assert app.candidate['report']['prompt_version']=='poetry-xieyi-machine/5.5.3'
            app.adopt_candidate();assert app.work['glyph_source']==str(font.resolve())
            frozen=copy.deepcopy(app.work['strokes'])
            app.select_glyph_source('');assert app.work['strokes']==frozen
            checks.append('5.5.3 image route creates and adopts gfont work; changing selection preserves existing XY')

            app.brush_enabled.set(True);app.save_features()
            app.open_settings('brush');root.update()
            assert app.settings_pages['brush'].winfo_exists()
            capture(app.settings_window,'v1.2_笔锋三档设置.png');app.close_settings()
            try:app.brush_profiles(app.work)
            except ValueError:pass
            else:raise AssertionError('Unmeasured brush accepted')
            app.brush_enabled.set(False);app.save_features()
            assert app.brush_profiles(app.work) is None
            checks.append('brush option persists; three-height panel and missing-height rejection')

            app.control.connect('TEST');pump(lambda:not app.control.busy and app.state['ready'])
            app.control.record('origin');pump(lambda:not app.control.busy and 'origin' in app.control.setup.confirmed)
            app.control.heights(4.1,.2,0);pump(lambda:not app.control.busy and 'down' in app.control.setup.confirmed)
            app.brush_profile=BrushProfile(low_height=.2,middle_height=.3,high_height=.4)
            app.brush_enabled.set(True);app.kind.set('首字试写');app.run('write')
            pump(lambda:not app.control.busy,60)
            assert app.control.last_result['completed']
            assert app.control.last_program['brush']['used']
            heights=app.control.last_program['brush']['height_samples_mm']
            assert len(set(round(h,3) for row in heights if row for h in row))>1
            checks.append('configured text heights produce changing XYZ in serial simulator')
            app.kind.set('完整书画');capture(root,'v1.2_主界面.png')
            assert not errors,errors
            app.control.link.close();root.destroy()
        except BaseException:
            if root.winfo_exists():root.destroy()
            raise
    result={'ok':True,'frozen':bool(getattr(sys,'frozen',False)),'checks':checks,
            'physical_serial_opened':False,'live_provider_verified':False,'artistic_acceptance':False}
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))
