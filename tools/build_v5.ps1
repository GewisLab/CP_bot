$ErrorActionPreference = 'Stop'
$v5Source = Split-Path -Parent $PSScriptRoot
$v5Root = Split-Path -Parent $v5Source
$v5Build = Join-Path $v5Source 'build'
$v55Release = Join-Path $v5Root '发布_v5.5'
New-Item -ItemType Directory -Force -Path $v55Release | Out-Null
Set-Content -LiteralPath (Join-Path $v55Release '工作记录目录.txt') -Value '../工作记录' -Encoding UTF8
Push-Location -LiteralPath $v5Source
try {
    $env:PYTHONPATH=(Join-Path $v5Source '.vendor_v55')
    python -X utf8 -m PyInstaller --noconfirm --clean --onefile --windowed --name BrushPoetry5_5_3 --distpath $v55Release --workpath $v5Build --specpath $v5Build --paths (Join-Path $v5Source '.vendor') --paths (Join-Path $v5Source '.vendor_v55') --collect-submodules skimage.morphology --collect-binaries skimage --collect-submodules scipy.ndimage --exclude-module matplotlib --exclude-module pandas --exclude-module IPython --exclude-module jupyter --exclude-module torch --exclude-module sympy --add-data ((Join-Path $v5Source 'writer_data/artwork.json') + ';writer_data') --add-data ((Join-Path $v5Source 'data/graphics.txt') + ';data') --add-data ((Join-Path $v5Source 'examples/poetry') + ';examples/poetry') --add-data ((Join-Path $v5Source 'licenses') + ';licenses') (Join-Path $v5Source 'poetry_workbench.py')
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }
} finally {
    Pop-Location
}
