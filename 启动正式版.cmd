@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
start "" "发布\书画工作台_v1.3.exe" --data-dir "%~dp0工作记录"
