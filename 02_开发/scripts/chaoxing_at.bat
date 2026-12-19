@echo off
chcp 65001 >nul
set "ROOT=%~dp0.."
set "API=%ROOT%\services\api"
set "LOG=%ROOT%\data\sign_at.log"
cd /d "%API%"
set PYTHONPATH=%API%
echo [%date% %time%] run %1>> "%LOG%"
"%API%\.venv\Scripts\python.exe" -c "from app import collect; print(collect.run('%1'))" >> "%LOG%" 2>&1
