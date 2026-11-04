"""The v1.4 desktop shell. Motion buttons only call existing app actions."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .layout import scroll_panel
from .text_flow_ui import TextFlowControls
from .glyph_adjustment_ui import GlyphEditControls

BG = '#f5f7f5'
INK = '#23382e'
GREEN = '#315e4b'


def section(parent, title):
    frame = ttk.Frame(parent, padding=(4, 8))
    frame.pack(fill='x', pady=(0, 6))
    ttk.Label(frame, text=title, style='Section.TLabel').pack(anchor='w', pady=(0, 6))
    return frame


def build_shell(app):
    root = app.root
    app.ui_ratio = max(1.0, float(root.tk.call('tk', 'scaling'))/(96/72))
    app.sidebar_width = round(268*app.ui_ratio)
    app.property_width = round(270*app.ui_ratio)
    app.workspace = tk.StringVar(root, value='create')
    app.preview_target = tk.StringVar(root, value='current')
    app.preview_title = tk.StringVar(root, value='当前作品')
    app.connection_badge = tk.StringVar(root, value='○ 未连接')
    app.properties_title = tk.StringVar(root, value='文字排版')
    app.candidate_quality = tk.StringVar(root)
    app.optional_summary = tk.StringVar(root)
    app._candidate_display = None
    app.properties_open = False
    app.mutation_menu_entries = []
    style = ttk.Style(root)
    style.configure('.', font=('Microsoft YaHei UI', 10), background=BG, foreground=INK)
    style.configure('TButton', padding=(10, 7))
    style.configure('TEntry', fieldbackground='white', padding=4)
    style.configure('TCombobox', padding=4)
    style.configure('Title.TLabel', font=('Microsoft YaHei UI', 17, 'bold'))
    style.configure('Section.TLabel', font=('Microsoft YaHei UI', 11, 'bold'))
    style.configure('Muted.TLabel', foreground='#68796f')
    style.configure('Primary.TButton', background=GREEN, foreground='white', borderwidth=0)
    style.map('Primary.TButton', background=[('active', '#244b3a'), ('disabled', '#dce3dd')], foreground=[('disabled', '#849187')])
    style.configure('Stop.TButton', background='#b5493b', foreground='white', borderwidth=0)
    style.map('Stop.TButton', background=[('active', '#983a2e')])
    style.configure('Nav.TRadiobutton', padding=(18, 10), indicatorrelief='flat', indicatormargin=0)
    style.layout('Nav.TRadiobutton', [('Radiobutton.padding', {'sticky': 'nswe', 'children': [('Radiobutton.label', {'sticky': 'nswe'})]})])
    style.map('Nav.TRadiobutton', background=[('selected', '#dfeae2'), ('active', '#e9eeea')], foreground=[('selected', GREEN)])
    root.configure(bg=BG); root.geometry('1280x800'); root.minsize(960, 640)
    root.columnconfigure(0, weight=1); root.rowconfigure(1, weight=1)

    top = app.header = ttk.Frame(root, padding=(18, 10)); top.grid(row=0, column=0, sticky='ew')
    top.columnconfigure(0,weight=1)
    nav=app.header_nav=ttk.Frame(top);nav.grid(row=0,column=0,sticky='w')
    actions=app.header_actions=ttk.Frame(top);actions.grid(row=0,column=1,sticky='e')
    ttk.Label(nav, text='书画工作台', style='Title.TLabel').pack(side='left')
    ttk.Label(nav, text='v1.4.4', style='Muted.TLabel').pack(side='left', padx=(8, 22))
    for label, value in [('创作排版', 'create'), ('机器书写', 'machine')]:
        ttk.Radiobutton(nav, text=label, variable=app.workspace, value=value, style='Nav.TRadiobutton').pack(side='left', padx=2)
    settings_menu = tk.Menu(root, tearoff=False)
    for label, tab in [('模型与服务…', 'model'), ('纸面与速度…', 'layout'), ('字体提按…', 'brush'), ('自动补墨…', 'ink'), ('设备轴向…', 'z')]:
        settings_menu.add_command(label=label, command=lambda tab=tab: app.guard(lambda: app.open_settings(tab)))
    button = ttk.Menubutton(actions, text='设置', menu=settings_menu, width=5); button.pack(side='right')
    tools = tk.Menu(root, tearoff=False)
    for label, fn in [('导入旧版设置…', app.import_legacy_settings), ('导入构图 JSON…', app.import_scene)]:
        tools.add_command(label=label, command=lambda fn=fn: app.guard(lambda: app.idle_action(fn)))
        app.mutation_menu_entries.append((tools, tools.index('end')))
    tools.add_separator()
    tools.add_command(label='串口日志', command=app.show_log)
    tools.add_command(label='卡住 / 失步：作废位置', command=lambda: app.guard(app.control.stalled))
    tools.add_command(label='使用说明', command=app.show_help)
    ttk.Menubutton(actions, text='高级工具', menu=tools, width=8).pack(side='right', padx=4)
    files = app.file_menu = tk.Menu(root, tearoff=False)
    for label, fn in [('导出作品与预览…', app.export_artwork), ('导出机器 G-code…', app.export_gcode)]:
        files.add_command(label=label, command=lambda fn=fn: app.guard(lambda: app.idle_action(fn)))
        app.mutation_menu_entries.append((files, files.index('end')))
    ttk.Menubutton(actions, text='导出', menu=files, width=5).pack(side='right', padx=4)
    ttk.Label(actions, textvariable=app.connection_badge, style='Muted.TLabel').pack(side='right', padx=12)

    body = app.studio_body = ttk.Frame(root, padding=(18, 0, 18, 8))
    body.grid(row=1, column=0, sticky='nsew'); body.columnconfigure(1, weight=1); body.rowconfigure(0, weight=1)
    app.creation_outer=ttk.Frame(body)
    app.route_host=ttk.Frame(app.creation_outer)
    app.route_host.pack(side='bottom',fill='x')
    creator_scroll, app.creation_panel, app.left_scroll = scroll_panel(app.creation_outer, app.sidebar_width)
    creator_scroll.pack(fill='both',expand=True)
    app.creation_outer.grid(row=0, column=0, sticky='nsew', padx=(0, 14))
    app.machine_outer, machine, app.right_scroll = scroll_panel(body, app.sidebar_width)
    app.machine_panel = machine

    preview = ttk.Frame(body); preview.grid(row=0, column=1, sticky='nsew')
    heading = ttk.Frame(preview, padding=(0, 6)); heading.pack(fill='x', pady=(0, 6))
    ttk.Label(heading, textvariable=app.preview_title, style='Section.TLabel').pack(side='left')
    app.current_button = ttk.Button(heading, text='当前', width=4, command=lambda: app.switch_preview('current'))
    app.current_button.pack(side='left', padx=(20, 4))
    app.candidate_button = ttk.Button(heading, text='候选', width=4, command=lambda: app.guard(app.show_candidate))
    app.candidate_button.pack(side='left')
    ttk.Button(heading, text='属性', width=4, command=lambda: app.open_properties()).pack(side='right')
    app.candidate_actions = ttk.Frame(preview)
    app.adopt_button = ttk.Button(app.candidate_actions, text='采用候选', style='Primary.TButton', command=lambda: app.guard(app.adopt_candidate))
    app.adopt_button.pack(side='left')
    ttk.Button(app.candidate_actions, text='检查详情…', command=lambda: app.guard(app.show_candidate_details)).pack(side='left', padx=4)
    app.discard_button = ttk.Button(app.candidate_actions, text='丢弃', command=lambda: app.guard(app.discard_candidate))
    app.discard_button.pack(side='left')
    app.reconvert_button = ttk.Button(app.candidate_actions, text='重新转换…', command=lambda: app.guard(app.reconvert_candidate))
    ttk.Label(app.candidate_actions, textvariable=app.candidate_quality, style='Muted.TLabel').pack(side='left', padx=8)
    app.edit_toolbar = ttk.Frame(preview)
    app.layout_text_button = ttk.Button(app.edit_toolbar, text='文字', width=5, command=lambda: app.select_layout_group('text'))
    app.layout_text_button.pack(side='left')
    app.layout_painting_button = ttk.Button(app.edit_toolbar, text='配画', width=5, command=lambda: app.select_layout_group('painting'))
    app.layout_painting_button.pack(side='left', padx=4)
    app.layout_reset_button = ttk.Button(app.edit_toolbar, text='重置布局', width=8, command=lambda: app.guard(app.reset_manual_layout))
    app.layout_reset_button.pack(side='right')
    app.canvas = tk.Canvas(preview, bg='#e8ede8', highlightthickness=0, width=400, height=480)
    app.canvas.pack(fill='both', expand=True)
    app.canvas.bind('<Configure>', lambda event: app.preview())
    app.preview_info = tk.StringVar(root)
    # Keep the caption to one/two lines so the paper receives the available height.
    app.preview_label=ttk.Label(preview, textvariable=app.preview_info, style='Muted.TLabel', wraplength=650)
    app.preview_label.pack(side='bottom',fill='x',before=app.canvas,pady=(7,0))
    preview.bind('<Configure>',lambda event:app.preview_label.configure(wraplength=max(180,event.width-8)))

    outer, props, _ = scroll_panel(body, app.property_width)
    app.properties_outer = outer
    header = ttk.Frame(props); header.pack(fill='x', pady=(6, 4))
    ttk.Label(header, textvariable=app.properties_title, style='Section.TLabel').pack(side='left')
    ttk.Button(header, text='关闭', command=app.close_properties).pack(side='right')
    ttk.Label(props, text='拖动框内移动 · 右下角等比缩放', style='Muted.TLabel', wraplength=240).pack(fill='x', pady=5)
    app.text_properties = ttk.Frame(props)
    app.text_flow_controls = TextFlowControls(app.text_properties, lambda: app.guard(app.apply_text_flow), lambda: app.guard(app.center_text_on_paper))
    app.text_flow_controls.pack(fill='x')
    ttk.Separator(app.text_properties).pack(fill='x', pady=12)
    app.glyph_controls = GlyphEditControls(app.text_properties, app.change_glyph_mode, app.select_individual_glyph,
                                         lambda: app.guard(app.reset_selected_glyph), lambda: app.guard(lambda: app.reset_selected_glyph(all_glyphs=True)))
    app.glyph_controls.pack(fill='x')
    app.painting_properties = ttk.Frame(props)
    ttk.Label(app.painting_properties, text='在画布上移动或缩放配画。\n需要重新构图时，在左侧填写修改要求。', wraplength=238, style='Muted.TLabel').pack(fill='x', pady=6)
    ttk.Button(app.painting_properties, text='重置布局', command=lambda: app.guard(app.reset_manual_layout)).pack(fill='x', pady=8)

    connection = section(machine, '01  连接设备')
    row = ttk.Frame(connection); row.pack(fill='x')
    app.port_box = ttk.Combobox(row, textvariable=app.port, width=12); app.port_box.pack(side='left', fill='x', expand=True)
    app.button(row, '刷新', app.refresh_ports, side='right', padx=(5, 0))
    row = ttk.Frame(connection); row.pack(fill='x', pady=6)
    app.connect_button = app.button(row, '连接并初始化', app.connect_machine, side='left', fill='x', expand=True)
    app.disconnect_button = ttk.Button(row, text='断开', command=lambda: app.guard(app.control.disconnect)); app.disconnect_button.pack(side='right', padx=(5, 0))
    ttk.Label(connection, textvariable=app.z_status, style='Muted.TLabel', wraplength=240).pack(fill='x')
    ttk.Label(connection, textvariable=app.position, style='Muted.TLabel', wraplength=app.sidebar_width-30).pack(fill='x',pady=4)
    locate = section(machine, '02  固定布局')
    row = ttk.Frame(locate); row.pack(fill='x')
    app.origin_button = app.button(row, '调整左上角位置', app.begin_positioning, side='left', fill='x', expand=True)
    ttk.Label(locate, textvariable=app.setup_summary, style='Muted.TLabel', wraplength=238).pack(fill='x', pady=5)
    move = app.jog_panel = ttk.Frame(locate)
    row = ttk.Frame(move); row.pack(fill='x')
    ttk.Label(row, text='XY 步长 mm').pack(side='left')
    ttk.Combobox(row, textvariable=app.xy_step, values=('1', '5', '10', '50'), width=6).pack(side='right')
    grid = ttk.Frame(move); grid.pack(pady=3)
    def jog_button(parent, text, axis, direction, width=5):
        button = ttk.Button(parent, text=text, width=width, command=lambda: app.guard(lambda: app.jog(axis, direction, False)) if app.mode.get() == 'step' else None)
        button.bind('<ButtonPress-1>', lambda event: app.guard(lambda: app.jog(axis, direction, True)) if app.mode.get() == 'hold' else None)
        button.bind('<Leave>', lambda event: app.control.release_hold())
        app.jog_buttons.append(button)
        return button
    for text, axis, direction, r, c in [('↑', 'Y', -1, 0, 1), ('←', 'X', -1, 1, 0), ('→', 'X', 1, 1, 2), ('↓', 'Y', 1, 2, 1)]:
        jog_button(grid, text, axis, direction).grid(row=r, column=c, padx=2, pady=2)
    row=ttk.Frame(move);row.pack(fill='x',pady=(6,3))
    ttk.Label(row,text='Z 步长 mm').pack(side='left')
    app.z_step_box=ttk.Combobox(row,textvariable=app.z_step,values=('0.1','0.2','0.5','1'),width=6)
    app.z_step_box.pack(side='right')
    row=ttk.Frame(move);row.pack(fill='x',pady=3)
    app.z_up_button=jog_button(row,'Z 轴上移','Z',1,width=11)
    app.z_up_button.pack(side='left',fill='x',expand=True,padx=(0,3))
    app.z_down_button=jog_button(row,'Z 轴下移','Z',-1,width=11)
    app.z_down_button.pack(side='left',fill='x',expand=True,padx=(3,0))
    row = ttk.Frame(move); row.pack(fill='x')
    ttk.Radiobutton(row, text='单步', variable=app.mode, value='step').pack(side='left')
    ttk.Radiobutton(row, text='按住移动', variable=app.mode, value='hold').pack(side='left', padx=5)
    app.fixed_origin_button=app.button(move,'采用当前位置为机器左上角',app.finish_positioning,fill='x',pady=5)
    app.button(move,'应用点动参数',app.apply_jog,fill='x',pady=3)
    heights = section(machine, '03  笔高与试写')
    for label, variable in [('抬笔 mm', app.up), ('写字落笔 mm', app.down), ('画画落笔 mm', app.paint)]:
        app.entry(heights, label, variable)
    app.apply_heights_button = app.button(heights, '应用笔高', app.apply_heights, fill='x', pady=5)
    row = ttk.Frame(heights); row.pack(fill='x')
    app.up_button = app.button(row, '抬笔', lambda: app.run('up'), side='left', fill='x', expand=True)
    app.down_button = app.button(row, '落笔（写字）', lambda: app.run('down'), side='left', fill='x', expand=True, padx=(5, 0))
    row = ttk.Frame(heights); row.pack(fill='x', pady=5)
    app.button(row, '浅 0.05', lambda: app.trim(-.05), side='left', fill='x', expand=True)
    app.button(row, '深 0.05', lambda: app.trim(.05), side='left', fill='x', expand=True, padx=(5, 0))
    trials = tk.Menu(root, tearoff=False)
    for label, kind, action in [('移到首笔', '完整书画', 'locate'), ('空走外框', '完整书画', 'bounds'), ('离纸预演', '完整书画', 'dry'), ('仅画图 · 预演', '仅画图', 'dry'), ('仅画图 · 试画', '仅画图', 'write'), ('短线与方框', '短线与方框', 'write'), ('首字试写', '首字试写', 'write')]:
        trials.add_command(label=label, command=lambda k=kind, a=action: app.guard(lambda: app.trial(k, a)))
    app.trial_button = ttk.Menubutton(heights, text='试写与预演 ▾', menu=trials); app.trial_button.pack(fill='x', pady=5)
    # Compatibility variable binding; selecting trials is now via the menu.
    app.kind_box = ttk.Combobox(heights, textvariable=app.kind, values=('短线与方框', '首字试写', '完整书画', '仅画图'), state='readonly')
    optional = section(machine, '按需功能')
    ttk.Label(optional, textvariable=app.optional_summary, wraplength=240, style='Muted.TLabel').pack(fill='x', pady=4)
    row = ttk.Frame(optional); row.pack(fill='x')
    app.button(row, '字体提按…', lambda: app.open_settings('brush'), side='left')
    app.button(row, '自动补墨…', lambda: app.open_settings('ink'), side='right')
    app.ink_status_label = ttk.Label(optional, textvariable=app.ink_status, wraplength=238, style='Muted.TLabel')
    app.ink_dry_button = app.button(optional, '补墨路线预演', lambda: app.run('ink_dry'))
    app.ink_button = app.button(optional, '补墨一次', lambda: app.run('ink'))

    footer = ttk.Frame(root, padding=(18, 8, 18, 12)); footer.grid(row=2, column=0, sticky='ew')
    actions = ttk.Frame(footer); actions.pack(fill='x')
    app.stop_button = ttk.Button(actions, text='停止 / Esc', style='Stop.TButton', command=app.stop)
    app.stop_button.pack(side='right')
    app.start_button = app.button(actions, '开始书写', app.start_full_work); app.start_button.configure(style='Primary.TButton')
    app.pause_button = ttk.Button(actions, text='暂停', command=lambda: app.guard(app.control.link.pause_program))
    app.resume_button = ttk.Button(actions, text='继续书写', command=lambda: app.guard(app.control.link.resume_program))
    ttk.Progressbar(actions, variable=app.progress, maximum=100, length=140).pack(side='left', padx=(0, 10))
    ttk.Label(actions, textvariable=app.stage, style='Muted.TLabel', width=22).pack(side='left')
    app.dirty_note = tk.StringVar(root)
    row = ttk.Frame(footer); row.pack(fill='x', pady=(6, 0))
    app.status_label = ttk.Label(row, textvariable=app.status, wraplength=900, style='Muted.TLabel')
    app.status_label.pack(side='left', fill='x', expand=True)
    ttk.Label(row, textvariable=app.dirty_note, foreground='#9d552a',wraplength=420,justify='right').pack(side='right', padx=8)


def build_creation(app):
    from .poetry_providers import ProviderStore
    from .poetry_media import WorkflowStore
    from .poetry_workflow_ui import MODES
    root = app.root; panel = app.creation_panel
    creative = section(panel, '创作内容')
    ttk.Label(creative, text='诗句正文', style='Muted.TLabel').pack(anchor='w')
    app.poem_input = tk.Text(creative, height=3, width=22, font=('Microsoft YaHei UI', 13), relief='flat', highlightthickness=1, highlightbackground='#d4ddd5', padx=9, pady=8, wrap='word',undo=True)
    app.poem_input.pack(fill='x', pady=(4, 8)); app.poem_input.insert('1.0', app.work.get('input', app.work.get('title', '春江水暖鸭先知')))
    app.poem_input.edit_modified(False)
    ttk.Label(creative,text='正文与文字排版修改后自动更新画面',style='Muted.TLabel',wraplength=230).pack(fill='x')
    app.font_panel = ttk.Frame(creative); app.font_panel.pack(fill='x', pady=(0, 4))
    ttk.Label(app.font_panel, text='字体', style='Muted.TLabel').pack(anchor='w')
    routes = section(app.route_host, '配画方案')
    app.workflow_store = WorkflowStore(app.control.data_dir/'创作流程设置.json')
    app.detail_mm = tk.StringVar(root, value=str(app.workflow_store.value['detail_mm']))
    app.generation_mode = tk.StringVar(root, value=next(k for k, v in MODES.items() if v == app.workflow_store.value.get('mode', 'text')))
    app.mode_buttons = []
    for label in MODES:
        button = ttk.Radiobutton(routes, text=label, variable=app.generation_mode, value=label, command=lambda: app.guard(app.save_workflow_settings))
        button.pack(fill='x', pady=2); app.mode_buttons.append(button)
    app.mode_box = ttk.Combobox(routes, textvariable=app.generation_mode, values=list(MODES), state='readonly')
    app.moxing_complexity = tk.StringVar(root, value=app.workflow_store.value['moxing_complexity'])
    app.moxing_options = ttk.Frame(routes)
    ttk.Label(app.moxing_options, text='细节', style='Muted.TLabel').pack(side='left')
    app.moxing_complexity_box = ttk.Combobox(app.moxing_options, textvariable=app.moxing_complexity, values=('简练', '标准', '细致'), state='readonly', width=11)
    app.moxing_complexity_box.pack(side='right')
    app.moxing_complexity_box.bind('<<ComboboxSelected>>', lambda event: app.guard(app.save_workflow_settings))
    app.ai_button = ttk.Button(routes, text='生成配画', style='Primary.TButton', command=lambda: app.generation_guard('new'))
    app.ai_button.pack(fill='x', pady=(8, 0))
    app.ai_status = tk.StringVar(root, value='生成后查看候选，再决定是否采用。')
    app.ai_status_display = tk.StringVar(root,value=app.ai_status.get())
    def brief_status(*args):
        message=app.ai_status.get()
        app.ai_status_display.set(message if len(message)<=36 else message[:33]+'…')
    app.ai_status.trace_add('write',brief_status)
    app.ai_status_label = ttk.Label(routes, textvariable=app.ai_status_display, style='Muted.TLabel', wraplength=app.sidebar_width-36)
    app.ai_status_label.pack(fill='x', pady=6)
    app.cancel_button = ttk.Button(routes, text='取消生成', command=app.cancel_generation)
    app.import_image_button = ttk.Button(panel, text='导入图片 / SVG / GAP…', command=lambda: app.guard(app.import_image))
    app.trajectory_button = ttk.Button(panel, text='素材与轨迹组合…', command=lambda: app.guard(app.open_trajectory_workspace))
    app.trajectory_button.pack(fill='x', pady=(0, 8))
    app.revision_toggle=ttk.Button(panel,text='修改配画 ▸',command=app.toggle_revision)
    app.revision_toggle.pack(fill='x',pady=(4,6))
    revision = app.revision_panel = ttk.Frame(panel,padding=4)
    app.revision_input = tk.Text(revision, height=3, width=22, font=('Microsoft YaHei UI', 10), wrap='word', relief='flat', highlightthickness=1, highlightbackground='#d4ddd5', padx=8, pady=6)
    app.revision_input.pack(fill='x')
    app.modify_button = ttk.Button(revision, text='修改当前显示版本', command=lambda: app.generation_guard('revise')); app.modify_button.pack(fill='x', pady=6)
    app.undo_button = ttk.Button(revision, text='撤回上一版', command=lambda: app.guard(app.undo_revision)); app.undo_button.pack(fill='x')
    # Provider fields stay bound while the settings dialog is closed.
    app.provider_choice = tk.StringVar(root)
    app.provider_box = ttk.Combobox(panel, textvariable=app.provider_choice, state='readonly')
    app.api_url = tk.StringVar(root); app.api_model = tk.StringVar(root); app.api_key = tk.StringVar(root)
    app.json_mode = tk.BooleanVar(root); app.max_output = tk.StringVar(root)
    app.model_list_status = tk.StringVar(root, value='首次配置请刷新模型列表')
    app.config_status = tk.StringVar(root)
    app.role_vars = {}
    for role in ('image', 'vision'):
        settings = app.workflow_store.settings(role)
        fields = ('base_url', 'model', 'api_key', 'size', 'quality') if role == 'image' else ('base_url', 'model', 'api_key')
        app.role_vars[role] = {key: tk.StringVar(root, value=getattr(settings, key)) for key in fields}
    app.image_edits = tk.BooleanVar(root, value=app.workflow_store.settings('image').edits)
    app.candidate = None; app.candidate_window = None
    app.provider_store = ProviderStore(app.control.data_dir/'模型商配置.json', app.control.data_dir/'AI设置.json')
    app.load_provider(app.provider_store.selected)
    for variable in (app.api_url, app.api_model, app.api_key, app.json_mode, app.max_output):
        variable.trace_add('write', app.schedule_profile_save)
    app.update_moxing_options()
