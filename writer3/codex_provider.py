"""Local Codex CLI transport using its own ChatGPT sign-in, never copied tokens."""
from __future__ import annotations

import base64
import json
import io
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from collections import deque
from pathlib import Path


def executable():
    found=shutil.which('codex.exe')
    if found:return found
    # Explorer-launched releases do not inherit the Codex app's private PATH.
    # Use its installed native CLI before considering a shell-command shim.
    local=os.environ.get('LOCALAPPDATA')
    if local:
        folder=Path(local)/'OpenAI/Codex/bin'
        candidates=[p for p in folder.glob('*/codex.exe') if p.is_file()]
        if candidates:return str(max(candidates,key=lambda p:p.stat().st_mtime_ns))
    return shutil.which('codex')


def login_status():
    exe=executable()
    if not exe:raise ValueError('未找到 Codex CLI；请先安装并用 ChatGPT 登录')
    try:result=subprocess.run([exe,'login','status'],capture_output=True,text=True,timeout=15,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (OSError,subprocess.TimeoutExpired):
        raise ValueError('无法检查 Codex CLI 登录；请在终端运行 codex login status') from None
    if result.returncode or 'Logged in using ChatGPT' not in result.stdout+result.stderr:
        raise ValueError('Codex CLI 尚未使用 ChatGPT 登录；请在终端运行 codex login')
    return exe


def start_login():
    """Let Codex own the interactive browser sign-in and credential storage."""
    exe=executable()
    if not exe:raise ValueError('未找到 Codex CLI；请先安装 Codex')
    try:
        subprocess.Popen([exe,'login'],creationflags=getattr(subprocess,'CREATE_NEW_CONSOLE',0))
    except OSError:raise ValueError('无法启动 Codex 登录；请在终端运行 codex login') from None


class AppServer:
    """Bounded stdio RPC session. Only native image generation is enabled."""
    def __init__(self,folder,timeout=30,cancel=None,exe=None):
        self.folder=Path(folder).resolve();self.deadline=time.monotonic()+timeout
        self.cancel=cancel;self.messages=queue.Queue();self.sequence=0;self.process=None
        self.notifications=deque()
        self.error_file=None;self.exe=exe or login_status()

    def __enter__(self):
        command=[self.exe,'app-server','--listen','stdio://','-c','model_provider="openai"',
                 '-c','model_providers={}','-c','mcp_servers={}','-c','history.persistence="none"',
                 '-c','web_search="disabled"','--enable','image_generation']
        for feature in ('shell_tool','multi_agent','apps','plugins','hooks','memories','browser_use','computer_use','skill_search','view_image'):
            command.extend(['--disable',feature])
        self.error_file=(self.folder/'app-server-stderr.txt').open('w',encoding='utf-8')
        try:
            self.process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.error_file,
                cwd=self.folder,text=True,encoding='utf-8',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            def reader():
                try:
                    for line in self.process.stdout:
                        try:self.messages.put(json.loads(line))
                        except ValueError:continue
                finally:self.messages.put(None)
            threading.Thread(target=reader,daemon=True).start()
            self.rpc('initialize',{'clientInfo':{'name':'brushpoetry','title':'书画工作台','version':'1.2.1'},
                                   'capabilities':{'experimentalApi':True}})
            self.send({'method':'initialized','params':{}})
            return self
        except BaseException:
            self.close();raise

    def send(self,message):
        try:
            self.process.stdin.write(json.dumps(message,ensure_ascii=False)+'\n');self.process.stdin.flush()
        except (OSError,ValueError):raise ValueError('Codex 本地服务连接已关闭') from None

    def receive(self,pending=True):
        if pending and self.notifications:return self.notifications.popleft()
        while True:
            if self.cancel is not None and self.cancel.is_set():raise ValueError('已取消生成')
            left=self.deadline-time.monotonic()
            if left<=0:raise ValueError('Codex 请求达到时间上限')
            try:message=self.messages.get(timeout=min(.1,left))
            except queue.Empty:continue
            if message is None:raise ValueError('Codex 本地服务退出；请检查登录和本地运行环境')
            if 'id' in message and 'method' in message:
                self.send({'id':message['id'],'error':{'code':-32601,'message':'BrushPoetry does not allow this operation'}})
                raise ValueError('Codex 请求了本次图像任务以外的操作，结果未采用')
            return message

    def rpc(self,method,params):
        self.sequence+=1;identity=self.sequence
        self.send({'id':identity,'method':method,'params':params})
        while True:
            message=self.receive(pending=False)
            if message.get('id')!=identity:
                if 'method' in message:self.notifications.append(message)
                continue
            if 'error' in message:
                raise ValueError('Codex 接口 '+method+' 失败；请检查 CLI 版本、账户权限和网络')
            return message.get('result',{})

    def close(self):
        if self.process is not None:
            if self.process.stdin:
                try:self.process.stdin.close()
                except OSError:pass
            try:self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:self.process.kill();self.process.wait(timeout=2)
            if self.process.stdout:self.process.stdout.close()
        if self.error_file:self.error_file.close()

    def __exit__(self,*args):self.close()


def list_models(workdir=None,timeout=30):
    """Read the current Codex catalog; a listed model is not an inference guarantee."""
    parent=Path(workdir) if workdir else Path.cwd()/'output'/'codex_requests'
    parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='codex-models-',dir=parent) as folder:
        with AppServer(folder,timeout) as server:
            models=[];cursor=None;seen=set()
            while True:
                params={'limit':100,'includeHidden':False}
                if cursor:params['cursor']=cursor
                result=server.rpc('model/list',params)
                for row in result.get('data',[]):
                    slug=row.get('model') or row.get('id')
                    if not isinstance(slug,str) or not slug or row.get('hidden') or slug in seen:continue
                    seen.add(slug)
                    models.append({k:row[k] for k in ('displayName','inputModalities','isDefault','defaultReasoningEffort','supportedReasoningEfforts') if k in row}|{'model':slug})
                cursor=result.get('nextCursor')
                if not cursor:break
            if not models:raise ValueError('Codex 返回了空模型列表，请检查登录账户')
            capabilities=server.rpc('modelProvider/capabilities/read',{})
            return {'models':models,'capabilities':capabilities,'fetched_at':int(time.time()),'source':'codex_app_server/model/list'}


