"""Reusable staged fixture and GUI/serial acceptance for v5.5."""
from __future__ import annotations

import copy
import io
import json
import tempfile
import time
from pathlib import Path
from unittest.mock import patch


def fixture_transport(scene,calls=None):
    """Protocol-correct fixture: planning, objects, repairs and vision."""
    def response(settings,messages,left):
        if calls is not None:calls.append(copy.deepcopy(messages))
        content=messages[-1]['content']
        if isinstance(content,list):return json.dumps({'issues':[]})
        value=json.loads(content);operation=value['operation']
        if operation in ('new_artwork','revise_artwork'):
            return json.dumps(scene,ensure_ascii=False)
        if operation=='plan_composition':
            return json.dumps({'description':scene['description'],'objects':[{'id':'o1','name':'主景','bounds':[25,800,975,1775] if scene['schema']=='poetry-scene/2' else [25,25,975,575],'depth':0,'features':['主体轮廓','必要细节']}],'relations':[]})
        if operation in ('draw_scene','repair_scene'):
            import math
            paths=[]
            for path in scene['paths']:
                closed=math.dist(path['commands'][0][1:],path['commands'][-1][-2:])<=.75
                paths.append({**path,'object_id':'o1','role':'contour' if closed else 'structure','closed':closed})
            return json.dumps({'description':scene['description'],'paths':paths})
        paths=[{**p,'role':'contour' if i==0 else 'detail'} for i,p in enumerate(scene['paths'])]
        draft={'object_id':'o1','paths':paths}
        return json.dumps({'objects':[draft]} if operation=='repair_objects' else draft)
    return response


def fixture_image():
    from PIL import Image,ImageDraw
    im=Image.new('RGB',(640,1152),'white');d=ImageDraw.Draw(im)
    d.arc((70,760,450,1020),5,350,fill='black',width=2)
    d.line((95,840,160,780,230,800,300,920),fill='black',width=2)
    d.ellipse((380,780,415,815),outline='black',width=2)
    d.line((55,1050,520,1050),fill='black',width=2)
    out=io.BytesIO();im.save(out,format='PNG');return out.getvalue()


