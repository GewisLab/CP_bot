"""Exercise the real v1.3 widgets with local model fixtures and a serial simulator."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch


def self_test(report_path, resources):
    import tkinter as tk
    from .poetry_app import PoetryWorkbench
    from . import poetry_app
    from .poetry import compose, export_machine_bundle
    from .poetry_ai import AISettings
    from .poetry55_testing import fixture_transport, fixture_image
    from .moxing2_testing import fixture as moxing_fixture
    from .manual_layout_testing import capture_window
    from .lettering_size import assessment
    from calibration_v2.writer_testing import ProgramWire

    target = Path(report_path).resolve(); target.parent.mkdir(parents=True, exist_ok=True)
    root = tk.Tk(); errors = []; checks = []
    root.report_callback_exception = lambda typ, value, tb: errors.append(str(value))
    wire = ProgramWire(); wire.execution_delay = .0001
    catalog = {'models': [{'model': 'fixture', 'isDefault': True}]}
    records=Path(tempfile.mkdtemp(prefix='frozen_records_' if getattr(sys,'frozen',False) else 'source_records_',dir=target.parent))
    legacy_review=records/'字体人工核验.json'
    legacy_review.write_text('{"old-record":true}',encoding='utf-8')
    original_generate = poetry_app.generate_scene
    app = None

    def pump(predicate=lambda: True, timeout=30):
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            root.update()
            if errors:
                raise AssertionError(errors)
            if predicate():
                return
            time.sleep(.005)
        raise AssertionError('UI timeout: '+app.status.get())

    def check(name):
        checks.append(name); print('PASS '+name, flush=True)

    def screenshot(name):
        pump(); capture_window(root, target.parent/(name+'.png'))

    def drag(phase='painting', mode='move', dx=0, dy=5):
        app.select_layout_group(phase); pump()
        editor = app.layout_editor
        rect = editor.boxes[phase]; scale = editor.mapping[0]
        x, y = (rect[2], rect[3]) if mode == 'resize' else ((rect[0]+rect[2])/2, (rect[1]+rect[3])/2)
        canvas = app.canvas
        canvas.event_generate('<ButtonPress-1>', x=round(x), y=round(y))
        assert editor.drag, (phase, app.status.get())
        canvas.event_generate('<B1-Motion>', x=round(x+dx*scale), y=round(y+dy*scale), state=256)
        pump(); assert editor.draft is not None
        canvas.event_generate('<ButtonRelease-1>', x=round(x+dx*scale), y=round(y+dy*scale)); pump()

    with patch('writer3.codex_provider.list_models', return_value=catalog):
        try:
            app = PoetryWorkbench(root, resources/'writer_data/artwork.json', records, resources/'data/graphics.txt', serial_factory=lambda **kw: wire)
            app.last_poll = time.monotonic()+3600
            root.geometry('1280x800'); pump()
            assert not wire.tx and not wire.is_open
            assert not app.brush_enabled.get() and not app.ink_enabled.get()
            assert all(button.winfo_viewable() for button in app.mode_buttons)
            assert app.canvas.winfo_width() > 800 and app.canvas.winfo_height() > 450
            screenshot('创作排版_1280x800')
            check('clean startup, three visible routes, large preview, no network request or physical port')

            app.workspace.set('machine'); pump()
            assert app.stop_button.winfo_viewable() and app.start_button.winfo_viewable()
            assert not app.jog_panel.winfo_viewable()
            screenshot('机器书写_1280x800')
            app.begin_positioning(); pump(); assert app.jog_panel.winfo_viewable()
            app.jog_panel.pack_forget()
            check('workspace switch preserves global stop; positioning expands on demand')
            app.workspace.set('create')

            # Custom dimensions apply through the actual settings UI; defaults
            # are editable draft values, never a cap or an automatic reset.
            app.open_settings('layout');pump()
            app.area_width.set('450');app.area_height.set('700')
            app.apply_settings_button.invoke();pump()
            assert (app.control.setup.area_width,app.control.setup.area_height)==(450,700)
            assert app.work['paper_mm']==[450,700]
            capture_window(app.settings_window,target.parent/'自定义幅面_450x700.png')
            saved_settings=app.control.setup_file.read_bytes()
            app.restore_defaults_button.invoke();pump()
            assert (app.area_width.get(),app.area_height.get())==('280','500')
            assert app.control.setup_file.read_bytes()==saved_settings
            assert (app.control.setup.area_width,app.control.setup.area_height)==(450,700)
            assert not wire.tx
            app.apply_settings_button.invoke();pump()
            assert app.work['paper_mm']==[280,500]
            app.close_settings();pump()
            check('custom paper applies to real preview; restoring defaults only fills drafts until applied')

            tx = list(wire.tx)
            for tab in ('model', 'layout', 'brush', 'ink', 'z'):
                app.open_settings(tab); pump()
            assert not app.brush_settings_body.winfo_manager() and not app.ink_settings_body.winfo_manager()
            app.brush_enabled.set(True); app.toggle_brush_settings(); pump()
            assert app.brush_settings_body.winfo_manager()
            app.brush_enabled.set(False); app.toggle_brush_settings()
            app.ink_enabled.set(True); app.toggle_ink_settings()
            assert app.ink_settings_body.winfo_manager()
            assert not any(key.startswith('edge_') for key in app.ink_vars)
            assert set(app.ink_vars)=={'redip_mm','scrape_height_mm','scrape_feed','dwell_seconds','scrape_round_trips'}
            app.open_settings('ink'); pump()
            capture_window(app.settings_window,target.parent/'自动补墨_无边缘蹭墨.png')
            app.ink_enabled.set(False); app.toggle_ink_settings()
            assert not app.dirty_groups.intersection({'ink'})
            app.settings_provider_box.current(app.provider_ids.index('custom'))
            app.change_provider(); pump(); assert app.active_provider == 'custom'
            app.close_settings(); pump(); assert wire.tx == tx
            check('settings switch providers; optional calibration hides when disabled; saving never moves')

            config = AISettings('http://localhost/v1', 'fixture')
            text_scene = json.loads((resources/'examples/poetry/春江水暖.scene.json').read_text('utf-8'))
            for path in text_scene['paths']:
                for command in path['commands']:
                    for i in range(1,len(command),2):
                        command[i]=1000-command[i]
            before = copy.deepcopy(app.work)
            app.start_generation(settings=config, raw=text_scene['poem'], transport=fixture_transport(text_scene))
            pump(lambda: not app.generating)
            assert app.candidate and app.work == before, app.ai_status.get()
            assert app.candidate['report']['generation_mode'] == 'text'
            assert app.candidate_window is None and app.preview_target.get() == 'candidate'
            app.close_properties(); screenshot('文字矢量_候选')
            check('real text pipeline stages candidate in the shared canvas without replacing work')

            previous = copy.deepcopy(app.work)
            candidate_before = copy.deepcopy(app.candidate_work())
            drag('painting', dy=-8)
            assert app.work == previous
            assert app.candidate_work()['strokes'] != candidate_before['strokes']
            assert (Path(app.candidate['folder'])/'手动布局.json').is_file()
            app.switch_preview('current'); assert app.work == previous
            app.show_candidate(); app.adopt_candidate(); pump()
            assert app.candidate is None and app.work['scene'] == text_scene
            assert app.paths() == [s['points'] for s in app.work['strokes']]
            check('candidate drag persists independently; explicit adoption matches executable geometry')

            app.select_layout_group('text')
            controls = app.text_flow_controls
            controls.orientation.set('横排'); controls.count.set('3'); controls.center.set(True)
            controls.frame_center_x.set(True); controls.frame_center_y.set(True)
            controls.apply_button.invoke(); pump()
            assert app.work['manual_layout']['text_flow']['orientation'] == 'horizontal'
            assert app.work['manual_layout']['text_frame']['center_x']
            assert min(assessment(app.work)['min_actual_mm']) >= 60
            arranged = copy.deepcopy(app.work)
            app.glyph_controls.enabled.set(True); app.change_glyph_mode(); pump()
            editor = app.layout_editor; b = editor.glyph_boxes[0]; scale = editor.mapping[0]
            x, y = (b[0]+b[2])/2, (b[1]+b[3])/2
            app.canvas.event_generate('<ButtonPress-1>', x=round(x), y=round(y))
            app.canvas.event_generate('<B1-Motion>', x=round(x+2*scale), y=round(y+2*scale), state=256)
            pump(); app.canvas.event_generate('<ButtonRelease-1>', x=round(x+2*scale), y=round(y+2*scale)); pump()
            assert app.work.get('manual_layout', {}).get('glyph_edits')
            assert min(assessment(app.work)['min_actual_mm']) >= 60
            screenshot('排版属性_逐字调整')
            app.undo_revision(); pump(); assert app.work['strokes'] == arranged['strokes']
            controls.orientation.set('横排'); controls.count.set('7'); controls.apply_button.invoke(); pump()
            assert len(app.work['glyphs'])==7 and assessment(app.work)['outside_paper']
            assert '超出纸面' in app.preview_info.get()
            assert app.paths()==[s['points'] for s in app.work['strokes']]
            screenshot('字体越纸_保留尺寸与完整预览')
            from .manual_layout import frame_bounds
            b=frame_bounds(app.work,'text')
            drag('text','resize',dx=-(b[2]-b[0])*.75,dy=-(b[3]-b[1])*.75)
            assert 0<min(assessment(app.work)['min_actual_mm'])<60
            assert '最小字格' in app.preview_info.get()
            screenshot('字体缩小_显示实际毫米尺寸')
            app.undo_revision();pump()
            controls.count.set('3'); controls.apply_button.invoke(); pump()
            check('orientation, alignment, glyph drag and undo; text extends off paper and shrinks below 60mm with dimensions visible')
            app.close_properties()

            # Image pipeline receives only local fixtures, including visual review.
            image_scene = json.loads((resources/'examples/poetry/春江水暖_融合.scene.json').read_text('utf-8'))
            app.generation_mode.set('图像转线')
            for role in ('image', 'vision'):
                app.role_vars[role]['base_url'].set('http://localhost/v1')
                app.role_vars[role]['model'].set('fixture')
            def image_generate(*args, **kwargs):
                kwargs['transport'] = fixture_transport(image_scene)
                kwargs['image_transport'] = lambda *a, **kw: fixture_image()
                return original_generate(*args, **kwargs)
            with patch('writer3.poetry_app.generate_scene', side_effect=image_generate):
                app.start_generation(settings=config, raw=image_scene['poem'])
                pump(lambda: not app.generating, 60)
            assert app.candidate and app.candidate['report']['generation_mode'] == 'image', app.ai_status.get()
            assert app.candidate['report']['quality']['checked'] == 'geometry_and_vision'
            app.show_candidate_details(); pump()
            for child in root.winfo_children():
                if isinstance(child, tk.Toplevel):
                    child.destroy()
            app.discard_candidate()
            check('image route generates original, centerlines and paired visual checks through fixtures')

            app.generation_mode.set('墨行矢量')
            app.start_generation(settings=config, raw='春', transport=lambda *a: json.dumps(moxing_fixture(), ensure_ascii=False))
            pump(lambda: not app.generating)
            assert app.candidate and app.candidate['report']['generation_mode'] == 'moxing2', app.ai_status.get()
            screenshot('墨行矢量_候选')
            app.adopt_candidate(); pump()
            check('moxing route keeps its original prompt and candidate adoption')

            svg = target.parent/'导入样例.svg'
            svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300"><path d="M30 200 Q150 20 360 200 M50 250 L350 250" fill="none" stroke="black"/></svg>', encoding='utf-8')
            png = target.parent/'导入样例.png'; png.write_bytes(fixture_image())
            for path, mode in ((svg, 'centerline'), (png, 'centerline'), (png, 'edges')):
                app.start_image_import(path, '', mode=mode, threshold=180, smoothing=.6, resolution=512)
                pump(lambda: not app.generating)
                assert app.candidate and app.candidate['report']['mode'] == 'local_image_import', app.ai_status.get()
                assert not app.candidate_work()['glyphs']
                app.discard_candidate()
            check('SVG vectors, PNG centerlines and PNG contours import as isolated pure-drawing candidates')

            installed = copy.deepcopy(app.work)
            app.start_generation(settings=config, raw='春', transport=lambda *a: '{}')
            pump(lambda: not app.generating)
            assert app.work == installed and app.candidate is None
            entered = threading.Event(); release = threading.Event()
            def delayed(*args):
                entered.set(); release.wait(10); return json.dumps(moxing_fixture())
            app.start_generation(settings=config, raw='春', transport=delayed)
            pump(entered.is_set); assert app.cancel_button.winfo_viewable()
            app.cancel_generation(); release.set()
            end=time.monotonic()+.4
            while time.monotonic()<end: root.update(); time.sleep(.005)
            assert app.candidate is None and app.work == installed
            check('failure and cancellation preserve current work and reject late responses')

            # A small original-form font exercises source filtering and playback.
            import io,struct,zipfile
            from .poetry import glyph_library
            from .gfont_ui import open_preview
            raw='春春，江\n水暖鸭先知'; library=glyph_library(str(resources/'data/graphics.txt'))
            buffer=io.BytesIO()
            with zipfile.ZipFile(buffer,'w') as archive:
                for char in set(raw)-set('，\n'):
                    points=[];flags=[]
                    for stroke in library[char]:
                        for index,(x,y) in enumerate(stroke):
                            points.extend([x,-y]);flags.append(0 if index==0 else 1)
                    body=struct.pack('>Hi',ord(char),len(points))+struct.pack('>%df'%len(points),*points)+struct.pack('>i',len(flags))+bytes(flags)
                    archive.writestr(str(ord(char)),body)
            font=target.parent/'预览测试字库.gfont';font.write_bytes(struct.pack('>ii',5,48)+bytes(48)+buffer.getvalue())
            app.poem_input.delete('1.0','end');app.poem_input.insert('1.0',raw)
            app.gfont_extra_paths.append(str(font));app.select_glyph_source(str(font));pump()
            audit=app.audit_gfont();pump()
            assert len(audit.result_tree.get_children())==len(raw)
            preview=open_preview(root,app.require_gfont(),raw);pump()
            assert len(preview.preview_canvases)==1
            assert not any(isinstance(w,tk.ttk.Button) and '已人工核对' in str(w.cget('text')) for w in preview.winfo_children())
            preview.destroy();audit.destroy()
            app.poem_input.insert('end','龘');app.refresh_gfont_choices()
            try:app.prepare_font(app.editor_text());raise AssertionError('Missing glyph accepted')
            except ValueError:pass
            app.select_glyph_source('');app.poem_input.delete('1.0','end');app.poem_input.insert('1.0',app.work['input'])
            assert legacy_review.read_text('utf-8')=='{"old-record":true}'
            check('gfont filtering and single-canvas stroke playback remain; manual confirmation removed and old records untouched')

            # Supported legacy setup and marker calibration both use their existing parsers.
            from .model import Setup
            legacy = target.parent/'旧参数.json'; app.control.setup.save(legacy)
            with patch('writer3.studio_ui.filedialog.askopenfilename', return_value=str(legacy)):
                app.import_legacy_settings()
            assert not app.control.setup.confirmed and not app.z_reference.confirmed
            marker = target.parent/'旧标定.json'; marker.write_text('{"records": {}}', encoding='utf-8')
            with patch('writer3.studio_ui.filedialog.askopenfilename', return_value=str(marker)), patch.object(app, 'import_calibration') as load:
                app.import_legacy_settings(); load.assert_called_once_with(str(marker))
            assert wire.tx == tx
            check('unified legacy import detects both shapes and invalidates session confirmations')

            app.workspace.set('machine'); app.preview_target.set('current')
            app.control.connect('SIMULATED'); pump(lambda: not app.control.busy and app.state.get('ready'))
            assert {'origin','up','down'}.issubset(app.control.setup.confirmed), (app.control.setup.confirmed,app.status.get())
            assert app.control.setup.origin==[wire.xyz[0]+110*app.control.setup.x_sign,wire.xyz[1]]
            app.begin_positioning();pump()
            assert tuple(app.z_step_box['values'])==('0.1','0.2','0.5','1')
            assert app.z_step_box.cget('state')!='readonly'
            assert app.z_up_button.winfo_viewable() and app.z_down_button.winfo_viewable()
            assert app.z_up_button.winfo_y()==app.z_down_button.winfo_y()
            for amount in (.1,.2,.5,1.,.3):
                original=app.z_reference.height(wire.xyz[2]);app.z_step.set(str(amount))
                app.z_down_button.invoke();pump(lambda:not app.control.busy)
                assert abs(app.z_reference.height(wire.xyz[2])-(original-amount))<.002
                app.z_up_button.invoke();pump(lambda:not app.control.busy)
                assert abs(app.z_reference.height(wire.xyz[2])-original)<.002
            sent=list(wire.tx);app.z_step.set('-1');app.z_down_button.invoke();pump()
            assert wire.tx==sent and not app.control.busy
            app.z_step.set('0.2');app.apply_jog();pump()
            assert json.loads(app.control.setup_file.read_text('utf-8'))['z_step']==.2
            capture_window(root,target.parent/'XY与Z轴步进.png')
            app.jog_panel.pack_forget()
            check('Z up/down controls below XY; preset and custom steps move simulated height correctly and invalid values send nothing')
            before=list(wire.tx)
            app.begin_positioning();pump();app.fixed_origin_button.invoke()
            pump(lambda:not app.control.busy)
            assert wire.tx==before or not any(line.startswith(b'G1 ') for line in wire.tx[len(before):])
            app.control.heights(4.1, .2, 0); pump(lambda: not app.control.busy and 'down' in app.control.setup.confirmed)
            painting=[s['points'] for s in app.work['strokes'] if s['phase']=='painting']
            for action in ('dry','write'):
                app.control.last_result=None;app.trial('仅画图',action)
                pump(lambda:not app.control.busy and app.control.last_result is not None,60)
                assert app.control.last_result['completed']
                assert app.control.last_program['preview']['paths']==painting
            check('simulated painting-only dry run and real pen-down dispatch exclude every text stroke')
            app.kind.set('完整书画')
            app.area_width.set('450');app.area_height.set('700');app.apply_settings();pump()
            assert app.work['paper_mm']==[450,700]
            app.open_settings('ink'); pump()
            app.ink_enabled.set(True); app.toggle_ink_settings()
            for key,value in {'scrape_height_mm':.5,'scrape_feed':120,
                              'dwell_seconds':.01,'scrape_round_trips':3}.items():app.ink_vars[key].set(str(value))
            before=list(wire.tx)
            app.ink_vars['scrape_round_trips'].set('1.5');app.guard(app.apply_ink);pump()
            assert '刮墨次数' in app.status.get() and wire.tx==before
            app.ink_vars['scrape_round_trips'].set('3');app.apply_ink()
            pump(lambda:not app.control.busy and 'ink' in app.control.setup.confirmed and 'ink' not in app.dirty_groups)
            assert wire.tx==before
            for action in ('ink_dry','ink'):
                app.control.last_result=None;app.run(action)
                pump(lambda:not app.control.busy and app.control.last_result is not None)
                assert app.control.last_result['completed']
                event=app.control.last_program['ink']['events'][0]
                assert event['scrape_round_trips']==3 and event['edge_round_trips']==0 and event['edge_z'] is None
                assert app.control.last_program['end'][0]==app.control.setup.ink.scrape_start_x
                assert not any('回正' in c['label'] or '轻蹭' in c['label'] for c in app.control.last_program['checkpoints'])
            capture_window(app.settings_window,target.parent/'自动补墨_次数与固定位置.png')
            ink_export=export_machine_bundle(app.work,app.control.setup,app.control.link.snapshot(),app.control.link.generation,
                                            app.graphics,target.parent/'无边缘蹭墨_机器导出',app.z_reference)
            assert ink_export['ink']['cycles']>0 and all(e['edge_round_trips']==0 for e in ink_export['ink']['events'])
            app.ink_enabled.set(False);app.toggle_ink_settings();app.apply_ink()
            pump(lambda:not app.control.busy and not app.dirty_groups.intersection({'ink'}))
            app.close_settings();pump()
            check('saved refill interval and scrape settings; fixed 30/80/110mm layout; preview, dip and export scrape selected count and end raised at scrape start')
            app.brush_enabled.set(True);app.toggle_brush_settings()
            try:
                app.run('write')
                raise AssertionError('Missing brush heights were accepted')
            except ValueError:
                pass
            app.kind.set('首字试写');app.control.last_result=None;app.run('dry')
            pump(lambda:not app.control.busy and app.control.last_result is not None)
            assert app.control.last_result['completed'] and not app.control.last_program['brush']['used']
            app.kind.set('完整书画')
            app.open_settings('brush');pump()
            assert set(app.brush_height_vars)=={'low_height','middle_height','high_height'}
            for key,value in {'low_height':.15,'middle_height':.2,'high_height':.25}.items():
                app.brush_height_vars[key].set(str(value))
            before=list(wire.tx)
            app.brush_apply_button.invoke();pump()
            assert wire.tx==before and 'brush' not in app.dirty_groups
            assert set(json.loads(app.brush_file.read_text('utf-8')))=={'schema','low_height','middle_height','high_height'}
            capture_window(app.settings_window,target.parent/'笔锋设置_仅三档高度.png')
            app.close_settings();app.open_settings('brush');pump()
            assert app.brush_height_vars['low_height'].get()=='0.15'
            app.close_settings();app.kind.set('首字试写')
            app.control.last_result=None;app.run('write')
            pump(lambda:not app.control.busy and app.control.last_result is not None,60)
            assert app.control.last_result['completed'] and app.control.last_program['brush']['used']
            s=app.control.setup
            assert app.control.last_program['end']==(s.origin[0]-110*s.x_sign,s.origin[1],s.up_z)
            assert app.control.last_program['brush']['execution']=='separate_z_then_xy'
            assert any(c['phase']=='pressure' for c in app.control.last_program['checkpoints'])
            assert not any('Z' in line and ('X' in line or 'Y' in line) for line in app.control.last_program['lines'])
            samples=app.control.last_program['brush']['height_samples_mm']
            assert all(.15<=h<=.25 for row in samples if row for h in row)
            brush_export=export_machine_bundle(app.work,app.control.setup,app.control.link.snapshot(),app.control.link.generation,
                app.graphics,target.parent/'三档笔锋_机器导出',app.z_reference,app.brush_profiles(app.work),app.brush_profile)
            assert brush_export['brush']['used']
            assert brush_export['brush']['execution']=='separate_z_then_xy'
            app.kind.set('完整书画')
            check('three brush heights persist; standalone Z is read back before next XY; manual text and export use separate Z')
            app.brush_enabled.set(False);app.toggle_brush_settings()
            transmitted = list(wire.tx)
            program = export_machine_bundle(app.work, app.control.setup, app.control.link.snapshot(), app.control.link.generation, app.graphics, target.parent/'机器导出', app.z_reference)
            assert wire.tx == transmitted and program['strokes'] == len(app.work['strokes'])
            wire.hold_barrier = True
            app.start_full_work(); pump(lambda: app.execution is not None and app.control.link.program_running)
            frozen = copy.deepcopy(app.execution['data']['paths'])
            app.workspace.set('create'); pump()
            app.start_generation(settings=config,raw='春',transport=lambda *a:json.dumps(moxing_fixture()))
            pump(lambda:not app.generating)
            assert app.candidate and app.preview_target.get()=='current'
            assert app.execution['data']['paths']==frozen
            try:
                app.adopt_candidate()
                raise AssertionError('Candidate adopted during running task')
            except ValueError:
                pass
            app.control.link.pause_program(); pump(lambda: app.control.link.paused.is_set())
            assert app.stop_button.winfo_viewable(), ('stop hidden', root.geometry(),
                [(w.cget('text') if 'text' in w.keys() else str(w),w.winfo_manager(),w.winfo_width(),w.winfo_x()) for w in app.stop_button.master.winfo_children()])
            pump(lambda: app.resume_button.instate(['!disabled']))
            app.resume_button.invoke(); pump(lambda: not app.control.link.paused.is_set())
            wire.hold_barrier = False
            pump(lambda: not app.control.busy and app.control.last_result is not None, 70)
            assert app.control.last_result['completed'] and app.execution['data']['paths'] == frozen
            app.discard_candidate()
            assert abs(wire.xyz[2]-app.z_reference.coordinate(app.z_reference.lift_mm)) < .001
            check('simulated full run, cross-workspace pause/resume and fixed execution paths finish pen-up')
            # Reconnection reuses values but clears XY confirmation.
            saved_heights = (app.z_reference.lift_mm, app.z_reference.write_mm)
            app.control.disconnect(); pump(lambda: not app.control.busy)
            app.control.connect('SIMULATED'); pump(lambda: not app.control.busy and app.state.get('ready'))
            assert (app.z_reference.lift_mm, app.z_reference.write_mm) == saved_heights
            assert 'origin' in app.control.setup.confirmed
            wire.hold_barrier = True; app.start_full_work()
            pump(lambda: app.control.link.program_running)
            app.stop(); wire.hold_barrier = False
            pump(lambda: not app.control.busy, 30)
            assert not app.control.link.program_running
            check('reconnect restores heights and anchors current top-left; stop cancels task across workspaces')

            app.area_width.set('450');app.area_height.set('700');app.apply_settings();pump()
            assert app.work['paper_mm']==[450,700]
            saved = copy.deepcopy(app.work)
            app.close(); pump(lambda: app.control.closed)
            root = tk.Tk(); root.report_callback_exception = lambda typ, value, tb: errors.append(str(value))
            app = PoetryWorkbench(root, resources/'writer_data/artwork.json', records, resources/'data/graphics.txt', serial_factory=lambda **kw: wire)
            pump(); assert app.work['strokes'] == saved['strokes']
            assert (app.control.setup.area_width,app.control.setup.area_height)==(450,700)
            assert not app.control.setup.confirmed
            assert (app.brush_profile.low_height,app.brush_profile.middle_height,app.brush_profile.high_height)==(.15,.2,.25)
            assert app.control.setup.ink.scrape_round_trips==3
            check('restart restores exact work geometry while machine confirmations remain unset')
            app.close();pump(lambda:app.control.closed)
            # Fresh roots create all fonts at the requested DPI, avoiding cached
            # text metrics when Tk scaling changes after widget creation.
            for scale in (1.0,1.25,1.5):
                root=tk.Tk();root.tk.call('tk','scaling',96/72*scale)
                root.report_callback_exception=lambda typ,value,tb:errors.append(str(value))
                app=PoetryWorkbench(root,resources/'writer_data/artwork.json',records,resources/'data/graphics.txt',serial_factory=lambda **kw:wire)
                app.last_poll=time.monotonic()+3600
                for width,height in ((1280,800),(1366,768),(960,640)):
                    root.geometry(f'{width}x{height}');pump()
                    app.select_layout_group('text');pump()
                    assert app.canvas.winfo_width()>=300
                    for button in (*app.mode_buttons,app.ai_button,app.stop_button):
                        assert button.winfo_viewable()
                        assert button.winfo_rooty()+button.winfo_height()<=root.winfo_rooty()+root.winfo_height()
                    threshold=max(1180,app.sidebar_width+app.property_width+420)
                    assert app.properties_outer.winfo_manager()==('grid' if width>=threshold else 'place')
                    assert app.text_flow_controls.count_box.winfo_rootx()+app.text_flow_controls.count_box.winfo_width()<=app.properties_outer.winfo_rootx()+app.properties_outer.winfo_width()
                    screenshot(f'适配_{width}x{height}_{round(scale*100)}')
                    app.close_properties()
                    app.workspace.set('machine');pump()
                    assert app.start_button.winfo_viewable() and app.stop_button.winfo_viewable()
                    app.workspace.set('create')
                app.close();pump(lambda:app.control.closed)
            check('fresh 100/125/150 percent Tk DPI fonts at 1280/1366/960 widths; fixed primary actions and property drawer')
            assert not errors
        finally:
            if app and not app.control.closing:
                app.close()
                end = time.monotonic()+8
                while not app.control.closed and time.monotonic()<end:
                    try: root.update()
                    except tk.TclError: break
                    time.sleep(.01)
    result = {'ok': True, 'frozen': bool(getattr(sys, 'frozen', False)), 'checks': checks,'records_directory':str(records),
              'hardware_executed': False, 'live_provider_requested': False, 'paper_output_verified': False,
              'dpi_validation': 'Tk font metrics at 100/125/150%; user Windows display settings unchanged'}
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'ok': True, 'checks': len(checks)}, ensure_ascii=False), flush=True)
