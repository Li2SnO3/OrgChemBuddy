<#
.SYNOPSIS
  撤销「本校课程版」映射，恢复成论文原版章节库 + 原版网页章节面板。
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $py)) { $py = Join-Path $root 'runtime\python\python.exe' }
$activeFile = Join-Path $root 'course_mapping\active_course.json'

if (Test-Path -LiteralPath $activeFile) {
    Remove-Item -LiteralPath $activeFile -Force
    Write-Host "[OK] 已移除课程映射记录（引擎回到论文原版 library_1270）"
}

if (Test-Path -LiteralPath $py) {
    & $py (Join-Path $root 'course_mapping\patch_ui_chapters.py') --revert --profile x --library x
}

Write-Host "重启服务..."
& (Join-Path $root 'stop-server.ps1') | Out-Null
Start-Sleep -Seconds 1
Start-Process -FilePath 'powershell.exe' `
    -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', "`"$(Join-Path $root 'server-hidden.ps1')`"" `
    -WindowStyle Hidden

$ok = $false
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        if ((Invoke-WebRequest -Uri 'http://127.0.0.1:8000/health' -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200) { $ok = $true; break }
    } catch { }
}
if ($ok) {
    Write-Host "[OK] 已恢复原版并重启服务：http://127.0.0.1:8000"
} else {
    Write-Warning "服务重启超时，请看 retro-agent\server.log"
}
