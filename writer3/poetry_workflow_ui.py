"""Candidate isolation and model role UI, without touching motion control."""
from __future__ import annotations

import copy
import io
import json
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk

from .poetry import compose,save_bundle,flatten_path
from .poetry_ai import AISettings
from .poetry_media import ImageSettings,WorkflowStore


MODES={'文字矢量':'text','图像转线':'image','墨行矢量':'moxing2'}


def build_controls(app,creative):
    app.workflow_store=WorkflowStore(app.control.data_dir/'创作流程设置.json')
    app.detail_mm=tk.StringVar(app.root,value=str(app.workflow_store.value['detail_mm']))
    app.generation_mode=tk.StringVar(app.root,value=next(k for k,v in MODES.items() if v==app.workflow_store.value.get('mode','text')))
    app.role_vars={}
    for role in ('image','vision'):
        settings=app.workflow_store.settings(role)
        fields=('base_url','model','api_key','size','quality') if role=='image' else ('base_url','model','api_key')
        app.role_vars[role]={k:tk.StringVar(app.root,value=getattr(settings,k)) for k in fields}
    app.image_edits=tk.BooleanVar(app.root,value=app.workflow_store.settings('image').edits)
    app.candidate=None;app.candidate_window=None
    label=ttk.Label(creative,text='生成方案');label.pack(fill='x',before=app.ai_button,pady=(3,0))
    app.mode_box=ttk.Combobox(creative,textvariable=app.generation_mode,values=list(MODES),state='readonly',width=22)
    app.mode_box.pack(fill='x',before=app.ai_button,pady=(3,8))
    app.mode_box.bind('<<ComboboxSelected>>',lambda e:app.guard(app.save_workflow_settings))
    ttk.Label(creative,text='纯文字：4.2 整幅线描\n图像：5.5.3 画稿转线\n墨行 AI 2.0：曲线配画',wraplength=230,style='Muted.TLabel').pack(fill='x',before=app.ai_button,pady=(0,6))
    app.moxing_complexity=tk.StringVar(app.root,value=app.workflow_store.value['moxing_complexity'])
    app.moxing_options=ttk.Frame(creative)
    ttk.Label(app.moxing_options,text='墨行生图细节').pack(anchor='w')
    app.moxing_complexity_box=ttk.Combobox(app.moxing_options,textvariable=app.moxing_complexity,values=('简练','标准','细致'),state='readonly',width=22)
    app.moxing_complexity_box.pack(fill='x',pady=(3,6))
    app.moxing_complexity_box.bind('<<ComboboxSelected>>',lambda e:app.guard(app.save_workflow_settings))
    app.update_moxing_options()
    app.candidate_button=ttk.Button(creative,text='查看候选 / 采用…',command=lambda:app.guard(app.show_candidate))
    app.candidate_button.pack(fill='x',pady=(5,0));app.candidate_button.state(['disabled'])
    app.import_image_button=ttk.Button(creative,text='导入图片 / SVG / GAP…',command=lambda:app.guard(app.import_image))
    app.import_image_button.pack(fill='x',pady=(5,0))


