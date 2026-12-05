@echo off
REM Stop the local Retro-Learn web agent (frees port 8000).
setlocal
set "ROOT=%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%stop-server.ps1"
pause
