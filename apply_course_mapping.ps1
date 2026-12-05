<#
.SYNOPSIS
  应用「本校课程版」章节映射：切换章节模板库、改写网页版章节面板，并重启服务。

.EXAMPLE
  .\apply_course_mapping.ps1 -Dataset .\course_mapping\library_course_chapter_templates.json -Profile .\course_mapping\course_profile.json

.EXAMPLE
  # 只切换引擎用的数据集，不改网页面板
  .\apply_course_mapping.ps1 -Dataset ... -Profile ... -NoUi
#>
param(
    [Parameter(Mandatory = $true)][string]$Dataset,
    [Parameter(Mandatory = $true)][string]$Profile,
    [switch]$NoUi
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $py)) { $py = Join-Path $root 'runtime\python\python.exe' }
$activeFile = Join-Path $root 'course_mapping\active_course.json'

function Resolve-File([string]$path) {
    if (-not [System.IO.Path]::IsPathRooted($path)) { $path = Join-Path $root $path }
    return [System.IO.Path]::GetFullPath($path)
}

$Dataset = Resolve-File $Dataset
$Profile = Resolve-File $Profile
foreach ($f in @($Dataset, $Profile)) {
    if (-not (Test-Path -LiteralPath $f)) { throw "找不到文件：$f" }
}
if (-not (Test-Path -LiteralPath $py)) { throw "找不到 Python 环境：$py" }

# 校验章节库
$lib = Get-Content -LiteralPath $Dataset -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $lib.templates -or -not $lib.available_chapters) { throw "不是有效的章节模板库：$Dataset" }
if ($lib.library_version -ne 'library_1270') { throw "章节库 library_version 必须是 library_1270，当前为：$($lib.library_version)" }

# 记录当前生效的课程映射（server-hidden.ps1 会读取它设置 RETRO_CHAPTER_DATASET）
$payload = [ordered]@{
    dataset    = $Dataset
    profile    = $Profile
    ui_patched = (-not $NoUi)
    applied_at = (Get-Date).ToString('s')
}
$payload | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $activeFile -Encoding UTF8
Write-Host "[OK] 已记录生效课程：$activeFile"

if (-not $NoUi) {
    & $py (Join-Path $root 'course_mapping\patch_ui_chapters.py') --profile $Profile --library $Dataset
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
    Write-Host "[OK] 服务已重启：http://127.0.0.1:8000  （章节库：$(Split-Path -Leaf $Dataset)）"
    Write-Host "     刷新或重开应用窗口即可看到新的章节面板。"
} else {
    Write-Warning "服务重启超时，请看 retro-agent\server.log"
}
