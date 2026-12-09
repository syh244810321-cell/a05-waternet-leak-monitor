@echo off
chcp 65001 >nul
setlocal
title WaterNet - Archive Packer

rem ---------------------------------------------------------------
rem  WaterNet local archive packer  (pure ASCII, GBK-safe)
rem  Requires: git in PATH, Python 3.8+
rem ---------------------------------------------------------------

set "PY="
for %%P in (
  "%USERPROFILE%\.workbuddy\binaries\python\versions\3.13.12\python.exe"
  "%USERPROFILE%\miniconda3\python.exe"
  "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
  "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
) do (
  if not defined PY if exist %%P set "PY=%%~P"
)
if not defined PY (
  for /f "delims=" %%W in ('where python 2^>nul') do (
    if not defined PY set "PY=%%W"
  )
)
if not defined PY (
  echo.
  echo   [ERROR] Python not found. Install Python 3, or edit this file to set PY manually.
  echo.
  pause
  exit /b 1
)

echo.
echo   ============================================================
echo    WaterNet - local archive packer
echo   ============================================================
echo     Source   : %~dp0..
echo     Python   : %PY%
echo     Output   : D:\waibao\_archive
echo   ------------------------------------------------------------
echo     1  source only              approx 122 MB
echo     2  source + runnable jar    approx 173 MB
echo   ------------------------------------------------------------
echo.

set "ARG="
set /p CHOICE=  Choose [1/2] (default 1):
if "%CHOICE%"=="2" set "ARG=--with-jar"
echo.

"%PY%" "%~dp0pack-archive.py" %ARG%
set "RC=%ERRORLEVEL%"

echo.
if "%RC%"=="0" (
  echo   Done.
) else (
  echo   Failed with exit code %RC%.
)
echo.
pause
exit /b %RC%
