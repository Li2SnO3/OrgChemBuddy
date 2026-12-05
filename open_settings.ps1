# 打开 OrgChemBuddy 设置页面（open_settings.ps1）
# 有桌面版 exe 时直接用它打开设置页（原生窗口）；否则退回浏览器。
$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$exe = Join-Path $root 'OrgChemBuddy.exe'
if (Test-Path -LiteralPath $exe) {
    Start-Process -FilePath $exe -ArgumentList '--settings'
    exit 0
}

$url = 'http://127.0.0.1:8000'
function Test-RetroHealth {
    try { return (Invoke-WebRequest -Uri "$url/health" -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200 } catch { return $false }
}
if (-not (Test-RetroHealth)) {
    Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', "`"$root\server-hidden.ps1`"" -WindowStyle Hidden
    for ($i = 0; $i -lt 80; $i++) {
        Start-Sleep -Milliseconds 500
        if (Test-RetroHealth) { break }
    }
}
Start-Process "$url/settings"
