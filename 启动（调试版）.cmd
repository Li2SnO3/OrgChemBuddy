@echo off
cd /d "%~dp0"
echo Running launcher in debug mode...
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0launcher.ps1"
echo.
echo Done. If there are errors above, please screenshot them.
echo Log file: launcher.log
pause
