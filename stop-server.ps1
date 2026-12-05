# Stop the local Retro-Learn web agent (all python processes running uvicorn agent_api).
$ErrorActionPreference = 'SilentlyContinue'
$killed = @()
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match 'uvicorn\s+agent_api' } |
    ForEach-Object {
        $killed += $_.ProcessId
        Stop-Process -Id $_.ProcessId -Force
    }

if ($killed.Count -gt 0) {
    Write-Host ("Stopped Retro-Learn server (PID: " + ($killed -join ', ') + ")")
} else {
    Write-Host "No Retro-Learn server is running."
}
