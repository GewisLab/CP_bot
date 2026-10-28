"""Exercise the real import dialog, worker, canvas, candidate and export offline."""
import copy
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch


def self_test(report_path,resources):
    import tkinter as tk
    from PIL import Image,ImageDraw
    from .poetry_app import PoetryWorkbench
    from .manual_layout_testing import capture_window
    from .poetry import compose,export_machine_bundle
    from .planner import build_program
    from .model import Setup
    from .lettering_size import validate
    target=Path(report_path).resolve();target.parent.mkdir(parents=True,exist_ok=True)
    root=tk.Tk();errors=[];checks=[];app=None
    root.report_callback_exception=lambda typ,value,tb:errors.append(str(value))
    prefix='EXE' if getattr(sys,'frozen',False) else '源码'
    catalog={'models':[{'model':'fixture','isDefault':True}],'capabilities':{'imageGeneration':True}}
    def no_serial(**kwargs):raise AssertionError('Unexpected hardware access')
    def pump(predicate,timeout=25):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            root.update()
            if predicate():return
            time.sleep(.01)
        raise AssertionError('GUI timeout: '+app.ai_status.get())
    def gesture(editor,mode,dx,dy):
        editor.selected='painting';editor.redraw();root.update()
        b=editor.boxes['painting'];s=editor.mapping[0]
        x,y=(b[2],b[3]) if mode=='resize' else ((b[0]+b[2])/2,(b[1]+b[3])/2)
        x,y=round(x),round(y);nx,ny=round(x+dx*s),round(y+dy*s)
        editor.canvas.event_generate('<ButtonPress-1>',x=x,y=y)
        assert editor.drag and editor.drag['mode']==mode
        editor.canvas.event_generate('<B1-Motion>',x=nx,y=ny,state=256);root.update()
        assert editor.draft
        editor.canvas.event_generate('<ButtonRelease-1>',x=nx,y=ny);root.update()
    def close(instance,window):
        instance.control.closing=True
        if instance.profile_timer:window.after_cancel(instance.profile_timer)
        if instance.timer:window.after_cancel(instance.timer)
        window.destroy()
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='import_gui_') as folder,patch('writer3.codex_provider.list_models',return_value=catalog):
        try:
            folder=Path(folder)
            svg=folder/'自选矢量.svg';svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><g transform="translate(4 5)"><path d="M20 150 Q90 10 160 150" stroke="blue" fill="none"/><circle cx="90" cy="70" r="25" fill="red"/></g></svg>',encoding='utf-8')
            png=folder/'透明线稿.png';im=Image.new('RGBA',(600,400),(0,0,0,0));draw=ImageDraw.Draw(im)
            draw.ellipse((50,50,550,350),outline='black',width=7);draw.line((100,200,500,200),fill='black',width=7);im.save(png)
            colors=folder/'彩色图.png';im=Image.new('RGB',(500,400),'#e3ecf0');draw=ImageDraw.Draw(im)
            draw.ellipse((60,40,240,350),fill='#ce442b');draw.polygon([(250,340),(450,340),(350,60)],fill='#295ea5');im.save(colors)
            app=PoetryWorkbench(root,resources/'writer_data/artwork.json',folder/'records',resources/'data/graphics.txt',serial_factory=no_serial)
            app.last_poll=10**20;root.update();initial=copy.deepcopy(app.work)
            with patch('writer3.image_import_ui.filedialog.askopenfilename',return_value=str(svg)):
                app.import_image_button.invoke();root.update()
            assert app.image_import_window.winfo_exists()
            capture_window(app.image_import_window,target.parent/(prefix+'_SVG导入选项.png'))
            app.image_import_start_button.invoke();pump(lambda:not app.generating)
            assert app.candidate,app.ai_status.get()
            assert app.work==initial and app.candidate['report']['mode']=='local_image_import'
            assert app.candidate['scene']['poem']==initial['title']
            assert app.candidate_work()['lettering_size']['passed']
            checks.append('import button opens SVG dialog; conversion retains lettering, stages candidate and leaves current work unchanged')
            expected=app.candidate_work();capture_window(app.candidate_window,target.parent/(prefix+'_SVG候选及题字.png'))
            app.adopt_candidate();root.update();assert app.work['strokes']==expected['strokes']
            assert Path(app.work['generation']['assets']['original_svg']).read_bytes()==svg.read_bytes()
            text_before=[s for s in app.work['strokes'] if s['phase']=='text']
            gesture(app.layout_editor,'resize',-25,-20)
            gesture(app.layout_editor,'move',10,-10)
            assert [s for s in app.work['strokes'] if s['phase']=='text']==text_before
            validate(app.work,app.control.setup)
            checks.append('SVG adoption preserves raw file, curve paths and lettering while painting group resizes and moves independently')
            previous=copy.deepcopy(app.work)
            app.start_image_import(png,'',smoothing=0);pump(lambda:not app.generating)
            assert app.candidate_work()['drawing_only'] and not app.candidate_work()['glyphs']
            assert app.work==previous
            assert 'disabled' in app.candidate_flow_controls.apply_button.state()
            assert 'disabled' in app.candidate_glyph_controls.mode_check.state()
            gesture(app.candidate_layout_editor,'resize',-55,-55)
            gesture(app.candidate_layout_editor,'move',12,15)
            expected=app.candidate_work();capture_window(app.candidate_window,target.parent/(prefix+'_PNG单线候选拖动.png'))
            app.candidate=None;app.restore_candidate()
            assert app.candidate_work()['strokes']==expected['strokes']
            app.adopt_candidate();root.update();assert app.work['strokes']==expected['strokes']
            assert not app.work['lettering_size']['applicable'] and set(app.layout_editor.boxes)=={'painting'}
            checks.append('transparent PNG becomes pure-art centreline candidate; actual drag/resize, candidate restore and adoption preserve exact paths')
            app.revision_input.insert('1.0','加一笔');app.generation_guard('revise')
            assert not app.generating and '重新转换' in app.ai_status.get()
            export=folder/'export'
            with patch('writer3.poetry_app.filedialog.askdirectory',return_value=str(export)):app.export_artwork()
            exported=json.loads((export/'artwork.json').read_text('utf-8'))
            assert exported['strokes']==app.work['strokes']
            assert (export/'导入原图.png').read_bytes()==png.read_bytes()
            assert (export/'作品预览.svg').is_file() and (export/'作品预览.png').is_file()
            capture_window(root,target.parent/(prefix+'_纯画作主预览.png'))
            checks.append('pure-art preview disables lettering controls and prevents AI revision; export contains exact paper paths, original image and monochrome SVG/PNG')
            other=tk.Toplevel(root)
            restored=PoetryWorkbench(other,resources/'writer_data/artwork.json',folder/'records',resources/'data/graphics.txt',serial_factory=no_serial)
            restored.last_poll=10**20;root.update()
            assert restored.work['strokes']==app.work['strokes']
            close(restored,other)
            assert app.paths()==[s['points'] for s in app.work['strokes']]
            checks.append('fresh application restores a pure imported work and execution paths exactly')
            # Export under a simulated calibration state; never open a port.
            from calibration_v2.writer_testing import ProgramWire
            from calibration_v2.writer_protocol import DirectLink
            from .z_reference import ZReference
            wire=ProgramWire();wire.xyz=[0.,0.,-4.];wire.parser_xyz=list(wire.xyz)
            link=DirectLink(serial_factory=lambda **kw:wire);link.connect('SIMULATED_IMPORT');link.stop_wait=.1
            try:
                state=link.snapshot();z=ZReference();z.record(state,link.generation,1,True)
                setup=copy.deepcopy(app.control.setup);setup.record('origin',state,link.generation)
                setup.apply_heights(z.coordinate(.5),z.coordinate(4.2),state,link.generation)
                before=list(wire.tx)
                program=export_machine_bundle(app.work,setup,state,link.generation,resources/'data/graphics.txt',export/'machine',z)
                assert program==build_program(setup,state,link.generation,app.paths(),'write',z)
                assert before==wire.tx and (export/'machine/书画.gcode').is_file()
            finally:link.close()
            checks.append('monochrome machine G-code and checkpointed trajectory export equal the direct planner under simulated calibration, with no motion sent')
            app.start_image_import(colors,'',mode='edges');pump(lambda:not app.generating)
            assert app.candidate['report']['conversion']['import_mode']=='edges'
            assert app.candidate['report']['network_used'] is False
            app.reconvert_candidate();root.update();assert app.image_import_window.winfo_exists()
            app.image_import_window.destroy()
            capture_window(app.candidate_window,target.parent/(prefix+'_彩图轮廓候选.png'))
            checks.append('colour PNG converts through edge extraction and can reopen conversion options using its retained source asset')
            current=copy.deepcopy(app.work);candidate=copy.deepcopy(app.candidate)
            blank=folder/'blank.png';Image.new('RGB',(100,100),'white').save(blank)
            app.start_image_import(blank,'');pump(lambda:not app.generating)
            assert app.work==current and app.candidate==candidate and '没有提取' in app.ai_status.get()
            waiting=threading.Event()
            def cancellable(*args,cancel=None,**kwargs):
                waiting.set()
                while not cancel.wait(.01):pass
                raise ValueError('已取消图像转换')
            with patch('writer3.image_import_ui.convert_file',side_effect=cancellable):
                app.start_image_import(png,'');pump(waiting.is_set)
                app.cancel_generation();pump(lambda:not app.generating)
            assert app.work==current and app.candidate==candidate
            checks.append('blank-file failure and cancellation retain current work and previous candidate')
            assert not errors,errors
            close(app,root)
        except BaseException:
            if root.winfo_exists():root.destroy()
            raise
    result={'ok':True,'frozen':bool(getattr(sys,'frozen',False)),'checks':checks,'hardware_executed':False,
            'external_model_requested':False,'artistic_acceptance':False}
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False))
