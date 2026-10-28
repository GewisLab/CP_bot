"""Create the standalone ZIP from the built EXE and distributable resources."""
import hashlib
import json
import shutil
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    manifest = json.loads((ROOT/'release.json').read_text('utf-8'))
    release = (ROOT/manifest['release_dir']).resolve()
    release.relative_to(ROOT.resolve())
    exe = release/manifest['exe_name']
    if not exe.is_file():
        raise SystemExit('请先运行 tools/build_release.ps1 构建独立 EXE')
    name = f'{manifest["app_name"]}_v{manifest["app_version"]}_独立版'
    archive = release/(name+'_Windows_x64.zip')
    with tempfile.TemporaryDirectory(prefix='package_', dir=release) as temporary:
        folder = Path(temporary)/name
        folder.mkdir()
        shutil.copy2(exe, folder/exe.name)
        for filename in ('README.md', '使用说明.md', 'LICENSE', 'release.json'):
            shutil.copy2(ROOT/filename, folder/filename)
        for directory in ('docs', 'licenses', 'examples/materials'):
            shutil.copytree(ROOT/directory, folder/directory)
        launcher = (ROOT/'启动正式版.cmd').read_text('utf-8-sig')
        launcher = launcher.replace('发布\\'+exe.name, exe.name)
        (folder/'启动工作台.cmd').write_text(launcher, encoding='utf-8', newline='\r\n')
        (folder/'SHA256SUMS.txt').write_text(f'{digest(exe)}  {exe.name}\n', 'utf-8')
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
            for path in sorted(folder.rglob('*')):
                if path.is_file():
                    bundle.write(path, path.relative_to(temporary))
    with zipfile.ZipFile(archive) as bundle:
        bad=bundle.testzip()
        if bad is not None:raise ValueError('独立包校验失败：'+bad)
    checksum = release/f'SHA256SUMS_v{manifest["app_version"]}.txt'
    checksum.write_text(''.join(f'{digest(path)}  {path.name}\n' for path in (exe, archive)), 'utf-8')
    print(json.dumps({'archive': str(archive), 'exe': str(exe), 'checksums': str(checksum)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
