# Calligraphy & Painting Workbench v1.4.4

> 中文文档见 [README.md](README.md)（AtomGit 主仓库默认中文）。

A Windows desktop tool for composing calligraphy and painting works from poems, fonts and illustrations, previewing and adjusting the layout on paper, then exporting trajectories or driving a connected writing machine. Version **1.4.4** adds a poetry-imagery material library and rapid single-line trajectory composition.

## Highlights

- **Three illustration routes**: text vectorization, image-to-line conversion, and ink-stroke vectorization, with candidate inspection, editing, adoption and rollback.
- **Fonts & layout**: built-in single-line fonts or local `.gfont` libraries, instant font switching, missing-glyph checks, per-stroke preview, canvas drag/zoom, horizontal/vertical layout and per-character adjustment.
- **Local import**: SVG / GAP vector paths and common images (PNG, JPG, BMP, WebP, GIF, TIFF) with real-time preview, thresholds, denoising and manual line editing.
- **Material & trajectory composition**: category upload/search, wheel zoom editing, trimming, line simplification, rotation, stroke ordering, continuous stitching; save reloadable JSON/SVG and generate paper candidates.
- **Machine control**: serial connection, paper positioning, pen-height tuning, preview, test writing, pause/resume/stop.
- **Export & migration**: work preview, paper trajectories, calibrated machine G-code, and explicit import of legacy settings/layout JSON.

## Requirements

- Windows 64-bit (built with Python 3.14 x64)
- USB/serial driver and `.gfont` fonts from the machine vendor (Kvenjoy / 奎享)
- For AI illustration: configure a model service in **Settings → Model Service** or use a logged-in local Codex

## Quick start

1. Build locally with `启动正式版.cmd`, or unzip a standalone release and run `启动工作台.cmd` (no Python needed; window title should show v1.4.4).
2. Configure paper and speed in **Settings → Paper & Speed**; configure AI illustration in **Settings → Model Service** if needed.
3. Enter a poem in **Compose & Layout**, choose font and illustration, then click **Generate illustration**.
4. Review the **candidate** and details, click **Adopt candidate**, then adjust or export.
5. For machine writing, move manually to the top-left of the layout, connect in **Machine Writing** and initialize. Preview and test-write before writing.

> The machine must be able to fall safely to the bottom during initialization (there is no touch sensor). `Stop` / `Esc` clears the motion queue; reconnect and re-initialize before writing again.

## Source setup & tests

```powershell
py -3.14 -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-writer.txt
python -X utf8 .\poetry_workbench.py --data-dir .\工作记录
```

```powershell
$env:TMP = (New-Item -ItemType Directory -Force tmp).FullName
$env:TEMP = $env:TMP
python -X utf8 -m unittest discover -s tests -q
python -X utf8 poetry_workbench.py --studio-test tmp/studio-test-report.json
python -X utf8 poetry_workbench.py --trajectory-test tmp/trajectory-test-report.json
python -X utf8 poetry_workbench.py --release-test tmp/v144-test-report.json
```

Build the standalone release with `powershell -ExecutionPolicy Bypass -File .\tools\build_release.ps1`; package ZIP + SHA256 with `python tools/package_release.py`. The EXE is distributed via Releases and is not committed to Git.

## Files

| Path | Purpose |
|---|---|
| [使用说明.md](使用说明.md) | Full user manual, FAQ and device notes (Chinese) |
| `poetry_workbench.py` | Source entry point |
| `tools/build_release.ps1` | Build script |
| `release.json` | Version and build identifier |

See the Chinese [README.md](README.md) for the complete changelog and details.
