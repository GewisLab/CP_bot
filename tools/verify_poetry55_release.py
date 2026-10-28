"""Frozen executable proof against real local HTTP transports and simulator."""
from __future__ import annotations
import base64,hashlib,json,os,shutil,subprocess,sys,tempfile,threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
ROOT=Path(__file__).resolve().parent.parent;sys.path.insert(0,str(ROOT))
from writer3.poetry55_testing import fixture_image,fixture_transport
from writer3.poetry_ai import HTTP_USER_AGENT


def main():
    exe=ROOT.parent/'发布_v5.5/BrushPoetry5_5_3.exe';records=ROOT.parent/'核验记录';records.mkdir(exist_ok=True)
    scene=json.loads((ROOT/'examples/poetry/春江水暖_融合.scene.json').read_text(encoding='utf-8'))
    fixture=fixture_transport(scene);png=fixture_image();calls=[];checks=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            value=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            assert self.headers['User-Agent']==HTTP_USER_AGENT
            model=value['model'];assert self.headers['Authorization']=='Bearer fixture-'+model
            if self.path=='/v1/images/generations':
                result={'data':[{'b64_json':base64.b64encode(png).decode()}]};stage='image_generation'
            else:
                assert self.path=='/v1/chat/completions'
                messages=value['messages'];content=messages[-1]['content']
                if isinstance(content,list):
                    assert len([p for p in content if p['type']=='image_url'])==2;stage='vision_review'
                else:stage=json.loads(content)['operation']
                result={'choices':[{'finish_reason':'stop','message':{'content':fixture(None,messages,20)}}]}
            calls.append({'endpoint':self.path,'model':model,'stage':stage,'user_agent':self.headers['User-Agent']})
            body=json.dumps(result,ensure_ascii=False).encode();self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(dir=records,prefix='中文 路径v55_') as tmp:
            temp=Path(tmp);copied=temp/'书画生成5.5.exe';shutil.copy2(exe,copied)
            env=os.environ.copy();url=f'http://127.0.0.1:{server.server_port}/v1'
            env.update(TEMP=str(temp),TMP=str(temp),POETRY_API_BASE=url,POETRY_MODEL='text',POETRY_API_KEY='fixture-text',
                       POETRY_IMAGE_BASE=url,POETRY_IMAGE_MODEL='image',POETRY_IMAGE_KEY='fixture-image',
                       POETRY_VISION_BASE=url,POETRY_VISION_MODEL='vision',POETRY_VISION_KEY='fixture-vision')
            for mode in ('text','image'):
                out=temp/(mode+' 输出')
                run=subprocess.run([str(copied),'--data-dir',str(temp/'独立记录'),'--generate','--generation-mode',mode,'--poem',scene['poem'],'--output',str(out)],env=env,timeout=100,creationflags=subprocess.CREATE_NO_WINDOW)
                assert run.returncode==0,(mode,run.returncode)
                record=json.loads((out/'生成报告.json').read_text(encoding='utf-8'))
                assert record['generation']['generation_mode']==mode and record['generation']['within_budget']
                assert record['generation']['quality']['adoptable']
                if mode=='image':
                    assert record['generation']['quality']['checked']=='geometry_and_vision'
                    assert (out/'画稿.png').exists() and (out/'轨迹回绘.png').exists()
                assert 'fixture-text' not in ''.join(p.read_text(encoding='utf-8') for p in out.glob('*.json'))
                checks.append('frozen '+mode+' route over local HTTP, complete editable export and Unicode path')
            run=subprocess.run([str(copied),'--self-test',str(records/'v55_gui_exe.json')],env=env,timeout=180,creationflags=subprocess.CREATE_NO_WINDOW)
            assert run.returncode==0,run.returncode
            gui=json.loads((records/'v55_gui_exe.json').read_text(encoding='utf-8'));assert gui['ok'] and gui['frozen']
            checks.extend(gui['checks'])
    finally:server.shutdown();server.server_close()
    report={'ok':True,'exe_sha256':hashlib.sha256(exe.read_bytes()).hexdigest(),'checks':checks,'protocol_calls':calls,
            'real_hardware_opened':False,'live_text_verified_separately':True,'live_image_provider_verified':False}
    (records/'v55_release_check.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':True,'checks':len(checks),'calls':len(calls)},ensure_ascii=False))

if __name__=='__main__':main()
