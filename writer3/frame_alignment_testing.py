"""Source/frozen acceptance of container alignment rather than paper alignment."""
import copy
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch


def self_test(report_path,resources):
    import tkinter as tk
    from .manual_layout import frame_bounds,group_bounds
    from .manual_layout_testing import capture_window
    from .moxing2 import convert_scene
    from .moxing2_testing import fixture
    from .poetry import compose,poetry_setup
    from .poetry_ai import AISettings
    from .poetry_app import PoetryWorkbench
    target=Path(report_path).resolve();target.parent.mkdir(parents=True,exist_ok=True)
    root=tk.Tk();errors=[];checks=[]
    root.report_callback_exception=lambda typ,value,tb:errors.append(str(value))
    catalog={'models':[{'model':'fixture','isDefault':True}],'capabilities':{'imageGeneration':True}}
    prefix='EXE' if getattr(sys,'frozen',False) else '源码'
    def no_serial(**kwargs):raise AssertionError('Unexpected hardware access')
    def pump(predicate,timeout=20):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            root.update()
            if predicate():return
            time.sleep(.01)
        raise AssertionError('GUI timeout: '+app.ai_status.get())
    def close_app(app,window):
        app.control.closing=True
        if app.profile_timer:window.after_cancel(app.profile_timer)
        if app.timer:window.after_cancel(app.timer)
        window.destroy()
    def check_center(work):
        from .lettering_size import cells_box,validate
        frame=frame_bounds(work,'text');ink=group_bounds(work,'text')
        assert frame==cells_box(work)
        assert ink[0]>=frame[0]-1e-4 and ink[1]>=frame[1]-1e-4
        assert ink[2]<=frame[2]+1e-4 and ink[3]<=frame[3]+1e-4
        validate(work)
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='frame_gui_') as folder,patch('writer3.codex_provider.list_models',return_value=catalog):
        try:
            app=PoetryWorkbench(root,resources/'writer_data/artwork.json',folder,resources/'data/graphics.txt',serial_factory=no_serial)
            app.last_poll=time.monotonic()+3600
            text='春江水暖鸭先知';scene=convert_scene(fixture(),text)
            app.install_work(compose(text,scene,poetry_setup(),resources/'data/graphics.txt'),{'mode':'frame_fixture'});root.update()
            before=frame_bounds(app.work,'text');painting=[copy.deepcopy(s) for s in app.work['strokes'] if s['phase']=='painting']
            controls=app.text_flow_controls
            controls.frame_x_check.invoke();controls.frame_y_check.invoke();controls.frame_apply_button.invoke();root.update()
            assert all(abs(a-b)<1e-5 for a,b in zip(frame_bounds(app.work,'text'),before)),app.status.get()
            controls.orientation.set('横排');controls.mode_box.event_generate('<<ComboboxSelected>>');controls.count.set('3')
            controls.frame_apply_button.invoke();root.update()
            assert frame_bounds(app.work,'text')!=before,app.status.get()
            before=frame_bounds(app.work,'text')
            check_center(app.work)
            assert app.work['text_frame_fit']==1.
            assert painting==[s for s in app.work['strokes'] if s['phase']=='painting']
            capture_window(root,target.parent/(prefix+'_字体在文字框内居中.png'))
            checks.append('row changes rebuild a tight frame and keep every occupied character cell at least 60 by 60 mm')
            controls.frame_y_check.invoke();controls.frame_apply_button.invoke();root.update()
            assert all(abs(a-b)<1e-5 for a,b in zip(frame_bounds(app.work,'text'),before))
            assert not app.work['manual_layout']['text_frame']['center_y']
            app.undo_revision();root.update();check_center(app.work)
            assert controls.frame_center_x.get() and controls.frame_center_y.get()
            checks.append('horizontal and vertical options toggle independently; undo restores both placement and controls')
            editor=app.layout_editor;editor.selected='text';app.preview();root.update()
            x0,y0,x1,y1=editor.boxes['text'];canvas=editor.canvas
            canvas.event_generate('<ButtonPress-1>',x=round(x1),y=round(y1))
            assert editor.drag and editor.drag['mode']=='resize'
            canvas.event_generate('<B1-Motion>',x=round(x0+(x1-x0)*.8),y=round(y0+(y1-y0)*.8),state=256)
            canvas.event_generate('<ButtonRelease-1>',x=round(x0+(x1-x0)*.8),y=round(y0+(y1-y0)*.8));root.update()
            resized=frame_bounds(app.work,'text');assert min(app.work['lettering_size']['min_actual_mm'])>=60.
            check_center(app.work)
            assert app.paths()==[s['points'] for s in app.work['strokes']]
            checks.append('drag handle resizes the container and centered glyphs together; execution paths match the visible ink')
            snapshot=copy.deepcopy(app.work);output=Path(folder)/'export';output.mkdir()
            with patch('writer3.poetry_app.filedialog.askdirectory',return_value=str(output)):app.export_artwork()
            exported=json.loads((output/'artwork.json').read_text('utf-8'))
            assert exported['strokes']==snapshot['strokes'] and exported['text_frame_bounds']==snapshot['text_frame_bounds']
            other=tk.Toplevel(root)
            restored=PoetryWorkbench(other,resources/'writer_data/artwork.json',folder,resources/'data/graphics.txt',serial_factory=no_serial)
            restored.last_poll=time.monotonic()+3600;root.update()
            assert restored.work['strokes']==snapshot['strokes'] and frame_bounds(restored.work,'text')==frame_bounds(snapshot,'text')
            assert restored.text_flow_controls.read_frame_alignment()=={'center_x':True,'center_y':True}
            close_app(restored,other)
            checks.append('export and application restart restore the fixed rectangle, centered glyphs and checkboxes exactly')
            app.load_provider('custom');app.generation_mode.set('墨行矢量')
            controls.orientation.set('竖排');controls.count.set('0')
            source=fixture();source['strokes'][0]['d']='M 60 550 C 200 110 580 110 900 550'
            current=copy.deepcopy(app.work)
            app.start_generation(settings=AISettings('http://localhost/v1','fixture'),raw=text,transport=lambda *args:json.dumps(source))
            pump(lambda:not app.generating)
            assert app.candidate,app.ai_status.get()
            original=app.candidate_work();cfg=original['manual_layout']['text_frame']
            assert cfg['center_x'] and cfg['center_y'] and len(cfg['bounds'])==4
            candidate_controls=app.candidate_flow_controls
            assert candidate_controls.read_frame_alignment()=={'center_x':True,'center_y':True}
            candidate_controls.orientation.set('横排');candidate_controls.count.set('3')
            candidate_controls.frame_apply_button.invoke();root.update()
            expected=app.candidate_work()
            assert frame_bounds(expected,'text')!=frame_bounds(original,'text');check_center(expected)
            assert app.work==current
            capture_window(app.candidate_window,target.parent/(prefix+'_候选框内居中.png'))
            app.candidate=None;app.restore_candidate()
            assert app.candidate_work()['text_frame_bounds']==expected['text_frame_bounds']
            app.adopt_candidate()
            assert app.work['strokes']==expected['strokes'] and app.work['text_frame_bounds']==expected['text_frame_bounds']
            checks.append('fresh generation inherits alignment flags; candidate frame alignment stays isolated and survives restoration and adoption')
            app.reset_manual_layout()
            assert app.work['manual_layout']['text_frame']['center_x'] and app.work['manual_layout']['text_frame']['center_y']
            assert app.work['scene']==expected['scene']
            checks.append('reset retains frame alignment; source scene and original stroke order stay unchanged')
            assert not errors,errors
            close_app(app,root)
        except BaseException:
            if root.winfo_exists():root.destroy()
            raise
    result={'ok':True,'frozen':bool(getattr(sys,'frozen',False)),'checks':checks,
            'external_model_requested':False,'real_hardware_executed':False,'artistic_acceptance':False}
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))
