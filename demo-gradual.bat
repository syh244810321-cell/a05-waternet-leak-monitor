@echo off
cd /d "%~dp0"
echo ========================================
echo   演示：渐进式漏损注入 (GRADUAL)
echo ========================================
echo.
echo 说明：本脚本会自动重启全套服务，并把 C++ 聚合周期调整为 60 秒，
echo       然后向指定DMA注入 22%% 的渐进式漏损
echo       约 7 分钟建立基线后开始泄漏并跨 10 个窗口爬坡，约第 13 分钟出现渐进式预警。
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-algorithm-demo.ps1" -Scenario gradual
if errorlevel 1 (
    echo.
    echo [ERROR] 演示启动失败，请查看上方错误信息。
    pause
    exit /b 1
)
echo.
echo ========================================
echo   演示已启动！等待约 13 分钟看算法验证链
echo ========================================
echo.
echo   系统入口 : http://127.0.0.1:5173/
echo   看什么   : 首页"最近预警"，DMA 漏损统计、GIS 声波漏点
echo   预期     : 渐进式(GRADUAL)警报，置信度递增，候选管段 Top-3
echo.
echo   演示结束后请运行 demo-stop.bat 恢复常态
echo.
echo 按任意键关闭本窗口（不影响已启动的服务）...
pause >nul
