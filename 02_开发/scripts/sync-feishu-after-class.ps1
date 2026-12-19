param(
    [switch]$Force,   # 忽略课表判断，强制同步一次
    [switch]$Probe    # 只做诊断：看令牌/服务/课表窗口，不真的同步
)

# 课后自动同步飞书 -> 本地库
# 由定时任务在课间调用：只有"刚下课"才真的读飞书，没有课就什么都不做，避免无谓请求与被限频。

$ROOT  = Split-Path -Parent $PSScriptRoot          # 02_开发
$API   = Join-Path $ROOT 'services\api'
$DATA  = Join-Path $ROOT 'data'
$DB    = Join-Path $DATA 'workbench.db'
$CRED  = Join-Path $DATA 'lark_env.json'
$LOG   = Join-Path $DATA 'feishu_sync.log'
$PY    = Join-Path $API '.venv\Scripts\python.exe'
$CLASS = Join-Path $PSScriptRoot 'class_now.py'

function Write-Log($msg) {
    $line = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + '  ' + $msg
    Add-Content -LiteralPath $LOG -Value $line -Encoding UTF8
    Write-Host $line
}

# 1) 取当前会话语义下的飞书临时令牌（豆包按每次调用注入），全部以 DOUBAO_/LARK_ 开头的变量保存
$envKeys = Get-ChildItem env: | Where-Object { $_.Name -match '^DOUBAO_|^LARK_|CLI_TOKEN' }
$token = $env:DOUBAO_OFFICE_CLI_TOKEN

if ($Probe) {
    Write-Log ('[诊断] 令牌变量数=' + $envKeys.Count + ' 主令牌=' + [bool]$token)
}

if (-not $token) {
    Write-Log '[跳过] 本次执行环境没有飞书令牌，不发起同步'
    exit 0
}

# 2) 课表判断：刚下课才同步
$inWindow = 0
if (Test-Path $PY) {
    $out = cmd /c "set PYTHONPATH=&& `"$PY`" `"$CLASS`" `"$DB`" 45" 2>$null
    if ($out -and ($out -split "`n")[0].Trim() -eq '1') { $inWindow = 1 }
    foreach ($l in ($out -split "`n")) { if ($l -like 'HIT*') { Write-Log ('[课表] ' + $l.Trim()) } }
} else {
    Write-Log '[跳过] 找不到 venv python，无法判断课表'
    exit 0
}

if ($Probe) {
    Write-Log ('[诊断] 课后窗口命中=' + $inWindow)
}

if (-not $Force -and -not $inWindow) {
    Write-Log '[跳过] 这个时段没有刚下课的课，未调用飞书'
    exit 0
}

# 3) 后端是否在跑
$alive = (Test-NetConnection -ComputerName 127.0.0.1 -Port 8000 -InformationLevel Quiet -WarningAction SilentlyContinue)
if (-not $alive) {
    Write-Log '[跳过] 后端 8000 未启动，先打开工作台再来同步'
    exit 0
}

# 4) 把令牌落盘给后端兜底（后端常驻进程自己拿不到沙箱令牌）
$envMap = @{}
foreach ($k in $envKeys) { if ($k.Value) { $envMap[$k.Name] = [string]$k.Value } }
if ($envMap.ContainsKey('DOUBAO_OFFICE_CLI_TOKEN')) {
    $payload = @{
        updated = [int][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
        env     = $envMap
    }
    $json = $payload | ConvertTo-Json -Depth 4
    [IO.File]::WriteAllText($CRED, $json, (New-Object Text.UTF8Encoding($false)))
    Write-Log ('[凭据] 已写入 lark_env.json（' + $envMap.Count + ' 个变量）')
}

# 5) 自签教师令牌，调后端同步接口
function B64U([byte[]]$b) {
    ([Convert]::ToBase64String($b)) -replace '\+', '-' -replace '/', '_' -replace '=', ''
}
$exp = [int][DateTimeOffset]::UtcNow.AddHours(2).ToUnixTimeSeconds()
$pl = '{"u":"teacher","r":"teacher","exp":' + $exp + '}'
$pB = B64U ([Text.Encoding]::UTF8.GetBytes($pl))
$hm = New-Object Security.Cryptography.HMACSHA256
$hm.Key = [Text.Encoding]::UTF8.GetBytes('wb-teacher-local-secret-2026')
$sig = (B64U ($hm.ComputeHash([Text.Encoding]::UTF8.GetBytes($pB)))).Substring(0, 32)
$auth = @{ Authorization = 'Bearer ' + $pB + '.' + $sig }

$sw = [Diagnostics.Stopwatch]::StartNew()
try {
    # 用 WebClient 指定 UTF8：PowerShell 5.1 的 Invoke-RestMethod 会按 Latin-1 解 JSON，中文摘要会变乱码
    $wc = New-Object System.Net.WebClient
    $wc.Encoding = [Text.Encoding]::UTF8
    $wc.Headers.Add('Content-Type', 'application/json')
    $wc.Headers.Add('Authorization', $auth['Authorization'])
    $body = $wc.UploadString('http://127.0.0.1:8000/api/v1/sync/run', 'POST', '{}')
    $r = $body | ConvertFrom-Json
    $sw.Stop()
    $okText = if ($r.ok) { '成功' } else { '失败' }
    $bits = @()
    foreach ($f in @('note', 'message', 'reason', 'okCount', 'failCount')) {
        if ($r.PSObject.Properties[$f] -and $r.$f) { $bits += [string]$r.$f }
    }
    $note = ($bits -join ' ') -replace '\s+', ' '
    Write-Log ('[同步] ' + $okText + ' 耗时' + [math]::Round($sw.Elapsed.TotalSeconds, 1) + 's ' + $note)
    exit 0
} catch {
    $sw.Stop()
    Write-Log ('[同步] 异常 ' + $_.Exception.Message)
    exit 1
}
