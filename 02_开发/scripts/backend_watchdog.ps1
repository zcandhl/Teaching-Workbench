# Workbench backend watchdog: keep uvicorn alive on 127.0.0.1:8000.
# Registered as a Windows scheduled task every 5 minutes.
$root = Split-Path -Parent $PSScriptRoot
$api  = Join-Path $root 'services\api'
$log  = Join-Path $root 'data\backend.log'
$err  = Join-Path $root 'data\backend.err'
$health = 'http://127.0.0.1:8000/api/v1/health'

try {
    Invoke-RestMethod -Uri $health -TimeoutSec 5 | Out-Null
    exit 0
} catch { }

$cmd = "cmd.exe /c cd /d $api && .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 >> $log 2>> $err"
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd } | Out-Null

Start-Sleep -Seconds 4
try { Invoke-RestMethod -Uri $health -TimeoutSec 8 | Out-Null } catch { }
exit 0
