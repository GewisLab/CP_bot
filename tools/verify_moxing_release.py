"""Inspect shipped bytecode and exercise source/frozen CLI with a local HTTP fixture."""
import copy
import hashlib
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import types
from pathlib import Path

from PyInstaller.archive.readers import CArchiveReader

source=Path(__file__).resolve().parents[1];root=source.parent
sys.path.insert(0,str(source))
from writer3 import moxing2_engine as engine
from writer3.moxing2_testing import fixture
from writer3.poetry_ai import AISettings
from writer3.poetry_providers import ProviderStore
from writer3.manual_layout import apply_layout,drag_state
from writer3.poetry import poetry_setup,save_bundle

manifest=json.loads((root/'release.json').read_text('utf-8'))
target=root/manifest['verification_dir']
exe=root/'发布'/manifest['exe_name']
old=root/'发布/BrushPoetry_v1.2.1.exe'
archive=CArchiveReader(exe);pyz=archive.open_embedded_archive('PYZ.pyz')
baseline=CArchiveReader(old).open_embedded_archive('PYZ.pyz')

def signature(code):
    return (code.co_code,code.co_names,code.co_varnames,
            tuple(signature(c) if isinstance(c,types.CodeType) else c for c in code.co_consts))

def functions(code):
    return {c.co_name:c for c in code.co_consts if isinstance(c,types.CodeType)}

compiled=compile((source/'writer3/moxing2_engine.py').read_text('utf-8'),'<engine>','exec')
embedded=pyz.extract('writer3.moxing2_engine')
before=functions(baseline.extract('writer3.poetry_workflow'))
after=functions(pyz.extract('writer3.poetry_workflow'))
checks={
    'engine_bytecode_matches_source':signature(embedded)==signature(compiled),
    'engine_original_system_in_exe':engine.SYSTEM in embedded.co_consts,
    'text42_bytecode_unchanged':signature(pyz.extract('writer3.text_v42'))==signature(baseline.extract('writer3.text_v42')),
    'image_and_quality_functions_unchanged':all(signature(code)==signature(after[name]) for name,code in before.items() if name!='generate'),
    'old_exe_hash_preserved':hashlib.sha256(old.read_bytes()).hexdigest()=='0c604d4eac657016b5756766a6c7b20633908583761c6eaf326eddd60b6a6453',
    'embedded_manifest_matches_release':json.loads(archive.extract('release.json'))==manifest,
}
provenance={'ok':all(checks.values()),'checks':checks,'sha256':hashlib.sha256(exe.read_bytes()).hexdigest()}
(target/'frozen_provenance.json').write_text(json.dumps(provenance,ensure_ascii=False,indent=2),encoding='utf-8')
assert provenance['ok'],provenance

requests=[]
class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        requests.append(body)
        assert self.path=='/v1/chat/completions'
        assert body['messages'][0]['content']==engine.SYSTEM
        design=fixture()
        if '上一版配画' in body['messages'][1]['content']:
            design=copy.deepcopy(design);design['strokes'][0]['d']='M 60 550 C 220 120 580 100 900 550'
        result={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(design,ensure_ascii=False)}}]}
        self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers()
        self.wfile.write(json.dumps(result).encode('utf-8'))
    def log_message(self,*args): pass

server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
cli_checks=[]
try:
    with tempfile.TemporaryDirectory(dir=target,prefix='cli_') as folder:
        records=Path(folder)/'records';store=ProviderStore(records/'模型商配置.json')
        identity=store.add_custom('本机验收')
        store.save(identity,AISettings(f'http://127.0.0.1:{server.server_port}/v1','fixture'))
        env=os.environ.copy()
        for key in ('POETRY_API_BASE','POETRY_API_KEY','POETRY_MODEL'):env.pop(key,None)
        for name,command in (('source',[sys.executable,'-X','utf8',str(source/'poetry_workbench.py')]),('frozen',[str(exe)])):
            output=Path(folder)/name
            common=['--data-dir',str(records),'--generation-mode','moxing2','--moxing-complexity','简练']
            result=subprocess.run(command+common+['--generate','--poem','春','--output',str(output)],env=env,capture_output=True,timeout=45)
            assert result.returncode==0,(name,result.stderr.decode('utf-8','replace')[:800])
            report=json.loads((output/'生成报告.json').read_text('utf-8'))['generation']
            assert report['moxing_scene']==fixture() and report['complexity']=='简练'
            assert (output/'作品预览.png').is_file()
            artwork=json.loads((output/'artwork.json').read_text('utf-8'))
            setup=poetry_setup()
            state=drag_state(artwork,None,'text','move',(-20,30),setup)
            state['text_flow']={'orientation':'horizontal','per_line':1,'center':True}
            state['text_frame']={'center_x':True,'center_y':True}
            state['glyph_edits']={'0':{'offset_mm':[-5.,5.],'scale':1.}}
            manual=apply_layout(artwork,setup,state)
            state=copy.deepcopy(manual['manual_layout'])
            save_bundle(manual,output,report)
            reimported=Path(folder)/(name+'_import')
            result=subprocess.run(command+['--scene',str(output/'AI构图.json'),'--output',str(reimported)],env=env,capture_output=True,timeout=45)
            assert result.returncode==0,(name,result.stderr.decode('utf-8','replace')[:800])
            imported=json.loads((reimported/'artwork.json').read_text('utf-8'))
            assert imported['strokes']==manual['strokes'] and imported['manual_layout']==state
            revised=Path(folder)/(name+'_revision')
            result=subprocess.run(command+common+['--revise-scene',str(output/'AI构图.json'),'--instruction','调整山势','--output',str(revised)],env=env,capture_output=True,timeout=45)
            assert result.returncode==0,(name,result.stderr.decode('utf-8','replace')[:800])
            report=json.loads((revised/'生成报告.json').read_text('utf-8'))['generation']
            assert report['old_scene_sent'] and report['moxing_scene']['strokes'][0]['d']!=fixture()['strokes'][0]['d']
            assert report['manual_layout']==state
            cli_checks.append(name+' fresh HTTP generation, manual-layout export/import and source-backed revision')
finally:
    server.shutdown();server.server_close()
result={'ok':True,'checks':cli_checks,'http_requests':len(requests),'external_network':False,'hardware_executed':False}
(target/'cli_protocols.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'provenance':provenance,'cli':result},ensure_ascii=False))
