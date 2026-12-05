@echo off
rem Prefer the native desktop app (own window, no browser). Falls back to the legacy PS launcher.
if exist "%~dp0OrgChemBuddy.exe" (
    start "" "%~dp0OrgChemBuddy.exe"
    exit /b 0
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0launcher.ps1"
exit /b 0
