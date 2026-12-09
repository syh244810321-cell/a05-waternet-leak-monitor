@echo off
cd /d "%~dp0"
echo ========================================
echo   停止全部服务（彻底关闭）
echo ========================================
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop-all.ps1"
echo.
echo 正在还原演示配置（如有）...
rem ? 不要改回 Copy-Item 整份覆盖：备份现在只存 AGG_INTERVAL_SEC 一行，
rem   整份覆盖会把 engine.env 清空（ZMQ_BIND/PG_CONN 全丢，引擎回退 5555）。
rem   统一走 scripts\restore-demo-env.ps1（只替换那一行 + 写前校验完整性）。
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\restore-demo-env.ps1" -Quiet
echo.
echo ========================================
echo   全部服务已停止，数据停止上传
echo   （PostgreSQL 数据库服务保持运行，属正常）
echo ========================================
echo 按任意键关闭本窗口...
pause >nul
