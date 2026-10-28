"""One background preview worker, with debouncing and latest-result display."""
import io
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from PIL import Image,ImageTk

from .image_import import decode_raster,raster_scene
from .poetry import validate_scene
from .line_editor_ui import LineEditingUI


class LiveImagePreview(LineEditingUI):
    def __init__(self,window,parent,path,variables,get_options,on_ready,initial_scene=None,confirmation_hint=None):
        self.window=window;self.path=Path(path);self.get_options=get_options;self.on_ready=on_ready
        self.closed=False;self.ready=False;self.revision=0;self.displayed_revision=0
        self.result=None;self.images={};self.error='';self.timer=None;self.poll_timer=None
        self.initial_scene=initial_scene
        self.condition=threading.Condition();self.pending=None;self.results=queue.Queue()
        self.view=tk.StringVar(window,value='单线轨迹')
        self.status=tk.StringVar(window,value='正在准备预览…')
        toolbar=ttk.Frame(parent);toolbar.pack(fill='x',pady=(0,8))
        ttk.Label(toolbar,text='实时对照预览',font=('Microsoft YaHei UI',12,'bold')).pack(side='left')
        box=ttk.Combobox(toolbar,textvariable=self.view,state='readonly',width=18,
                         values=('单线轨迹','识别 / 去杂点结果','去杂点前黑白图'))
        box.pack(side='right');box.bind('<<ComboboxSelected>>',lambda event:self.draw())
        editor_bar=ttk.Frame(parent);editor_bar.pack(fill='x',pady=(0,5))
        ttk.Label(parent,text='拖动线条移动；节点模式拖动节点；新增模式按住绘线。长按后拖框多选，Delete 删除。修改识别参数会清空手动编辑。',
                  wraplength=700).pack(fill='x',pady=(0,6))
        pictures=ttk.Frame(parent);pictures.pack(fill='both',expand=True)
        pictures.columnconfigure((0,1),weight=1,uniform='preview');pictures.rowconfigure(1,weight=1)
        ttk.Label(pictures,text='原图',anchor='center').grid(row=0,column=0,sticky='ew',pady=5)
        self.result_title=ttk.Label(pictures,text='单线轨迹',anchor='center')
        self.result_title.grid(row=0,column=1,sticky='ew',pady=5)
        self.source_canvas=tk.Canvas(pictures,bg='white',highlightthickness=1,highlightbackground='#d7dfd9')
        self.canvas=tk.Canvas(pictures,bg='white',highlightthickness=1,highlightbackground='#d7dfd9')
        self.source_canvas.grid(row=1,column=0,sticky='nsew',padx=(0,4))
        self.canvas.grid(row=1,column=1,sticky='nsew',padx=(4,0))
        self.source_canvas.bind('<Configure>',lambda event:self.draw())
        self.canvas.bind('<Configure>',lambda event:self.draw())
        self.build_line_editor(editor_bar)
        self.status_label=ttk.Label(parent,textvariable=self.status,wraplength=660,foreground='#607267')
        self.status_label.pack(fill='x',pady=(10,3))
        ttk.Label(parent,text=confirmation_hint or '调整参数后自动更新；确认后生成纸面候选，再决定是否采用。',
                  wraplength=660).pack(fill='x',pady=(3,5))
        self.traces=[(variable,variable.trace_add('write',self.changed)) for variable in variables]
        window.bind('<Destroy>',lambda event:self.close() if event.widget==window else None,add='+')
        self.worker=threading.Thread(target=self._worker,daemon=True);self.worker.start()
        self.poll_timer=window.after(40,self._poll)
        self.changed()

    def changed(self,*args):
        if self.closed:return
        self.revision+=1;self.ready=False;self.result=None;self.on_ready(False)
        if self.revision>1:self.initial_scene=None
        self.reset_line_editor()
        if self.timer is not None:self.window.after_cancel(self.timer);self.timer=None
        try:options=self.get_options()
        except (ValueError,tk.TclError) as exc:
            self._show_error(str(exc) or '请输入有效的参数');return
        self.error='';self.status.set('正在更新预览…');self.status_label.configure(foreground='#607267')
        revision=self.revision
        self.timer=self.window.after(200,lambda:self._submit(revision,options))

    def _submit(self,revision,options):
        self.timer=None
        if self.closed or revision!=self.revision:return
        with self.condition:
            self.pending=(revision,options);self.condition.notify()

    def _worker(self):
        data=None;decoded=None;source_view=None
        while True:
            with self.condition:
                self.condition.wait_for(lambda:self.closed or self.pending is not None)
                if self.closed:return
                revision,options=self.pending;self.pending=None
            began=time.monotonic()
            try:
                if data is None:
                    if self.path.stat().st_size>20_000_000:raise ValueError('图像文件超过20MB，请先缩小或简化')
                    data=self.path.read_bytes()
                if decoded is None:
                    decoded=decode_raster(data)
                    source_view=decoded[0].copy();source_view.thumbnail((1000,1000),Image.Resampling.LANCZOS)
                scene,conversion,assets=raster_scene(data,'',decoded=decoded,**options)
                validate_scene(scene,'')
                images={'source':source_view}
                for kind in ('binary','binary_before','traced'):
                    if kind in assets:
                        with Image.open(io.BytesIO(assets[kind])) as picture:
                            preview=picture.convert('RGB');preview.thumbnail((1000,1000),Image.Resampling.LANCZOS)
                            images[kind]=preview
                result={'options':options,'scene':scene,'conversion':conversion,'assets':assets,
                        'images':images,'seconds':time.monotonic()-began}
                error=None
            except Exception as exc:
                result=None;error=str(exc) if isinstance(exc,(ValueError,OSError)) else '预览失败，请检查图片或调整参数'
            with self.condition:
                if self.closed:return
                self.results.put((revision,result,error))

    def _poll(self):
        self.poll_timer=None
        if self.closed:return
        while True:
            try:revision,result,error=self.results.get_nowait()
            except queue.Empty:break
            if revision!=self.revision:continue
            if error:self._show_error(error)
            else:self._apply(revision,result)
        self.poll_timer=self.window.after(40,self._poll)

    def _apply(self,revision,result):
        self.result=result;self.images=result['images'];self.displayed_revision=revision
        self.ready=True;self.error=''
        self.reset_line_editor(result['scene'],self.initial_scene);self.initial_scene=None
        info=result['conversion'];denoise=info['denoise']
        text=f'预览已更新 · {info["paths"]} 笔 · {result["seconds"]:.2f} 秒'
        if denoise['enabled']:text+=f' · 去除 {denoise["components_removed"]} 个杂点'
        self.status.set(text);self.status_label.configure(foreground='#315f4c')
        self.on_ready(bool(self.line_model.scene['paths']));self.draw()

    def _show_error(self,message):
        self.ready=False;self.result=None;self.error=message
        self.images={key:value for key,value in self.images.items() if key=='source'}
        self.status.set(message);self.status_label.configure(foreground='#ab412c')
        self.on_ready(False);self.draw()

    def ready_for(self,options):
        return self.ready and self.result is not None and bool(self.result['scene']['paths']) and self.result['options']==options

    def draw(self):
        if self.closed:return
        self.sync_line_buttons()
        key={'单线轨迹':'traced','识别 / 去杂点结果':'binary','去杂点前黑白图':'binary_before'}[self.view.get()]
        self.result_title.configure(text=self.view.get())
        for canvas,picture in ((self.source_canvas,self.images.get('source')),
                               (self.canvas,self.images.get(key,self.images.get('binary') if key=='binary_before' else None))):
            width,height=max(1,canvas.winfo_width()),max(1,canvas.winfo_height())
            canvas.delete('all')
            if canvas is self.canvas and key=='traced' and self.result is not None:
                # Draw vectors at a readable screen width instead of fading
                # one-pixel raster lines while shrinking a large source image.
                scale=min(max(1,width-16)/1000,max(1,height-16)/600)
                x=(width-1000*scale)/2;y=(height-600*scale)/2
                self.draw_lines(canvas,scale,x,y)
                canvas.photo=None;continue
            if picture is None:
                canvas.create_text(width/2,height/2,text='请调整参数' if self.error else '正在准备预览…',fill='#607267')
                canvas.photo=None;continue
            preview=picture.copy();preview.thumbnail((max(1,width-16),max(1,height-16)),Image.Resampling.LANCZOS)
            canvas.photo=ImageTk.PhotoImage(preview,master=canvas)
            canvas.create_image(width/2,height/2,image=canvas.photo)

    def close(self):
        if self.closed:return
        with self.condition:
            self.closed=True;self.pending=None;self.condition.notify()
        self.ready=False
        self.cancel_line_drag()
        for timer in (self.timer,self.poll_timer):
            if timer is not None:
                try:self.window.after_cancel(timer)
                except tk.TclError:pass
        for variable,trace in self.traces:
            try:variable.trace_remove('write',trace)
            except tk.TclError:pass
