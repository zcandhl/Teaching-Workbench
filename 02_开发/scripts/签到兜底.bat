@echo off
chcp 65001 >nul
setlocal
set "ROOT=%~dp0.."
set "API=%ROOT%\services\api"
cd /d "%API%" || exit /b 1
echo [%date% %time%] 签到兜底开始 >> "%ROOT%\data\sign_backup.log"
.venv\Scripts\python.exe -c "from app import collect; print(collect.run('sign'))" >> "%ROOT%\data\sign_backup.log" 2>&1
exit /b 0
