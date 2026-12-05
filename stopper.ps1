# OrgChemBuddy 便携版停止服务（stopper.ps1）
$ErrorActionPreference = 'SilentlyContinue'
$killed = @()
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match 'uvicorn\s+agent_api' } |
    ForEach-Object { $killed += $_.ProcessId; Stop-Process -Id $_.ProcessId -Force }
try {
    Add-Type -AssemblyName PresentationFramework
    if ($killed.Count -gt 0) {
        [System.Windows.MessageBox]::Show("已停止 OrgChemBuddy 服务（PID: $($killed -join ', ')）", 'OrgChemBuddy', 'OK', 'Information') | Out-Null
    } else {
        [System.Windows.MessageBox]::Show('OrgChemBuddy 服务当前没有在运行。', 'OrgChemBuddy', 'OK', 'Information') | Out-Null
    }
} catch {}
