param([string]$PythonExe = "python")
$ErrorActionPreference = 'Stop'
$V13Source = Split-Path -Parent $PSScriptRoot
$V13Root = $V13Source
$V13Manifest = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $V13Root 'release.json') | ConvertFrom-Json
$V13ExeBase = [System.IO.Path]::GetFileNameWithoutExtension($V13Manifest.exe_name)
$V13Report = Join-Path $V13Root $V13Manifest.verification_dir
$V13Dist = Join-Path $V13Root '发布'
$V13Build = Join-Path $V13Source ('build/' + $V13Manifest.app_version)
New-Item -ItemType Directory -Force -Path $V13Report,$V13Dist | Out-Null
$env:TMP = Join-Path $V13Report 'tmp'
$env:TEMP = $env:TMP
New-Item -ItemType Directory -Force -Path $env:TMP | Out-Null
$env:PYTHONPATH = (Join-Path $V13Source '.vendor_v55') + ';' + (Join-Path $V13Source '.vendor')
$env:PYTHONUTF8 = '1'
Push-Location -LiteralPath $V13Source
try {
    # Windows PowerShell 5 treats redirected native stderr as ErrorRecords.
    # PyInstaller logs progress there; its exit code determines build success.
    $ErrorActionPreference = 'Continue'
    & $PythonExe -X utf8 -m PyInstaller --noconfirm --clean --onefile --windowed `
        --name $V13ExeBase --distpath $V13Dist --workpath $V13Build --specpath $V13Build `
        --paths (Join-Path $V13Source '.vendor') --paths (Join-Path $V13Source '.vendor_v55') `
        --collect-submodules skimage.morphology --collect-submodules skimage.measure --collect-binaries skimage `
        --collect-submodules scipy.ndimage `
        --exclude-module matplotlib --exclude-module pandas --exclude-module IPython `
        --exclude-module jupyter --exclude-module torch --exclude-module sympy `
        --add-data ((Join-Path $V13Source 'data/graphics.txt') + ';data') `
        --add-data ((Join-Path $V13Source 'data/stroke_references.json') + ';data') `
        --add-data ((Join-Path $V13Source 'references') + ';references') `
        --add-data ((Join-Path $V13Source 'writer_data/artwork.json') + ';writer_data') `
        --add-data ((Join-Path $V13Source 'examples/poetry') + ';examples/poetry') `
        --add-data ((Join-Path $V13Source 'examples/materials') + ';examples/materials') `
        --add-data ((Join-Path $V13Source 'writer3/material_library.html') + ';writer3') `
        --add-data ((Join-Path $V13Source 'licenses') + ';licenses') `
        --add-data ((Join-Path $V13Root 'release.json') + ';.') `
        (Join-Path $V13Source 'poetry_workbench.py') *> (Join-Path $V13Report 'build.log')
    $V13BuildExit = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($V13BuildExit -ne 0) { throw 'PyInstaller 构建失败，请查看验收记录/build.log' }
    Copy-Item -LiteralPath (Join-Path $V13Source 'licenses') -Destination $V13Dist -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $V13Source 'LICENSE') -Destination $V13Dist -Force
    Copy-Item -LiteralPath (Join-Path $V13Root 'release.json') -Destination $V13Dist -Force
    Set-Content -LiteralPath (Join-Path $V13Dist '工作记录目录.txt') -Value '../工作记录' -Encoding UTF8
    Get-FileHash -LiteralPath (Join-Path $V13Dist $V13Manifest.exe_name) -Algorithm SHA256 |
        Select-Object Hash,Path | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $V13Report 'exe_sha256.json') -Encoding UTF8
    Write-Output "BUILD_OK $($V13Manifest.exe_name)"
}
finally { Pop-Location }
