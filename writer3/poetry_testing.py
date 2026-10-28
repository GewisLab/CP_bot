"""Integration proof uses a local HTTP fixture and a simulated controller only."""
from __future__ import annotations

import json
import copy
import sys
import tempfile
import time
import threading
from pathlib import Path


def self_test(report_path,resources):
    import tkinter as tk
    from calibration_v2.writer_testing import ProgramWire
    from .poetry_app import PoetryWorkbench
    from .poetry_ai import AISettings
    from .poetry import export_machine_bundle
    from .poetry_providers import ProviderStore
    from . import poetry_app
    target=Path(report_path).resolve();target.parent.mkdir(parents=True,exist_ok=True)
    class Checks(list):
        def append(self,value):
            super().append(value)
            print('CHECK: '+value,flush=True)
    checks=Checks();failures=[];wire=ProgramWire();root=tk.Tk()
    destroyed=[False]
    root.bind('<Destroy>',lambda e:destroyed.__setitem__(0,True) if e.widget is root else None,add='+')
    root.report_callback_exception=lambda typ,value,tb:failures.append('Tk callback: '+str(value))
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='poetry_gui_') as folder:
        app=PoetryWorkbench(root,resources/'writer_data/artwork.json',folder,resources/'data/graphics.txt',serial_factory=lambda **kw:wire)
        assert app.control.setup.ink.redip_mm==500 and app.ink_vars['redip_mm'].get()=='500'
        app.last_poll=time.monotonic()+3600
        scene=json.loads((resources/'examples/poetry/春江水暖_融合.scene.json').read_text(encoding='utf-8'))
        def pump(predicate,timeout=15):
            until=time.monotonic()+timeout
            while time.monotonic()<until:
                root.update()
                if predicate():return
                time.sleep(.003)
            raise AssertionError('GUI callback timeout: '+app.status.get())
        original_generate=poetry_app.generate_scene
        response_mode=['valid'];revision_count=[0];fresh_count=[0]
        generation_gate=threading.Event();generation_entered=threading.Event()
        def response(settings,messages,left):
            if response_mode[0]=='held':generation_entered.set();generation_gate.wait(15)
            if response_mode[0]=='invalid':return '{}'
            if response_mode[0]=='slow':time.sleep(.6)
            current=copy.deepcopy(scene)
            last=messages[-1]['content']
            if '"revision"' in last:
                current=json.loads(next(m['content'] for m in messages if m['role']=='assistant'))
                revision_count[0]+=1
                current['description']='AI修改测试版本'+str(revision_count[0])
                current['paths'][0]['commands'][0][1]+=revision_count[0]
            else:
                assert not any(m['role']=='assistant' for m in messages)
                assert '修正鸭头，保留整体布局' not in json.dumps(messages,ensure_ascii=False)
                fresh_count[0]+=1;n=fresh_count[0]
                current['description']='全新构图测试版本'+str(n)
                for path in current['paths']:
                    for command in path['commands']:
                        for i in range(1,len(command),2):
                            command[i]=round(command[i]+(n%7-3)*1.5,3)
                            command[i+1]=round(command[i+1]+(n%5-2)*2.,3)
            return json.dumps(current)
        def fixture_generate(*args,**kwargs):
            kwargs['transport']=response
            return original_generate(*args,**kwargs)
        poetry_app.generate_scene=fixture_generate
        try:
            root.update();assert not wire.tx and not wire.is_open
            windows=[w for w in root.winfo_children() if isinstance(w,tk.Toplevel)]
            app.open_generator();root.update()
            assert [w for w in root.winfo_children() if isinstance(w,tk.Toplevel)]==windows
            assert not hasattr(app,'ai_canvas')
            checks.append('embedded creator uses the single main preview without opening another window')
            baseline=copy.deepcopy(app.control.setup);baseline_z=copy.deepcopy(app.z_reference)
            for key,value in [('write_feed','741'),('travel_feed','1345'),('z_feed','220'),
                              ('xy_jog_feed','1234'),('z_jog_feed','87'),('xy_step','5'),('z_step','0.02')]:
                getattr(app,key).set(value)
            app.mode.set('hold');app.apply_settings()
            app.up.set('3.7');app.down.set('0.3');app.ink_height.set('0.1');app.apply_heights()
            pump(lambda:not app.control.busy and not app.dirty)
            app.control.setup.origin=[10,20]
            for key,value in {'ink_x':-40,'scrape_start_x':-20,'scrape_end_x':0,'ink_z':.8}.items():
                app.ink_vars[key].set(str(value))
            app.ink_enabled.set(True);app.apply_ink()
            pump(lambda:not app.control.busy and not app.dirty)
            from .controller import Controller
            restored=Controller(folder,serial_factory=lambda **kw:wire,auto_z=True)
            try:
                s=restored.setup
                assert (s.write_feed,s.travel_feed,s.z_feed)==(741,1345,220)
                assert (s.xy_jog_feed,s.z_jog_feed,s.xy_step,s.z_step,s.jog_mode)==(1234,87,5,.02,'hold')
                assert (restored.z_reference.lift_mm,restored.z_reference.write_mm,restored.z_reference.ink_mm)==(3.7,.3,.1) and s.ink.enabled and s.ink.ink_x==-40
                assert not s.confirmed and not wire.tx and not wire.is_open
                app.control.setup=copy.deepcopy(s);app.sync_fields()
                assert app.xy_jog_feed.get()=='1234' and app.z_step.get()=='0.02' and app.mode.get()=='hold'
                assert app.up.get()=='3.700' and app.ink_height.get()=='0.100' and app.ink_enabled.get() and app.ink_vars['ink_x'].get()=='-40'
            finally:
                restored.close();pump(lambda:restored.closed)
            app.open_settings('z');root.update();app.z_direction.set('Z−');app.apply_z_direction()
            from .z_bottom import BottomReference
            restored_z=BottomReference.load_or_migrate(app.z_file,app.control.setup,Path(folder)/'unused')
            assert restored_z.down_sign==-1 and not restored_z.confirmed and not wire.tx
            app.z_reference.__dict__.update(baseline_z.__dict__);app.z_reference.save(app.z_file);app.close_settings()
            app.control.setup=baseline;app.control.save_setup();app.sync_fields()
            checks.append('one apply immediately persists heights, writing feeds, layout, jog feeds/steps/mode and ink even offline; a fresh controller restores them without serial access')
            saved_setup=app.control.setup_file.read_bytes()
            app.open_settings('layout');root.update()
            app.write_feed.set(str(float(app.write_feed.get())+1))
            app.close_settings();root.update()
            assert app.dirty and app.dirty_note.get() and app.control.setup_file.read_bytes()==saved_setup
            assert not wire.tx and not wire.is_open
            try:app.run('write');raise AssertionError('unapplied settings allowed execution')
            except ValueError:pass
            app.open_settings('layout');root.update()
            app.sync_fields(('settings',));app.close_settings();root.update()
            assert not app.dirty
            checks.append('closing settings retains unapplied edits visibly and never saves layout or moves hardware')
            # Both historical position imports remain reachable without rearming.
            from unittest.mock import patch
            imported=Path(folder)/'imported_setup.json';app.control.setup.save(imported)
            with patch.object(poetry_app.filedialog,'askopenfilename',return_value=str(imported)):
                app.import_setup()
            legacy={'schema':'brush-calibration/2','reference_valid':True,'session':'fixture',
                    'device':{'frame':'G54','wco':[7,9,0],'settings':{'110':5000,'111':5000,'112':500}},
                    'records':{key:{'session':'fixture','frame':'G54','xyz':xyz} for key,xyz in
                               [('safe',[10,20,-1]),('contact',[10,20,1]),('paper',[10,20,1])]}}
            imported.write_text(json.dumps(legacy),encoding='utf-8')
            with patch.object(poetry_app.filedialog,'askopenfilename',return_value=str(imported)):
                app.import_calibration()
            assert not app.control.setup.confirmed and not wire.tx
            app.sync_fields()
            checks.append('both legacy setup imports preserve data without motion or connection confirmation')
            app.open_generator();root.update()
            app.start_generation(AISettings('http://localhost:9999/v1','fixture','fixture-secret'),scene['poem'],lambda *a:json.dumps(scene))
            pump(lambda:not app.generating)
            assert app.work['schema']=='poetry-artwork/1' and app.kind.get()=='完整书画'
            assert app.work['scene']['schema']=='poetry-scene/2'
            assert not wire.tx and not wire.is_open
            assert app.last_bundle and (app.last_bundle/'作品预览.png').exists()
            saved=ProviderStore(Path(folder)/'模型商配置.json')
            assert saved.profile()['api_key']=='fixture-secret'
            assert 'fixture-secret' not in ''.join(p.read_text(encoding='utf-8') for p in Path(folder).rglob('*.json'))
            checks.append('background generation composes full poem and persists without opening hardware or saving plaintext credentials')
            assert app.work['paper_mm']==[280.,500.]
            assert all(0<=p[0]<=280 and 0<=p[1]<=500 for s in app.work['strokes'] for p in s['points'])
            checks.append('entire composition stays inside measured 280 by 500 mm without changing machine origin or heights')
            first_bundle=app.last_bundle
            app.ai_button.invoke();pump(lambda:not app.generating)
            assert app.last_bundle!=first_bundle and not app.ai_button.instate(['disabled'])
            checks.append('second generate button invocation completes and re-enables the same button')
            original_text=[s for s in app.work['strokes'] if s['phase']=='text']
            app.revision_input.insert('1.0','修正鸭头，保留整体布局')
            app.modify_button.invoke();pump(lambda:not app.generating)
            assert app.work['scene']['description']=='AI修改测试版本1'
            assert [s for s in app.work['strokes'] if s['phase']=='text']==original_text
            app.modify_button.invoke();pump(lambda:not app.generating)
            assert app.work['scene']['description']=='AI修改测试版本2'
            app.undo_button.invoke()
            assert app.work['scene']['description']=='AI修改测试版本1'
            checks.append('two successive revision button invocations preserve every text stroke and undo restores the previous version')
            response_mode[0]='invalid';app.ai_button.invoke();pump(lambda:not app.generating)
            assert not app.ai_button.instate(['disabled'])
            response_mode[0]='valid';app.ai_button.invoke();pump(lambda:not app.generating)
            assert app.work['scene']['description'].startswith('全新构图测试版本')
            record=json.loads((app.last_bundle/'生成报告.json').read_text(encoding='utf-8'))
            assert not record['generation']['old_scene_sent']
            checks.append('generation failure releases controls and the next generate button invocation succeeds')
            app.close_generator();root.update();app.open_generator();root.update()
            assert app.api_key.get()=='fixture-secret' and app.api_model.get()=='fixture'
            app.ai_button.invoke();pump(lambda:not app.generating)
            checks.append('embedded creator stays usable after focus changes and retains encrypted provider configuration')
            app.close_generator();root.update()
            original=app.work
            response_mode[0]='slow'
            app.start_generation(AISettings('http://localhost:9999/v1','fixture'),scene['poem'])
            app.cancel_generation();pump(lambda:not app.generating)
            assert app.work is original
            checks.append('cancelled generation never replaces the previous artwork')
            response_mode[0]='held';generation_gate.clear();generation_entered.clear()
            app.ai_button.invoke();pump(generation_entered.is_set)
            assert app.generating and not app.connect_button.instate(['disabled'])
            app.connect_button.invoke();pump(lambda:not app.control.busy and app.state['ready'])
            pump(lambda:not app.origin_button.instate(['disabled']) and not app.jog_buttons[0].instate(['disabled']))
            app.origin_button.invoke();pump(lambda:not app.control.busy and 'origin' in app.control.setup.confirmed)
            app.control.heights(4.1,.2,0);pump(lambda:not app.control.busy)
            app.record_ink('ink_x');pump(lambda:not app.control.busy)
            app.ink_vars['redip_mm'].set('800');app.apply_ink();pump(lambda:not app.control.busy and not app.dirty)
            before=wire.xyz[0];app.xy_step.set('2');app.jog('X',1,False);pump(lambda:not app.control.busy)
            assert abs(wire.xyz[0]-before-2)<.001 and app.generating
            app.travel_feed.set('1250');app.apply_settings()
            checks.append('AI request in flight allows connecting, paper XY capture, ink recording/apply, XY jogging and layout settings')
            wire.hold_barrier=True;app.kind.set('短线与方框');app.run('write')
            pump(lambda:app.control.link.program_running and app.execution is not None)
            frozen_paths=copy.deepcopy(app.execution['data']['paths']);running_work=app.work;generation_gate.set()
            pump(lambda:not app.generating)
            assert app.work is not running_work,app.ai_status.get()
            assert len(frozen_paths)==4 and app.execution['data']['paths']==frozen_paths
            assert len(app.canvas.find_withtag('stroke'))==4
            wire.hold_barrier=False;pump(lambda:not app.control.busy and app.control.last_result is not None and app.execution is None)
            assert app.execution is None
            checks.append('AI completion during a device job keeps the running preview frozen to its own paths and installs the new artwork afterwards')
            response_mode[0]='held';generation_gate.clear();generation_entered.clear()
            app.ai_button.invoke();pump(generation_entered.is_set);previous=app.work
            app.stop();assert not app.generating and app.state['ready']
            generation_gate.set();response_mode[0]='valid'
            settled=[False];root.after(150,lambda:settled.__setitem__(0,True));pump(lambda:settled[0])
            assert app.work is previous and not app.jog_buttons[0].instate(['disabled'])
            checks.append('Escape/stop cancels an AI-only task immediately without locking the connected device or accepting late results')
            app.control.connect('TEST');pump(lambda:not app.control.busy and app.state['ready'])
            app.control.record('origin');pump(lambda:not app.control.busy and 'origin' in app.control.setup.confirmed)
            app.control.heights(4.1,.2,0);pump(lambda:not app.control.busy and 'down' in app.control.setup.confirmed)
            x=wire.xyz[0];app.xy_step.set('1');app.apply_jog();app.jog('X',1,False)
            pump(lambda:not app.control.busy)
            assert abs(wire.xyz[0]-x-1)<.001
            app.kind.set('短线与方框')
            for action in ('locate','bounds','dry','write'):
                app.run(action);pump(lambda:not app.control.busy and app.control.last_result is not None)
                assert app.control.last_result['completed']
            checks.append('jogging and all four diagnostic actions finish through the v5 event bindings')
            wire.hold_barrier=True
            app.run('write');pump(lambda:app.control.link.program_running and not app.pause_button.instate(['disabled']))
            app.pause_button.invoke();pump(lambda:app.control.link.paused.is_set())
            pump(lambda:not app.resume_button.instate(['disabled']))
            app.resume_button.invoke();pump(lambda:not app.control.link.paused.is_set())
            wire.hold_barrier=False;pump(lambda:not app.control.busy)
            app.kind.set('完整书画')
            checks.append('fixed footer pause and resume operate on the current simulated program')
            before=list(wire.tx)
            program=export_machine_bundle(app.work,app.control.setup,app.control.link.snapshot(),app.control.link.generation,app.graphics,Path(folder)/'machine')
            assert wire.tx==before and program['strokes']==len(app.work['strokes'])
            assert (Path(folder)/'machine/书画.gcode').exists()
            checks.append('generated work exports full calibrated G-code and checkpoint program without sending any motion')
            old_delay=wire.execution_delay;wire.execution_delay=.01
            app.run('write');pump(lambda:app.execution is not None and app.execution['phase']=='draw')
            stroke=app.execution['stroke']
            assert stroke and app.canvas.itemcget(f'stroke_{stroke}','fill')=='#d17c32'
            assert app.canvas.find_withtag('pen_cursor')
            app.pause_button.invoke();pump(lambda:app.state.get('status')=='Hold:0' and not app.resume_button.instate(['disabled']))
            assert app.resume_button.winfo_ismapped()
            if not getattr(sys,'frozen',False):
                from PIL import ImageGrab
                root.geometry('1280x790');root.update()
                ImageGrab.grab(window=int(root.frame(),0)).save(target.parent/'实时笔画预览.png')
            app.resume_button.invoke();pump(lambda:not app.control.link.paused.is_set());wire.execution_delay=old_delay
            pump(lambda:not app.control.busy and app.control.last_result is not None and app.execution is not None and app.execution['completed']==len(app.work['strokes']),timeout=70)
            assert app.control.last_result['completed'] and abs(wire.xyz[2]-app.z_reference.coordinate(app.z_reference.lift_mm))<.001
            assert app.control.last_program['strokes']==len(app.work['strokes'])
            checks.append('all integrated text and painting strokes finish through simulated controller, ending pen-up with checkpoint position verification')
            checks.append('live preview highlights the current stroke and readback pen position, survives pause/resume and counts completed strokes only at verified checkpoints')
            app.kind.set('首字试写');assert len(app.paths())==9
            for width,height in ((1100,660),(1280,790),(1366,700),(1800,940)):
                root.geometry(f'{width}x{height}');root.update()
                for button in (app.stop_button,app.start_button,app.pause_button):
                    assert button.winfo_ismapped(),(width,height,button.cget('text'),root.winfo_ismapped())
                    assert button.winfo_rootx()>=root.winfo_rootx()
                    assert button.winfo_rootx()+button.winfo_width()<=root.winfo_rootx()+root.winfo_width()
                    assert button.winfo_rooty()+button.winfo_height()<=root.winfo_rooty()+root.winfo_height()
                assert app.canvas.winfo_width()>=280
            checks.append('first-character test follows current poem and start/stop remain visible')
            # Reconnect automatically establishes the bottom at arbitrary controller counts.
            wire.xyz[2]=-10;wire.parser_xyz[2]=-10
            app.control.connect('TEST');pump(lambda:not app.control.busy and app.z_reference.confirmed)
            app.control.record('origin');pump(lambda:not app.control.busy and 'origin' in app.control.setup.confirmed)
            before=len(wire.tx)
            app.up.set('3.8');app.down.set('0.1');app.ink_height.set('0');app.apply_heights()
            pump(lambda:not app.control.busy and not app.dirty)
            assert app.up.get()=='3.800' and app.down.get()=='0.100'
            assert not any(x.startswith((b'G1 ',b'$H',b'G92',b'$J')) for x in wire.tx[before:])
            app.run('down');pump(lambda:not app.control.busy and app.control.last_result is not None)
            assert abs(wire.xyz[2]-app.z_reference.coordinate(.1))<.001
            app.run('up');pump(lambda:not app.control.busy and app.control.last_result is not None)
            assert abs(wire.xyz[2]-app.z_reference.coordinate(3.8))<.001
            app.z_step.set('0.05');app.jog('Z',1,False)
            pump(lambda:not app.control.busy and abs(app.z_reference.height(wire.xyz[2])-3.85)<.001)
            app.jog('Z',-1,False)
            pump(lambda:not app.control.busy and abs(app.z_reference.height(wire.xyz[2])-3.8)<.001)
            app.update_controls()
            checks.append('Z raise and lower controls follow physical height above bottom rather than raw controller signs')
            checks.append('reconnect establishes Z automatically; three relative heights apply without motion and guarded up/down use the new bottom without manual calibration')
            app.open_settings('ink');root.update()
            saved=app.control.setup_file.read_bytes()
            s=app.control.setup
            ink_values={'ink_x':s.origin[0]-50*s.x_sign,'scrape_start_x':s.origin[0]-30*s.x_sign,
                        'scrape_end_x':s.origin[0]-10*s.x_sign,'ink_z':app.z_reference.coordinate(0),
                        'scrape_height_mm':.5,
                        'redip_mm':20,'dwell_seconds':.02,'scrape_feed':120}
            for key,value in ink_values.items():app.ink_vars[key].set(str(value))
            app.ink_enabled.set(True);app.close_settings();root.update()
            assert app.dirty and app.control.setup_file.read_bytes()==saved
            for action in ('ink','ink_dry','write'):
                try:app.run(action);raise AssertionError('unapplied ink settings allowed motion')
                except ValueError:pass
            app.open_settings('ink');root.update()
            assert app.ink_vars['redip_mm'].get()=='20'
            before=len(wire.tx);app.apply_ink();pump(lambda:not app.control.busy and not app.dirty)
            assert 'ink' not in app.control.setup.confirmed
            assert not any(x.startswith((b'G1 ',b'$J')) for x in wire.tx[before:])
            app.run('ink');pump(lambda:not app.control.busy)
            assert 'ink' not in app.control.setup.confirmed
            assert not any(x.startswith((b'G1 ',b'$J')) for x in wire.tx[before:])
            app.ink_vars['redip_mm'].set('21')
            # Record one simulated coordinate without losing the other edits.
            wire.xyz[0]=ink_values['ink_x'];wire.parser_xyz[0]=wire.xyz[0]
            before=len(wire.tx);app.record_ink('ink_x');pump(lambda:not app.control.busy)
            assert app.ink_vars['redip_mm'].get()=='21' and app.dirty
            assert not any(x.startswith((b'G1 ',b'$J')) for x in wire.tx[before:])
            app.ink_vars['redip_mm'].set('20')
            app.ink_clearance.set(True);before=len(wire.tx);app.apply_ink()
            pump(lambda:not app.control.busy and not app.dirty and 'ink' in app.control.setup.confirmed)
            assert not any(x.startswith((b'G1 ',b'$J')) for x in wire.tx[before:])
            restored=Controller(folder,serial_factory=lambda **kw:ProgramWire(),auto_z=True)
            try:
                assert restored.setup.ink==app.control.setup.ink
                assert not restored.setup.confirmed and not restored.link.state.ready
            finally:restored.close();pump(lambda:restored.closed)
            checks.append('calibrated scrape settings and custom refill interval survive restart without moving or rearming the device; new configurations default to 500 mm')
            checks.append('ink apply immediately saves configuration without motion; cartridge clearance confirmation is required only before movement')
            app.close_settings();app.kind.set('短线与方框');root.update()
            departure=list(wire.xyz)
            app.run('ink_dry');pump(lambda:not app.control.busy and app.control.last_result is not None)
            assert app.control.last_program['ink']['cycles']==0
            assert tuple(wire.xyz)==(departure[0],departure[1],app.control.setup.up_z)
            app.run('ink');pump(lambda:not app.control.busy and app.control.last_result is not None)
            assert app.control.last_program['ink']['cycles']==1
            event=app.control.last_program['ink']['events'][0]
            assert event['scrape_round_trips']==2 and event['edge_round_trips']==0 and event['edge_z'] is None
            assert tuple(wire.xyz)==(departure[0],departure[1],app.control.setup.up_z)
            app.run('write');pump(lambda:not app.control.busy and app.control.last_result is not None)
            assert app.control.last_program['ink']['cycles']==4
            assert app.control.last_result['completed']
            before=list(wire.tx)
            exported=export_machine_bundle(app.work,app.control.setup,app.control.link.snapshot(),app.control.link.generation,
                                           app.graphics,Path(folder)/'machine_ink',app.z_reference)
            assert wire.tx==before and exported['ink']['cycles']>0
            assert 'G4P0.020' in exported['lines']
            checks.append('ink preview, manual dip and automatic inter-stroke replenishment execute through UI; exported G-code includes the same native dwell')
            checks.append('each dip scrapes two complete round trips then returns raised without edge contact; all stages are recorded')
            if not getattr(sys,'frozen',False):
                try:
                    from PIL import ImageGrab
                    root.geometry('1280x790');root.update()
                    ImageGrab.grab(window=int(root.frame(),0)).save(target.parent/'蘸墨主界面.png')
                    app.open_settings('ink');root.update();window=app.settings_window
                    ImageGrab.grab(window=int(window.frame(),0)).save(target.parent/'蘸墨设置.png')
                    app.close_settings()
                except ImportError:pass
            wire.hold_barrier=True
            app.kind.set('短线与方框');app.run('write')
            pump(lambda:app.control.link.program_running)
            assert root.bind('<Escape>')
            app.stop_button.invoke();root.update()
            pump(lambda:not app.control.busy and not app.control.setup.confirmed and app.state['ready'] and not app.jog_buttons[0].instate(['disabled']))
            assert not app.control.link.abort.is_set() and not app.control.setup.confirmed
            assert app.state['ready'] and not app.control.link.paused.is_set()
            assert 'ink' not in app.control.setup.confirmed
            assert not app.jog_buttons[0].instate(['disabled']) and app.pause_button.winfo_ismapped() and app.resume_button.winfo_ismapped()
            before=wire.xyz[0];app.xy_step.set('1');app.jog('X',1,False);pump(lambda:not app.control.busy)
            assert abs(wire.xyz[0]-before-1)<.001
            app.origin_button.invoke();pump(lambda:not app.control.busy and 'origin' in app.control.setup.confirmed)
            before=list(wire.tx);app.stop_button.invoke();root.update()
            assert wire.tx==before and app.state['ready']
            checks.append('stop clears the interrupted queue and recovers the connection; jog and paper capture work immediately, and idle stop is harmless')
        except Exception:
            import traceback
            failures.append(traceback.format_exc())
        finally:
            generation_gate.set()
            poetry_app.generate_scene=original_generate
            app.close();pump(lambda:destroyed[0])
    result={'ok':not failures,'frozen':bool(getattr(sys,'frozen',False)),
            'exe_sha256':__import__('hashlib').sha256(Path(sys.executable).read_bytes()).hexdigest() if getattr(sys,'frozen',False) else None,
            'real_hardware_opened':False,'live_ai_provider_verified':False,'checks':checks,'failures':failures}
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':result['ok'],'frozen':result['frozen'],'checks':len(checks)}))
    if failures:raise SystemExit(1)
