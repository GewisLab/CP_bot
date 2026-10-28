"""Adjust raster conversion with the existing asynchronous preview before import."""
import copy
import tkinter as tk
from tkinter import ttk

from .image_import import validate_raster_options
from .image_import_preview import LiveImagePreview


class RasterImportDialog:
    def __init__(self, workspace, path, accept, finished):
        self.workspace = workspace
        window = self.window = tk.Toplevel(workspace.window)
        window.title('调整图片并预览 · ' + path.name)
        window.geometry(f'{min(1180,window.winfo_screenwidth()-40)}x{min(760,window.winfo_screenheight()-80)}')
        window.transient(workspace.window)
        footer = ttk.Frame(window, padding=10); footer.pack(side='bottom', fill='x')
        body = ttk.Frame(window, padding=12); body.pack(fill='both', expand=True)
        panel = ttk.Frame(body, width=230); panel.pack(side='left', fill='y', padx=(0,12))
        preview = ttk.Frame(body); preview.pack(side='left', fill='both', expand=True)
        self.variables = {key: tk.StringVar(window, value=str(value)) for key,value in
                          (('threshold',180),('smoothing',.6),('resolution',1024),('noise_area',8))}
        mode = tk.StringVar(window, value='中心线')
        noise = tk.BooleanVar(window, value=False)
        ttk.Label(panel, text='先调整参数，再确认导入', font=('Microsoft YaHei UI',11,'bold')).pack(anchor='w', pady=8)
        ttk.Combobox(panel, textvariable=mode, values=('中心线','轮廓'), state='readonly', width=22).pack(fill='x', pady=6)
        for key,label in (('threshold','识别阈值 1–255'),('smoothing','平滑 0–4'),('resolution','转换精度 512–2048'),('noise_area','杂点面积')):
            ttk.Label(panel, text=label).pack(anchor='w', pady=(8,2))
            ttk.Entry(panel, textvariable=self.variables[key], width=22).pack(fill='x')
            if key=='threshold':
                def slide(v):
                    value=str(round(float(v)))
                    if self.variables['threshold'].get()!=value:self.variables['threshold'].set(value)
                slider=ttk.Scale(panel, from_=1, to=255, command=slide)
                slider.set(180);slider.pack(fill='x', pady=6)
                syncing=False
                def sync_slider(*args):
                    nonlocal syncing
                    if syncing:return
                    try:value=int(self.variables['threshold'].get())
                    except ValueError:return
                    if not 1<=value<=255:return
                    syncing=True
                    try:slider.set(value)
                    finally:syncing=False
                slider_trace=self.variables['threshold'].trace_add('write',sync_slider)
                def detach(event):
                    if event.widget is window:self.variables['threshold'].trace_remove('write',slider_trace)
                window.bind('<Destroy>',detach,add='+')
        ttk.Checkbutton(panel, text='去除杂点', variable=noise).pack(anchor='w', pady=10)
        ttk.Label(panel, text='参数改变后自动更新预览。确认前不会向组合加入轨迹；取消将跳过本张图片。', wraplength=220).pack(fill='x', pady=10)
        self.done = False
        def options():
            try:
                value={key:(float(var.get()) if key=='smoothing' else int(var.get())) for key,var in self.variables.items()}
            except (ValueError,tk.TclError):raise ValueError('请填写有效的阈值、精度、平滑与杂点面积') from None
            value.update(mode='edges' if mode.get()=='轮廓' else 'centerline', remove_noise=noise.get())
            validate_raster_options(**value);return value
        def close():
            if self.done:return
            self.done=True
            window.grab_release();window.destroy()
            if not workspace.closed:workspace.window.after_idle(finished)
        def confirm():
            def apply():
                if not self.preview.ready_for(options()):raise ValueError('请等待当前参数的预览完成')
                scene=copy.deepcopy(self.preview.line_model.scene)
                if not scene['paths']:raise ValueError('当前没有可导入的线条')
                accept(scene);close()
            workspace.guard(apply)
        self.confirm = ttk.Button(footer, text='确认加入组合', command=confirm)
        self.confirm.pack(side='right')
        self.cancel = ttk.Button(footer, text='取消本张', command=close)
        self.cancel.pack(side='right', padx=6)
        self.preview=LiveImagePreview(window, preview, path, [*self.variables.values(),mode,noise], options,
            lambda ready:self.confirm.state(['!disabled'] if ready else ['disabled']),
            confirmation_hint='先调整参数与修线，再确认加入组合；取消不会导入当前图片。')
        window.protocol('WM_DELETE_WINDOW',close)
        window.grab_set()
