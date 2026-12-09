@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-local.ps1"
echo.
echo 按任意键关闭本窗口（不影响已启动的服务）...
pause >nul
