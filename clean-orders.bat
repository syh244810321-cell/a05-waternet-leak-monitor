@echo off
cd /d "%~dp0"
echo ========================================
echo   清空抢修工单（演示数据重置）
echo ========================================
echo.
set PGPASSWORD=CHANGE_ME_LOCALLY
set PGCLIENTENCODING=GBK
set PSQL="D:\Program Files\PostgreSQL\16\bin\psql.exe"
echo 清理前各表数量：
%PSQL% -U postgres -h 127.0.0.1 -d waternet_monitor -t -A -c "SELECT '  抢修工单: '||count(*) FROM repair_order;"
%PSQL% -U postgres -h 127.0.0.1 -d waternet_monitor -t -A -c "SELECT '  工单照片: '||count(*) FROM repair_order_photo;"
echo.
set /p CONFIRM=确认清空？输入 Y 继续，其他键取消：
if /i not "%CONFIRM%"=="Y" (
    echo 已取消，未删除任何数据。
    pause
    exit /b 0
)
%PSQL% -U postgres -h 127.0.0.1 -d waternet_monitor -c "DELETE FROM repair_order_photo; DELETE FROM repair_order;"
echo.
echo ========================================
echo   已清空。清理后数量：
echo ========================================
%PSQL% -U postgres -h 127.0.0.1 -d waternet_monitor -t -A -c "SELECT '  抢修工单: '||count(*) FROM repair_order;"
%PSQL% -U postgres -h 127.0.0.1 -d waternet_monitor -t -A -c "SELECT '  工单照片: '||count(*) FROM repair_order_photo;"
echo.
echo 注意：如果服务还在运行，AI 可能会继续产生新工单。
echo       建议先运行 stop-all.bat 停止服务，再清理。
echo 按任意键关闭本窗口...
pause >nul
