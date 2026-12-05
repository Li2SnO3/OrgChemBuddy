# OrgChemBuddy 便携版启动器（launcher.ps1）
$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$url = 'http://127.0.0.1:8000'
$log = Join-Path $root 'launcher.log'

function Write-Log($msg) {
    try { "[$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))] $msg" | Out-File -LiteralPath $log -Append -Encoding utf8 } catch {}
}
function Test-RetroHealth {
    try { return (Invoke-WebRequest -Uri "$url/health" -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200 }
    catch { return $false }
}
function Show-LogError($text) {
    try {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show($text, 'OrgChemBuddy', 'OK', 'Error') | Out-Null
    } catch {}
    try { Start-Process notepad.exe $log } catch {}
}

Write-Log '--- launcher start ---'

if (-not (Test-RetroHealth)) {
    Write-Log 'server not running, starting server-hidden.ps1'
    Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', "`"$root\server-hidden.ps1`"" -WindowStyle Hidden
    $ok = $false
    for ($i = 0; $i -lt 80; $i++) {
        Start-Sleep -Milliseconds 500
        if (Test-RetroHealth) { $ok = $true; break }
    }
    Write-Log "health after start: $ok"
    if (-not $ok) {
        Show-LogError "OrgChemBuddy 服务启动失败。`n请把日志文件发给开发者：`n$log"
        exit 1
    }
} else {
    Write-Log 'server already running'
}

# 检查是否已配置 API Key；没配置就顺便打开设置页
$needKey = $false
try {
    $settings = Invoke-RestMethod -Uri "$url/api/settings" -TimeoutSec 5
    if (-not $settings.llm.api_key_set) { $needKey = $true }
} catch { Write-Log 'read settings failed' }
Write-Log "needKey=$needKey"

$browser = @(
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1

# 加时间戳参数，强制加载最新页面（避免旧版页面缓存）；默认打开中文界面
$pageUrl = "$url/static/index_CN.html?t=" + [DateTimeOffset]::Now.ToUnixTimeMilliseconds()
Write-Log "page url: $pageUrl"

if ($browser) {
    Write-Log "opening app window: $browser"
    Start-Process -FilePath $browser -ArgumentList @("--app=$pageUrl", "--window-size=1440,960")
} else {
    Write-Log 'opening default browser'
    Start-Process $pageUrl
}

if ($needKey) {
    Start-Sleep -Milliseconds 1200
    Write-Log 'opening settings page (no API key configured)'
    Start-Process "$url/settings"
}

Write-Log '--- launcher done ---'
