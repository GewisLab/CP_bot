"""Local image conversion dialog uses the existing isolated candidate workflow."""
import copy
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk,filedialog

from .image_import import convert_file,IMAGE_PATTERNS,RASTER_EXTENSIONS,validate_raster_options


class ImageImportUI:
    def import_image(self,path=None,options=None,raw=None,edited_scene=None):
        if self.generating or self.control.busy or self.control.closing:raise ValueError('请先结束当前操作再导入图像')
        if 'settings' in self.dirty_groups:raise ValueError('请先应用纸面和排版参数')
        if path is None:
            path=filedialog.askopenfilename(parent=self.root,title='导入图片 / SVG / GAP',
                    filetypes=[('支持的图像',IMAGE_PATTERNS),('JPG / JPEG','*.jpg *.jpeg *.jpe'),
                               ('PNG / BMP / WebP / GIF / TIFF','*.png *.bmp *.webp *.gif *.tif *.tiff'),
                               ('奎享 GAP 画稿','*.gap'),('SVG 矢量图','*.svg')])
        if not path:return
        old=getattr(self,'image_import_window',None)
        if old is not None and old.winfo_exists():old.destroy()
        raster=Path(path).suffix.lower() in RASTER_EXTENSIONS
        window=self.image_import_window=tk.Toplevel(self.root);window.title('图像转单色线描 · 实时预览' if raster else '图像转单色线描')
        window.geometry(f'{min(1180,window.winfo_screenwidth()-40)}x{min(740,window.winfo_screenheight()-80)}' if raster else '660x620')
        window.transient(self.root)
        footer=ttk.Frame(window,padding=(14,8));footer.pack(side='bottom',fill='x')
        self.image_import_live_preview=None
        if raster:
            from .layout import scroll_panel
            body=ttk.Frame(window,padding=12);body.pack(fill='both',expand=True)
            outer,panel,_=scroll_panel(body,340);outer.pack(side='left',fill='y')
            preview_panel=ttk.Frame(body,padding=(12,0,0,0));preview_panel.pack(side='right',fill='both',expand=True)
        else:
            panel=ttk.Frame(window,padding=18);panel.pack(fill='both',expand=True)
        wrap=310 if raster else 560
        ttk.Label(panel,text=Path(path).name,font=('Microsoft YaHei UI',13,'bold'),wraplength=wrap).pack(anchor='w')
        ttk.Label(panel,text='调整参数 → 实时对照 → 生成候选 → 采用' if raster else '本地转换 → 候选预览 → 采用',wraplength=wrap).pack(anchor='w',pady=(6,12))
        defaults={'mode':'centerline','threshold':180,'smoothing':.6,'resolution':1024,
                  'remove_noise':False,'noise_area':8};defaults.update(options or {})
        mode=tk.StringVar(window,value='照片/彩图提取轮廓' if defaults['mode']=='edges' else '线稿提取中心线')
        threshold=tk.StringVar(window,value=str(defaults['threshold']))
        smoothing=tk.StringVar(window,value=str(defaults['smoothing']))
        resolution=tk.StringVar(window,value=str(defaults['resolution']))
        remove_noise=tk.BooleanVar(window,value=defaults['remove_noise'])
        noise_area=tk.StringVar(window,value=str(defaults['noise_area']))
        self.image_import_vars={'mode':mode,'threshold':threshold,'smoothing':smoothing,'resolution':resolution,
                                'remove_noise':remove_noise,'noise_area':noise_area}
        keep=tk.BooleanVar(window,value=bool((self.editor_text() if raw is None else raw).strip()))
        if Path(path).suffix.lower()=='.svg':
            ttk.Label(panel,text='SVG：直接转换矢量路径。描边保留中心路径；填色图形转边界线，不填充。文字须已转路径。',wraplength=560).pack(anchor='w',pady=8)
        elif Path(path).suffix.lower()=='.gap':
            ttk.Label(panel,text='GAP：直接读取奎享 v2 矢量画稿，保留原始曲线、路径顺序和独立起笔，等比适配纸面。设备参数不导入。',wraplength=560).pack(anchor='w',pady=8)
        else:
            ttk.Label(panel,text='转换方式').pack(anchor='w')
            ttk.Combobox(panel,textvariable=mode,values=('线稿提取中心线','照片/彩图提取轮廓'),state='readonly',width=30).pack(anchor='w',pady=(3,8))
            for label,var,values in [('识别阈值（1–255，越大保留越多）',threshold,None),
                                     ('平滑程度（0–4像素，越大越平滑）',smoothing,None),
                                     ('转换精度（越高保留细节越多）',resolution,(512,1024,1536,2048))]:
                row=ttk.Frame(panel);row.pack(fill='x',pady=4)
                ttk.Label(row,text=label,wraplength=220).pack(side='left')
                widget=ttk.Combobox(row,textvariable=var,values=values,state='readonly',width=8) if values else ttk.Entry(row,textvariable=var,width=8)
                widget.pack(side='right')
                if var is threshold:
                    slider=ttk.Scale(panel,from_=1,to=255,command=lambda value:threshold.set(str(round(float(value)))) if str(round(float(value)))!=threshold.get() else None)
                    slider.pack(fill='x',pady=(1,5));slider.set(float(threshold.get()))
                    syncing=False
                    def sync_slider(*args):
                        nonlocal syncing
                        if syncing:return
                        try:value=float(threshold.get())
                        except ValueError:return
                        if not 1<=value<=255:return
                        syncing=True
                        try:slider.set(value)
                        finally:syncing=False
                    slider_trace=threshold.trace_add('write',sync_slider)
                    def detach_slider(event):
                        if event.widget==window:
                            try:threshold.trace_remove('write',slider_trace)
                            except tk.TclError:pass
                    window.bind('<Destroy>',detach_slider,add='+')
            def toggle_noise():
                self.image_import_noise_entry.state(['!disabled'] if remove_noise.get() else ['disabled'])
            self.image_import_noise_toggle=ttk.Checkbutton(panel,text='去除杂点',variable=remove_noise,command=toggle_noise)
            self.image_import_noise_toggle.pack(anchor='w',pady=(10,3))
            row=ttk.Frame(panel);row.pack(fill='x',pady=4)
            ttk.Label(row,text='杂点面积阈值（转换后像素数）',wraplength=220).pack(side='left')
            self.image_import_noise_entry=ttk.Spinbox(row,from_=1,to=1000000,increment=1,textvariable=noise_area,width=8)
            self.image_import_noise_entry.pack(side='right');toggle_noise()
            ttk.Label(panel,text='删除面积不大于阈值的独立小块；阈值越大删除越多。动态图片 / 多页 TIFF 仅导入首帧 / 首页。',wraplength=wrap).pack(fill='x',pady=5)
        ttk.Checkbutton(panel,text='保留左侧正文作为题字',variable=keep).pack(anchor='w',pady=12)
        tip=('检查候选中的构图和线条，采用后可拖动、缩放并导出。原 GAP 文件会随作品保存。'
             if Path(path).suffix.lower()=='.gap' else
             '线稿适合中心线；照片和彩色图适合轮廓。转换后可对照原图检查，线条过密时可调整参数重新转换。')
        ttk.Label(panel,text=tip,wraplength=wrap).pack(anchor='w',pady=4)
        message=tk.StringVar(window);ttk.Label(panel,textvariable=message,wraplength=wrap,foreground='#ab412c').pack(fill='x',pady=6)
        def get_settings():
            try:
                settings={'mode':'edges' if mode.get()=='照片/彩图提取轮廓' else 'centerline',
                          'threshold':int(threshold.get()),'smoothing':float(smoothing.get()),'resolution':int(resolution.get()),
                          'remove_noise':remove_noise.get(),'noise_area':int(noise_area.get())}
            except (ValueError,tk.TclError):
                raise ValueError('请填写有效数字：识别阈值、转换精度和杂点面积须为整数。') from None
            validate_raster_options(**settings)
            return settings
        def start():
            try:
                settings=get_settings()
                if raster and not self.image_import_live_preview.ready_for(settings):
                    raise ValueError('正在更新预览，请稍候再生成候选')
                caption=self.editor_text() if raw is None else raw
                self.start_image_import(path,caption.strip() if keep.get() else '',
                                        edited_scene=self.image_import_live_preview.edited_scene() if raster else None,**settings)
                window.destroy()
            except (ValueError,OSError) as exc:message.set(str(exc))
        self.image_import_start_button=ttk.Button(footer,text='确认并生成候选' if raster else '转换并查看候选',command=start)
        self.image_import_start_button.pack(side='right')
        ttk.Label(footer,text='当前作品在采用候选前保持不变。').pack(side='left')
        if raster:
            from .image_import_preview import LiveImagePreview
            button=self.image_import_start_button
            self.image_import_live_preview=LiveImagePreview(window,preview_panel,path,self.image_import_vars.values(),get_settings,
                lambda ready:button.state(['!disabled'] if ready else ['disabled']),initial_scene=edited_scene)

    def reconvert_candidate(self):
        value=self.candidate
        if not value:raise ValueError('当前没有候选')
        report=value['report'];kind='original_'+report.get('source_format','')
        path=report.get('assets',{}).get(kind)
        if not path or not Path(path).is_file():raise ValueError('原图文件不可用，请重新导入')
        self.import_image(path,report.get('import_options'),raw=value['input'],
                          edited_scene=value['scene'] if report.get('manual_line_edits') else None)

    def start_image_import(self,path,raw='',**options):
        if self.generating or self.control.busy or self.control.closing:raise ValueError('请先结束当前操作再转换')
        if 'settings' in self.dirty_groups:raise ValueError('请先应用纸面和排版参数')
        from .poetry import poem_text,check_glyphs,layout_parameters
        if raw.strip():
            self.prepare_font(raw);text=poem_text(raw)
            layout_parameters(text,self.control.setup,check_glyphs(text,self.graphics))
        manual=None
        if raw.strip() and self.work.get('title')==text and self.work.get('manual_layout'):
            manual={k:copy.deepcopy(v) for k,v in self.work['manual_layout'].items() if k!='painting'}
        self.job_id+=1;job=self.job_id
        cancel=self.ai_cancel=threading.Event();self.generating=True
        setup=copy.deepcopy(self.control.setup);graphics=str(self.graphics);began=time.monotonic()
        self.update_controls();self.set_ai_status('正在本地转换图像为单色线描…')
        def worker():
            try:
                scene,report=convert_file(path,raw,setup,graphics,cancel=cancel,**options)
                if manual is not None:report['manual_layout']=manual
                self.ai_events.put((job,'done',(scene['poem'],scene,report,began,cancel)))
            except Exception as exc:
                message=str(exc) if isinstance(exc,(ValueError,OSError)) else '图像转换失败，请检查文件内容或降低转换精度'
                self.ai_events.put((job,'error',message))
        threading.Thread(target=worker,daemon=True).start()
