@echo off
chcp 936 >nul
cd /d "%~dp0"
echo ========================================
echo   WaterNet 后端重打包（安全版）
echo ========================================
echo.
echo  前置条件（脚本会自行检查，不满足会拒绝）：
echo    1. 后端已停止 —— 8081 端口空闲
echo    2. 页面文件可用不少于 2 GB
echo.
echo  打包约需 1-3 分钟，期间请勿关闭本窗口。
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0rebuild-backend.ps1"
if errorlevel 1 (
    echo.
    echo [失败] 请查看上方红色提示。
    echo.
    pause
    exit /b 1
)
echo.
echo 按任意键关闭本窗口...
pause >nul
