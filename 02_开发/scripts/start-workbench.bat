@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0workbench-start.ps1" %*
set "RC=%ERRORLEVEL%"
echo.
if not defined WB_NOPAUSE pause
exit /b %RC%
