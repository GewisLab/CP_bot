"""Exercise mouse line editing and immediate font replacement through real widgets."""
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
    from PIL import Image,ImageDraw
    from .poetry_app import PoetryWorkbench
    from .manual_layout_testing import capture_window
    from .poetry import glyph_library,save_bundle
    from .manual_layout import group_bounds
    target=Path(report_path).resolve();target.parent.mkdir(parents=True,exist_ok=True)
    root=tk.Tk();errors=[];checks=[];app=None
    root.report_callback_exception=lambda typ,value,tb:errors.append(str(value))
    def no_serial(**kwargs):raise AssertionError('Unexpected hardware access')
    def pump(predicate=lambda:True):
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            root.update();assert not errors,errors
            if predicate():return
            time.sleep(.005)
        raise AssertionError('Editing UI timeout: '+app.status.get())
    def make_font(path,text):
        library=glyph_library(str(resources/'data/graphics.txt'));buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w') as archive:
            for char in dict.fromkeys(text):
                values=[];flags=[]
                for stroke in library[char]:
                    for i,(x,y) in enumerate(stroke):values.extend([x+.2*y,-y]);flags.append(0 if i==0 else 1)
                body=struct.pack('>Hi',ord(char),len(values))+struct.pack(f'>{len(values)}f',*values)
                archive.writestr(str(ord(char)),body+struct.pack('>i',len(flags))+bytes(flags))
        path.write_bytes(struct.pack('>ii',5,48)+bytes(48)+buffer.getvalue());return path
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='editing_records_') as folder, \
            patch('writer3.codex_provider.list_models',return_value={'models':[]}):
        try:
            folder=Path(folder);source=folder/'待编辑线条.png'
            image=Image.new('RGB',(512,384),'white');draw=ImageDraw.Draw(image)
            for line in ((40,60,470,60),(60,150,450,150),(100,260,300,300)):draw.line(line,fill='black',width=3)
            image.save(source)
            app=PoetryWorkbench(root,resources/'writer_data/artwork.json',folder/'records',resources/'data/graphics.txt',serial_factory=no_serial)
            app.last_poll=time.monotonic()+3600;root.geometry('1280x800');pump()
            app.poem_input.delete('1.0','end');app.poem_input.insert('1.0','春江')
            installed=copy.deepcopy(app.work)
            app.import_image(source,options={'smoothing':0,'resolution':512},raw='春江')
            live=app.image_import_live_preview;pump(lambda:live.ready)
            original=copy.deepcopy(live.line_model.scene)
            assert len(original['paths'])==3
            def screen(point):
                scale,x,y=live.mapping;return round(x+point[0]*scale),round(y+point[1]*scale)
            def mode(index):
                live.line_mode_box.current(index);live.line_mode_box.event_generate('<<ComboboxSelected>>');pump()
            def gesture(start,end,hold=False,middle=(),capture=None):
                a,b=screen(start),screen(end);canvas=live.canvas
                canvas.event_generate('<ButtonPress-1>',x=a[0],y=a[1]);pump()
                if hold:
                    until=time.monotonic()+.3;pump(lambda:time.monotonic()>=until)
                    assert live.line_drag['kind']=='box'
                for point in (*middle,end):
                    x,y=screen(point);canvas.event_generate('<B1-Motion>',x=x,y=y,state=256);pump()
                if capture:capture_window(app.image_import_window,target.parent/capture)
                canvas.event_generate('<ButtonRelease-1>',x=b[0],y=b[1]);pump()
            path=live.line_model.scene['paths'][0]['commands']
            center=[(path[0][-2]+path[-1][-2])/2,(path[0][-1]+path[-1][-1])/2]
            gesture(center,[center[0]+30,center[1]+15])
            assert live.line_model.edited and live.line_model.scene['paths'][0]!=original['paths'][0]
            checks.append('mouse dragging moves the selected line while current work and candidate remain untouched')
            mode(2);before=copy.deepcopy(live.line_model.scene)
            node=before['paths'][0]['commands'][0][-2:]
            gesture(node,[node[0]+20,node[1]+30])
            assert live.line_model.scene['paths'][0]['commands'][0]!=before['paths'][0]['commands'][0]
            checks.append('node handles modify an endpoint through mouse gestures')
            mode(1);count=len(live.line_model.scene['paths'])
            gesture([600,400],[750,440],middle=([650,420],[700,410]))
            assert len(live.line_model.scene['paths'])==count+1
            checks.append('add mode creates a freehand polyline and selects the new line')
            mode(0);gesture([5,5],[995,330],hold=True,capture='长按拖框多选.png')
            selected=set(live.line_model.selection);assert {0,1}.issubset(selected)
            count=len(live.line_model.scene['paths'])
            live.canvas.focus_force();live.canvas.event_generate('<Delete>');pump()
            assert len(live.line_model.scene['paths'])==count-len(selected)
            live.line_undo_button.invoke();pump();assert len(live.line_model.scene['paths'])==count
            live.line_redo_button.invoke();pump();assert len(live.line_model.scene['paths'])==count-len(selected)
            capture_window(app.image_import_window,target.parent/'长按框选与线条编辑.png')
            checks.append('long-press rectangle selects crossing lines; Delete removes the whole selection; undo and redo work')
            app.image_import_vars['threshold'].set('181');pump(lambda:live.ready)
            assert not live.line_model.edited and live.line_model.scene['paths']==original['paths']
            checks.append('changing recognition parameters automatically reidentifies the image and clears manual line edits')
            mode(0);gesture([0,0],[1000,600],hold=True)
            assert len(live.line_model.selection)==3
            live.line_delete_button.invoke();pump()
            assert not live.line_model.scene['paths'] and app.image_import_start_button.instate(['disabled'])
            mode(1);gesture([50,50],[250,100]);gesture([400,250],[800,420],middle=([500,300],))
            assert len(live.line_model.scene['paths'])==2 and app.image_import_start_button.instate(['!disabled'])
            expected=copy.deepcopy(live.line_model.scene['paths'])
            assert app.work==installed and app.candidate is None
            capture_window(app.image_import_window,target.parent/'手绘线条实时预览.png')
            app.image_import_start_button.invoke();pump(lambda:not app.generating)
            assert app.candidate,app.ai_status.get()
            assert app.candidate['scene']['paths']==expected and app.candidate['report']['manual_line_edits']
            app.reconvert_candidate();pump(lambda:app.image_import_live_preview.ready)
            assert app.image_import_live_preview.line_model.scene['paths']==expected
            app.image_import_window.destroy();pump()
            checks.append('delete-all permits drawing again; confirmation and reopening preserve the edited paths')
            before=copy.deepcopy(app.candidate_work());font=make_font(folder/'实时字体.gfont','春江')
            app.gfont_extra_paths.append(str(font));app.select_glyph_source(str(font));pump()
            after=app.candidate_work()
            assert after['glyph_source']==str(font.resolve())
            assert [s for s in after['strokes'] if s['phase']=='text']!=[s for s in before['strokes'] if s['phase']=='text']
            assert after['scene']==before['scene'] and app.work==installed
            for a,b in zip(group_bounds(before,'painting'),group_bounds(after,'painting')):assert abs(a-b)<.002,(a,b)
            stored=json.loads((app.control.data_dir/'候选作品.json').read_text('utf-8'))
            assert stored['glyph_source']==str(font.resolve())
            capture_window(root,target.parent/'候选文字框实时换字体.png')
            checks.append('font selection instantly replaces candidate lettering, retains painting placement and persists without replacing current work')
            app.adopt_candidate();pump();assert app.work['strokes']==after['strokes']
            save_bundle(app.work,target.parent/'编辑与字体导出')
            old=copy.deepcopy(app.work)
            app.poem_input.delete('1.0','end');app.poem_input.insert('1.0','春江，春')
            app.select_glyph_source('');pump()
            assert app.work['glyph_source']=='builtin' and app.work['strokes']!=old['strokes']
            assert app.editor_text()=='春江，春'
            app.undo_revision();pump();assert app.work['glyph_source']==str(font.resolve())
            assert app.paths()==[s['points'] for s in app.work['strokes']]
            checks.append('adoption and export use edited lines and selected font; current-font changes are immediate and undoable')
            before=copy.deepcopy(app.work);selected=app.selected_font
            missing=make_font(folder/'缺字字体.gfont','春')
            try:app.select_glyph_source(str(missing));raise AssertionError('missing glyph accepted')
            except ValueError:pass
            assert app.work==before and app.selected_font==selected
            checks.append('missing-glyph replacement fails before modifying either the work or font preference')
        finally:
            if app:app.close();pump(lambda:app.control.closed)
            else:root.destroy()
    result={'ok':True,'frozen':bool(getattr(sys,'frozen',False)),'checks':checks,
            'hardware_executed':False,'network_used':False,'paper_output_verified':False}
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
    print(json.dumps(result,ensure_ascii=False),flush=True)
