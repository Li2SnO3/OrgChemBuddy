@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0stopper.ps1"
exit /b 0
