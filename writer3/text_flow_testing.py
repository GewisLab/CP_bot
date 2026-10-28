"""Source/frozen UI acceptance for real glyph arrangement, controls and storage."""
import copy
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch


def glyph_centers(work):
    from calibration_v2.artwork import bbox
    groups={}
    for stroke in work['strokes']:
        if stroke['phase']=='text':groups.setdefault(stroke['char_index'],[]).extend(stroke['points'])
    boxes={i:bbox(points) for i,points in groups.items()}
    return {i:((b[0]+b[2])/2,(b[1]+b[3])/2) for i,b in boxes.items()}


def self_test(report_path,resources):
    import tkinter as tk
    from .poetry_app import PoetryWorkbench
    from .poetry import compose,poetry_setup
    from .poetry_ai import AISettings
    from .moxing2 import convert_scene
    from .moxing2_testing import fixture
    from .manual_layout import group_bounds
    from .manual_layout_testing import capture_window
    target=Path(report_path).resolve();target.parent.mkdir(parents=True,exist_ok=True)
    checks=[];errors=[];root=tk.Tk()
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
    def set_controls(controls,mode,count,center):
        controls.orientation.set(mode);controls.mode_box.event_generate('<<ComboboxSelected>>')
        controls.count.set(str(count));controls.center.set(center)
    def close_app(app,window):
        app.control.closing=True
        if app.profile_timer:window.after_cancel(app.profile_timer)
        if app.timer:window.after_cancel(app.timer)
        window.destroy()
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='text_flow_gui_') as folder,patch('writer3.codex_provider.list_models',return_value=catalog):
        try:
            app=PoetryWorkbench(root,resources/'writer_data/artwork.json',folder,resources/'data/graphics.txt',serial_factory=no_serial)
            app.last_poll=time.monotonic()+3600
            text='春江水暖鸭先知';scene=convert_scene(fixture(),text)
            work=compose(text,scene,poetry_setup(),resources/'data/graphics.txt')
            app.install_work(work,{'mode':'flow_fixture'});root.update()
            original=copy.deepcopy(app.work);controls=app.text_flow_controls
            set_controls(controls,'横排',3,True);controls.apply_button.invoke();root.update()
            assert controls.unit.get()=='每行字数'
            assert app.work['manual_layout']['text_flow']=={'orientation':'horizontal','per_line':3,'center':True},app.status.get()
            p=glyph_centers(app.work)
            assert p[0][0]<p[1][0]<p[2][0] and p[3][1]>p[0][1]
            assert abs(p[6][0]-(p[0][0]+p[2][0])/2)<1e-4
            assert [s for s in app.work['strokes'] if s['phase']=='painting']==[s for s in original['strokes'] if s['phase']=='painting']
            capture_window(root,target.parent/(prefix+'_横排每行3字居中.png'))
            checks.append('horizontal control applies three characters per row and centers the final short row')
            set_controls(controls,'竖排',3,True);controls.apply_button.invoke();root.update()
            assert controls.unit.get()=='每列字数'
            p=glyph_centers(app.work)
            assert p[0][1]<p[1][1]<p[2][1] and p[3][0]<p[0][0]
            assert abs(p[6][1]-(p[0][1]+p[2][1])/2)<1e-4
            capture_window(root,target.parent/(prefix+'_竖排每列3字居中.png'))
            checks.append('vertical control applies three characters per column, reads right-to-left and centers short columns')
            controls.center_check.invoke();controls.apply_button.invoke();root.update()
            p=glyph_centers(app.work);assert abs(p[6][1]-p[0][1])<1e-4
            app.undo_revision();assert controls.center.get() and app.work['manual_layout']['text_flow']['center']
            controls.paper_center_button.invoke();root.update()
            box=group_bounds(app.work,'text');assert abs((box[0]+box[2])/2-app.control.setup.area_width/2)<1e-4
            checks.append('center checkbox toggles, undo restores controls, and paper centering moves the whole lettering frame')
            editor=app.layout_editor;editor.selected='text';app.preview();root.update()
            x0,y0,x1,y1=editor.boxes['text'];x,y=round(x1),round(y1)
            canvas=editor.canvas;canvas.event_generate('<ButtonPress-1>',x=x,y=y)
            canvas.event_generate('<B1-Motion>',x=round(x0+(x1-x0)*.8),y=round(y0+(y1-y0)*.8),state=256)
            canvas.event_generate('<ButtonRelease-1>',x=round(x0+(x1-x0)*.8),y=round(y0+(y1-y0)*.8));root.update()
            assert 60.<=min(app.work['lettering_size']['min_actual_mm'])<=60.1
            assert [len(s['points']) for s in app.work['strokes']]==[len(s['points']) for s in original['strokes']]
            assert app.paths()==[s['points'] for s in app.work['strokes']]
            checks.append('bottom-right resize preserves arrangement, source point counts and preview/execution agreement')
            snapshot=copy.deepcopy(app.work)
            controls.count.set('3.5');controls.apply_button.invoke();root.update()
            assert app.work==snapshot and '整数' in app.status.get()
            controls.load(snapshot['manual_layout']['text_flow'])
            output=Path(folder)/'export';output.mkdir()
            with patch('writer3.poetry_app.filedialog.askdirectory',return_value=str(output)):app.export_artwork()
            saved=json.loads((output/'artwork.json').read_text('utf-8'))
            assert saved['strokes']==snapshot['strokes']
            assert json.loads((output/'手动布局.json').read_text('utf-8'))['text_flow']==snapshot['manual_layout']['text_flow']
            restored_root=tk.Toplevel(root)
            restored=PoetryWorkbench(restored_root,resources/'writer_data/artwork.json',folder,resources/'data/graphics.txt',serial_factory=no_serial)
            restored.last_poll=time.monotonic()+3600;root.update()
            assert restored.work['strokes']==snapshot['strokes']
            assert restored.text_flow_controls.read()==snapshot['manual_layout']['text_flow']
            close_app(restored,restored_root)
            checks.append('invalid counts preserve work; export and new application instance restore exact arrangement and controls')
            app.load_provider('custom');app.generation_mode.set('墨行矢量')
            set_controls(controls,'横排',3,True)
            source=fixture();source['strokes'][0]['d']='M 60 550 C 200 110 580 110 900 550'
            current=copy.deepcopy(app.work)
            app.start_generation(settings=AISettings('http://localhost/v1','fixture'),raw=text,transport=lambda *args:json.dumps(source))
            pump(lambda:not app.generating)
            assert app.candidate,app.ai_status.get()
            assert app.candidate_work()['manual_layout']['text_flow']=={'orientation':'horizontal','per_line':3,'center':True}
            assert app.work==current
            checks.append('fresh generation uses selected arrangement while keeping installed work isolated')
            candidate_controls=app.candidate_flow_controls
            set_controls(candidate_controls,'竖排',3,False);candidate_controls.apply_button.invoke();root.update()
            candidate_controls.paper_center_button.invoke();root.update()
            expected=app.candidate_work()
            assert expected['manual_layout']['text_flow']=={'orientation':'vertical','per_line':3,'center':False}
            capture_window(app.candidate_window,target.parent/(prefix+'_候选文字排列.png'))
            app.candidate=None;app.restore_candidate()
            assert app.candidate_work()['strokes']==expected['strokes']
            app.adopt_candidate()
            assert app.work['strokes']==expected['strokes']
            assert app.text_flow_controls.read()==expected['manual_layout']['text_flow']
            checks.append('candidate controls change column length, persist on disk and transfer exact layout and controls on adoption')
            app.reset_manual_layout()
            assert app.work['manual_layout']['text_flow']==expected['manual_layout']['text_flow']
            set_controls(controls,'横排',0,True);controls.apply_button.invoke();root.update()
            assert app.work['manual_layout']['text_flow']['per_line']==0
            assert app.work['manual_layout']['text_flow']['orientation']=='horizontal'
            checks.append('reset retains text direction and centering; zero count selects automatic row length')
            assert not errors,errors
            close_app(app,root)
        except BaseException:
            if root.winfo_exists():root.destroy()
            raise
    result={'ok':True,'frozen':bool(getattr(sys,'frozen',False)),'checks':checks,
            'external_model_requested':False,'real_hardware_executed':False,'artistic_acceptance':False}
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))
