# 在桌面创建 OrgChemBuddy 快捷方式
# 指向应用根目录下的桌面版 exe；找不到时提示，不再回退到旧启动脚本。
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$desktop = [Environment]::GetFolderPath('Desktop')
$exe = Join-Path $root 'OrgChemBuddy.exe'
$link = Join-Path $desktop 'OrgChemBuddy.lnk'

if (-not (Test-Path -LiteralPath $exe)) {
    Write-Host "没有找到：$exe"
    Write-Host "请把本脚本放在应用根目录（与 OrgChemBuddy.exe 同级）。"
    exit 1
}

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($link)
$sc.TargetPath = $exe
$sc.WorkingDirectory = $root
$sc.IconLocation = "$exe,0"
$sc.Description = 'OrgChemBuddy 逆合成路线规划（桌面版）'
$sc.Save()

if (Test-Path -LiteralPath $link) {
    Write-Host "已创建桌面快捷方式：$link"
    exit 0
} else {
    Write-Host "创建失败：$link"
    exit 1
}
