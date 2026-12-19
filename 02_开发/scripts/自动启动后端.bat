@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0.."
set "API=%ROOT%\services\api"
set "DATADIR=%ROOT%\data"

netstat -ano | findstr /r /c:":8000 .*LISTENING" >nul
if errorlevel 1 (
  start "" /min cmd /c "cd /d %API% && .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 >> %DATADIR%\backend.log 2>> %DATADIR%\backend.err"
)
exit /b 0