def build_role_settings(app,panel):
    ttk.Separator(panel).pack(fill='x',pady=12)
    ttk.Label(panel,text='图像生成与视觉检查',style='Title.TLabel').pack(anchor='w')
    app.role_route_status=tk.StringVar(app.root)
    ttk.Label(panel,textvariable=app.role_route_status,wraplength=550).pack(fill='x',pady=6)
    app.entry(panel,'配画最小细节（mm）',app.detail_mm,12)
    ttk.Label(panel,text='两种方案共用。先按1.2 mm试画；增大可减少碎笔与密线，实际值按笔触调整。正文不受影响。',wraplength=550).pack(fill='x',pady=4)
    app.entry(panel,'画稿尺寸',app.role_vars['image']['size'],20)
    app.entry(panel,'画稿质量（可留空）',app.role_vars['image']['quality'],20)
    app.role_api_box=ttk.Frame(panel)
    for role,title in (('image','图像生成 API'),('vision','视觉检查 API')):
        box=ttk.LabelFrame(app.role_api_box,text=title,padding=8);box.pack(fill='x',pady=6)
        for key,label in (('base_url','API Base URL'),('model','模型 ID'),('api_key','API Key')):
            row=ttk.Frame(box);row.pack(fill='x',pady=2);ttk.Label(row,text=label).pack(side='left')
            ttk.Entry(row,textvariable=app.role_vars[role][key],width=42,show='●' if key=='api_key' else '').pack(side='right')
        if role=='image':
            ttk.Checkbutton(box,text='服务支持 /images/edits 编辑接口',variable=app.image_edits).pack(anchor='w')
    app.role_save_button=ttk.Button(panel,text='应用并保存创作配置',command=lambda:app.guard(app.save_workflow_settings))
    app.role_save_button.pack(fill='x',pady=8)
    app.update_role_route()


