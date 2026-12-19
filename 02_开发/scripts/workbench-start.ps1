<#
教师工作台 一键启动
用法：
  直接双击同目录下的「一键启动工作台.bat」，或
  powershell -ExecutionPolicy Bypass -File .\workbench-start.ps1 [-NoBrowser] [-Rebuild]
逻辑：检测 8000 / 4173 是否已在跑 → 缺谁起谁 → 等就绪 → 汇总健康状态 → 打开教师端页面
#>
param(
  [switch]$NoBrowser,
  [switch]$Rebuild
)

$ErrorActionPreference = 'Stop'
try {
  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
  $OutputEncoding = [System.Text.Encoding]::UTF8
} catch { }
$ROOT = Split-Path -Parent $PSScriptRoot          # 02_开发
$API  = Join-Path $ROOT 'services\api'
$WEB  = Join-Path $ROOT 'workbench'
$PY   = Join-Path $API  '.venv\Scripts\python.exe'
$RUNTIME = Join-Path $ROOT 'runtime\python313\python.exe'
$DIST = Join-Path $WEB  'dist\index.html'

function Write-Step($msg) { Write-Host "  $msg" }

function Test-Listening([int]$port) {
  try {
    $c = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction Stop
    return [bool]$c
  } catch {
    $out = netstat -ano | Select-String -Pattern (":$port\s+.*LISTENING")
    return [bool]$out
  }
}

function Wait-Http([string]$url, [int]$seconds) {
  $deadline = (Get-Date).AddSeconds($seconds)
  while ((Get-Date) -lt $deadline) {
    try {
      $r = Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3
      if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 400) { return $true }
    } catch { }
    Start-Sleep -Milliseconds 800
  }
  return $false
}

# PowerShell 5.1 默认按 Latin-1 解 JSON，中文会乱码；这里按 UTF-8 取正文
function Get-TextUtf8([string]$url) {
  $wc = New-Object System.Net.WebClient
  $wc.Encoding = [System.Text.Encoding]::UTF8
  try { return $wc.DownloadString($url) } finally { $wc.Dispose() }
}

Write-Host ''
Write-Host '==== 教师工作台 启动 ====' -ForegroundColor Cyan
Write-Host "项目目录: $ROOT"

# 0. 前置检查
if (-not (Test-Path $PY))  { Write-Host "[错误] 找不到后端虚拟环境: $PY" -ForegroundColor Red; exit 1 }
if (-not (Test-Path $RUNTIME)) { Write-Host "[提示] 项目自带的独立 Python 运行时缺失: $RUNTIME（后端可能起不来，需还原 runtime\python313）" -ForegroundColor Yellow }
if (-not (Test-Path (Join-Path $WEB 'node_modules'))) { Write-Host "[错误] 前端依赖缺失，请先在 workbench 目录执行 npm install" -ForegroundColor Red; exit 1 }

if ($Rebuild -or -not (Test-Path $DIST)) {
  Write-Host '[构建] 前端 dist' -ForegroundColor Yellow
  Push-Location $WEB
  & cmd /c "npm run build > build.log 2>&1"
  Pop-Location
  if (-not (Test-Path $DIST)) { Write-Host '[错误] 前端构建失败，详见 workbench\build.log' -ForegroundColor Red; exit 1 }
}

# 1. 后端
if (Test-Listening 8000) {
  Write-Step '[跳过] 后端 8000 已在运行'
} else {
  Write-Step '[启动] 后端 8000'
  $log = Join-Path $API 'api.log'
  Start-Process -FilePath $PY `
    -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8000' `
    -WorkingDirectory $API -WindowStyle Hidden `
    -RedirectStandardOutput $log -RedirectStandardError "$log.err"
}

# 2. 前端
if (Test-Listening 4173) {
  Write-Step '[跳过] 前端 4173 已在运行'
} else {
  Write-Step '[启动] 前端 4173'
  Start-Process -FilePath 'cmd.exe' `
    -ArgumentList '/c','npm run preview -- --port 4173 --host 0.0.0.0 > preview.log 2>&1' `
    -WorkingDirectory $WEB -WindowStyle Hidden
}

# 3. 校友邦专用浏览器（登录态是 session cookie，必须靠这个浏览器常驻 + 后台心跳保活）
$XybTools = Join-Path $API 'tools'
$xybS = $null
if (Test-Path (Join-Path $XybTools 'xyb_session.js')) {
  Push-Location $XybTools
  try {
    Write-Step '[检查] 校友邦专用浏览器 9222'
    $raw = & node xyb_session.js check 2>$null | Select-Object -Last 1
    if ($raw) { $xybS = $raw | ConvertFrom-Json }
    if (-not $xybS -or -not $xybS.cdp) {
      Write-Step '[启动] 校友邦专用浏览器'
      & node xyb_session.js open | Out-Null
      Start-Sleep -Seconds 6
      $raw = & node xyb_session.js check 2>$null | Select-Object -Last 1
      if ($raw) { $xybS = $raw | ConvertFrom-Json }
    }
  } catch { }
  Pop-Location
  if ($xybS -and $xybS.login) {
    Write-Step ("  校友邦已登录：{0}（后台每 10 分钟心跳保活）" -f $xybS.state.user)
  } else {
    Write-Host '  [需登录] 校友邦未登录：请在专用浏览器窗口登录一次，再回工作台点「记住登录」' -ForegroundColor Yellow
  }
}

# 4. 等就绪
Write-Step '[等待] 后端健康检查...'
$apiOk = Wait-Http 'http://127.0.0.1:8000/api/v1/health' 45
Write-Step '[等待] 前端页面...'
$webOk = Wait-Http 'http://127.0.0.1:4173/' 30

Write-Host ''
if (-not $apiOk -or -not $webOk) {
  Write-Host '启动失败：' -ForegroundColor Red
  if (-not $apiOk) { Write-Host "  后端 45 秒内未就绪，日志: $API\api.log" }
  if (-not $webOk) { Write-Host "  前端 30 秒内未就绪，日志: $WEB\preview.log" }
  exit 1
}

# 5. 健康汇总
try {
  $h = (Get-TextUtf8 'http://127.0.0.1:8000/api/v1/health') | ConvertFrom-Json
  Write-Host '外部连接状态：' -ForegroundColor Cyan
  foreach ($it in $h.items) {
    $mark = 'OK  '
    if (-not $it.ok) { $mark = 'WARN' }
    Write-Host ("  [{0}] {1} - {2}" -f $mark, $it.system, $it.detail)
  }
} catch {
  Write-Host '  （健康详情读取失败，但服务已在监听）' -ForegroundColor Yellow
}

# 6. 局域网 IP（学生端用）
$lan = @()
try {
  $lan = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop |
          Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' }).IPAddress
} catch { }

Write-Host ''
Write-Host '访问地址：' -ForegroundColor Cyan
Write-Host '  教师端  http://127.0.0.1:4173/'
if ($lan.Count -gt 0) {
  foreach ($ip in $lan) { Write-Host ("  学生端  http://{0}:4173/student.html" -f $ip) }
} else {
  Write-Host '  学生端  http://<本机局域网IP>:4173/student.html'
}
Write-Host '  接口文档 http://127.0.0.1:8000/docs'

if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:4173/' }
Write-Host ''
Write-Host '启动完成。' -ForegroundColor Green
