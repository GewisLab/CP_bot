"""v1.4 presentation: two workspaces and one editor for works and candidates.

Hardware actions stay in Controller. A candidate is never assigned to app.work
until the operator adopts it; the running program always keeps its own snapshot.
"""
from __future__ import annotations

import copy
import json
import tkinter as tk
from pathlib import Path
from tkinter import ttk, filedialog

from .poetry import SCHEMA, compose, save_bundle, layout_signature
from .manual_layout_ui import CanvasLayoutEditor
from .text_flow_ui import TextFlowControls
from .glyph_adjustment_ui import GlyphEditControls
from .text_flow import arrange, center_on_paper, reset_positions
from .frame_alignment import set_alignment
from .glyph_adjustment import reset as reset_glyph


class StudioUI:
    def build(self):
        from .layout_studio import build_shell, build_creation
        build_shell(self)
        build_creation(self)
        self.build_font_controls()

    def begin_positioning(self):
        self.jog_panel.pack(fill='x', pady=5)
        self.status.set('将机器移到整套布局的左上角，再点击“采用当前位置为机器左上角”；纸面向右偏移 110 mm。')

    def finish_positioning(self):
        self.control.record('machine_top_left')

    def toggle_revision(self):
        if self.revision_panel.winfo_manager():
            self.revision_panel.pack_forget(); self.revision_toggle.configure(text='修改配画 ▸')
        else:
            self.revision_panel.pack(fill='x'); self.revision_toggle.configure(text='收起修改 ▾')
            self.revision_input.focus_set()

    def refresh_optional_settings(self):
        for name, enabled in (('brush_settings_body', self.brush_enabled.get()), ('ink_settings_body', self.ink_enabled.get())):
            body = getattr(self, name, None)
            if body is not None and body.winfo_exists():
                body.pack_forget()
                if enabled:
                    body.pack(fill='x', pady=6)

    def toggle_brush_settings(self):
        if self.control.busy:
            self.brush_enabled.set(bool(self.features.get('brush_enabled', False)))
            raise ValueError('请等待设备动作完成后切换提按')
        self.save_features()
        self.refresh_optional_settings()
        self.sync_studio_controls()

    def toggle_ink_settings(self):
        if self.control.busy:
            self.sync_fields(('ink',))
            raise ValueError('请等待设备动作完成后切换自动补墨')
        if not self.ink_enabled.get():
            setup = copy.deepcopy(self.control.setup)
            setup.ink.enabled = False
            setup.confirmed.discard('ink')
            setup.save(self.control.setup_file); self.control.setup = setup
            self.sync_fields(('ink',))
            self.status.set('自动补墨已关闭并保存，使用人工补墨。')
        else:
            self.status.set('请配置并应用墨盒参数，再预演补墨路线。')
        self.refresh_optional_settings()
        self.sync_studio_controls()

    def initialize_layout_editor(self):
        self.layout_editor = CanvasLayoutEditor(
            self.canvas, self.displayed_work, lambda: self.control.setup,
            self.layout_editable, self.commit_manual_layout, self.preview,
            lambda message: self.status.set(message))
        self.layout_editor.selection_changed = self.glyph_controls.select
        self.canvas.bind('<ButtonRelease-1>', self.selection_properties, add='+')
        self.workspace.trace_add('write', lambda *args: self.switch_workspace())
        self.root.bind('<Configure>', self.resize_studio, add='+')
        self.root.bind('<Control-Key-1>', lambda event: self.workspace.set('create'))
        self.root.bind('<Control-Key-2>', lambda event: self.workspace.set('machine'))
        self.sync_text_flow_controls()
        self.switch_workspace()

    def build_font_controls(self):
        panel = self.font_panel
        self.glyph_source = tk.StringVar(self.root, value='内置单线字体')
        self.glyph_box = ttk.Menubutton(panel, textvariable=self.glyph_source)
        self.glyph_box.pack(fill='x', pady=(4, 6))
        self.glyph_menu = tk.Menu(self.glyph_box, tearoff=False, postcommand=self.refresh_gfont_choices)
        self.glyph_box.configure(menu=self.glyph_menu)
        row = ttk.Frame(panel); row.pack(fill='x')
        ttk.Button(row, text='选择字库…', width=8, command=lambda: self.guard(self.import_gfont)).pack(side='left',fill='x',expand=True,padx=(0,3))
        ttk.Button(row, text='逐笔查看…', width=8, command=lambda: self.guard(self.audit_gfont)).pack(side='right',fill='x',expand=True)
        self.brush_enabled = tk.BooleanVar(self.root, value=bool(self.features.get('brush_enabled', False)))
        self.poem_input.bind('<<Modified>>', self.editor_changed, add='+')
        self.refresh_gfont_choices()

    def editor_changed(self,event=None):
        changed=self.poem_input.edit_modified()
        super().editor_changed(event)
        if not changed or not hasattr(self,'layout_editor') or self.control.closing or getattr(self,'preserve_live_editor',False):return
        timer=getattr(self,'live_text_timer',None)
        if timer is not None:self.root.after_cancel(timer)
        self.live_text_target=self.preview_target.get()
        self.live_text_timer=self.root.after(300,self.apply_live_text)

    def apply_live_text(self):
        timer=getattr(self,'live_text_timer',None)
        if timer is not None:self.root.after_cancel(timer)
        self.live_text_timer=None
        if getattr(self,'live_text_target',self.preview_target.get())!=self.preview_target.get():return
        if self.control.closing:return
        if self.generating or self.control.busy:
            self.live_text_timer=self.root.after(300,self.apply_live_text);return
        original=self.displayed_work();raw=self.editor_text()
        if original.get('schema')!=SCHEMA or raw==original.get('input'):return
        if 'settings' in self.dirty_groups:
            self.status.set('正文尚未更新：请先应用纸面参数');return
        try:
            from .text_replacement import replace_text
            graphics=self.graphics
            if raw.strip():self.prepare_font(raw);graphics=self.graphics
            work=replace_text(original,self.control.setup,graphics,raw)
            self.cancel_layout_drag();self.execution=None
            self.preserve_live_editor=True
            try:self.commit_manual_layout(work)
            finally:self.preserve_live_editor=False
            self.status.set('正文已实时更新并保存，配画沿用当前构图。')
        except (ValueError,OSError) as exc:
            self.status.set('正文尚未更新：'+str(exc))

    def flush_live_text(self):
        self.apply_live_text()
        work=self.displayed_work()
        if work.get('schema')==SCHEMA and self.editor_text()!=work.get('input'):
            raise ValueError('正文尚未成功排版，请先修正输入或纸面参数')

    def close(self):
        timer=getattr(self,'live_text_timer',None)
        if timer is not None:self.root.after_cancel(timer)
        self.live_text_timer=None
        return super().close()

    def select_glyph_source(self,path):
        if self.generating or self.control.busy:raise ValueError('请等待当前任务完成再更换字体')
        from .font_replacement import replace_font
        draft=self.editor_text();insert=self.poem_input.index('insert')
        original=self.displayed_work()
        graphics=Path(path) if path else self.builtin_graphics
        # Validate the replacement before saving the active-font preference.
        replacement=None;draft_error=None
        if original.get('schema')==SCHEMA:
            if draft!=original.get('input'):
                from .text_replacement import replace_text
                try:replacement=replace_text(original,self.control.setup,graphics,draft)
                except ValueError as exc:
                    draft_error=str(exc)
                    replacement=replace_font(original,self.control.setup,graphics)
            else:replacement=replace_font(original,self.control.setup,graphics)
        super().select_glyph_source(path)
        if replacement is not None:
            self.cancel_layout_drag()
            if self.preview_target.get()=='candidate':self.commit_manual_layout(replacement)
            else:self.install_work(replacement,copy.deepcopy(replacement['generation']))
            if self.editor_text()!=draft:
                self.poem_input.delete('1.0','end');self.poem_input.insert('1.0',draft)
                self.poem_input.mark_set('insert',insert)
                self.refresh_gfont_choices()
            self.set_ai_status('字体已切换；正文尚未更新：'+draft_error if draft_error else '文字框字体已实时更新；配画保持原构图和位置。')
            self.preview()
        else:self.set_ai_status('字体已选定；当前为纯画作，添加题字时使用所选字体。')

    def displayed_work(self):
        if self.preview_target.get() == 'candidate' and self.candidate:
            if self._candidate_display is None:
                self._candidate_display = self.candidate_work()
            return self._candidate_display
        return self.work

    def apply_settings(self):
        result=super().apply_settings()
        self._candidate_display=None
        self.sync_text_flow_controls(); self.preview()
        return result

    def restore_layout_defaults(self):
        from .poetry import poetry_setup
        defaults=poetry_setup()
        for variable,field in (('area_width','area_width'),('area_height','area_height'),('size','char_size'),
                               ('inset','inset'),('edge_clearance','edge_clearance'),('top_margin','top_margin'),
                               ('write_feed','write_feed'),('travel_feed','travel_feed'),('z_feed','z_feed'),
                               ('xy_jog_feed','xy_jog_feed'),('z_jog_feed','z_jog_feed')):
            value=getattr(defaults,field)
            getattr(self,variable).set('' if value is None else f'{value:g}')
        self.status.set('已回填本页默认值；点击“应用并保存”后生效。')

    def switch_workspace(self):
        self.cancel_layout_drag()
        machine = self.workspace.get() == 'machine'
        if machine:
            if self.preview_target.get()=='candidate':self.switch_preview('current')
            self.creation_outer.grid_remove()
            self.machine_outer.grid(row=0, column=0, sticky='nsew', padx=(0, 14))
            self.preview_target.set('current')
            self.close_properties()
        else:
            self.machine_outer.grid_remove()
            self.creation_outer.grid(row=0, column=0, sticky='nsew', padx=(0, 14))
        self.sync_studio_controls()
        self.preview()

    def switch_preview(self, target):
        changed=target!=self.preview_target.get()
        if target!=self.preview_target.get() and getattr(self,'live_text_timer',None) is not None:
            self.apply_live_text()
        if target == 'candidate' and not self.candidate:
            self.status.set('还没有候选，请先生成或导入图像。'); return
        if target == 'candidate' and self.execution and self.execution['running']:
            self.status.set('正在执行固定轨迹；任务结束后可查看候选。'); return
        self.cancel_layout_drag()
        self.preview_target.set(target)
        if target == 'candidate':
            self.workspace.set('create')
        self.kind.set('完整书画')
        if not self.control.busy:
            self.execution = None
        self._candidate_display = None
        work=self.displayed_work()
        if changed and work.get('schema')==SCHEMA and self.editor_text()!=work.get('input',''):
            self.poem_input.delete('1.0','end');self.poem_input.insert('1.0',work.get('input',''))
            self.poem_input.edit_modified(False)
        self.sync_text_flow_controls()
        self.sync_studio_controls()
        self.preview()

    def cancel_layout_drag(self):
        editor = getattr(self, 'layout_editor', None)
        if editor and editor.drag:
            editor._clear()

    def show_candidate(self):
        if not self.candidate:
            raise ValueError('当前没有候选草稿')
        self._candidate_display = None
        if self.control.busy:
            self.status.set('候选已保存；当前机器轨迹保持不变，任务结束后点击“候选”查看。')
            self.sync_studio_controls()
            return
        self.switch_preview('candidate')

    def stage_candidate(self, raw, scene, report):
        self._candidate_display = None
        return super().stage_candidate(raw, scene, report)

    def discard_candidate(self):
        self.cancel_layout_drag()
        super().discard_candidate()
        self._candidate_display = None
        self.preview_target.set('current')
        self.sync_text_flow_controls()
        self.sync_studio_controls()
        self.preview()

    def adopt_candidate(self):
        if self.control.busy:
            raise ValueError('请等待机器动作结束后采用候选')
        # Recompose against the currently applied paper before installing.
        super().adopt_candidate()
        self.switch_preview('current')

    def commit_manual_layout(self, work):
        if self.preview_target.get() != 'candidate':
            return super().commit_manual_layout(work)
        value = copy.deepcopy(self.candidate)
        value['input']=work['input'];value['scene']=copy.deepcopy(work['scene'])
        value['glyph_source']=work['glyph_source']
        value['manual_layout'] = copy.deepcopy(work.get('manual_layout'))
        report = copy.deepcopy(value['report'])
        report['glyph_source']=work['glyph_source']
        if work.get('generation',{}).get('font_replacement'):
            report['font_replacement']=copy.deepcopy(work['generation']['font_replacement'])
        if work.get('generation',{}).get('text_replacement'):
            report['text_replacement']=copy.deepcopy(work['generation']['text_replacement'])
        report['manual_layout'] = copy.deepcopy(work.get('manual_layout'))
        save_bundle(work, value['folder'], report)
        value['report'] = report
        for path in (Path(value['folder'])/'候选.json', self.control.data_dir/'候选作品.json'):
            temp = path.with_suffix('.tmp')
            temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(path)
        self.candidate = value
        self._candidate_display = work
        self.sync_text_flow_controls()
        self.status.set('候选排版已保存；采用后才用于导出和书写。')
        self.preview()

    def install_work(self, work, report=None, remember=True):
        result = super().install_work(work, report, remember)
        self.sync_studio_controls()
        return result

    def undo_revision(self):
        if self.control.busy:
            raise ValueError('请等待机器动作结束后撤回')
        self.preview_target.set('current')
        return super().undo_revision()

    def sync_text_flow_controls(self):
        if not hasattr(self, 'text_flow_controls'):
            return
        try:
            work = self.displayed_work()
        except (ValueError, OSError):
            work = {}
        state = work.get('manual_layout', {}) or {}
        self.text_flow_controls.load(state.get('text_flow'), state.get('text_frame'))
        has_text = bool(work.get('glyphs'))
        self.text_flow_controls.set_available(has_text)
        editor = getattr(self, 'layout_editor', None)
        index = editor.selected_glyph if editor else 0
        self.glyph_controls.load(work, index)
        if editor:
            editor.selected_glyph = self.glyph_controls.index()
            if not has_text:
                editor.glyph_mode = False; editor.selected = 'painting'
        self.layout_text_button.configure(state='normal' if has_text else 'disabled')

    def layout_editable(self):
        if not hasattr(self, 'workspace') or self.workspace.get() != 'create':
            return False
        if self.generating or self.control.busy or self.control.closing or self.execution:
            return False
        if 'settings' in self.dirty_groups or self.kind.get() != '完整书画':
            return False
        try:
            work = self.displayed_work()
            return work.get('schema') == SCHEMA and work.get('layout_signature') == layout_signature(self.control.setup)
        except (ValueError, OSError):
            return False

    def select_layout_group(self, phase):
        if self.control.busy or self.generating or self.control.closing:
            return
        self.kind.set('完整书画'); self.execution = None
        self.layout_editor.selected = phase; self.layout_editor.glyph_mode = False
        self.glyph_controls.enabled.set(False); self.glyph_controls.activate()
        self.open_properties(phase)
        self.preview()

    def selection_properties(self, event=None):
        if self.layout_editable():
            editor = self.layout_editor
            if event is None or editor.hit(event.x, event.y):
                self.open_properties('text' if editor.glyph_mode else editor.selected)

    def open_properties(self, phase=None):
        if self.workspace.get() != 'create':
            return
        phase = phase or getattr(getattr(self, 'layout_editor', None), 'selected', 'text')
        self.properties_open = True
        self.properties_title.set('文字排版' if phase == 'text' else '配画属性')
        self.text_properties.pack_forget(); self.painting_properties.pack_forget()
        (self.text_properties if phase == 'text' else self.painting_properties).pack(fill='x', pady=8)
        self.position_properties()

    def close_properties(self):
        self.properties_open = False
        self.properties_outer.grid_remove(); self.properties_outer.place_forget()

    def position_properties(self):
        self.properties_outer.grid_remove(); self.properties_outer.place_forget()
        if not self.properties_open or self.workspace.get() != 'create':
            return
        threshold=max(1180,self.sidebar_width+self.property_width+420)
        if self.root.winfo_width() >= threshold:
            self.properties_outer.configure(borderwidth=0,relief='flat')
            self.properties_outer.grid(row=0, column=2, sticky='ns', padx=(14, 0))
        else:
            self.properties_outer.configure(borderwidth=1,relief='solid')
            self.properties_outer.place(relx=1, rely=0, anchor='ne', width=self.property_width+20, relheight=1)
            self.properties_outer.lift()

    def resize_studio(self, event):
        if event.widget is not self.root:
            return
        self.position_properties()
        self.status_label.configure(wraplength=max(300, event.width-100))
        if self.header_nav.winfo_reqwidth()+self.header_actions.winfo_reqwidth()+50>event.width:
            self.header_actions.grid(row=1,column=0,columnspan=2,sticky='e',pady=(5,0))
        else:
            self.header_actions.grid(row=0,column=1,columnspan=1,sticky='e',pady=0)

    def change_glyph_mode(self):
        if not self.layout_editable():
            self.glyph_controls.enabled.set(False); self.glyph_controls.activate(); return
        self.layout_editor.glyph_mode = self.glyph_controls.enabled.get()
        self.layout_editor.selected_glyph = self.glyph_controls.index()
        self.glyph_controls.activate(); self.preview()

    def select_individual_glyph(self):
        self.glyph_controls.enabled.set(True); self.change_glyph_mode()

    def reset_selected_glyph(self, all_glyphs=False):
        if not self.layout_editable():
            raise ValueError('请先结束当前操作再调整单字')
        original = self.displayed_work()
        base = compose(original['input'], original['scene'], self.control.setup, original['glyph_source'])
        base['generation'] = copy.deepcopy(original.get('generation', {}))
        self.commit_manual_layout(reset_glyph(base, self.control.setup, original.get('manual_layout'),
                                             None if all_glyphs else self.layout_editor.selected_glyph))

    def change_text_flow(self, center=False, frame=False):
        flow=self.text_flow_controls.read()
        alignment=self.text_flow_controls.read_frame_alignment()
        paper_center=self.text_flow_controls.paper_center.get()
        self.flush_live_text()
        if self.execution and not self.control.busy:self.execution=None
        if not self.layout_editable():
            raise ValueError('请先结束当前操作，并应用纸面参数后调整排版')
        original = self.displayed_work()
        if not original.get('glyphs'):
            raise ValueError('纯画作没有正文')
        base = compose(original['input'], original['scene'], self.control.setup, original['glyph_source'])
        base['generation'] = copy.deepcopy(original.get('generation', {}))
        try:
            work = set_alignment(base, self.control.setup, original.get('manual_layout'),
                                 alignment, flow)
            if center or paper_center:
                work = center_on_paper(base, self.control.setup, work['manual_layout'])
        except ValueError as exc:
            self.text_flow_controls.feedback.set(str(exc)); raise
        self.commit_manual_layout(work)

    def reset_manual_layout(self):
        if not self.layout_editable():
            raise ValueError('请先结束当前操作再重置布局')
        original = self.displayed_work()
        work = compose(original['input'], original['scene'], self.control.setup, original['glyph_source'], reset_positions(original))
        work['generation'] = copy.deepcopy(original.get('generation', {}))
        self.commit_manual_layout(work)

    def preview(self):
        if not hasattr(self, 'canvas'):
            return
        editor = getattr(self, 'layout_editor', None)
        candidate = self.preview_target.get() == 'candidate' and self.candidate and not (self.execution and self.execution['running'])
        if candidate and editor:
            try:
                work = editor.draft or self.displayed_work()
                self.preview_map = editor.render(work)
                from .lettering_size import size_caption
                self.preview_info.set('候选 · '+size_caption(work,self.control.setup)+' · 尚未采用')
                if editor.glyph_mode:
                    self.glyph_controls.update_metrics(work, editor.selected_glyph)
            except (ValueError, OSError) as exc:
                self.canvas.delete('all'); editor.boxes = {}; editor.glyph_boxes = {}
                self.canvas.create_text(max(150, self.canvas.winfo_width()/2), 80,
                                        text='候选暂不可排版\n'+str(exc), width=380, fill='#9e3d32')
                self.preview_info.set('候选未采用，可查看检查详情。')
        else:
            super().preview()
            self.compact_preview_caption()

    def compact_preview_caption(self):
        if self.execution:
            live=self.execution
            self.preview_info.set(f'{live["status"]} · 已完成 {live["completed"]}/{len(live["data"]["paths"])} 笔 · 红圈为回读笔位')
        elif self.work.get('schema') == SCHEMA:
            from .lettering_size import size_caption
            self.preview_info.set(f'纸面 {self.control.setup.area_width:g} × {self.control.setup.area_height:g} mm · '+size_caption(self.work,self.control.setup)+f' · {len(self.work["strokes"])} 笔')

    def paint_execution_preview(self):
        super().paint_execution_preview()
        self.compact_preview_caption()

    def run(self, action):
        if self.preview_target.get() == 'candidate':
            raise ValueError('当前显示候选，请先采用或切回当前作品再执行')
        self.cancel_layout_drag()
        if action not in ('up','down','ink','ink_dry'):
            requested_kind=self.kind.get()
            if requested_kind=='仅画图':self.apply_live_text()
            else:self.flush_live_text()
            self.kind.set(requested_kind)
        return super().run(action)

    def trial(self, kind, action='write'):
        if self.control.busy:
            raise ValueError('请等待当前动作完成')
        if kind=='仅画图':self.apply_live_text()
        else:self.flush_live_text()
        self.switch_preview('current')
        self.workspace.set('machine')
        self.kind.set(kind); self.reset_preview(); self.run(action)

    def start_full_work(self):
        self.flush_live_text()
        self.switch_preview('current')
        self.workspace.set('machine')
        self.kind.set('完整书画')
        self.run('write')

    def start_generation(self, *args, **kwargs):
        revision = kwargs.get('revision', False)
        candidate = self.candidate
        # The visible tab is the explicit revision target; hidden candidates do
        # not take precedence over the current work.
        if revision and self.preview_target.get() == 'current':
            self.candidate = None
        try:
            return super().start_generation(*args, **kwargs)
        finally:
            self.candidate = candidate

    def export_artwork(self):
        if self.preview_target.get() == 'candidate':
            raise ValueError('请先采用候选，或切回当前作品再导出')
        self.flush_live_text()
        return super().export_artwork()

    def export_gcode(self):
        if self.preview_target.get() == 'candidate':
            raise ValueError('请先采用候选，或切回当前作品再导出')
        self.flush_live_text()
        return super().export_gcode()

    def import_legacy_settings(self):
        path = filedialog.askopenfilename(parent=self.root, title='导入旧版设置', filetypes=[('设置 / 标定 JSON', '*.json')])
        if not path:
            return
        value = json.loads(Path(path).read_text(encoding='utf-8-sig'))
        # Existing parsers remain the authority; choose by their stored shape.
        if 'origin' in value and 'up_z' in value:
            return self.import_setup(path)
        return self.import_calibration(path)

    def show_candidate_details(self):
        if not self.candidate:
            raise ValueError('当前没有候选')
        window = tk.Toplevel(self.root); window.title('候选检查与画稿对照'); window.geometry('900x700')
        book = ttk.Notebook(window); book.pack(fill='both', expand=True, padx=12, pady=12)
        from PIL import Image, ImageTk
        photos = []
        for title, im in self.candidate_images():
            page = ttk.Frame(book); book.add(page, text=title)
            canvas = tk.Canvas(page, bg='#f6f7f5', highlightthickness=0); canvas.pack(fill='both', expand=True)
            def draw(event=None, source=im.copy(), canvas=canvas):
                resized = source.copy()
                resized.thumbnail((max(80, canvas.winfo_width()-16), max(80, canvas.winfo_height()-16)), Image.Resampling.LANCZOS)
                photo = ImageTk.PhotoImage(resized); canvas.photo = photo
                canvas.delete('all'); canvas.create_image(canvas.winfo_width()/2, canvas.winfo_height()/2, image=photo)
            canvas.bind('<Configure>', draw)
        text = tk.Text(window, height=4, wrap='word', font=('Microsoft YaHei UI', 10), relief='flat')
        text.pack(fill='x', padx=12, pady=(0, 12))
        issues = self.candidate['report'].get('quality', {}).get('issues', [])
        text.insert('1.0', '\n'.join('• '+i.get('message', '') for i in issues) or '路径检查未发现明确问题，请结合预览检查造型与细节。')
        text.configure(state='disabled')

    def update_controls(self):
        super().update_controls()
        self.sync_studio_controls()

    def sync_studio_controls(self):
        if not hasattr(self, 'candidate_button'):
            return
        idle = not self.control.busy and not self.control.closing
        connected = bool(self.state.get('ready'))
        running = self.control.link.program_running
        machine = self.workspace.get() == 'machine'
        candidate = bool(self.candidate)
        self.candidate_button.state(['!disabled'] if candidate and idle else ['disabled'])
        self.current_button.state(['!disabled'] if idle else ['disabled'])
        self.candidate_actions.pack_forget()
        self.edit_toolbar.pack_forget()
        if not machine and not running:
            self.edit_toolbar.pack(fill='x', before=self.canvas, pady=(0, 6))
        if self.preview_target.get() == 'candidate' and candidate and not running:
            self.candidate_actions.pack(fill='x', before=self.edit_toolbar, pady=(0, 6))
        quality = self.candidate['report'].get('quality', {}) if candidate else {}
        self.adopt_button.state(['!disabled'] if idle and candidate and quality.get('adoptable') and not self.generating else ['disabled'])
        self.discard_button.state(['!disabled'] if idle and candidate and not self.generating else ['disabled'])
        self.reconvert_button.pack_forget()
        if candidate and self.candidate['report'].get('mode') == 'local_image_import':
            self.reconvert_button.pack(side='left', padx=4)
        self.reconvert_button.state(['!disabled'] if idle and not self.generating else ['disabled'])
        self.candidate_quality.set('可采用 · 请查看造型' if quality.get('adoptable') else '需要修复 · 查看检查详情')
        self.start_button.pack_forget(); self.pause_button.pack_forget(); self.resume_button.pack_forget()
        if running:
            (self.resume_button if self.control.link.paused.is_set() else self.pause_button).pack(side='right', padx=6)
        elif machine:
            self.start_button.pack(side='right', padx=6)
        located={'origin','up','down'}.issubset(self.control.setup.confirmed) and self.z_reference.confirmed
        enabled=idle and connected and located and self.work.get('schema') == SCHEMA and not self.generating
        self.start_button.state(['!disabled'] if enabled else ['disabled'])
        if not enabled:
            reason=('请先连接设备' if not connected else '等待设备动作完成' if not idle else
                    '等待配画生成完成' if self.generating else '请先生成或导入作品' if self.work.get('schema') != SCHEMA else
                    'Z基准未就绪，请重新连接初始化' if not self.z_reference.confirmed else
                    '请应用笔高并设置纸面左上角')
            self.dirty_note.set('暂不能书写：'+reason)
        self.connect_button.configure(text='重新连接' if connected else '连接并初始化')
        self.disconnect_button.state(['!disabled'] if idle and connected else ['disabled'])
        self.connection_badge.set('● 已连接' if connected else '○ 未连接')
        self.trial_button.state(['!disabled'] if idle and connected else ['disabled'])
        for menu, index in self.mutation_menu_entries:
            menu.entryconfigure(index, state='normal' if idle and not self.generating else 'disabled')
        if hasattr(self, 'brush_enabled'):
            self.optional_summary.set('字体提按：'+('开启' if self.brush_enabled.get() else '关闭')+'   ·   自动补墨：'+('开启' if self.control.setup.ink.enabled else '关闭'))
        self.ink_status_label.pack_forget(); self.ink_dry_button.pack_forget(); self.ink_button.pack_forget()
        if self.control.setup.ink.enabled:
            self.ink_status_label.pack(fill='x', pady=5)
            self.ink_dry_button.pack(fill='x', pady=3); self.ink_button.pack(fill='x', pady=3)
        if self.generating:
            self.ai_button.pack_forget()
        elif not self.ai_button.winfo_manager():
            self.ai_button.pack(fill='x', before=self.ai_status_label, pady=(6, 0))
        self.preview_title.set('执行轨迹' if running else '候选 · 尚未采用' if self.preview_target.get() == 'candidate' else '当前作品')
        for button in self.mode_buttons:
            button.state(['!disabled'] if not self.generating and not self.control.closing else ['disabled'])

    def show_help(self):
        window = tk.Toplevel(self.root); window.title('使用说明 · v1.4.4'); window.geometry('640x560')
        text = tk.Text(window, wrap='word', font=('Microsoft YaHei UI', 11), padx=22, pady=20, relief='flat')
        text.pack(fill='both', expand=True)
        text.insert('1.0', '创作排版\n输入正文、选择字体和生成方案，点击生成配画。结果进入候选；查看后点击采用候选。可在主画布拖动框体移动、拖动右下角缩放，点击文字或配画展开属性。字体大小可自由调整，预览显示文字框与逐字毫米尺寸，文字超出纸面也可添加和书写。修改配画针对当前显示的版本。\n\n机器书写\n连接时会释放全部电机，等待自然落底后抬笔；机器须能自由落底，软件没有触底传感器。连接前手动移至机器左上角；连接时自动采用该点，纸面向右偏移110 mm，无需逐点标定。分别设置写字落笔、画画落笔及共同的抬笔高度，再应用。使用试写与预演核对后开始书写。高度为距机械底部的毫米数，数值越小笔越深。\n\n按需功能\n字体提按默认关闭，开启后设置并保存低、中、高三档高度。自动补墨默认关闭，开启后设置刮墨高度、速度、蓄墨停留秒和刮墨次数（默认2次，每次往返一轮）。起点向右30 mm、终点向右80 mm、纸面向右110 mm；取墨高度固定0 mm；补墨间隔默认500 mm，可自行修改并保存。两项关闭时不要求对应配置。\n\n执行与保存\n应用参数只保存，不移动机器。暂停保留任务，继续恢复；停止 / Esc 清空运动队列，重新连接前手动回到机器左上角，初始化后自动采用固定布局。刮墨结束时在刮墨起点抬笔，再前往下一笔。整份书写正常完成后自动抬笔，返回连接时的机器左上角（取墨点）。运行时显示启动时固定的轨迹。\n\nCtrl+1 创作排版，Ctrl+2 机器书写。模型服务和设备高级参数在右上角设置，串口日志及旧版设置导入在高级工具。独立工作记录与v1.2.8分开保存。')
        text.configure(state='disabled')
