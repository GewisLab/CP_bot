"""Reproducible selective integration; never writes into the donor versions."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DONOR = ROOT.parents[1] / '测试v5.10.1' / '源码'


def read(path):
    return path.read_text(encoding='utf-8-sig')


def write(path, text):
    path.write_text(text, encoding='utf-8')


def extract(path, name, cls=None):
    text = read(path)
    tree = ast.parse(text)
    nodes = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls).body if cls else tree.body
    node = next(n for n in nodes if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name)
    return '\n'.join(text.splitlines()[node.lineno-1:node.end_lineno])


def replace_node(path, name, donor, cls=None):
    old = extract(path, name, cls)
    write(path, read(path).replace(old, donor, 1))


ai = ROOT / 'writer3/poetry_ai.py'
replace_node(ai, 'AISettings', extract(DONOR / 'writer3/poetry_ai.py', 'AISettings'))
media = ROOT / 'writer3/poetry_media.py'
replace_node(media, 'ImageSettings', extract(DONOR / 'writer3/poetry_media.py', 'ImageSettings'))
write(media, read(media) + '\n\n' + extract(DONOR / 'writer3/poetry_media.py', 'effective_roles') + '\n')
# Image decoding, prompts and tracing stay at the original 5.5.3 baseline.
# Route both normal callers and the command-line entry through the same transport.
workflow = ROOT / 'writer3/poetry_workflow.py'
text = read(workflow)
needle = '    text=poem_text(raw);settings.endpoint();transport=transport or _request;detail_mm=detail_value(detail_mm)'
replacement = '''    from .poetry_media import effective_roles
    image_settings,vision_settings=effective_roles(settings,image_settings,vision_settings)
    if settings.auth_mode=='codex_cli' and transport is None:
        from .codex_provider import CodexTransport
        transport=CodexTransport(cancel)
    if settings.auth_mode=='codex_cli' and image_transport is None:
        image_transport=getattr(transport,'image_request',None)
    text=poem_text(raw);settings.endpoint();transport=transport or _request;detail_mm=detail_value(detail_mm)'''
assert needle in text
write(workflow, text.replace(needle, replacement, 1))

app = ROOT / 'writer3/poetry_app.py'
donor_app = DONOR / 'writer3/poetry_app.py'
for name in ('current_ai_settings', 'load_provider', 'flush_profile'):
    replace_node(app, name, extract(donor_app, name, 'PoetryWorkbench'), 'PoetryWorkbench')
extra = '\n\n'.join(extract(donor_app, name, 'PoetryWorkbench') for name in
                    ('check_codex_login','begin_codex_login','refresh_codex_models','poll_codex_models'))
write(app, read(app) + '\n\n' + extra + '\n')
text = read(app).replace('class PoetryWorkbench(WorkflowUI,Workbench):',
                        'from .v12_features import VersionFeatures\n\n\nclass PoetryWorkbench(VersionFeatures,WorkflowUI,Workbench):')
text = text.replace('        self.graphics=Path(graphics);', '        self.initialize_features(data_dir,graphics)\n        self.graphics=Path(graphics);',1)
text = text.replace("root.title('书画工作台 · 测试 v5.5.3 · 写意白描')", "root.title('书画工作台 · 正式版 v1.2 · v5.5.3 图像作画')")
text = text.replace('        build_creation(self)', '        build_creation(self)\n        self.build_font_controls()',1)
text = text.replace('        self.sync_z_status()\n        while True:', '        self.poll_codex_models()\n        self.sync_z_status()\n        while True:',1)
text = text.replace('self.work=compose(previous[\'input\'],previous[\'scene\'],self.control.setup,self.graphics)', "self.work=compose(previous['input'],previous['scene'],self.control.setup,previous.get('glyph_source',self.graphics))")
text = text.replace('        super().run(action)', '        self.run_with_brush(action)',1)
text = text.replace("        if self.work.get('schema')==SCHEMA and kind!='test':\n            return paths_for(self.work,self.control.setup,self.graphics,single=kind=='single')", "        if self.work.get('schema')==SCHEMA and kind!='test':\n            self.reflow_current()\n            return paths_for(self.work,self.control.setup,self.work.get('glyph_source',self.graphics),single=kind=='single')")
text = text.replace("        if self.generating:raise ValueError('请先等待当前AI任务完成')\n        if 'settings'", "        if self.generating:raise ValueError('请先等待当前AI任务完成')\n        self.prepare_font(raw if raw is not None else self.editor_text())\n        if 'settings'",1)
text = text.replace("        image_settings,vision_settings=self.workflow_settings()\n", "        image_settings,vision_settings=self.workflow_settings()\n        from .poetry_media import effective_roles\n        image_settings,vision_settings=effective_roles(settings,image_settings,vision_settings)\n",1)
text = text.replace('        snapshot=copy.deepcopy(self.control.setup);began=time.monotonic())', '        snapshot=copy.deepcopy(self.control.setup);began=time.monotonic())')
text = text.replace('        snapshot=copy.deepcopy(self.control.setup);began=time.monotonic()','        source_snapshot=str(self.graphics.resolve())\n        snapshot=copy.deepcopy(self.control.setup);began=time.monotonic()',1)
text = text.replace("                report['generation_seconds']=round(time.monotonic()-began,3)", "                report['glyph_source']=source_snapshot\n                report['generation_seconds']=round(time.monotonic()-began,3)",1)
text = text.replace("compose(self.work['input'],self.work['scene'],self.control.setup,self.graphics)","compose(self.work['input'],self.work['scene'],self.control.setup,self.work.get('glyph_source',self.graphics))")
text = text.replace("compose(previous['input'],previous['scene'],self.control.setup,self.graphics)","compose(previous['input'],previous['scene'],self.control.setup,previous.get('glyph_source',self.graphics))")
text = text.replace("self.history.append({'input':self.work['input'],", "self.history.append({'glyph_source':self.work.get('glyph_source',str(self.graphics)), 'input':self.work['input'],")
text = text.replace('folder,self.z_reference)', 'folder,self.z_reference,self.brush_profiles(work),self.brush_profile)',1)
write(app,text)

ui = ROOT / 'writer3/poetry_workflow_ui.py'
replace_node(ui, 'build_role_settings', extract(DONOR / 'writer3/poetry_workflow_ui.py', 'build_role_settings'))
write(ui, read(ui) + '\n\n' + extract(DONOR / 'writer3/poetry_workflow_ui.py','update_role_route','WorkflowUI') + '\n')
text = read(ui)
text = text.replace('work=compose(raw,scene,self.control.setup,self.graphics)', "work=compose(raw,scene,self.control.setup,report.get('glyph_source',self.graphics))")
text = text.replace("'input':raw,'scene':scene,'report':report", "'input':raw,'scene':scene,'glyph_source':report.get('glyph_source',str(self.graphics)),'report':report")
text = text.replace("check_glyphs(value['scene']['poem'],self.graphics)","check_glyphs(value['scene']['poem'],value.get('glyph_source',self.graphics))")
text = text.replace("compose(value['input'],value['scene'],self.control.setup,self.graphics)","compose(value['input'],value['scene'],self.control.setup,value.get('glyph_source',self.graphics))")
write(ui,text)

layout = ROOT / 'writer3/layout.py'
replace_node(layout,'open_settings',extract(DONOR / 'writer3/layout.py','open_settings'))
text = read(layout).replace('    app.config_status = tk.StringVar(root)','    app.model_list_status = tk.StringVar(root,value="选择 Codex 后自动读取模型列表")\n    app.config_status = tk.StringVar(root)')
write(layout,text)

poetry = ROOT / 'writer3/poetry.py'
text = read(poetry)
text = text.replace('    glyphs = glyph_library(str(Path(graphics).resolve()))', "    if Path(graphics).suffix.lower()=='.gfont':\n        from .gfont_source import load,glyphs_for\n        return glyphs_for(text,load(graphics))\n    glyphs = glyph_library(str(Path(graphics).resolve()))",1)
text = text.replace("'scene':copy.deepcopy(scene),'glyphs':metadata", "'glyph_source':str(Path(graphics).resolve()),'scene':copy.deepcopy(scene),'glyphs':metadata")
text = text.replace("work = compose(work['input'],work['scene'],setup,graphics)","work = compose(work['input'],work['scene'],setup,work.get('glyph_source',graphics))")
text = text.replace("def export_machine_bundle(work, setup, state, generation, graphics, folder, z_reference=None):", "def export_machine_bundle(work, setup, state, generation, graphics, folder, z_reference=None,stroke_profiles=None,brush_profile=None):")
text = text.replace("build_program(setup,state,generation,paths,'write',z_reference)","build_program(setup,state,generation,paths,'write',z_reference,stroke_profiles,brush_profile)")
text = text.replace("'ink':program['ink'],", "'ink':program['ink'],'brush':program.get('brush',{}),")
write(poetry,text)

entry = ROOT / 'poetry_workbench.py'
text = read(entry).replace("description='书画工作台 v5：创作、预览与机器控制'", "description='书画工作台 正式版v1.2：v5.5.3图像作画与gfont'")
text = text.replace("if (ROOT/'.vendor').exists():sys.path.insert(0,str(ROOT/'.vendor'))", "for vendor in ('.vendor','.vendor_v55'):\n    if (ROOT/vendor).exists():sys.path.insert(0,str(ROOT/vendor))")
text = text.replace("parser.add_argument('--data-dir');", "parser.add_argument('--gfont',help='使用指定gfont原形字库');parser.add_argument('--version',action='store_true');parser.add_argument('--data-dir');")
text = text.replace("    graphics=ROOT/'data/graphics.txt'", "    if args.version:print('1.2.0');return\n    graphics=Path(args.gfont) if args.gfont else ROOT/'data/graphics.txt'")
text = text.replace("profile['max_output_tokens'])", "profile['max_output_tokens'],'codex_cli' if profile['base_url']=='codex-cli://local' else 'api_key')")
text = text.replace("root,ROOT/'writer_data/artwork.json',args.data_dir or default_records(base),ROOT/'data/graphics.txt'", "root,ROOT/'writer_data/artwork.json',args.data_dir or default_records(base),graphics")
write(entry,text)
print('Selective integration complete')
