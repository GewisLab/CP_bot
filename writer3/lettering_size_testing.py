"""Regression acceptance for stale text frames and the 60 by 60 mm cell floor."""
import copy
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch


def self_test(report_path,resources):
    import tkinter as tk
    from .lettering_size import assessment,cells_box,validate
    from .manual_layout import frame_bounds,group_bounds,layout_state
    from .manual_layout_testing import capture_window
    from .moxing2 import convert_scene
    from .moxing2_testing import fixture
    from .poetry import compose,poetry_setup
    from .poetry_app import PoetryWorkbench
    target=Path(report_path).resolve();target.parent.mkdir(parents=True,exist_ok=True)
    root=tk.Tk();checks=[];errors=[]
    root.report_callback_exception=lambda typ,value,tb:errors.append(str(value))
    catalog={'models':[{'model':'fixture','isDefault':True}],'capabilities':{'imageGeneration':True}}
    prefix='EXE' if getattr(sys,'frozen',False) else '源码'
    def no_serial(**kwargs):raise AssertionError('Unexpected hardware access')
    def resize(editor,delta):
        editor.selected='text';editor.redraw();root.update()
        x0,y0,x1,y1=editor.boxes['text'];scale=editor.mapping[0];canvas=editor.canvas
        x,y=round(x1),round(y1)
        canvas.event_generate('<ButtonPress-1>',x=x,y=y)
        assert editor.drag and editor.drag['mode']=='resize'
        canvas.event_generate('<B1-Motion>',x=round(x+delta*scale),y=round(y+delta*scale),state=256)
        canvas.event_generate('<ButtonRelease-1>',x=round(x+delta*scale),y=round(y+delta*scale));root.update()
    def close(app,window):
        app.control.closing=True
        if app.profile_timer:window.after_cancel(app.profile_timer)
        if app.timer:window.after_cancel(app.timer)
        window.destroy()
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='cell60_gui_') as folder,patch('writer3.codex_provider.list_models',return_value=catalog):
        try:
            text='春江水暖鸭先知';scene=convert_scene(fixture(),text)
            original=compose(text,scene,poetry_setup(),resources/'data/graphics.txt')
            old_state=layout_state();old_state['text']['scale']=.2
            old_state['text_flow']={'orientation':'horizontal','per_line':7,'center':True}
            old_state['text_frame']={'bounds':[0,0,260,480],'center_x':True,'center_y':True}
            legacy=copy.deepcopy(original);legacy['manual_layout']=old_state;legacy['generation']={'manual_layout':old_state}
            saved=Path(folder)/'生成作品.json';saved.write_text(json.dumps(legacy,ensure_ascii=False),encoding='utf-8');old_bytes=saved.read_bytes()
            app=PoetryWorkbench(root,resources/'writer_data/artwork.json',folder,resources/'data/graphics.txt',serial_factory=no_serial)
            app.last_poll=10**20;root.update()
            validate(app.work,app.control.setup)
            assert 'layout_recovery' in app.work and saved.read_bytes()==old_bytes
            assert app.work['title']==text and app.work['scene']==scene
            checks.append('legacy undersized impossible layout recovers with a visible notice and leaves its saved source file untouched')
            controls=app.text_flow_controls
            controls.orientation.set('竖排');controls.count.set('4');controls.frame_center_x.set(True);controls.frame_center_y.set(True)
            controls.frame_apply_button.invoke();root.update()
            vertical=frame_bounds(app.work,'text')
            controls.orientation.set('横排');controls.count.set('3');controls.apply_button.invoke();root.update()
            horizontal=frame_bounds(app.work,'text')
            assert horizontal!=vertical and horizontal==cells_box(app.work)
            assert app.work['text_frame_fit']==1. and assessment(app.work)['passed']
            assert group_bounds(app.work,'text')[2]-group_bounds(app.work,'text')[0]>.7*(horizontal[2]-horizontal[0])
            capture_window(root,target.parent/(prefix+'_切换排列后的紧凑字框.png'))
            checks.append('switching row/column layout rebuilds a tight occupied-cell frame without shrinking glyphs into cached empty space')
            before=copy.deepcopy(app.work)
            controls.count.set('7');controls.apply_button.invoke();root.update()
            assert app.work==before and controls.count.get()=='3'
            assert '60×60' in controls.feedback.get()
            checks.append('an impossible seven-character row reports the 60 mm requirement and preserves the work and previous controls')
            from .poetry_ai import AISettings
            from .lettering_size import LetteringSizeError
            from unittest.mock import Mock
            controls.count.set('7');transport=Mock()
            try:app.start_generation(settings=AISettings('http://localhost/v1','fixture'),raw=text,transport=transport)
            except LetteringSizeError:pass
            else:raise AssertionError('Invalid row should be rejected before requesting a model')
            transport.assert_not_called();assert not app.generating
            checks.append('impossible requested text layout is rejected before any model request')
            resize(app.layout_editor,-10000)
            minimum=assessment(app.work)['min_actual_mm']
            assert 60.<=min(minimum)<=60.01
            assert '60' in app.preview_info.get()
            capture_window(root,target.parent/(prefix+'_缩放到60毫米下限.png'))
            checks.append('actual bottom-right mouse shrink stops at 60 by 60 mm and displays the measured minimum cell')
            resize(app.layout_editor,10000)
            frame=frame_bounds(app.work,'text');ink=group_bounds(app.work,'text')
            assert min(assessment(app.work)['min_actual_mm'])>=60.
            assert ink[2]-ink[0]>.7*(frame[2]-frame[0])
            assert app.paths()==[s['points'] for s in app.work['strokes']]
            checks.append('maximum mouse enlargement grows glyphs with the tight frame and keeps preview/execution paths identical')
            snapshot=copy.deepcopy(app.work);output=Path(folder)/'export';output.mkdir()
            with patch('writer3.poetry_app.filedialog.askdirectory',return_value=str(output)):app.export_artwork()
            report=json.loads((output/'生成报告.json').read_text('utf-8'))
            assert report['lettering_size']['passed'] and len(report['lettering_size']['characters'])==len(text)
            other=tk.Toplevel(root)
            restored=PoetryWorkbench(other,resources/'writer_data/artwork.json',folder,resources/'data/graphics.txt',serial_factory=no_serial)
            restored.last_poll=10**20;root.update()
            assert restored.work['strokes']==snapshot['strokes']
            validate(restored.work,restored.control.setup);close(restored,other)
            checks.append('export reports every occupied cell; a fresh application restores the exact compliant points and frame')
            candidate_folder=Path(folder)/'old_candidate';candidate_folder.mkdir()
            app.candidate={'input':text,'scene':scene,'glyph_source':'builtin','folder':str(candidate_folder),
                           'report':{'manual_layout':old_state,'quality':{'adoptable':True,'passed':True,'issues':[]}}}
            app.show_candidate();root.update()
            recovered=app.candidate_work();validate(recovered,app.control.setup)
            assert 'layout_recovery' in app.candidate['report']
            candidate_controls=app.candidate_flow_controls
            candidate_controls.orientation.set('横排');candidate_controls.count.set('3')
            candidate_controls.apply_button.invoke();root.update()
            expected=app.candidate_work();validate(expected,app.control.setup)
            app.adopt_candidate();assert app.work['strokes']==expected['strokes']
            validate(app.work,app.control.setup)
            checks.append('legacy candidates recover, can change row length, and adopt the same compliant frame and source-ordered glyph paths')
            assert not errors,errors
            close(app,root)
        except BaseException:
            if root.winfo_exists():root.destroy()
            raise
    result={'ok':True,'frozen':bool(getattr(sys,'frozen',False)),'checks':checks,
            'minimum_cell_mm':[60,60],'basis':'occupied_character_cell',
            'real_hardware_executed':False,'external_model_requested':False,'artistic_acceptance':False}
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))
