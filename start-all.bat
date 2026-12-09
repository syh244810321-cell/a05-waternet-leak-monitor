@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-all.ps1"
if errorlevel 1 (
    echo.
    echo [ERROR] start-all.ps1 failed.
    pause
    exit /b 1
)
echo.
echo ========================================
echo   启动完成！请等待约 20 秒让各服务就绪
echo ========================================
echo.
echo   系统入口 : http://127.0.0.1:5173/
echo   后端 API : http://127.0.0.1:8081/
echo   登录账号 : admin / Admin@12345
echo.
echo   运行日志 : local-runtime\service-logs\
echo   停止服务 : stop-background.ps1
echo.
echo 按任意键关闭本窗口（不影响已启动的服务）...
pause >nul