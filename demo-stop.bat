@echo off
cd /d "%~dp0"
echo ========================================
echo   停止演示，恢复常态
echo ========================================
echo.
echo 说明：停止泄漏注入，还原 C++ 聚合周期为 300 秒，
echo       并以正常模式重启全套服务（服务保持运行）。
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop-algorithm-demo.ps1"
if errorlevel 1 (
    echo.
    echo [ERROR] 演示停止失败（可能本来就没有演示在运行）。
    pause
    exit /b 1
)
echo.
echo 正在以正常模式重启服务，请稍候约 40 秒...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-local.ps1"
if errorlevel 1 (
    echo.
    echo [WARN] 服务重启异常，请手动双击 start-all.bat 再试一次。
)
echo.
echo ========================================
echo   已恢复常态！系统正常运行，无泄漏注入
echo ========================================
echo.
echo   系统入口 : http://127.0.0.1:5173/
echo   账号     : admin / Admin@12345
echo.
echo 按任意键关闭本窗口...
pause >nul