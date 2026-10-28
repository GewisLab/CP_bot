from __future__ import annotations

import json
import hashlib
import os
import shutil
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent


def main():
    exe=ROOT.parent/'BrushPoetry5_4.exe'
    folder=ROOT.parent/'核验记录';checks=[];calls=[]
    scene=json.loads((ROOT/'examples/poetry/春江水暖_融合.scene.json').read_text(encoding='utf-8'))
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            assert body['model']=='fixture-model' and self.path=='/v1/chat/completions'
            assert body['max_tokens']==16384
            revision=any(m['role']=='assistant' for m in body['messages'])
            design=json.loads(body['messages'][-1]['content'])['layout_context']
            assert design['canvas']==[1000,1800] and len(design['text_regions'])==7
            if revision:
                assert json.loads(body['messages'][-1]['content'])['operation']=='revise_artwork'
            else:
                assert json.loads(body['messages'][1]['content'])['operation']=='new_artwork'
                assert '修正鸭头，保留双鸭布局' not in json.dumps(body['messages'],ensure_ascii=False)
            calls.append({'endpoint':self.path,'model':body['model'],'messages':len(body['messages']),'text_regions':len(design['text_regions'])})
            encoded=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(scene,ensure_ascii=False)}}]}).encode('utf-8')
            self.send_response(200);self.send_header('Content-Length',str(len(encoded)));self.end_headers();self.wfile.write(encoded)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix='中文路径 空格_',dir=folder) as tmp:
            temp=Path(tmp);copied=temp/'书画生成.exe';shutil.copy2(exe,copied)
            for index,name in enumerate(('春江水暖','明月清泉','接天莲叶')):
                source=ROOT/'examples/poetry'/(name+'.scene.json')
                target=temp/f'离线示例 {index}'
                result=subprocess.run([str(copied),'--scene',str(source),'--output',str(target)],timeout=40,creationflags=subprocess.CREATE_NO_WINDOW)
                assert result.returncode==0
                record=json.loads((target/'生成报告.json').read_text(encoding='utf-8'))
                assert record['generation']['within_10_minutes'] and record['generation']['mode']=='imported_scene'
                work=json.loads((target/'artwork.json').read_text(encoding='utf-8'))
                assert work['paper_mm']==[280.,500.]
                assert all(0<=p[0]<=280 and 0<=p[1]<=500 for s in work['strokes'] for p in s['points'])
                assert (target/'作品预览.png').stat().st_size>1000
                checks.append({'mode':'frozen_imported_scene','poem':record['poem'],'generation_seconds':record['generation']['generation_seconds']})
            env=os.environ.copy();env.update(POETRY_API_BASE=f'http://127.0.0.1:{server.server_port}/v1',POETRY_MODEL='fixture-model',POETRY_API_KEY='fixture-release-key')
            target=temp/'联网协议测试'
            result=subprocess.run([str(copied),'--data-dir',str(temp/'工作记录'),'--generate','--poem',scene['poem'],'--output',str(target)],env=env,timeout=40,creationflags=subprocess.CREATE_NO_WINDOW)
            assert result.returncode==0 and len(calls)==1
            record=json.loads((target/'生成报告.json').read_text(encoding='utf-8'))
            assert record['generation']['mode']=='online_ai' and record['generation']['within_10_minutes']
            assert record['generation']['composition_mode']=='integrated'
            assert not record['generation']['old_scene_sent']
            assert 'fixture-release-key' not in ''.join(p.read_text(encoding='utf-8') for p in target.glob('*.json'))
            checks.append({'mode':'frozen_local_http_fixture','poem':record['poem'],'generation_seconds':record['generation']['generation_seconds']})
            revised=temp/'联网修改测试'
            result=subprocess.run([str(copied),'--data-dir',str(temp/'工作记录'),'--revise-scene',str(target/'AI构图.json'),'--instruction','修正鸭头，保留双鸭布局','--output',str(revised)],env=env,timeout=40,creationflags=subprocess.CREATE_NO_WINDOW)
            assert result.returncode==0 and len(calls)==2
            record=json.loads((revised/'生成报告.json').read_text(encoding='utf-8'))
            assert record['generation']['mode']=='online_ai_revision'
            assert record['generation']['old_scene_sent']
            checks.append({'mode':'frozen_revision_local_http_fixture','poem':record['poem'],'generation_seconds':record['generation']['generation_seconds']})
    finally:
        server.shutdown();server.server_close()
    report={'ok':True,'frozen':True,'exe_sha256':hashlib.sha256(exe.read_bytes()).hexdigest(),'real_hardware_opened':False,'live_ai_provider_verified':False,
            'local_http_contract_verified':True,'unicode_and_spaces_path_verified':True,'checks':checks}
    (folder/'release_check.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'checks':len(checks),'live_ai_provider_verified':False}))


if __name__=='__main__':main()
