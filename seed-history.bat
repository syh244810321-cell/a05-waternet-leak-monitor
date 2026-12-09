@echo off
rem Seed 90-day demo history into waternet_monitor (run AFTER backend started)
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo [1/2] Generating seed.sql ...
python scripts\seed-demo-history.py > seed.sql
if errorlevel 1 (
  echo FAILED: seed-demo-history.py error
  pause
  exit /b 1
)
echo [2/2] Loading into waternet_monitor ...
set PGPASSWORD=CHANGE_ME_LOCALLY
set PGCLIENTENCODING=UTF8
"D:\Program Files\PostgreSQL\16\bin\psql.exe" -U postgres -h localhost -d waternet_monitor -v ON_ERROR_STOP=1 -f seed.sql
if errorlevel 1 (
  echo FAILED: psql error - check that backend has started once (it seeds dma_zone)
  pause
  exit /b 1
)
echo DONE. You can re-run this anytime; it is idempotent.
pause
