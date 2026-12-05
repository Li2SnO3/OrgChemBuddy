@echo off
REM Render a route-result JSON into an HTML route view and open it in the browser
REM Usage:
REM   retro-view.cmd result.json
REM   retro-view.cmd result.json my_view.html
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%ROOT%runtime\python\python.exe"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
if "%~1"=="" (
  echo Usage: retro-view.cmd ^<result.json^> [output.html]
  exit /b 1
)
if not exist "%PY%" (
  echo [ERROR] Python runtime not found: %PY%
  pause
  exit /b 1
)
set "JSON=%~f1"
set "HTML=%~2"
if "%HTML%"=="" set "HTML=%~dpn1_view.html"
"%PY%" "%ROOT%retro-learn-skill\scripts\visualize.py" "%JSON%" -o "%HTML%"
if exist "%HTML%" (
  echo.
  echo Opening: %HTML%
  start "" "%HTML%"
)