class WorkflowUI:
    def update_moxing_options(self):
        self.moxing_options.pack_forget()
        if MODES[self.generation_mode.get()]=='moxing2':
            self.moxing_options.pack(fill='x',pady=5)

    def workflow_settings(self):
        image=ImageSettings(**{k:v.get().strip() for k,v in self.role_vars['image'].items()},edits=self.image_edits.get())
        vision=AISettings(**{k:v.get().strip() for k,v in self.role_vars['vision'].items()})
        return image,vision

    def save_workflow_settings(self):
        image,vision=self.workflow_settings()
        self.workflow_store.save(MODES[self.generation_mode.get()],image,vision,self.detail_mm.get(),self.moxing_complexity.get())
        self.update_moxing_options()
        self.set_ai_status('生成方案与图像 / 视觉配置已保存；密钥由当前Windows账户加密。')

    def stage_candidate(self,raw,scene,report):
        folder=self.control.data_dir/('候选_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
        folder.mkdir(parents=True)
        report['generation_seconds']=max(report.get('generation_seconds',0),report.get('ai_seconds',0))
        report['within_budget']=report['generation_seconds']<=report.get('deadline_seconds',1200)
        report['within_10_minutes']=report['generation_seconds']<600
        if report.get('generation_mode')=='text' and not report['within_budget']:
            quality=report.setdefault('quality',{})
            quality.update(adoptable=False,passed=False)
            quality.setdefault('issues',[]).append({'code':'generation_timeout','severity':'blocking',
                'message':'本次文本生成超出限时，保留草稿供查看，不可采用','bounds':None,'paths':[]})
        try:
            work=compose(raw,scene,self.control.setup,report.get('glyph_source',self.graphics),report.get('manual_layout'))
            save_bundle(work,folder,report)
        except ValueError as exc:
            # Keep invalid drawing inspectable, but never install it as executable.
            report.setdefault('quality',{}).update(adoptable=False,passed=False)
            report['quality'].setdefault('issues',[]).append({'code':'layout','severity':'blocking','message':str(exc),'bounds':None,'paths':[]})
            self.persist_draft_assets(folder,report)
        value={'input':raw,'scene':scene,'glyph_source':report.get('glyph_source',str(self.graphics)),'report':report,'folder':str(folder.resolve())}
        (folder/'候选.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
        latest=self.control.data_dir/'候选作品.json';tmp=latest.with_suffix('.tmp')
        tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(latest)
        self.candidate=value;self.candidate_button.state(['!disabled'])
        self.set_ai_status('候选已保存；请查看画稿与轨迹，可继续修改或主动采用。')
        self.show_candidate()

    @staticmethod
    def persist_draft_assets(folder,report):
        assets=report.pop('_assets_bytes',{})
        if assets:
            report['assets']={}
            for kind,data in assets.items():
                from .image_import import asset_filename
                p=folder/asset_filename(kind);p.write_bytes(data);report['assets'][kind]=str(p.resolve())

    def restore_candidate(self):
        path=self.control.data_dir/'候选作品.json'
        if path.exists():
            try:
                value=json.loads(path.read_text(encoding='utf-8'))
                if all(k in value for k in ('input','scene','report')):
                    self.candidate=value;self.candidate_button.state(['!disabled'])
            except (ValueError,OSError):pass

    def show_candidate(self):
        if not self.candidate:raise ValueError('当前没有候选草稿')
        if self.candidate_window and self.candidate_window.winfo_exists():self.candidate_window.destroy()
        window=self.candidate_window=tk.Toplevel(self.root);window.title('候选画作 · 尚未采用');window.geometry('1000x790+120+40')
        window.transient(self.root);window.lift()
        toolbar=ttk.Frame(window,padding=8);toolbar.pack(fill='x')
        ttk.Button(toolbar,text='采用此候选',command=lambda:self.guard(self.adopt_candidate)).pack(side='left',padx=4)
        if self.candidate['scene']['schema']=='poetry-import-scene/1':
            ttk.Button(toolbar,text='重新转换原图…',command=lambda:self.guard(self.reconvert_candidate)).pack(side='left',padx=4)
        else:
            ttk.Button(toolbar,text='按左侧修改要求继续修改',command=lambda:self.guard(lambda:self.start_generation(revision=True))).pack(side='left',padx=4)
        ttk.Button(toolbar,text='丢弃',command=lambda:self.guard(self.discard_candidate)).pack(side='left',padx=4)
        quality=self.candidate['report'].get('quality',{})
        caption=('自动检查未发现明确问题' if quality.get('checked')=='geometry_and_vision' else '路径检查通过，造型请看图复核') if quality.get('passed') else ('存在待复核问题，可查看后采用' if quality.get('adoptable') else '未满足执行约束，须修复后采用')
        ttk.Label(toolbar,text=caption).pack(side='right')
        book=ttk.Notebook(window);book.pack(fill='both',expand=True,padx=8)
        editor=self.build_candidate_editor(book)
        if editor is not None:book.add(editor,text='完整书画 / 拖动布局')
        images=self.candidate_images()
        self.candidate_photos=[]
        from PIL import Image,ImageTk
        for title,im in images:
            if editor is not None and title=='完整书画轨迹':continue
            frame=ttk.Frame(book);book.add(frame,text=title)
            # Full picture and explicit enlarged view preserve reviewable details.
            canvas=tk.Canvas(frame,bg='#f7f7f1');canvas.pack(fill='both',expand=True)
            im.thumbnail((940,590),Image.Resampling.LANCZOS);photo=ImageTk.PhotoImage(im);self.candidate_photos.append(photo)
            canvas.create_image(470,4,image=photo,anchor='n')
        text=tk.Text(window,height=5,wrap='word');text.pack(fill='x',padx=8,pady=5)
        issues=quality.get('issues',[])
        text.insert('1.0','\n'.join(f'• {i.get("message","")}'+(f' · 位置 {i["bounds"]}' if i.get('bounds') else '') for i in issues) or '自动检查未发现明确问题。艺术表现仍请结合实际轨迹预览判断。')
        text.configure(state='disabled')

    def candidate_images(self):
        from PIL import Image,ImageDraw
        value=self.candidate;scene=value['scene'];context=self.current_candidate_context(value)
        size=(1000,1800 if scene['schema']=='poetry-scene/2' else 600)
        trajectory=Image.new('RGB',size,'white');draw=ImageDraw.Draw(trajectory)
        for path in scene.get('paths',[]):
            try:draw.line([tuple(p) for p in flatten_path(path['commands'],.1)],fill='black',width=2)
            except (ValueError,IndexError,TypeError):continue
        for region in (context or {}).get('text_regions',[]):
            draw.rectangle(region['bounds'],outline='#94aa9d',width=2)
            draw.text((region['bounds'][0],region['bounds'][1]),region['char'],fill='#6c7c73')
        for issue in value['report'].get('quality',{}).get('issues',[]):
            if issue.get('bounds') and len(issue['bounds'])==4:draw.rectangle(issue['bounds'],outline='#d65b3c',width=3)
            for i in issue.get('paths',[]):
                if 0<=i<len(scene.get('paths',[])):
                    draw.line([tuple(p) for p in flatten_path(scene['paths'][i]['commands'],.1)],fill='#d65b3c',width=3)
        images=[('配画轨迹 / 问题位置',trajectory.copy())]
        complete=Path(value.get('folder',''))/'作品预览.png'
        if complete.is_file():
            with Image.open(complete) as im:images.insert(0,('完整书画轨迹',im.convert('RGB')))
        assets=value['report'].get('assets',{})
        for kind,title in (('binary_before','去杂点前黑白图'),('binary','识别与去杂点结果')):
            path=assets.get(kind)
            if path and Path(path).is_file():
                with Image.open(path) as im:images.append((title,im.convert('RGB')))
        source=assets.get('source')
        if source and Path(source).exists():
            with Image.open(source) as im:original=im.convert('RGB')
            source_title=(value['report']['source_format'].upper()+'路径预览' if value['report'].get('source_format') in ('svg','gap') else '导入原图') if value['report'].get('mode')=='local_image_import' else '原始白描画稿'
            images.insert(0,(source_title,original.copy()))
            left=original.copy();left.thumbnail((500,900));right=trajectory.copy();right.thumbnail((500,900))
            comparison=Image.new('RGB',(1000,920),'white');comparison.paste(left,(0,20));comparison.paste(right,(500,20));images.append(('画稿 / 轨迹对照',comparison))
        # Detail review has a larger on-screen scale than a full-height image.
        points=[p for path in scene.get('paths',[]) for p in flatten_path(path['commands'],.05)]
        if points:
            box=[min(p[0] for p in points),min(p[1] for p in points),max(p[0] for p in points),max(p[1] for p in points)]
            images.append(('配画放大',trajectory.crop((max(0,box[0]-10),max(0,box[1]-10),min(size[0],box[2]+10),min(size[1],box[3]+10)))))
        return images

    def current_candidate_context(self,value):
        from .poetry import composition_context,check_glyphs
        if value['scene']['schema']!='poetry-scene/2':return None
        return composition_context(value['scene']['poem'],self.control.setup,check_glyphs(value['scene']['poem'],value.get('glyph_source',self.graphics)))

    def adopt_candidate(self):
        if self.generating:raise ValueError('请等待生成或取消后再采用')
        if not self.candidate:raise ValueError('没有候选')
        value=self.candidate
        if not value['report'].get('quality',{}).get('adoptable',False):raise ValueError('候选未满足执行约束，请先修复')
        work=compose(value['input'],value['scene'],self.control.setup,value.get('glyph_source',self.graphics),value.get('manual_layout',value['report'].get('manual_layout')))
        self.install_work(work,copy.deepcopy(value['report']))
        self.discard_candidate();self.set_ai_status('已采用候选画作；机器任务仍使用各自启动时的轨迹。')

    def discard_candidate(self):
        if self.generating:raise ValueError('请先取消或等待生成完成')
        self.candidate=None;self.candidate_button.state(['disabled'])
        path=self.control.data_dir/'候选作品.json'
        if path.exists():path.unlink()
        if self.candidate_window and self.candidate_window.winfo_exists():self.candidate_window.destroy()
        self.candidate_window=None


    def update_role_route(self):
        if self.active_provider=='openai_chatgpt':
            self.role_api_box.pack_forget()
            self.role_route_status.set('文字、图像生成和视觉检查统一使用上方选定的 Codex 模型与当前登录账户，无需配置图像或视觉 API。图像由 Codex 内置图像工具生成。')
        else:
            self.role_api_box.pack(fill='x',pady=6,before=self.role_save_button)
            self.role_route_status.set('当前模型商使用下方独立图像与视觉 API；密钥按当前 Windows 账户加密保存。')
