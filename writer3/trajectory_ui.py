"""Desktop workspace for local trajectories and the shared imagery library."""
from __future__ import annotations

import copy
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from .line_editor import LineEditor
from .line_editor_ui import LineEditingUI
from .material_client import MaterialClient
from .trajectory import SOURCE_PATTERNS, MAX_SOURCE_BYTES, dumps, empty_scene, load_source, save


class TrajectoryWorkspace(LineEditingUI):
    def __init__(self, app, scene=None):
        self.app = app
        self.window = tk.Toplevel(app.root)
        self.window.title('诗词意象素材与轨迹组合')
        self.window.geometry(f'{min(1280,self.window.winfo_screenwidth()-40)}x{min(800,self.window.winfo_screenheight()-80)}')
        self.window.minsize(960, 620)
        self.window.transient(app.root)
        self.closed = False
        self.ready = True
        self.working = False
        self.events = queue.Queue()
        self.poll_timer = None
        self.result = {'scene': copy.deepcopy(scene or empty_scene())}
        self.view = tk.StringVar(self.window, value='单线轨迹')
        self.status = tk.StringVar(self.window, value='导入多个文件，或检索素材后加入组合。')
        self.on_ready = lambda ready: None
        self.actions = []
        self.library_items = {}

        files = ttk.Frame(self.window, padding=(12, 8)); files.pack(fill='x')
        for text, action in (('导入多个文件…', self.import_files), ('保存轨迹 JSON…', self.save_json),
                             ('导出 SVG…', self.save_svg), ('生成纸面候选', self.stage)):
            self.action_button(files, text, action).pack(side='left', padx=(0, 6))
        self.selected_only = tk.BooleanVar(self.window)
        ttk.Checkbutton(files, text='仅保存 / 上传选中线条', variable=self.selected_only).pack(side='left')
        self.keep_text = tk.BooleanVar(self.window, value=bool(app.editor_text().strip()))
        ttk.Checkbutton(files, text='候选保留正文', variable=self.keep_text).pack(side='right')

        self.status_label = ttk.Label(self.window, textvariable=self.status, padding=12, wraplength=1150, foreground='#315f4c')
        self.status_label.pack(side='bottom', fill='x')

        body = ttk.Panedwindow(self.window, orient='horizontal'); body.pack(fill='both', expand=True, padx=12)
        from .layout import scroll_panel
        library_outer, library, _ = scroll_panel(body, 280); body.add(library_outer, weight=0)
        editor = ttk.Frame(body); body.add(editor, weight=1)
        self.build_library(library)
        bar = ttk.Frame(editor); bar.pack(fill='x', pady=(0, 6))
        drawing = ttk.Frame(editor)
        self.canvas = tk.Canvas(drawing, bg='#f7f9f5', highlightthickness=1, highlightbackground='#cfdbd0')
        self.build_line_editor(bar)
        operations = ttk.Frame(editor); operations.pack(fill='x', pady=(0, 6))
        for index, (text, operation) in enumerate((('缩小', lambda: self.line_model.transform(.8)),
                                ('放大', lambda: self.line_model.transform(1.25)),
                                ('左转15°', lambda: self.line_model.transform(degrees=-15)),
                                ('右转15°', lambda: self.line_model.transform(degrees=15)),
                                ('反向', lambda: self.line_model.reverse()),
                                ('前移', lambda: self.line_model.reorder(-1)),
                                ('后移', lambda: self.line_model.reorder(1)),
                                ('按笔序拼接', lambda: self.line_model.join()))):
            self.action_button(operations, text, lambda operation=operation: self._line_commit(operation), width=7).grid(row=index//4, column=index%4, sticky='ew', padx=2, pady=2)
        operations.columnconfigure((0, 1, 2, 3), weight=1)
        ttk.Label(editor, text='拖动移动 · 长按拖框多选 · 节点模式拖动端点。拼接会在间隙加入实际落笔连接线；可先调整笔序与方向。', wraplength=780).pack(fill='x', pady=(0, 6))
        drawing.pack(fill='both', expand=True)
        self.path_list = tk.Listbox(drawing, width=20, exportselection=False, selectmode='extended')
        self.path_list.pack(side='right', fill='y', padx=(8, 0))
        self.path_list.bind('<<ListboxSelect>>', self.select_paths)
        self.canvas.pack(side='left', fill='both', expand=True)
        self.canvas.bind('<Configure>', lambda event: self.draw())
        self.line_model = LineEditor(self.result['scene'])
        self.window.protocol('WM_DELETE_WINDOW', self.close)
        self.poll_timer = self.window.after(40, self.poll)
        self.draw()

    def action_button(self, parent, text, action, **kwargs):
        button = ttk.Button(parent, text=text, command=lambda: self.guard(action), **kwargs)
        self.actions.append(button)
        return button

    def guard(self, action):
        try:
            if self.working:
                raise ValueError('正在处理，请稍候')
            return action()
        except (ValueError, OSError, tk.TclError) as exc:
            self.status.set(str(exc)); self.status_label.configure(foreground='#ab412c')

    def build_library(self, parent):
        ttk.Label(parent, text='诗词意象素材库', font=('Microsoft YaHei UI', 12, 'bold')).pack(anchor='w', pady=(0, 8))
        self.url = tk.StringVar(self.window, value=os.environ.get('CP_BOT_LIBRARY_URL', 'http://127.0.0.1:8765'))
        self.token = tk.StringVar(self.window, value=os.environ.get('CP_BOT_LIBRARY_TOKEN', ''))
        self.query = tk.StringVar(self.window)
        self.category_filter = tk.StringVar(self.window)
        self.fields = {key: tk.StringVar(self.window, value='未分类' if key == 'category' else '')
                       for key in ('name', 'category', 'tags', 'description')}
        for label, variable, secret in (('服务器地址', self.url, False), ('访问令牌（可留空，仅本次窗口）', self.token, True),
                                        ('主题关键词', self.query, False)):
            ttk.Label(parent, text=label).pack(anchor='w')
            ttk.Entry(parent, textvariable=variable, show='●' if secret else '', width=30).pack(fill='x', pady=(2, 5))
        ttk.Label(parent, text='分类（留空为全部）').pack(anchor='w')
        self.category_box = ttk.Combobox(parent, textvariable=self.category_filter, width=28)
        self.category_box.pack(fill='x', pady=(2, 5))
        self.action_button(parent, '检索素材', self.search_library).pack(fill='x', pady=4)
        self.material_list = tk.Listbox(parent, height=7, exportselection=False, width=30)
        self.material_list.pack(fill='both', expand=True, pady=4)
        self.material_list.bind('<<ListboxSelect>>', lambda event: self.guard(self.preview_material))
        self.action_button(parent, '将所选素材加入组合', self.add_material).pack(fill='x', pady=4)
        ttk.Separator(parent).pack(fill='x', pady=8)
        for key, label in (('name', '素材名称'), ('category', '分类'), ('tags', '标签（逗号分隔）'), ('description', '说明 / 适用诗句')):
            ttk.Label(parent, text=label).pack(anchor='w')
            ttk.Entry(parent, textvariable=self.fields[key]).pack(fill='x', pady=(2, 5))
        self.action_button(parent, '上传组合轨迹为新素材', self.upload_material).pack(fill='x', pady=4)

    def client(self):
        return MaterialClient(self.url.get().strip(), self.token.get().strip())

    def run_background(self, operation, apply, message):
        if self.working:
            raise ValueError('正在处理，请稍候')
        self.cancel_line_drag(); self.working = True; self.ready = False
        self.status.set(message); self.status_label.configure(foreground='#315f4c')
        self.sync_line_buttons()
        for button in self.actions:
            button.state(['disabled'])
        def worker():
            try:
                self.events.put((True, operation(), apply))
            except Exception as exc:
                self.events.put((False, str(exc) if isinstance(exc, (ValueError, OSError)) else '处理失败，请检查素材或服务状态', apply))
        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        self.poll_timer = None
        if self.closed:
            return
        try:
            ok, value, apply = self.events.get_nowait()
        except queue.Empty:
            pass
        else:
            self.working = False; self.ready = True
            for button in self.actions:
                button.state(['!disabled'])
            if ok:
                self.guard(lambda: apply(value))
            else:
                self.status.set(value); self.status_label.configure(foreground='#ab412c')
            self.draw()
        self.poll_timer = self.window.after(40, self.poll)

    def import_files(self, paths=None):
        if paths is None:
            paths = filedialog.askopenfilenames(parent=self.window, title='导入多个图片或轨迹文件',
                                                filetypes=[('图片及轨迹', SOURCE_PATTERNS)])
        if not paths:
            return
        paths = tuple(Path(path) for path in paths)
        def read_all():
            scenes = []
            for path in paths:
                if path.stat().st_size > MAX_SOURCE_BYTES:
                    raise ValueError(path.name + ' 超过20MB')
                scenes.append(load_source(path.read_bytes(), path.name))
            return scenes
        self.run_background(read_all, lambda scenes: self._line_commit(lambda: self.line_model.append(scenes)),
                            '正在读取与转换轨迹…')

    def export_scene(self):
        return self.line_model.selected_scene() if self.selected_only.get() else copy.deepcopy(self.line_model.scene)

    def save_file(self, suffix, path=None):
        scene = self.export_scene()
        # Validate before showing the picker, including an empty editor.
        dumps(scene)
        if path is None:
            path = filedialog.asksaveasfilename(parent=self.window, title='保存可复用轨迹',
                    defaultextension=suffix, initialfile='意象组合' + suffix,
                    filetypes=[('SVG' if suffix == '.svg' else '轨迹 JSON', '*' + suffix)])
        if path:
            save(scene, path); self.status.set('已保存：' + str(path))

    def save_json(self, path=None):
        self.save_file('.trajectory.json', path)

    def save_svg(self, path=None):
        self.save_file('.svg', path)

    def select_paths(self, event=None):
        if self.working or self.line_model is None:
            return
        selected = set(self.path_list.curselection())
        if selected != self.line_model.selection:
            self.line_model.selection = selected; self._line_status(); self.draw()

    def draw(self):
        if self.closed or self.line_model is None:
            return
        width, height = max(100, self.canvas.winfo_width()), max(100, self.canvas.winfo_height())
        scale = min((width-20)/1000, (height-20)/600)
        x, y = (width-1000*scale)/2, (height-600*scale)/2
        self.canvas.delete('all')
        self.canvas.create_rectangle(x, y, x+1000*scale, y+600*scale, fill='white', outline='#cad7cb')
        self.draw_lines(self.canvas, scale, x, y)
        labels = [f'{i+1}. {path["label"]}' for i, path in enumerate(self.line_model.scene['paths'])]
        if tuple(self.path_list.get(0, 'end')) != tuple(labels):
            self.path_list.delete(0, 'end')
            for label in labels:
                self.path_list.insert('end', label)
        if set(self.path_list.curselection()) != self.line_model.selection:
            self.path_list.selection_clear(0, 'end')
            for index in sorted(self.line_model.selection):
                self.path_list.selection_set(index)
        self.sync_line_buttons()

    def search_library(self):
        client = self.client(); query, category = self.query.get(), self.category_filter.get()
        def apply(value):
            self.library_items = {i: item for i, item in enumerate(value['items'])}
            self.material_list.delete(0, 'end')
            for item in value['items']:
                self.material_list.insert('end', f'{item["name"]} · {item["category"]}')
            self.category_box.configure(values=value['categories'])
            self.status.set(f'找到 {value["total"]} 项素材；显示前200项，选择后可加入组合。')
        self.run_background(lambda: client.search(query, category), apply, '正在检索素材…')

    def preview_material(self):
        selected = self.material_list.curselection()
        if not selected:
            return
        item = self.library_items[selected[0]]
        for key, variable in self.fields.items():
            variable.set('，'.join(item[key]) if key == 'tags' else item[key])
        self.status.set(f'「{item["name"]}」共 {item["path_count"]} 条轨迹；点击加入组合后可预览与编辑。')

    def add_material(self):
        selected = self.material_list.curselection()
        if not selected:
            raise ValueError('请先在检索结果中选择素材')
        item = self.library_items[selected[0]]; client = self.client()
        from .trajectory import loads
        self.run_background(lambda: client.get(item['id']),
            lambda value: self._line_commit(lambda: self.line_model.append([loads(json_bytes(value['trajectory']))])),
            '正在调用素材轨迹…')

    def upload_material(self):
        client = self.client(); data = dumps(self.export_scene())
        fields = {key: value.get().strip() for key, value in self.fields.items()}
        fields['tags'] = [tag.strip() for tag in fields['tags'].replace('，', ',').split(',') if tag.strip()]
        self.run_background(lambda: client.upload(fields, '组合.trajectory.json', data),
            lambda value: self.status.set('已上传新素材：' + value['name']), '正在上传轨迹素材…')

    def stage(self):
        self.app.stage_trajectory(self.line_model.scene, self.keep_text.get())
        self.status.set('组合已生成纸面候选；在主工作台查看并采用。')

    def close(self):
        if self.closed:
            return
        self.closed = True; self.cancel_line_drag()
        if self.poll_timer is not None:
            self.window.after_cancel(self.poll_timer)
        self.token.set(''); self.window.destroy()


def json_bytes(value):
    import json
    return json.dumps(value, ensure_ascii=False).encode('utf-8')


class TrajectoryUI:
    def open_trajectory_workspace(self):
        if self.generating or self.control.busy or self.control.closing:
            raise ValueError('请先结束当前操作再编辑轨迹')
        existing = getattr(self, 'trajectory_workspace', None)
        if existing is not None and not existing.closed:
            existing.window.lift(); return existing
        value = self.displayed_work().get('scene', {})
        scene = copy.deepcopy(value) if value.get('schema') == empty_scene()['schema'] else None
        if scene is not None:
            scene['poem'] = ''
        self.trajectory_workspace = TrajectoryWorkspace(self, scene)
        return self.trajectory_workspace

    def stage_trajectory(self, scene, keep_text=False):
        if self.generating or self.control.busy or self.control.closing:
            raise ValueError('请先结束当前操作再生成候选')
        if 'settings' in self.dirty_groups:
            raise ValueError('请先应用纸面和排版参数')
        from .poetry import poem_text, compose
        from .poetry_quality import inspect_scene
        from .poetry_machine import check_machine_quality
        from .trajectory import portable_scene, svg_bytes
        from .image_import import scene_box
        from calibration_v2.artwork import bbox
        value = portable_scene(scene)
        raw = self.editor_text() if keep_text else ''
        if raw.strip():
            self.prepare_font(raw)
        value['poem'] = poem_text(raw) if raw.strip() else ''
        work = compose(raw, value, self.control.setup, self.graphics)
        source = scene_box(value)
        target = bbox([p for s in work['strokes'] if s['phase'] == 'painting' for p in s['points']])
        scale = max((target[2]-target[0])/max(1e-9, source[2]-source[0]),
                    (target[3]-target[1])/max(1e-9, source[3]-source[1]))
        quality = check_machine_quality(inspect_scene(value), value, {'paper_scale': scale}, 1.2)
        report = {'mode': 'trajectory_composition', 'generation_mode': 'trajectory_composition',
                  'quality': quality, 'glyph_source': str(self.graphics), 'generation_seconds': 0,
                  'network_used': False, 'hardware_executed': False,
                  '_assets_bytes': {'original_svg': svg_bytes(value)}}
        self.stage_candidate(raw, value, report)
