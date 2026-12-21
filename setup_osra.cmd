@echo off
setlocal
pushd "%~dp0"
if not exist "runtime\python\python.exe" (
  echo Place this update next to OrgChemBuddy.exe, then try again.
  pause
  exit /b 1
)
"runtime\python\python.exe" -X utf8 "scripts\setup_osra.py"
set "rc=%ERRORLEVEL%"
popd
pause
exit /b %rc%
