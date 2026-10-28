"""Exercise common image codecs, threshold controls and denoising offline."""
import copy
import io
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
    from .poetry import save_bundle

    target=Path(report_path).resolve();target.parent.mkdir(parents=True,exist_ok=True)
    root=tk.Tk();errors=[];checks=[];app=None
    root.report_callback_exception=lambda typ,value,tb:errors.append(str(value))
    def no_serial(**kwargs):raise AssertionError('Unexpected hardware access')
    def pump(predicate=lambda:True):
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            root.update()
            assert not errors,errors
            if predicate():return
            time.sleep(.01)
        raise AssertionError('Raster GUI timeout: '+app.ai_status.get())
    def binary(report):
        with Image.open(report['assets']['binary']) as image:return image.copy()

    with tempfile.TemporaryDirectory(dir=target.parent,prefix='raster_records_') as folder, \
            patch('writer3.codex_provider.list_models',return_value={'models':[]}):
        try:
            folder=Path(folder)
            image=Image.new('RGB',(512,384),'white');draw=ImageDraw.Draw(image)
            draw.ellipse((100,70,400,290),outline='black',width=4)
            draw.line((70,220,440,220),fill='black',width=4)
            draw.line((100,340,400,340),fill=(205,205,205),width=3)
            for x,y,size in ((20,20,1),(40,40,2),(65,40,3)):
                draw.rectangle((x,y,x+size-1,y+size-1),fill='black')
            jpg=folder/'含灰线与杂点.jpg';image.save(jpg,quality=96,subsampling=0)
            app=PoetryWorkbench(root,resources/'writer_data/artwork.json',folder/'records',
                               resources/'data/graphics.txt',serial_factory=no_serial)
            app.last_poll=time.monotonic()+3600;root.geometry('1280x800');pump()
            initial=copy.deepcopy(app.work)
            for extension,format in (('jpg','JPEG'),('bmp','BMP'),('webp','WEBP'),('gif','GIF'),('tiff','TIFF')):
                path=folder/('codec.'+extension)
                if format in ('GIF','TIFF'):
                    image.save(path,format=format,save_all=True,
                               append_images=[Image.new('RGB',image.size,'black')])
                else:image.save(path,format=format)
                app.start_image_import(path,'',threshold=180,smoothing=0,resolution=512,remove_noise=True,noise_area=8)
                pump(lambda:not app.generating)
                assert app.candidate,app.ai_status.get()
                assert app.candidate['report']['conversion']['decoded_format']==format
                assert Path(app.candidate['report']['assets']['original_'+extension]).read_bytes()==path.read_bytes()
                if format in ('GIF','TIFF'):assert app.candidate['report']['conversion']['frame_count']==2
                assert app.work==initial
                app.discard_candidate()
            checks.append('JPEG, BMP, WebP, animated GIF and multi-page TIFF decode and preserve originals without changing current work')
            app.poem_input.delete('1.0','end')
            with patch('writer3.image_import_ui.filedialog.askopenfilename',return_value=str(jpg)) as dialog:
                app.import_image_button.invoke();pump()
                assert any('*.jpg' in patterns for _,patterns in dialog.call_args.kwargs['filetypes'])
            live=app.image_import_live_preview
            pump(lambda:live.ready)
            assert app.work==initial and app.candidate is None
            assert live.result['images']['traced'] and app.image_import_start_button.instate(['!disabled'])
            checks.append('opening the dialog automatically previews the original and exact traced paths without staging a candidate')
            variables=app.image_import_vars
            assert not variables['remove_noise'].get()
            assert app.image_import_noise_entry.instate(['disabled'])
            app.image_import_noise_toggle.invoke();pump()
            assert app.image_import_noise_entry.instate(['!disabled'])
            for key,value in {'threshold':'220','noise_area':'8','resolution':'512','smoothing':'0'}.items():variables[key].set(value)
            pump(lambda:live.ready)
            assert live.result['options']['threshold']==220
            variables['threshold'].set('');pump()
            assert '有效数字' in live.status.get() and not live.ready
            variables['threshold'].set('0');pump()
            assert not live.ready and app.image_import_start_button.instate(['disabled'])
            variables['threshold'].set('220');pump(lambda:live.ready)
            checks.append('parameter changes update preview automatically; invalid entries disable confirmation and recover after editing')
            from .image_import_preview import raster_scene as original_raster
            entered=threading.Event();release=threading.Event();accepted=[]
            original_apply=live._apply
            def delayed(*args,**kwargs):
                if kwargs['threshold']==140:entered.set();release.wait(5)
                return original_raster(*args,**kwargs)
            def apply(revision,result):
                accepted.append(result['options']['threshold']);original_apply(revision,result)
            with patch('writer3.image_import_preview.raster_scene',side_effect=delayed),patch.object(live,'_apply',side_effect=apply):
                try:
                    variables['threshold'].set('140');pump(entered.is_set)
                    for value in ('170','190','220'):variables['threshold'].set(value)
                    pump(lambda:live.pending is not None)
                    release.set();pump(lambda:live.ready)
                finally:release.set()
            assert accepted==[220],accepted
            assert live.result['options']['threshold']==220
            checks.append('a delayed old computation and rapid edits never overwrite the latest preview')
            expected_binary=live.result['assets']['binary']
            capture_window(app.image_import_window,target.parent/'JPG识别阈值与去杂点设置.png')
            app.image_import_start_button.invoke();pump(lambda:not app.generating)
            assert app.candidate,app.ai_status.get()
            high=app.candidate['report']
            assert Path(high['assets']['binary']).read_bytes()==expected_binary
            assert high['conversion']['denoise']['components_removed']>0
            assert binary(high).getpixel((200,340))==0
            assert app.work==initial
            checks.append('real JPG dialog exposes recognition threshold, opt-in denoising and an editable pixel-area threshold')
            titles=[title for title,_ in app.candidate_images()]
            assert '去杂点前黑白图' in titles and '识别与去杂点结果' in titles
            for key,name in (('binary_before','去杂点前.png'),('binary','去杂点后.png')):
                (target.parent/name).write_bytes(Path(high['assets'][key]).read_bytes())
            capture_window(root,target.parent/'JPG去杂点候选.png')
            checks.append('candidate review contains original, before/after binary images and traced geometry')
            app.reconvert_candidate();pump()
            variables=app.image_import_vars
            assert variables['threshold'].get()=='220'
            assert variables['noise_area'].get()=='8' and variables['remove_noise'].get()
            variables['threshold'].set('180');variables['noise_area'].set('16')
            pump(lambda:app.image_import_live_preview.ready)
            app.image_import_start_button.invoke();pump(lambda:not app.generating)
            assert app.candidate,app.ai_status.get()
            low=app.candidate['report']
            assert binary(low).getpixel((200,340))==255
            assert low['import_options']['threshold']==180 and low['import_options']['noise_area']==16
            assert app.work==initial
            checks.append('reconversion restores controls and changed thresholds remove the gray line and additional small components')
            expected=copy.deepcopy(app.candidate_work())
            app.adopt_candidate();pump()
            assert app.work['strokes']==expected['strokes']
            export=target.parent/'JPG去杂点导出';save_bundle(app.work,export)
            assert (export/'导入原图.jpg').read_bytes()==jpg.read_bytes()
            assert (export/'去杂点前黑白图.png').is_file() and (export/'转换黑白图.png').is_file()
            assert app.work['generation']['import_options']['remove_noise']
            checks.append('adoption and export keep exact paper paths, original JPG, comparison assets and conversion settings')
            installed=copy.deepcopy(app.work)
            empty=Image.new('RGB',(100,100),'white');ImageDraw.Draw(empty).rectangle((20,20,21,21),fill='black')
            empty_path=folder/'全部为杂点.bmp';empty.save(empty_path)
            app.start_image_import(empty_path,'',smoothing=0,resolution=512,remove_noise=True,noise_area=8)
            pump(lambda:not app.generating)
            assert app.work==installed and app.candidate is None
            assert '去杂点后没有' in app.ai_status.get()
            checks.append('over-filtered image fails with an actionable message and preserves the adopted work')
            app.import_image(empty_path,options={'remove_noise':True,'noise_area':8,'smoothing':0,'resolution':512},raw='')
            empty_live=app.image_import_live_preview
            pump(lambda:bool(empty_live.error))
            assert not empty_live.ready and app.image_import_start_button.instate(['disabled'])
            app.image_import_noise_toggle.invoke();pump(lambda:empty_live.ready)
            assert app.work==installed and app.candidate is None
            app.image_import_window.destroy();pump()
            checks.append('empty filtering results appear inside the live preview and recover immediately when denoising is disabled')
            entered=threading.Event();release=threading.Event()
            def closing_job(*args,**kwargs):
                if kwargs['threshold']==180:entered.set();release.wait(5)
                return original_raster(*args,**kwargs)
            with patch('writer3.image_import_preview.raster_scene',side_effect=closing_job):
                try:
                    app.import_image(jpg,raw='');old_live=app.image_import_live_preview
                    pump(entered.is_set);app.image_import_window.destroy();pump()
                    assert old_live.closed
                    app.import_image(jpg,options={'threshold':220},raw='')
                    new_live=app.image_import_live_preview
                    pump(lambda:new_live.ready)
                    release.set();pump(lambda:not old_live.worker.is_alive())
                    assert new_live.result['options']['threshold']==220
                    assert app.work==installed and app.candidate is None
                    app.image_import_window.destroy();pump()
                finally:release.set()
            checks.append('closing a busy dialog stops its callbacks; reopening has an independent preview and no late UI updates')
        finally:
            if app:app.close();pump(lambda:app.control.closed)
            else:root.destroy()
    result={'ok':True,'frozen':bool(getattr(sys,'frozen',False)),'checks':checks,
            'hardware_executed':False,'network_used':False,'paper_output_verified':False}
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
    print(json.dumps(result,ensure_ascii=False),flush=True)
