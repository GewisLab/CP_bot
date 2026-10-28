"""Source/frozen acceptance of individual glyph canvas gestures and saved paths."""
import copy
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch


def strokes(work,index):
    return [s for s in work['strokes'] if s['phase']=='text' and s['char_index']==index]


def self_test(report_path,resources):
    import tkinter as tk
    from .lettering_size import validate
    from .manual_layout_testing import capture_window
    from .moxing2 import convert_scene
    from .moxing2_testing import fixture
    from .poetry import compose,poetry_setup
    from .poetry_ai import AISettings
    from .poetry_app import PoetryWorkbench
    target=Path(report_path).resolve();target.parent.mkdir(parents=True,exist_ok=True)
    root=tk.Tk();checks=[];errors=[]
    root.report_callback_exception=lambda typ,value,tb:errors.append(str(value))
    catalog={'models':[{'model':'fixture','isDefault':True}],'capabilities':{'imageGeneration':True}}
    prefix='EXE' if getattr(sys,'frozen',False) else '源码'
    def no_serial(**kwargs):raise AssertionError('Unexpected hardware access')
    def pump(predicate,timeout=25):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            root.update()
            if predicate():return
            time.sleep(.01)
        raise AssertionError('GUI timeout: '+app.ai_status.get())
    def choose(controls,index):
        controls.select_box.current(index);controls.select_box.event_generate('<<ComboboxSelected>>');root.update()
    def gesture(editor,index,mode,dx,dy,release=True):
        editor.redraw();root.update();b=editor.glyph_boxes[index];scale=editor.mapping[0]
        x,y=(b[2],b[3]) if mode=='resize' else ((b[0]+b[2])/2,(b[1]+b[3])/2)
        x,y=round(x),round(y);nx,ny=round(x+dx*scale),round(y+dy*scale)
        canvas=editor.canvas;canvas.event_generate('<ButtonPress-1>',x=x,y=y)
        assert editor.drag and editor.drag['phase']==f'glyph:{index}' and editor.drag['mode']==mode
        canvas.event_generate('<B1-Motion>',x=nx,y=ny,state=256);root.update()
        if release:canvas.event_generate('<ButtonRelease-1>',x=nx,y=ny);root.update()
        return ((nx-x)/scale,(ny-y)/scale)
    def close(app,window):
        app.control.closing=True
        if app.profile_timer:window.after_cancel(app.profile_timer)
        if app.timer:window.after_cancel(app.timer)
        window.destroy()
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='glyph_gui_') as folder,patch('writer3.codex_provider.list_models',return_value=catalog):
        try:
            app=PoetryWorkbench(root,resources/'writer_data/artwork.json',folder,resources/'data/graphics.txt',serial_factory=no_serial)
            app.last_poll=10**20
            text='春春春';scene=convert_scene(fixture(),text)
            app.install_work(compose(text,scene,poetry_setup(),resources/'data/graphics.txt'),{'mode':'glyph_fixture'});root.update()
            initial=copy.deepcopy(app.work);controls=app.glyph_controls
            controls.mode_check.invoke();root.update()
            delta=gesture(app.layout_editor,1,'move',-20,15)
            assert controls.index()==1 and app.layout_editor.selected_glyph==1
            moved=copy.deepcopy(app.work)
            assert strokes(moved,0)==strokes(initial,0) and strokes(moved,2)==strokes(initial,2)
            for a,b in zip(strokes(initial,1),strokes(moved,1)):
                for p,q in zip(a['points'],b['points']):
                    assert abs(q[0]-p[0]-delta[0])<1e-4 and abs(q[1]-p[1]-delta[1])<1e-4
            assert [s for s in initial['strokes'] if s['phase']=='painting']==[s for s in moved['strokes'] if s['phase']=='painting']
            checks.append('actual click selects the second repeated character and moves only its source strokes')
            choose(controls,2);gesture(app.layout_editor,2,'move',-10,10)
            before=copy.deepcopy(app.work);gesture(app.layout_editor,2,'resize',12,12)
            assert app.work['glyphs'][2]['cell_bounds'][2]-app.work['glyphs'][2]['cell_bounds'][0]>70.
            assert strokes(app.work,0)==strokes(before,0) and strokes(app.work,1)==strokes(before,1)
            gesture(app.layout_editor,2,'resize',-10000,-10000)
            b=app.work['glyphs'][2]['cell_bounds'];assert abs(min(b[2]-b[0],b[3]-b[1])-60.)<1e-4
            assert '60.0' in controls.metrics.get()
            validate(app.work,app.control.setup)
            capture_window(root,target.parent/(prefix+'_选中字单独移动缩放.png'))
            checks.append('indexed selector distinguishes repeated characters; selected corner enlarges uniformly and stops shrinking at 60 mm')
            before=copy.deepcopy(app.work);choose(controls,1);controls.reset_button.invoke();root.update()
            assert strokes(app.work,1)==strokes(initial,1) and strokes(app.work,2)==strokes(before,2)
            app.undo_revision();root.update();assert app.work['strokes']==before['strokes']
            snapshot=copy.deepcopy(app.work)
            gesture(app.layout_editor,1,'move',5,5,release=False);app.layout_editor.cancel();root.update()
            assert app.work==snapshot
            checks.append('reset one character preserves the others, undo restores edits, and cancel discards a transient move')
            output=Path(folder)/'export';output.mkdir()
            with patch('writer3.poetry_app.filedialog.askdirectory',return_value=str(output)):app.export_artwork()
            exported=json.loads((output/'artwork.json').read_text('utf-8'))
            assert exported['strokes']==snapshot['strokes'] and exported['manual_layout']['glyph_edits']==snapshot['manual_layout']['glyph_edits']
            other=tk.Toplevel(root)
            restored=PoetryWorkbench(other,resources/'writer_data/artwork.json',folder,resources/'data/graphics.txt',serial_factory=no_serial)
            restored.last_poll=10**20;root.update()
            assert restored.work['strokes']==snapshot['strokes']
            validate(restored.work,restored.control.setup);close(restored,other)
            assert app.paths()==[s['points'] for s in snapshot['strokes']]
            checks.append('export, fresh application restore and execution use the exact individually adjusted paths')
            app.load_provider('custom');app.generation_mode.set('墨行矢量')
            source=fixture();source['strokes'][0]['d']='M 60 550 C 200 110 580 110 900 550'
            current=copy.deepcopy(app.work);cfg=AISettings('http://localhost/v1','fixture')
            app.start_generation(settings=cfg,raw=text,transport=lambda *args:json.dumps(source));pump(lambda:not app.generating)
            assert app.candidate,app.ai_status.get()
            assert not app.candidate_work().get('manual_layout',{}).get('glyph_edits')
            candidate_controls=app.candidate_glyph_controls;choose(candidate_controls,1)
            gesture(app.candidate_layout_editor,1,'move',-15,15)
            expected=app.candidate_work();edited=copy.deepcopy(expected['manual_layout']['glyph_edits'])
            assert app.work==current
            capture_window(app.candidate_window,target.parent/(prefix+'_候选逐字调整.png'))
            checks.append('fresh generation starts without old glyph edits; candidate glyph gestures stay isolated from installed work')
            revised=copy.deepcopy(source);revised['strokes'][0]['d']='M 60 550 C 200 120 580 100 900 550'
            app.start_generation(settings=cfg,raw=text,transport=lambda *args:json.dumps(revised),revision=True,instruction='调整山线')
            pump(lambda:not app.generating)
            assert app.candidate_work()['manual_layout']['glyph_edits']==edited
            app.candidate=None;app.restore_candidate()
            expected=app.candidate_work();app.adopt_candidate()
            assert app.work['strokes']==expected['strokes'] and app.work['manual_layout']['glyph_edits']==edited
            checks.append('explicit candidate revision, saved candidate restoration and adoption preserve edits by character index')
            app.layout_text_button.invoke();root.update();assert not app.layout_editor.glyph_mode
            before=copy.deepcopy(app.work);editor=app.layout_editor;x0,y0,x1,y1=editor.boxes['text'];scale=editor.mapping[0]
            x,y=round((x0+x1)/2),round((y0+y1)/2);nx,ny=round(x-10*scale),round(y+10*scale)
            editor.canvas.event_generate('<ButtonPress-1>',x=x,y=y)
            editor.canvas.event_generate('<B1-Motion>',x=nx,y=ny,state=256)
            editor.canvas.event_generate('<ButtonRelease-1>',x=nx,y=ny);root.update()
            for a,b in zip(before['strokes'],app.work['strokes']):
                if a['phase']=='text':
                    for p,q in zip(a['points'],b['points']):assert abs(q[0]-p[0]-(nx-x)/scale)<1e-4 and abs(q[1]-p[1]-(ny-y)/scale)<1e-4
                else:assert a==b
            app.glyph_controls.reset_all_button.invoke();root.update()
            assert not app.work.get('manual_layout',{}).get('glyph_edits')
            validate(app.work,app.control.setup)
            checks.append('whole lettering movement carries individual edits, and reset-all removes only individual transforms')
            assert not errors,errors
            close(app,root)
        except BaseException:
            if root.winfo_exists():root.destroy()
            raise
    result={'ok':True,'frozen':bool(getattr(sys,'frozen',False)),'checks':checks,
            'minimum_cell_mm':[60,60],'real_hardware_executed':False,'external_model_requested':False,'artistic_acceptance':False}
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))