def generated_image(item,folder):
    """Accept only real image bytes emitted by Codex's native image tool."""
    data=None;raw=item.get('result','')
    if isinstance(raw,str):
        if raw.startswith('data:image/') and ';base64,' in raw:raw=raw.split(';base64,',1)[1]
        try:data=base64.b64decode(raw,validate=True) if raw else None
        except (ValueError,base64.binascii.Error):pass
    if not data and item.get('savedPath'):
        path=Path(item['savedPath']).resolve();root=Path(folder).resolve()
        if path.is_relative_to(root) and path.is_file() and path.stat().st_size<=32_000_000:data=path.read_bytes()
    if not data or len(data)>32_000_000:raise ValueError('Codex 未返回可读取的实际图像')
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width*image.height>16_000_000:raise ValueError('Codex 图像像素过大')
            image.load();rgba=image.convert('RGBA');paper=Image.new('RGBA',rgba.size,'white');paper.alpha_composite(rgba)
            output=io.BytesIO();paper.convert('RGB').save(output,format='PNG');return output.getvalue()
    except OSError:raise ValueError('Codex 图像数据损坏，未采用') from None


class CodexTransport:
    supports_images=True

    def __init__(self,cancel=None,executable_path=None,workdir=None):
        self.exe=executable_path or login_status()
        self.cancel=cancel
        self.workdir=Path(workdir) if workdir else Path.cwd()/'output'/'codex_requests'
        self.workdir.mkdir(parents=True,exist_ok=True)

    def image_request(self,settings,prompt,left,source=None):
        with tempfile.TemporaryDirectory(prefix='codex-image-',dir=self.workdir) as folder:
            folder=Path(folder).resolve()
            with AppServer(folder,left,self.cancel,self.exe) as server:
                capabilities=server.rpc('modelProvider/capabilities/read',{})
                if not capabilities.get('imageGeneration'):
                    raise ValueError('当前 Codex 登录通道未开放图像生成，请检查账户或 CLI 版本')
                thread=server.rpc('thread/start',{'model':settings.model,'modelProvider':'openai','cwd':str(folder),
                    'ephemeral':True,'sandbox':'read-only','approvalPolicy':'never','allowProviderModelFallback':False,
                    'baseInstructions':'你是书画软件的图像生成服务。必须调用内置 image_generation 生成或编辑一张真实图像。只允许此工具，禁止读取其他文件或调用其他工具。不输出代码、SVG或用文字代替图像。'})
                text='请使用内置图像生成工具完成以下画稿。只生成一张图像。\n'+prompt
                if settings.size:text+='\n目标画幅尺寸：'+settings.size+'。'
                if settings.quality:text+='\n目标质量：'+settings.quality+'。'
                inputs=[{'type':'text','text':text}]
                if source is not None:
                    path=folder/'source.png';path.write_bytes(source)
                    inputs.append({'type':'localImage','path':str(path)})
                server.rpc('turn/start',{'threadId':thread['thread']['id'],'input':inputs})
                images=[]
                while True:
                    message=server.receive();method=message.get('method');params=message.get('params',{})
                    if method=='item/completed':
                        item=params.get('item',{})
                        if item.get('type')=='imageGeneration' and item.get('status')=='completed':images.append(item)
                        elif item.get('type') in ('commandExecution','fileChange','mcpToolCall','webSearch'):
                            raise ValueError('Codex 图像任务出现其他工具调用，未采用')
                    elif method=='turn/completed':
                        turn=params.get('turn',{})
                        if turn.get('status')!='completed':raise ValueError('Codex 图像生成未完成；请检查账户用量或模型权限')
                        if len(images)!=1:raise ValueError('Codex 未返回恰好一张真实图像，未采用')
                        return generated_image(images[0],folder)

    def __call__(self,settings,messages,left):
        sections=[]
        with tempfile.TemporaryDirectory(prefix='brushpoetry-codex-',dir=self.workdir) as temporary:
            folder=Path(temporary);images=[]
            for message in messages:
                parts=[];content=message['content']
                if isinstance(content,str):parts.append(content)
                else:
                    for item in content:
                        if item['type']=='text':parts.append(item['text'])
                        elif item['type']=='image_url':
                            url=item['image_url']['url']
                            if not url.startswith('data:image/png;base64,'):
                                raise ValueError('Codex 仅接受本次生成的本地 PNG 参考图')
                            path=folder/f'input_{len(images)}.png'
                            path.write_bytes(base64.b64decode(url.split(',',1)[1],validate=True));images.append(path)
                sections.append(message['role'].upper()+':\n'+'\n'.join(parts))
            prompt='这是书画软件的独立模型推理请求。不得调用工具、读写其他文件或解释方案；严格按请求只输出一个完整 JSON 对象。\n\n'+'\n\n'.join(sections)
            content=messages[-1]['content']
            try:payload=json.loads(content if isinstance(content,str) else next(i['text'] for i in content if i['type']=='text'))
            except (ValueError,KeyError,StopIteration):payload={}
            if payload.get('operation')=='design_lettering':
                from PIL import Image
                from .font_basis import reference_image
                chars=payload.get('characters',[])
                if chars:
                    sample=Image.new('RGB',(400*len(chars),400),'white')
                    for index,char in enumerate(chars):
                        sample.paste(reference_image(payload['font_type'],char['char']),(index*400,0))
                    path=folder/'style_reference.png';sample.save(path);images.append(path)
                    prompt+='\n\n附图按请求中的字序展示真实书体字样，仅用作结体、笔势和粗细节奏参考。字样轮廓没有笔顺，不要沿边描线；逐笔中心线须保留规范逻辑身份与顺序。无法可靠映射的笔画应明确失败，不能拼凑成看似通过的字。'
            answer=folder/'answer.json';events=folder/'events.jsonl';errors=folder/'stderr.txt'
            command=[self.exe,'exec','--ignore-user-config','--ephemeral','--skip-git-repo-check',
                     '--sandbox','read-only','--json','--color','never','-C',str(folder),
                     '-c','approval_policy="never"','-c','web_search="disabled"',
                     '-c','mcp_servers={}','-c','history.persistence="none"',
                     '-c','model_reasoning_effort="high"']
            for feature in ('shell_tool','multi_agent','apps','plugins','hooks','memories','browser_use','computer_use','image_generation','skill_search','view_image'):
                command.extend(['--disable',feature])
            if settings.model.strip():command.extend(['--model',settings.model.strip()])
            if images:command.extend(['--image',*map(str,images)])
            command.extend(['--output-last-message',str(answer),'-'])
            started=time.monotonic()
            with events.open('w',encoding='utf-8') as output,errors.open('w',encoding='utf-8') as error:
                process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=output,stderr=error,
                                         cwd=folder,text=True,encoding='utf-8',
                                         creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                try:
                    process.stdin.write(prompt);process.stdin.close()
                    while process.poll() is None:
                        if self.cancel is not None and self.cancel.is_set():raise ValueError('已取消生成')
                        if time.monotonic()-started>=left:raise ValueError('Codex 推理达到本次时间上限')
                        time.sleep(.1)
                except BaseException:
                    process.kill();process.wait(timeout=5);raise
            completed=False;forbidden=False
            for line in events.read_text('utf-8').splitlines():
                try:event=json.loads(line)
                except ValueError:continue
                if event.get('type')=='turn.completed':completed=True
                if event.get('item',{}).get('type') in ('command_execution','file_change','mcp_tool_call','web_search'):
                    forbidden=True
            if process.returncode or not completed or not answer.is_file():
                raise ValueError(inference_failure(errors.read_text('utf-8'),
                                                   events.read_text('utf-8'),process.returncode))
            if forbidden:raise ValueError('Codex 调用了超出纯推理范围的工具，结果未采用')
            raw=answer.read_text('utf-8')
            try:json.loads(raw)
            except ValueError:raise ValueError('Codex 没有返回完整 JSON，结果未采用') from None
            return raw


def inference_failure(stderr, events='', exit_code=None):
    """Classify known CLI failures without forwarding raw bodies or credentials."""
    value=(stderr+'\n'+events).lower()
    if any(word in value for word in ('quota','rate_limit','rate limit','usage limit','insufficient_quota')):
        reason='订阅用量不足或请求限流，请稍后继续此候选'
    elif any(word in value for word in ('unauthorized','authentication','not logged in','401')):
        reason='登录已失效，请在设置中重新登录后继续此候选'
    elif any(word in value for word in ('model_not_found','unsupported model','model is not supported')):
        reason='所选模型不可用，请在设置中更换模型后继续此候选'
    elif any(word in value for word in ('access is denied','拒绝访问','permission denied','unable to open database file')):
        reason='本地 Codex 运行目录不可写，请用当前 Windows 账户重新启动工作台'
    elif any(word in value for word in ('connection','timed out','timeout','network','dns')):
        reason='模型连接中断，请检查网络后继续此候选'
    else:
        reason='请检查登录状态、模型权限或订阅用量后继续此候选'
    return 'Codex 推理未完成（退出码 '+str(exit_code)+'）：'+reason
