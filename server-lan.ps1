# OrgChemBuddy 手机服务：让同一 Wi-Fi 下的 Android 客户端连接本机后端
# 运行：powershell -ExecutionPolicy Bypass -File .\server-lan.ps1
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$agentDir = Join-Path $root 'retro-agent'

$candidates = @(
    (Join-Path $root '.venv\Scripts\python.exe'),
    (Join-Path $root 'runtime\python\python.exe'),
    (Join-Path $root 'runtime\python.exe')
)
$python = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $python) {
    Write-Host '没有找到 Python 运行时（.venv 或 runtime\python）。请从便携版目录运行本脚本。'
    exit 1
}

$listener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($listener) {
    Write-Host '8000 端口已被占用。请先关闭当前的 OrgChemBuddy 服务，再运行本脚本。'
    exit 1
}

$ips = @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
    Select-Object -ExpandProperty IPAddress -Unique)
Write-Host ''
Write-Host 'OrgChemBuddy 手机服务（局域网）'
Write-Host '手机和电脑必须连接同一个 Wi-Fi。在手机端填写以下任一地址：'
foreach ($ip in $ips) { Write-Host ("  http://{0}:8000" -f $ip) }
Write-Host ''
Write-Host '按 Ctrl+C 停止服务。首次启动时 Windows 防火墙可能弹窗，请允许专用网络。'
Write-Host ''

Set-Location -LiteralPath $agentDir
$env:PYTHONUTF8 = '1'
& $python -m uvicorn agent_api:app --host 0.0.0.0 --port 8000
