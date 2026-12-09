@echo off
cd /d "%~dp0"
echo ========================================
echo   演示：突发爆管注入 (BURST)
echo ========================================
echo.
echo 说明：本脚本会自动重启全套服务，并把 C++ 聚合周期调整为 60 秒，
echo       然后向指定DMA注入 28%% 的突发性管网泄漏。
echo       约 7 分钟建立基线后瞬间爆管，约 1~2 分钟后出现高级警报（即启动后约第 9 分钟）。
echo       并自动进行爆管关阀推演，GIS 显示停水范围等。
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-algorithm-demo.ps1" -Scenario burst
if errorlevel 1 (
    echo.
    echo [ERROR] 演示启动失败，请查看上方错误信息。
    pause
    exit /b 1
)
echo.
echo ========================================
echo   演示已启动！等待约 9 分钟看算法验证链
echo ========================================
echo.
echo   系统入口 : http://127.0.0.1:5173/
echo   看什么   : 首页"最近预警"，GIS 爆管应急态势（红色停水区域）
echo   预期     : 突发式(BURST)高级警报 + 自动爆管推演 + 抢修工单
echo.
echo   演示结束后请运行 demo-stop.bat 恢复常态
echo.
echo 按任意键关闭本窗口（不影响已启动的服务）...
pause >nul
