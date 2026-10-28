"""Launch a copied one-file app with no Python/Codex paths or user configuration."""
import ctypes
import json
import os
import shutil
import tempfile
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

source=Path(__file__).resolve().parents[1];root=source
sys.path.insert(0,str(source))
from writer3.manual_layout_testing import capture_window

manifest=json.loads((root/'release.json').read_text('utf-8'))
target=root/'验收记录'/('独立EXE_'+manifest['app_version']);target.mkdir(parents=True,exist_ok=True)
runtime=Path(tempfile.mkdtemp(prefix='clean_runtime_',dir=target))
exe=runtime/manifest['exe_name']
shutil.copy2(root/manifest['release_dir']/manifest['exe_name'],exe)
assert list(runtime.iterdir())==[exe]
for name in ('localappdata','appdata','tmp'):(runtime/name).mkdir()
env=os.environ.copy()
for key in list(env):
    if key.startswith('PYTHON') or key in ('VIRTUAL_ENV','CONDA_PREFIX','CONDA_DEFAULT_ENV'):env.pop(key)
windows=env.get('SYSTEMROOT',env.get('SystemRoot',r'C:\Windows'))
env.update(PATH=os.pathsep.join([str(Path(windows)/'System32'),windows]),
           LOCALAPPDATA=str(runtime/'localappdata'),APPDATA=str(runtime/'appdata'),
           TEMP=str(runtime/'tmp'),TMP=str(runtime/'tmp'))
startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=0
user=ctypes.windll.user32;kernel=ctypes.windll.kernel32
user.EnumWindows.argtypes=[ctypes.c_void_p,wintypes.LPARAM]
user.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
user.GetWindowTextW.argtypes=[wintypes.HWND,wintypes.LPWSTR,ctypes.c_int]
user.PostMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
kernel.QueryFullProcessImageNameW.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
kernel.CloseHandle.argtypes=[wintypes.HANDLE]


def own_window():
    matches=[]
    @ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    def visit(hwnd,param):
        pid=wintypes.DWORD();user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        handle=kernel.OpenProcess(0x1000,False,pid.value)
        if not handle:return True
        try:
            length=wintypes.DWORD(32768);path=ctypes.create_unicode_buffer(length.value)
            if not kernel.QueryFullProcessImageNameW(handle,0,path,ctypes.byref(length)):return True
            if os.path.normcase(path.value)!=os.path.normcase(str(exe)):return True
            title=ctypes.create_unicode_buffer(512);user.GetWindowTextW(hwnd,title,len(title))
            if manifest['app_name'] in title.value and ('v'+manifest['app_version']) in title.value:matches.append((hwnd,title.value))
        finally:kernel.CloseHandle(handle)
        return True
    user.EnumWindows(visit,0)
    return matches[0] if matches else None


class Surface:
    def __init__(self,hwnd):self.hwnd=hwnd
    def update(self):pass
    def update_idletasks(self):pass
    def winfo_id(self):return self.hwnd


started=time.monotonic();process=subprocess.Popen([str(exe)],cwd=runtime,env=env,startupinfo=startup)
window=None
try:
    while time.monotonic()-started<35:
        window=own_window()
        if window:break
        if process.poll() is not None:raise AssertionError('Standalone GUI exited before showing its window')
        time.sleep(.1)
    assert window,'Standalone GUI did not open'
    time.sleep(1)
    capture_window(Surface(window[0]),target/'独立EXE_干净环境启动.png')
    assert (runtime/'工作记录/位置与笔高.json').is_file()
    user.PostMessageW(window[0],0x0010,0,0)
    assert process.wait(timeout=20)==0
finally:
    if process.poll() is None:
        if window:user.PostMessageW(window[0],0x0010,0,0)
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.terminate();process.wait(timeout=10)
checks=['only EXE copied to new folder; native GUI opens and closes with Python/Codex paths removed and fresh AppData',
        'default work records created beside the standalone EXE without a source directory or pointer file']
print('PASS clean standalone GUI',flush=True)
report=target/'frozen_ui/report.json'
run=subprocess.run([str(exe),'--studio-test',str(report)],cwd=runtime,env=env,startupinfo=startup,
                   capture_output=True,timeout=240)
assert run.returncode==0 and report.is_file(),('frozen_ui',run.returncode,run.stderr.decode('utf-8','replace')[:500])
frozen=json.loads(report.read_text('utf-8'));assert frozen['ok'],frozen
checks.extend(frozen['checks']);print('PASS frozen UI',flush=True)
trajectory_report=target/'frozen_trajectory/report.json'
run=subprocess.run([str(exe),'--trajectory-test',str(trajectory_report)],cwd=runtime,env=env,startupinfo=startup,
                   capture_output=True,timeout=120)
assert run.returncode==0 and trajectory_report.is_file(),('frozen_trajectory',run.returncode,run.stderr.decode('utf-8','replace')[:1000])
trajectory=json.loads(trajectory_report.read_text('utf-8'));assert trajectory['ok'],trajectory
checks.extend(trajectory['checks']);print('PASS frozen trajectory and live text',flush=True)
result={'ok':True,'exe':str(exe),'native_window_title':window[1],'checks':checks,
        'python_and_codex_removed_from_PATH':True,'fresh_AppData':True,'only_exe_initially_copied':True,
        'hardware_executed':False,'live_provider_requested':False}
(target/'独立运行验收.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'ok':True,'checks':len(checks)},ensure_ascii=False),flush=True)
