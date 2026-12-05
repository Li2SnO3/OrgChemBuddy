@echo off
REM Start the Retro-Learn web agent in this window (Ctrl+C to stop) and open the browser.
REM Credentials: retro-agent\agent_config.ps1 ; active course mapping: course_mapping\active_course.json
setlocal
set "ROOT=%~dp0"
set "SERVER=%ROOT%server-hidden.ps1"

if not exist "%ROOT%.venv\Scripts\python.exe" (
  echo [ERROR] venv not found: %ROOT%.venv
  pause & exit /b 1
)
if not exist "%SERVER%" (
  echo [ERROR] server script not found: %SERVER%
  pause & exit /b 1
)

echo Starting Retro-Learn web agent on http://127.0.0.1:8000 ...
echo (Close this window or press Ctrl+C to stop the server.)
echo.

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "Start-Process cmd -ArgumentList '/c','timeout /t 4 >nul ^&^& start http://127.0.0.1:8000' -WindowStyle Hidden;" ^
  "& '%SERVER%'"

exit /b %ERRORLEVEL%
