"""Three editable brush heights; applying settings never initiates motion."""
import tkinter as tk
from tkinter import ttk
from .brush import BrushProfile


def build_brush_panel(app,panel):
    ttk.Label(panel,text='笔锋高度 · 距底部 mm',style='Title.TLabel').pack(anchor='w',pady=8)
    ttk.Label(panel,text='低档下压较深，高档提笔较轻；低档 < 中档 < 高档。',wraplength=570).pack(fill='x',pady=6)
    if not hasattr(app,'brush_height_vars'):
        app.brush_height_vars={key:tk.StringVar(app.root,value='' if getattr(app.brush_profile,key) is None
                                              else f'{getattr(app.brush_profile,key):g}')
                               for key in ('low_height','middle_height','high_height')}
        for var in app.brush_height_vars.values():
            var.trace_add('write',lambda *args:app.edited('brush'))
    for key,label in (('low_height','低档高度 mm'),('middle_height','中档高度 mm'),('high_height','高档高度 mm')):
        row=ttk.Frame(panel);row.pack(fill='x',pady=6)
        ttk.Label(row,text=label).pack(side='left')
        ttk.Entry(row,textvariable=app.brush_height_vars[key],width=13).pack(side='right')

    def save():
        if app.control.busy:raise ValueError('请等待设备当前动作结束后应用笔锋高度')
        try:values={key:float(var.get().strip()) for key,var in app.brush_height_vars.items()}
        except ValueError:raise ValueError('请填写低、中、高三档高度')
        profile=BrushProfile(**values).validate()
        profile.save(app.brush_file);app.brush_profile=profile
        app.dirty_groups.discard('brush');app.dirty=bool(app.dirty_groups)
        app.status.set('低、中、高三档笔锋高度已保存。')
        app.update_controls()
    app.brush_apply_button=ttk.Button(panel,text='应用并保存',command=lambda:app.guard(save))
    app.brush_apply_button.pack(fill='x',pady=8)
