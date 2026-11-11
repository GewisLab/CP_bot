"""Compact v5 presentation layer; all motion goes through the existing controller."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

BG = '#f5f7f5'
INK = '#263e33'
MUTED = '#607267'


def scroll_panel(parent, width):
    outer = ttk.Frame(parent, width=width)
    canvas = tk.Canvas(outer, width=width, bg=BG, highlightthickness=0)
    bar = ttk.Scrollbar(outer, orient='vertical', command=canvas.yview)
    bar.pack(side='right', fill='y')
    canvas.pack(side='left', fill='both', expand=True)
    canvas.configure(yscrollcommand=bar.set)
    panel = ttk.Frame(canvas, padding=(2, 0, 8, 6))
    item = canvas.create_window(0, 0, window=panel, anchor='nw')
    panel.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
    canvas.bind('<Configure>', lambda e: canvas.itemconfigure(item, width=e.width))

    def wheel(event):
        widget = event.widget
        while widget is not None:
            if widget == outer:
                if canvas.bbox('all') and canvas.bbox('all')[3] > canvas.winfo_height():
                    canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units')
                    return 'break'
                return
            widget = getattr(widget, 'master', None)
    # Binding belongs to this toplevel; returning break prevents scrolling another pane.
    parent.winfo_toplevel().bind('<MouseWheel>', wheel, add='+')
    return outer, panel, canvas


def section(parent, title):
    frame = ttk.LabelFrame(parent, text=title, padding=10)
    frame.pack(fill='x', pady=(0, 10))
    return frame


def open_settings(app, tab='model'):
    if app.settings_window is not None and app.settings_window.winfo_exists():
        app.settings_tabs.select(app.settings_pages[tab])
        app.settings_window.lift()
        return
    window = app.settings_window = tk.Toplevel(app.root)
    window.title('设置 · 书画工作台 v1.4.4')
    window.geometry('720x650')
    window.minsize(630, 500)
    window.bind('<Escape>', lambda e: app.stop())
    footer = ttk.Frame(window, padding=10)
    footer.pack(side='bottom', fill='x')
    ttk.Label(footer, text='应用即保存，下次启动自动读取。', style='Muted.TLabel').pack(side='left')
    ttk.Button(footer, text='关闭', command=app.close_settings).pack(side='right')
    book = app.settings_tabs = ttk.Notebook(window)
    book.pack(fill='both', expand=True, padx=12, pady=(12, 0))
    app.settings_pages = {}
    for key, label in [('model', '模型与服务'), ('layout', '纸面与速度'), ('z', '设备轴向'), ('ink','自动补墨'),('brush','字体提按')]:
        page = ttk.Frame(book)
        book.add(page, text=label)
        app.settings_pages[key] = page

    outer, model, _ = scroll_panel(app.settings_pages['model'], 620)
    outer.pack(fill='both', expand=True)
    ttk.Label(model,text='模型服务',style='Title.TLabel').pack(anchor='w',pady=8)
    app.settings_provider_box=ttk.Combobox(model,textvariable=app.provider_choice,values=list(app.provider_box['values']),state='readonly')
    app.settings_provider_box.pack(fill='x',pady=(0,12))
    app.settings_provider_box.bind('<<ComboboxSelected>>',app.change_provider)
    app.provider_api_frame=ttk.Frame(model)
    url_row=ttk.Frame(app.provider_api_frame);url_row.pack(fill='x',pady=2)
    ttk.Label(url_row,text='API Base URL').pack(side='left')
    app.api_url_entry=ttk.Entry(url_row,textvariable=app.api_url,width=40)
    app.api_url_entry.pack(side='right')
    row = ttk.Frame(model)
    row.pack(fill='x', pady=4)
    ttk.Label(row, text='模型 ID').pack(side='left')
    app.model_box = ttk.Combobox(row, textvariable=app.api_model, width=38)
    app.model_box.pack(side='right')
    value = app.provider_store.profile(app.active_provider)
    app.model_box.configure(values=[m['model'] for m in app.codex_catalog.get('models',[])] if app.active_provider=='openai_chatgpt' else value.get('models', []))
    app.model_refresh_button=ttk.Button(model,text='刷新模型列表',command=lambda:app.refresh_codex_models(force=True))
    app.model_refresh_button.pack(anchor='w',pady=4)
    app.model_refresh_button.configure(state='normal' if app.active_provider=='openai_chatgpt' else 'disabled')
    ttk.Label(model,textvariable=app.model_list_status,wraplength=570,style='Muted.TLabel').pack(fill='x',pady=4)
    row = ttk.Frame(app.provider_api_frame)
    row.pack(fill='x', pady=4)
    ttk.Label(row, text='API Key').pack(side='left')
    app.api_key_entry=ttk.Entry(row, textvariable=app.api_key, show='●', width=40)
    app.api_key_entry.pack(side='right')
    app.json_mode_check=ttk.Checkbutton(app.provider_api_frame, text='接口支持 JSON 模式', variable=app.json_mode)
    app.json_mode_check.pack(anchor='w', pady=8)
    tokens_row=ttk.Frame(app.provider_api_frame);tokens_row.pack(fill='x',pady=2)
    ttk.Label(tokens_row,text='最大输出 tokens').pack(side='left')
    app.max_output_entry=ttk.Entry(tokens_row,textvariable=app.max_output,width=12)
    app.max_output_entry.pack(side='right')
    if app.active_provider=='openai_chatgpt':
        for widget in (app.api_url_entry,app.api_key_entry,app.json_mode_check,app.max_output_entry):
            widget.configure(state='disabled')
    else:app.provider_api_frame.pack(fill='x',pady=4)
    app.provider_config_label=ttk.Label(model, textvariable=app.config_status, wraplength=570, style='Muted.TLabel')
    app.provider_config_label.pack(fill='x', pady=10)
    app.codex_login_frame=ttk.Frame(model)
    if app.active_provider=='openai_chatgpt':app.codex_login_frame.pack(fill='x')
    ttk.Button(app.codex_login_frame,text='登录 / 切换 ChatGPT 账户',command=lambda:app.guard(app.begin_codex_login)).pack(anchor='w',pady=(0,6))
    ttk.Button(app.codex_login_frame,text='检查本机 ChatGPT 登录',command=lambda:app.guard(app.check_codex_login)).pack(anchor='w',pady=(0,6))
    app.custom_provider_button=ttk.Button(model, text='添加自定义模型商…', command=lambda: app.guard(app.add_provider))
    app.custom_provider_button.pack(anchor='w')
    from .poetry_workflow_ui import build_role_settings
    build_role_settings(app,model)
    from .material_settings import build_library_settings
    build_library_settings(app,model)

    outer, layout, _ = scroll_panel(app.settings_pages['layout'], 620)
    outer.pack(fill='both', expand=True)
    paper = section(layout, '纸面与排版')
    for title, variable in [('可写宽 mm', app.area_width), ('可写高 mm', app.area_height), ('字体最大边长 mm', app.size), ('纸边留白 mm', app.inset), ('完整作品向内收边 mm', app.edge_clearance), ('完整作品上边距 mm', app.top_margin)]:
        app.entry(paper, title, variable)
    ttk.Label(paper, text='幅面可自定义，280 × 500 mm仅为默认值。上边距留空时自动排版。', style='Muted.TLabel',wraplength=560).pack(anchor='w', pady=5)
    speeds = section(layout, '速度')
    for title, variable in [('落笔速度 mm/min', app.write_feed), ('离纸速度 mm/min', app.travel_feed), ('升降笔速度 mm/min', app.z_feed), ('XY 点动速度', app.xy_jog_feed), ('Z 点动速度', app.z_jog_feed)]:
        app.entry(speeds, title, variable)
    layout_actions=ttk.Frame(window,padding=(12,6))
    app.apply_settings_button = app.button(layout_actions, '应用并保存', app.apply_settings, side='left', padx=(0,6))
    app.apply_settings_button.configure(style='Primary.TButton')
    app.restore_defaults_button = app.button(layout_actions, '恢复本页默认', app.restore_layout_defaults, side='left', padx=(0,6))
    app.button(layout_actions, '撤销未应用的修改', lambda: app.sync_fields(('settings','jog')), side='left')
    def settings_tab_changed(event=None):
        layout_actions.pack_forget()
        if book.select()==str(app.settings_pages['layout']):
            layout_actions.pack(side='bottom',fill='x',before=book)
    book.bind('<<NotebookTabChanged>>',settings_tab_changed)
    outer, zpanel, _ = scroll_panel(app.settings_pages['z'], 620)
    outer.pack(fill='both', expand=True)
    app.z_window = window
    app.build_z_panel(zpanel)
    for title, variable, values in [('纸面向右对应', app.xmap, ('X+', 'X−')), ('纸面向下对应', app.ymap, ('Y−', 'Y+'))]:
        row = ttk.Frame(zpanel)
        row.pack(fill='x', pady=3)
        ttk.Label(row, text=title).pack(side='left')
        ttk.Combobox(row, textvariable=variable, values=values, state='readonly', width=8).pack(side='right')
    app.button(zpanel,'应用并保存轴向',app.apply_settings,fill='x',pady=5)
    app.entry(zpanel,'Z 点动步长 mm',app.z_step)
    app.button(zpanel,'应用点动参数',app.apply_jog,fill='x',pady=5)
    outer, inkpanel, app.ink_scroll = scroll_panel(app.settings_pages['ink'], 620)
    outer.pack(fill='both',expand=True)
    ttk.Checkbutton(inkpanel,text='启用自动补墨',variable=app.ink_enabled,command=lambda:app.guard(app.toggle_ink_settings)).pack(anchor='w',pady=10)
    app.ink_settings_body=ttk.Frame(inkpanel)
    app.build_ink_panel(app.ink_settings_body)
    ttk.Label(inkpanel,text='关闭时使用人工补墨，无需配置墨盒。',style='Muted.TLabel').pack(anchor='w',pady=8)
    from .brush_ui import build_brush_panel
    outer,brushpanel,_=scroll_panel(app.settings_pages['brush'],620)
    outer.pack(fill='both',expand=True)
    ttk.Checkbutton(brushpanel,text='启用字体提按',variable=app.brush_enabled,command=lambda:app.guard(app.toggle_brush_settings)).pack(anchor='w',pady=10)
    app.brush_settings_body=ttk.Frame(brushpanel)
    build_brush_panel(app,app.brush_settings_body)
    ttk.Label(brushpanel,text='关闭时文字使用“写字落笔高度”；配画始终使用“画画落笔高度”。',style='Muted.TLabel').pack(anchor='w',pady=8)
    app.refresh_optional_settings()
    window.protocol('WM_DELETE_WINDOW', app.close_settings)
    book.select(app.settings_pages[tab])
    settings_tab_changed()
    app.update_controls()

