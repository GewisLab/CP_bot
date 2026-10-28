from __future__ import annotations

import copy
import json
import os
import queue
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, simpledialog, ttk

from .app import Workbench
from .model import Setup
from .planner import strokes_for
from .poetry import (SCHEMA, INTEGRATED_SCENE_SCHEMA, check_glyphs, compose, composition_context, export_machine_bundle,
                     layout_parameters, paths_for, poem_text, poetry_setup, save_bundle)
from .poetry_ai import AISettings, generate_scene
from .poetry_providers import PRESETS, ProviderStore
from .z_bottom import BottomReference
from .poetry_workflow_ui import WorkflowUI,MODES


from .v12_features import VersionFeatures
from .manual_layout_ui import ManualLayoutUI
from .image_import_ui import ImageImportUI
from .trajectory_ui import TrajectoryUI


class LegacyPoetryWorkbench(TrajectoryUI,ImageImportUI,ManualLayoutUI,VersionFeatures,WorkflowUI,Workbench):
    def __init__(self,root,artwork_file,data_dir,graphics,serial_factory=None):
        self.initialize_features(data_dir,graphics)
        self.graphics=Path(graphics);self.generating=False;self.ai_events=queue.Queue()
        self.ai_cancel=threading.Event();self.settings_window=None;self.last_bundle=None
        self.job_id=0;self.profile_loading=False;self.profile_timer=None;self.provider_store=None;self.history=[]
        self.z_window=None
        had_saved_setup=(Path(data_dir)/'位置与笔高.json').exists()
        super().__init__(root,artwork_file,data_dir,serial_factory)
        self.control.height_guard=self.z_reference.check_heights
        self.control.z_reference=self.z_reference
        self.control.run_guard=self.check_z_run
        self.control.reference_invalidated=self.z_reference.invalidate
        root.title('书画工作台 · v1.4.1 · 创作与书写')
        # Migrate the layout only. Keep the user's physical origin, pen heights,
        # axis directions and tested feeds exactly as recorded.
        if had_saved_setup:
            self.control.setup=poetry_setup(self.control.setup)
        else:
            defaults=poetry_setup()
            self.control.setup=poetry_setup(self.control.setup,area_width=defaults.area_width,
                                           area_height=defaults.area_height,inset=defaults.inset,edge_clearance=defaults.edge_clearance)
        self.control.save_setup();self.sync_fields()
        self.kind_box.configure(values=('短线与方框','首字试写','完整书画'))
        example=Path(artwork_file).parent.parent/'examples/poetry/春江水暖.scene.json'
        if example.exists():
            scene=json.loads(example.read_text(encoding='utf-8'))
            try:self.work=compose(scene['poem'],scene,self.control.setup,self.graphics)
            except ValueError:self.status.set('已读取上次参数；当前幅面放不下示范作品，请调整排版或生成新作品。')
        saved=self.control.data_dir/'生成作品.json'
        if saved.exists():
            try:
                previous=json.loads(saved.read_text(encoding='utf-8'))
                from .lettering_size import compose_saved
                self.work=compose_saved(previous['input'],previous['scene'],self.control.setup,previous.get('glyph_source',self.graphics),previous.get('manual_layout'))
                self.work['generation']=previous.get('generation',{})
                self.status.set('已恢复上次生成作品：'+self.work['title'])
                if self.work.get('layout_recovery'):
                    self.work['generation']['manual_layout']=copy.deepcopy(self.work.get('manual_layout'))
                    self.work['generation']['layout_recovery']=copy.deepcopy(self.work['layout_recovery'])
                    self.status.set(self.work['layout_recovery']['message'])
            except (ValueError,KeyError,OSError):self.status.set('上次作品未能恢复，保留原示范；请重新生成或导入构图。')
        history_file=self.control.data_dir/'作品历史.json'
        if history_file.exists():
            try:self.history=json.loads(history_file.read_text(encoding='utf-8'))[-20:]
            except (ValueError,OSError,TypeError):self.history=[]
        self.poem_input.delete('1.0','end')
        self.poem_input.insert('1.0', self.work.get('input', self.work['title']))
        self.kind.set('完整书画')
        self.preview();self.update_controls()
        self.restore_candidate()
        # Keep the initial window inside the current display work area.
        root.update_idletasks()
        width=min(1280,root.winfo_screenwidth()-60)
        height=min(800,root.winfo_screenheight()-110)
        root.geometry(f'{max(960,width)}x{max(640,height)}')
        self.initialize_layout_editor()

    def build(self):
        from .layout import build_creation
        super().build()
        build_creation(self)
        self.build_font_controls()

    def idle_action(self, fn):
        if self.control.busy or self.control.closing:
            raise ValueError('先等待当前任务完成或停止任务')
        return fn()

    def open_settings(self, tab='model'):
        from .layout import open_settings
        open_settings(self, tab)

    def close_settings(self):
        self.flush_profile()
        if self.settings_window and self.settings_window.winfo_exists():
            self.settings_window.destroy()
        self.settings_window=None
        self.z_window=None
        self.update_controls()

    def show_help(self):
        from .layout import show_help
        show_help(self)

    def paths(self):
        kind='test' if self.kind.get().startswith('短线') else 'single' if self.kind.get() in ('首字试写','单字春') else 'full'
        if self.work.get('schema')==SCHEMA and kind!='test':
            self.reflow_current()
            return paths_for(self.work,self.control.setup,self.work.get('glyph_source',self.graphics),single=kind=='single',painting_only=self.kind.get()=='仅画图')
        if kind!='test':raise ValueError('请先生成或导入带有逐字字格尺寸的书画，确认每字至少60×60 mm后再执行')
        return strokes_for(self.work,kind,self.control.setup)

    def run(self,action):
        self.run_with_brush(action)

    def stop(self):
        cancelled=self.generating
        if cancelled:self.cancel_generation()
        super().stop()
        if cancelled and not self.control.busy:self.status.set('AI生成已取消，设备可继续操作。')

    def update_controls(self):
        super().update_controls()
        self.sync_ai_buttons()
        idle=not self.control.busy and not self.control.closing
        creative=not self.generating and not self.control.closing
        self.provider_box.configure(state='readonly' if creative else 'disabled')
        self.poem_input.configure(state='normal' if creative else 'disabled')
        self.revision_input.configure(state='normal' if creative else 'disabled')
        self.dirty_note.set('有参数待应用' if self.dirty else '')
        self.sync_z_status()
        self.sync_ink_status()

    def apply_settings(self):
        super().apply_settings()
        self.draw_generator_preview()

    def check_z_run(self,state,generation,action='write'):
        if action in ('ink','ink_dry'):
            self.control.setup.validate_ink(state,generation,self.z_reference)
        else:self.z_reference.check_heights(self.control.setup.up_z,self.control.setup.down_z,state,generation)

    def open_z_reference(self):
        self.open_settings('z')

    def build_z_panel(self, panel):
        ttk.Label(panel,text='Z 轴自动落底',font=('Microsoft YaHei UI',13,'bold')).pack(anchor='w',pady=8)
        ttk.Label(panel,text='连接时短暂释放全部电机，等待自然落底，再自动抬笔。无需人工记录顶部。\n抬笔、落笔及蘸墨高度统一在主界面“笔高”调整，单位为距机械底部抬起的毫米数。',wraplength=570).pack(fill='x',pady=8)
        self.z_summary=tk.StringVar(self.settings_window)
        ttk.Label(panel,textvariable=self.z_summary,wraplength=570).pack(fill='x',pady=8)
        self.z_direction=tk.StringVar(self.settings_window,value='Z+' if self.z_reference.down_sign==1 else 'Z−')
        row=ttk.Frame(panel);row.pack(fill='x',pady=8)
        ttk.Label(row,text='向纸面下降对应控制器').pack(side='left')
        ttk.Combobox(row,textvariable=self.z_direction,values=('Z+','Z−'),state='readonly',width=8).pack(side='left',padx=12)
        self.button(panel,'应用并保存方向',self.apply_z_direction,fill='x',pady=5)
        ttk.Label(panel,text='方向变更后重新连接生效。默认行程 4.6 mm，顶部保留 0.05 mm 间隙。\n落底以机械自由下落为前提，软件未使用触底传感器。',wraplength=570,foreground='#607267').pack(fill='x',pady=8)
        self.sync_z_status()

    def apply_z_direction(self):
        if self.control.busy:raise ValueError('先等待设备当前动作结束')
        direction=1 if self.z_direction.get()=='Z+' else -1
        if direction!=self.z_reference.down_sign:
            self.z_reference.down_sign=direction;self.z_reference.invalidate();self.control.setup.confirmed.clear()
        self.z_reference.save(self.z_file)
        self.status.set('Z 方向已保存；方向变更后请重新连接。');self.update_controls()

    def sync_z_status(self):
        if not hasattr(self,'control') or not hasattr(self,'z_status'):return
        z=self.z_reference
        valid=z.confirmed and z.generation==self.control.link.generation and self.control.link.state.ready
        message='Z 已就绪 · 底部为 0 mm' if valid else '连接后自动落底并抬笔'
        self.z_status.set(message)
        if self.z_window and self.z_window.winfo_exists() and hasattr(self,'z_summary'):
            self.z_summary.set(message+f'\n抬笔 {z.lift_mm:g} / 落笔 {z.write_mm:g} / 蘸墨固定 0 mm')

    def open_generator(self):
        self.poem_input.focus_set()

    def close_generator(self):
        self.flush_profile()
        self.cancel_generation()

    def cancel_generation(self):
        self.ai_cancel.set()
        if self.generating:
            self.job_id+=1;self.generating=False
            self.ai_status.set('已取消生成，可继续操作或重新生成。')
            self.sync_ai_buttons();self.update_controls()

    def current_ai_settings(self):
        try:maximum=int(self.max_output.get())
        except ValueError:raise ValueError('最大输出须为整数') from None
        if self.active_provider=='openai_chatgpt':
            return AISettings('codex-cli://local',self.api_model.get(),'',True,maximum,'codex_cli')
        return AISettings(self.api_url.get(),self.api_model.get(),self.api_key.get(),self.json_mode.get(),maximum)

    def fill_ai_fields(self,settings):
        self.profile_loading=True
        try:
            self.api_url.set(settings.base_url);self.api_model.set(settings.model);self.api_key.set(settings.api_key)
            self.json_mode.set(settings.json_mode);self.max_output.set(str(settings.max_output_tokens))
        finally:self.profile_loading=False

    def load_provider(self,identity):
        value=self.provider_store.profile(identity);self.active_provider=identity
        self.provider_ids=self.provider_store.ids()
        names=[self.provider_store.profile(key)['name'] for key in self.provider_ids]
        self.provider_box.configure(values=names);self.provider_box.current(self.provider_ids.index(identity))
        if hasattr(self,'settings_provider_box') and self.settings_provider_box.winfo_exists():
            self.settings_provider_box.configure(values=names)
        if hasattr(self,'model_box') and self.model_box.winfo_exists():
            self.model_box.configure(values=[m['model'] for m in self.codex_catalog.get('models',[])] if identity=='openai_chatgpt'
                                     else value.get('models',PRESETS.get(identity,{}).get('models',[])))
        self.fill_ai_fields(AISettings('codex-cli://local' if identity=='openai_chatgpt' else value['base_url'],
            value['model'],'' if identity=='openai_chatgpt' else value['api_key'],value['json_mode'],value['max_output_tokens']))
        for name in ('api_url_entry','api_key_entry','json_mode_check','max_output_entry'):
            widget=getattr(self,name,None)
            if widget is not None and widget.winfo_exists():
                widget.configure(state='disabled' if identity=='openai_chatgpt' else 'normal')
        self.config_status.set('文字、图像生成与视觉检查统一使用本机 Codex 登录；无需 API Key。' if identity=='openai_chatgpt' else
            (self.provider_store.notice or '当前模型商的配置与API Key会自动保存；不同模型商分别保存。'))
        if hasattr(self,'model_refresh_button') and self.model_refresh_button.winfo_exists():
            self.model_refresh_button.configure(state='normal' if identity=='openai_chatgpt' else 'disabled')
        if hasattr(self,'provider_api_frame') and self.provider_api_frame.winfo_exists():
            self.provider_api_frame.pack_forget();self.codex_login_frame.pack_forget()
            if identity=='openai_chatgpt':self.codex_login_frame.pack(fill='x',before=self.custom_provider_button)
            else:self.provider_api_frame.pack(fill='x',pady=4,before=self.provider_config_label)
        if hasattr(self,'role_api_box') and self.role_api_box.winfo_exists():self.update_role_route()
        if identity=='openai_chatgpt':self.root.after(0,self.refresh_codex_models)

    def schedule_profile_save(self,*args):
        if self.profile_loading:return
        if self.profile_timer:self.root.after_cancel(self.profile_timer)
        self.profile_timer=self.root.after(500,self.flush_profile)

    def flush_profile(self):
        if self.profile_timer:
            self.root.after_cancel(self.profile_timer);self.profile_timer=None
        if self.provider_store is None:return
        try:
            self.provider_store.save(self.active_provider,self.current_ai_settings())
            self.config_status.set('已保存 ChatGPT 登录通道的模型选择；登录状态由本机 Codex CLI 管理。' if self.active_provider=='openai_chatgpt'
                                   else '已自动保存配置和API Key（当前Windows账户加密）。')
        except (ValueError,OSError) as exc:self.config_status.set('尚未保存：'+str(exc))

    def change_provider(self,event=None):
        identity=self.provider_ids[self.provider_box.current()]
        self.flush_profile();self.load_provider(identity)
        self.flush_profile()

    def add_provider(self):
        name=simpledialog.askstring('添加自定义模型商','填写名称，例如“我的中转接口”',parent=self.root)
        if name is None:return
        self.flush_profile()
        identity=self.provider_store.add_custom(name);self.load_provider(identity)

    def set_ai_status(self,message):
        if self.control.active not in ('run','jog'):self.status.set(message)
        self.ai_status.set(message)

    def sync_ai_buttons(self):
        if hasattr(self,'cancel_button'):
            if self.generating:self.cancel_button.pack(fill='x',pady=5)
            else:self.cancel_button.pack_forget()
        for name in ('ai_button','modify_button','undo_button','import_image_button','trajectory_button'):
            button=getattr(self,name,None)
            if button is not None and button.winfo_exists():
                enabled=not self.generating and not self.control.closing and 'settings' not in self.dirty_groups
                if name=='undo_button':enabled=enabled and bool(self.history)
                button.state(['!disabled'] if enabled else ['disabled'])

    def draw_generator_preview(self):
        self.preview()

    def save_history(self):
        path=self.control.data_dir/'作品历史.json';temp=path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.history,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(path)

    def undo_revision(self):
        if self.generating:raise ValueError('请先等待当前AI任务完成')
        if not self.history:raise ValueError('没有可撤回的上一版')
        previous=self.history[-1]
        from .lettering_size import compose_saved
        work=compose_saved(previous['input'],previous['scene'],self.control.setup,previous.get('glyph_source',self.graphics),previous.get('manual_layout'))
        work['generation']=previous.get('generation',{})
        if work.get('layout_recovery'):work['generation']['manual_layout']=copy.deepcopy(work.get('manual_layout'))
        self.history.pop()
        self.install_work(work,work.get('generation',{'mode':'undo'}),remember=False)
        self.sync_ai_buttons()
        self.poem_input.delete('1.0','end');self.poem_input.insert('1.0',work['input'])
        self.set_ai_status('已撤回上一版；可继续填写修改要求。')

    def generation_guard(self,operation='new'):
        try:
            if operation not in ('new','revise'):raise ValueError('AI操作类型不符')
            self.start_generation(revision=operation=='revise')
        except (ValueError,OSError) as exc:
            self.ai_status.set(str(exc));self.status.set(str(exc))

    def start_generation(self,settings=None,raw=None,transport=None,revision=False,instruction=None):
        if self.generating:raise ValueError('请先等待当前AI任务完成')
        if revision:
            source=self.candidate['scene'] if self.candidate else self.work.get('scene',{})
            if source.get('schema')=='poetry-import-scene/1':raise ValueError('导入图像请通过“导入图片 / SVG / GAP”重新转换；候选窗口也可选择“重新转换原图”')
        self.prepare_font(raw if raw is not None else self.editor_text())
        if 'settings' in self.dirty_groups:raise ValueError('请先应用速度与排版参数')
        raw=raw if raw is not None else self.poem_input.get('1.0','end').strip()
        text=poem_text(raw)
        glyphs=check_glyphs(text,self.graphics)
        layout_parameters(text,self.control.setup,glyphs)
        previous=None
        avoid=None
        previous_report=None
        from .text_flow import settings as flow_settings,DEFAULT as DEFAULT_FLOW
        flow=self.text_flow_controls.read() if hasattr(self,'text_flow_controls') else flow_settings()
        frame_alignment=self.text_flow_controls.read_frame_alignment() if hasattr(self,'text_flow_controls') else {}
        if revision:
            candidate=self.candidate if self.candidate and self.candidate['scene']['poem']==text else None
            if candidate:
                previous=copy.deepcopy(candidate['scene']);previous_report=copy.deepcopy(candidate['report'])
            else:
                if self.work.get('schema')!=SCHEMA or self.work['title']!=text:raise ValueError('请保留当前作品的诗句再修改配画；更换诗句请点击重新生成')
                previous=copy.deepcopy(self.work['scene']);previous_report=copy.deepcopy(self.work.get('generation',{}))
            instruction=instruction if instruction is not None else self.revision_input.get('1.0','end').strip()
            if not instruction or len(instruction)>2000:raise ValueError('请填写1–2000字修改要求')
        else:
            instruction=None
            if self.work.get('schema')==SCHEMA and self.work['title']==text and self.work['scene']['schema']!='poetry-import-scene/1':avoid=copy.deepcopy(self.work['scene'])
        from .lettering_size import validate_requested_flow,LetteringSizeError
        requested=previous_report.get('manual_layout',{}).get('text_flow',flow_settings()) if revision and previous_report else flow
        try:validate_requested_flow(text,self.control.setup,glyphs,requested)
        except LetteringSizeError as exc:
            self.sync_text_flow_controls();self.text_flow_controls.feedback.set(str(exc));raise
        if settings is not None:self.fill_ai_fields(settings)
        settings=settings or self.current_ai_settings()
        settings.endpoint()
        mode=MODES[self.generation_mode.get()]
        image_settings,vision_settings=self.workflow_settings()
        from .poetry_media import effective_roles
        image_settings,vision_settings=effective_roles(settings,image_settings,vision_settings)
        if mode=='image':image_settings.endpoint();vision_settings.endpoint()
        self.save_workflow_settings()
        if self.provider_store:self.provider_store.save(self.active_provider,settings)
        self.job_id+=1;job=self.job_id
        self.ai_cancel=threading.Event();cancel=self.ai_cancel;self.generating=True
        self.sync_ai_buttons()
        self.update_controls();self.set_ai_status('修改当前画作：结合题字布局调整配画。' if revision else '全新生成：根据诗句和题字占位创作整幅书画。')
        if mode=='text':
            self.set_ai_status('4.2文字方案：仅修改选定画作，保留正文和画框。' if revision else '4.2文字方案：直接创作整幅配画，正文按本地字体排版。')
        elif mode=='moxing2':
            self.set_ai_status('墨行 AI 2.0：依据修改要求调整当前墨行配画。' if revision else '墨行 AI 2.0：生成曲线配画，正文按本地字体排版。')
        source_snapshot='builtin' if self.graphics.resolve()==self.builtin_graphics.resolve() else str(self.graphics.resolve())
        snapshot=copy.deepcopy(self.control.setup);began=time.monotonic()
        detail_mm=self.workflow_store.value['detail_mm']
        moxing_complexity=self.workflow_store.value['moxing_complexity']
        design=composition_context(text,snapshot,glyphs) if previous is None or previous['schema']==INTEGRATED_SCENE_SCHEMA else None
        if design is not None:
            from .poetry import integrated_frame
            design['paper_scale']=integrated_frame(layout_parameters(text,snapshot,glyphs))[2]
        if mode in ('text','moxing2') and (previous is None or previous['schema']=='poetry-scene/1'):
            from .text_v42 import paper_context
            design=paper_context(text,layout_parameters(text,snapshot,glyphs))
        def worker():
            try:
                scene,report=generate_scene(raw,settings,cancel,lambda m:self.ai_events.put((job,'progress',m)),transport=transport,previous_scene=previous,instruction=instruction,avoid_scene=avoid,design_context=design,mode=mode,image_settings=image_settings if mode=='image' else None,vision_settings=vision_settings if mode=='image' else None,previous_report=previous_report,detail_mm=detail_mm,moxing_complexity=moxing_complexity)
                if cancel.is_set():raise ValueError('已取消生成')
                report['glyph_source']=source_snapshot
                if revision and previous_report and previous_report.get('manual_layout'):
                    report['manual_layout']=copy.deepcopy(previous_report['manual_layout'])
                elif not revision and flow!=DEFAULT_FLOW:
                    report['manual_layout']={'schema':'poetry-manual-layout/1','text_flow':copy.deepcopy(flow)}
                if not revision and any(frame_alignment.values()):
                    report.setdefault('manual_layout',{'schema':'poetry-manual-layout/1'})['text_frame']=copy.deepcopy(frame_alignment)
                report['generation_seconds']=round(time.monotonic()-began,3)
                if report['generation_seconds']>=report.get('deadline_seconds',1200):raise ValueError('总生成时间超过本次限时，未采用本次结果')
                self.ai_events.put((job,'done',(raw,scene,report,began,cancel)))
            except Exception as exc:
                # Provider bodies/tracebacks may contain credentials; show only
                # our own validated ValueErrors and a generic unexpected error.
                message=str(exc) if isinstance(exc,ValueError) else '生成失败，请检查接口返回格式'
                if settings.api_key:message=message.replace(settings.api_key,'[已隐藏]')
                self.ai_events.put((job,'error',message))
        try:threading.Thread(target=worker,daemon=True).start()
        except Exception:
            self.generating=False;self.sync_ai_buttons();self.update_controls();raise

    def install_work(self,work,report=None,remember=True):
        target=self.control.data_dir/('生成_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
        save_bundle(work,target,report)
        latest=self.control.data_dir/'生成作品.json';temp=latest.with_suffix('.tmp')
        temp.write_text(json.dumps(work,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(latest)
        if remember and self.work.get('schema')==SCHEMA:
            self.history.append({'glyph_source':self.work.get('glyph_source',str(self.graphics)), 'input':self.work['input'],'scene':copy.deepcopy(self.work['scene']),'generation':copy.deepcopy(self.work.get('generation',{})),'manual_layout':copy.deepcopy(self.work.get('manual_layout'))});self.history=self.history[-20:]
        self.save_history()
        self.work=work;self.sync_text_flow_controls();self.last_bundle=target;self.kind.set('完整书画');self.preview()
        if self.control.active!='run':self.execution=None;self.preview()
        if not getattr(self,'preserve_live_editor',False):
            state=str(self.poem_input.cget('state'));self.poem_input.configure(state='normal')
            self.poem_input.delete('1.0','end');self.poem_input.insert('1.0',work['input'])
            self.poem_input.edit_modified(False)
            self.poem_input.configure(state=state)
        self.status.set('已生成：'+work['title']+' · '+str(len(work['strokes']))+'笔，已保存。')
        self.draw_generator_preview()
        return target

    def tick(self):
        self.poll_codex_models()
        self.sync_z_status()
        while True:
            try:job,kind,value=self.ai_events.get_nowait()
            except queue.Empty:break
            if job!=self.job_id:continue
            if kind=='progress':
                self.set_ai_status(value)
                continue
            try:
                if kind=='done':
                    raw,scene,report,began,cancel=value
                    if cancel.is_set() or self.control.closing:
                        self.status.set('已取消生成，保留原作品。')
                    else:
                        # Hardware coordinates never enter the AI request. Refit
                        # against the currently applied layout when it changes.
                        elapsed=round(time.monotonic()-began,3)
                        report.update(generation_seconds=elapsed,within_10_minutes=elapsed<600,within_budget=elapsed<1200)
                        self.stage_candidate(raw,scene,report)
                else:
                    self.set_ai_status(value+'；保留原作品，可重试。')
            except Exception as exc:self.set_ai_status('处理生成结果失败：'+str(exc)+'；可以重试。')
            finally:
                self.generating=False;self.sync_ai_buttons();self.update_controls()
        super().tick()

    def import_scene(self):
        path=filedialog.askopenfilename(parent=self.root,title='导入AI构图JSON（包含原样诗句）',filetypes=[('构图 JSON','*.json')])
        if not path:return
        if self.generating:self.cancel_generation()
        scene=json.loads(Path(path).read_text(encoding='utf-8'))
        layout_path=Path(path).parent/'手动布局.json'
        manual=json.loads(layout_path.read_text('utf-8')) if layout_path.exists() else None
        work=compose(scene.get('poem',''),scene,self.control.setup,self.graphics,manual)
        self.install_work(work,{'mode':'imported_scene','online_ai_verified':False})

    def export_artwork(self):
        if self.work.get('schema')!=SCHEMA:raise ValueError('请先生成诗句书画或导入构图')
        folder=filedialog.askdirectory(parent=self.root,title='导出完整书画')
        if folder:
            self.reflow_current()
            work=compose(self.work['input'],self.work['scene'],self.control.setup,self.work.get('glyph_source',self.graphics),self.work.get('manual_layout'))
            save_bundle(work,folder,copy.deepcopy(self.work.get('generation',{'mode':'reexport'})))
            self.status.set('预览和纸面轨迹已导出：'+folder)

    def export_gcode(self):
        if self.work.get('schema')!=SCHEMA:raise ValueError('请先生成诗句书画')
        if self.dirty:raise ValueError('请先应用修改的参数')
        self.control.setup.validate(self.control.link.snapshot(),self.control.link.generation)
        folder=filedialog.askdirectory(parent=self.root,title='导出已标定的机器轨迹')
        if not folder:return
        self.reflow_current()
        work=copy.deepcopy(self.work)
        profiles=self.brush_profiles(work);brush=copy.deepcopy(self.brush_profile)
        def operation():
            state=self.control.link.capture()
            self.check_z_run(state,self.control.link.generation,'write')
            program=export_machine_bundle(work,self.control.setup,state,self.control.link.generation,self.graphics,folder,self.z_reference,profiles,brush)
            self.control.emit('notice',f'已导出G-code与带回读检查点的执行轨迹。理想实写时间{program["ideal_seconds"]/60:.1f}分钟，另计。')
        self.control.submit('export',operation)

    def import_setup(self,path=None):
        path=path or filedialog.askopenfilename(parent=self.root,title='选择旧工作台的“位置与笔高.json”',filetypes=[('工作台设置','*.json')])
        if not path:return
        setup=poetry_setup(Setup.load(path));setup.validate_layout()
        setup.fixed_ink_layout=True;setup.configure_fixed_ink()
        source=Path(path).parent
        if (source/'Z轴设置.json').exists() or (source/'Z顶部参考.json').exists():
            z=BottomReference.load_or_migrate(source/'Z轴设置.json',setup,source/'Z顶部参考.json')
            self.z_reference.__dict__.update(z.__dict__);self.z_reference.save(self.z_file)
        self.z_reference.invalidate()
        self.control.setup=setup;self.control.save_setup();self.sync_fields();self.update_controls()
        self.status.set('已导入设置。连接前手动移至机器左上角，连接后自动采用固定布局；笔高采用底部相对毫米数。')

    def close(self):
        workspace=getattr(self,'trajectory_workspace',None)
        if workspace is not None:workspace.close()
        self.flush_profile()
        self.cancel_generation()
        super().close()


    def check_codex_login(self):
        from .codex_provider import login_status
        login_status()
        self.config_status.set('本机 Codex CLI 已使用 ChatGPT 登录；实际模型和用量是否可用以完成一次生成请求为准。')
        self.refresh_codex_models(force=True)

    def begin_codex_login(self):
        from .codex_provider import start_login
        start_login()
        self.config_status.set('请在新打开的终端和浏览器完成 ChatGPT 登录，然后点击“检查本机 ChatGPT 登录”。')

    def refresh_codex_models(self,force=False):
        if self.active_provider!='openai_chatgpt' or self.control.closing:return
        if self.model_refreshing:
            if force:self.model_refresh_pending=True
            return
        self.model_refreshing=True;self.model_list_status.set('正在从本机 Codex 获取模型列表…')
        def worker():
            try:
                from .codex_provider import list_models
                self.model_events.put((True,list_models(self.control.data_dir,30)))
            except Exception as exc:
                self.model_events.put((False,str(exc) if isinstance(exc,ValueError) else 'Codex 模型列表获取失败'))
        threading.Thread(target=worker,daemon=True).start()

    def poll_codex_models(self):
        while True:
            try:ok,value=self.model_events.get_nowait()
            except queue.Empty:break
            self.model_refreshing=False
            if ok:
                self.codex_catalog=value
                try:
                    self.catalog_path.parent.mkdir(parents=True,exist_ok=True)
                    temporary=self.catalog_path.with_suffix('.tmp')
                    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');temporary.replace(self.catalog_path)
                except OSError:pass
                if self.active_provider=='openai_chatgpt':
                    models=value['models'];ids=[m['model'] for m in models]
                    if ids and not self.api_model.get().strip():
                        self.api_model.set(next((m['model'] for m in models if m.get('isDefault')),ids[0]))
                    if hasattr(self,'model_box') and self.model_box.winfo_exists():self.model_box.configure(values=ids)
                    self.model_list_status.set(f'已获取 {len(ids)} 个 Codex 模型；当前选择保留，实际调用确认权限。')
            elif self.active_provider=='openai_chatgpt':
                self.model_list_status.set('获取失败：'+value+'；保留当前选择和上次列表。')
            if self.model_refresh_pending:
                self.model_refresh_pending=False;self.refresh_codex_models()


from .studio_ui import StudioUI


class PoetryWorkbench(StudioUI, LegacyPoetryWorkbench):
    """Public desktop entry point with the v1.4 presentation layer."""
