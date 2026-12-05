# Retro-Learn 后台服务启动器（开发环境 / 便携安装包通用）
# - 自动选择 Python 运行时：优先 .venv，其次 runtime\python（便携包）
# - 配置（API Key / 知识库 / 点评开关）由程序从 retro-agent\config\settings.json 读取，
#   修改后即时生效，不需要重启本服务
# - 日志写入 retro-agent\server.log
$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$agentDir = Join-Path $root 'retro-agent'
$log = Join-Path $agentDir 'server.log'

$candidates = @(
    (Join-Path $root '.venv\Scripts\python.exe'),
    (Join-Path $root 'runtime\python\python.exe'),
    (Join-Path $root 'runtime\python.exe')
)
$python = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $python) {
    "[$(Get-Date -Format s)] [ERROR] Python runtime not found. Checked: $($candidates -join '; ')" | Out-File -LiteralPath $log -Append -Encoding utf8
    exit 1
}

$listener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($listener) {
    "[$(Get-Date -Format s)] [INFO] port 8000 already in use, skip start" | Out-File -LiteralPath $log -Append -Encoding utf8
    exit 0
}

Set-Location $agentDir
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
"[$(Get-Date -Format s)] [INFO] starting uvicorn with $python" | Out-File -LiteralPath $log -Append -Encoding utf8
& $python -m uvicorn agent_api:app --host 127.0.0.1 --port 8000 *>> $log
