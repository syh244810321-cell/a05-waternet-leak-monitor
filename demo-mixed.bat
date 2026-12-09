@echo off
cd /d "%~dp0"
echo ========================================
echo   综合演示：三种状态一次展示 (MIXED)
echo ========================================
echo.
echo 说明：本脚本会自动重启全套服务，并把 C++ 聚合周期调整为 60 秒，
echo       然后同时注入两种漏损：
echo         鄞州DMA: 渐进式漏损 22%%，缓慢加重
echo         海曙DMA: 突发爆管 22%%，瞬间爆发
echo         奉化DMA: 保持正常，作为对照
echo.
echo       约 7 分钟建立基线后开始注入；突发告警约在第 9 分钟、渐进告警约在第 13 分钟出现。
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-algorithm-demo.ps1" -Scenario mixed
if errorlevel 1 (
    echo.
    echo [ERROR] 演示启动失败，请查看上方错误信息。
    pause
    exit /b 1
)
echo.
echo ========================================
echo   演示已启动，请等待约 13 分钟看算法验证链
echo ========================================
echo.
echo   系统入口 : http://127.0.0.1:5173/
echo   看什么   : 同一屏对比三个分区
echo              鄞州 = 渐进式 GRADUAL 预警，置信度逐步爬升
echo              海曙 = 突发式 BURST 严重告警 + 自动爆管推演
echo              奉化 = 正常无告警，作为对照
echo   数字大屏 : http://127.0.0.1:5173/screen
echo.
echo   演示结束后请双击 demo-stop.bat 恢复常态
echo.
echo 按任意键关闭本窗口，不影响已启动的服务...
pause >nul
