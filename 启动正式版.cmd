@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if not defined CP_BOT_LIBRARY_URL set "CP_BOT_LIBRARY_URL=https://wutisy.xyz/cp-bot-materials/"
start "" "发布\书画工作台_v1.4.1.exe" --data-dir "%~dp0工作记录"