def self_test(report_path,resources):
    import tkinter as tk
    from PIL import ImageGrab
    from .poetry_app import PoetryWorkbench
    from .poetry_ai import AISettings
    from .poetry import export_machine_bundle
    from . import poetry_app
    from calibration_v2.writer_testing import ProgramWire
    target=Path(report_path).resolve();target.parent.mkdir(parents=True,exist_ok=True)
    checks=[];errors=[];wire=ProgramWire();root=tk.Tk()
    root.report_callback_exception=lambda kind,value,tb:errors.append(str(value))
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='v55_gui_') as folder:
        app=PoetryWorkbench(root,resources/'writer_data/artwork.json',folder,resources/'data/graphics.txt',serial_factory=lambda **kw:wire)
        app.last_poll=time.monotonic()+3600
        original=poetry_app.generate_scene
        scene=json.loads((resources/'examples/poetry/春江水暖_融合.scene.json').read_text(encoding='utf-8'))
        response=fixture_transport(scene)
        def fixture(*args,**kwargs):
            kwargs['transport']=response
            kwargs['image_transport']=lambda *a,**kw:fixture_image()
            return original(*args,**kwargs)
        poetry_app.generate_scene=fixture
        def pump(predicate,timeout=40):
            until=time.monotonic()+timeout
            while time.monotonic()<until:
                root.update()
                if predicate():return
                time.sleep(.01)
            raise AssertionError('界面超时：'+app.ai_status.get())
        try:
            root.update();assert not wire.tx and not wire.is_open
            checks.append('starts with text route and never opens physical serial')
            assert app.generation_mode.get()=='文字矢量'
            before=copy.deepcopy(app.work)
            text_scene=json.loads((resources/'examples/poetry/春江水暖.scene.json').read_text(encoding='utf-8'))
            for path in text_scene['paths']:
                for command in path['commands']:
                    for index in range(1,len(command),2):command[index]=1000-command[index]
            with patch('writer3.poetry_app.generate_scene',
                    side_effect=lambda *a,**kw:original(*a,**{**kw,'transport':fixture_transport(text_scene)})):
                app.start_generation(AISettings('http://localhost:9999/v1','fixture'),scene['poem'])
                pump(lambda:not app.generating)
            assert app.candidate and app.work==before,app.ai_status.get()
            checks.append('staged text generation yields isolated persistent candidate')
            app.adopt_candidate();assert app.work['scene']==text_scene and app.history
            assert app.work['generation']['strategy_source']=='4.2'
            assert app.work['generation']['generation_mode']=='text'
            app.undo_revision();assert app.work['scene']==before['scene']
            checks.append('adoption and undo preserve text, artwork and generation metadata')
            for role in ('image','vision'):
                for key,value in (('base_url','http://localhost:9999/v1'),('model','fixture')):app.role_vars[role][key].set(value)
                app.role_vars[role]['api_key'].set('fixture-secret-'+role)
            app.generation_mode.set('图像转线');app.save_workflow_settings()
            assert 'fixture-secret' not in (Path(folder)/'创作流程设置.json').read_text(encoding='utf-8')
            app.start_generation(raw=scene['poem']);pump(lambda:not app.generating)
            assert app.candidate and app.candidate['report']['generation_mode']=='image',app.ai_status.get()
            assert app.candidate['report']['quality']['checked']=='geometry_and_vision'
            assert all(Path(p).exists() for p in app.candidate['report']['assets'].values())
            app.show_candidate();root.update()
            checks.append('independent encrypted roles generate image, centerlines and paired-image vision review')
            window=app.candidate_window;window.lift();window.update();time.sleep(.4);window.update()
            ImageGrab.grab(window=int(window.frame(),0)).save(target.parent/'双路线候选预览.png')
            app.adopt_candidate();assert not (Path(folder)/'候选作品.json').exists()
            assert app.work['generation']['generation_mode']=='image'
            app.open_settings('model');root.update();time.sleep(.4);root.update()
            window=app.settings_window
            ImageGrab.grab(window=int(window.frame(),0)).save(target.parent/'双路线模型设置.png');app.close_settings()
            checks.append('candidate views and settings render, discard clears latest candidate')
            app.generation_mode.set('文字矢量')
            app.start_generation(raw=scene['poem']);app.cancel_generation();pump(lambda:not app.generating)
            until=time.monotonic()+.6
            while time.monotonic()<until:root.update();time.sleep(.01)
            assert app.candidate is None
            checks.append('cancelled generation cannot install late candidate')
            assert not wire.tx and not wire.is_open
            app.control.connect('TEST');pump(lambda:not app.control.busy and app.state['ready'])
            app.control.record('origin');pump(lambda:not app.control.busy and 'origin' in app.control.setup.confirmed)
            app.control.heights(4.1,.2,0);pump(lambda:not app.control.busy and 'down' in app.control.setup.confirmed)
            app.control.setup.ink.enabled=False
            sent=list(wire.tx)
            program=export_machine_bundle(app.work,app.control.setup,app.control.link.snapshot(),app.control.link.generation,app.graphics,target.parent/'v55_simulated_export',app.z_reference)
            assert sent==wire.tx and program['strokes']==len(app.work['strokes'])
            checks.append('image centerlines and local glyphs export calibrated G-code without sending motion')
            app.kind.set('完整书画');wire.hold_barrier=True;app.run('write')
            pump(lambda:app.control.link.program_running and app.execution is not None)
            frozen=copy.deepcopy(app.execution['data']['paths'])
            app.generation_mode.set('图像转线')
            app.start_generation(raw=scene['poem']);pump(lambda:not app.generating)
            assert app.candidate,app.ai_status.get()
            app.adopt_candidate();assert app.execution['data']['paths']==frozen
            wire.hold_barrier=False;pump(lambda:not app.control.busy and app.control.last_result is not None,timeout=75)
            assert app.control.last_result['completed']
            assert abs(wire.xyz[2]-app.z_reference.coordinate(app.z_reference.lift_mm))<.001
            checks.append('full image-route work finishes on simulated controller, pen-up; candidate adoption during run keeps original execution paths')
            if errors:raise AssertionError(errors)
        finally:
            poetry_app.generate_scene=original;app.close()
    report={'ok':True,'frozen':bool(getattr(__import__('sys'),'frozen',False)),'checks':checks,'physical_serial_opened':False,'live_provider_verified':False}
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False))
