# Retro-Learn desktop launcher
# - starts the local web agent (uvicorn on 127.0.0.1:8000) if it is not running yet
# - then opens the UI in a standalone app window (Edge/Chrome --app), falling back to the default browser
# Intended to be launched from a desktop shortcut, so it never shows a console window.

$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $py)) { $py = Join-Path $root 'runtime\python\python.exe' }
$agentDir = Join-Path $root 'retro-agent'
$log = Join-Path $root 'retro-agent\server.log'
$url = 'http://127.0.0.1:8000'

function Test-RetroServer {
    try {
        $r = Invoke-WebRequest -Uri "$url/health" -UseBasicParsing -TimeoutSec 2
        return ($r.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Show-Error($msg) {
    try {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show($msg, 'Retro-Learn', 'OK', 'Error') | Out-Null
    } catch {
        Write-Host $msg
    }
}

if (-not (Test-RetroServer)) {
    if (-not (Test-Path -LiteralPath $py)) { Show-Error "找不到 Python 环境：`n$py"; exit 1 }

    $serverScript = Join-Path $root 'server-hidden.ps1'
    Start-Process -FilePath 'powershell.exe' `
        -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', "`"$serverScript`"" `
        -WindowStyle Hidden

    $ok = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Milliseconds 500
        if (Test-RetroServer) { $ok = $true; break }
    }
    if (-not $ok) {
        Show-Error "Retro-Learn 服务启动超时。`n请查看日志：`n$log"
        exit 1
    }
}

# Open as a desktop-app style window (no browser chrome)
$edgePaths = @(
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
)
$chromePaths = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
)
$appArgs = @("--app=$url/", "--window-size=1440,960", "--window-position=160,90")

$browser = ($edgePaths + $chromePaths) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if ($browser) {
    Start-Process -FilePath $browser -ArgumentList $appArgs
} else {
    Start-Process $url
}
