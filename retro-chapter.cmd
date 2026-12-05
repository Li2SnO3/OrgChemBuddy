@echo off
REM Chapter-restricted single-step retrosynthesis (curriculum scope control)
REM Usage examples:
REM   retro-chapter.cmd -p "CCOC(=O)CC" -c 5,6,7 -k 10
REM   retro-chapter.cmd -p "CC(=O)C=C(C)C" -c 1,2,3,4 -k 5 -o result.json
REM   retro-chapter.cmd -p "CCO" -c 7 --stock emol_under_2_carbons.txt -o result.json
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%ROOT%runtime\python\python.exe"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
set "MPLBACKEND=Agg"
if not exist "%PY%" (
  echo [ERROR] Python runtime not found: %PY%
  pause
  exit /b 1
)
pushd "%ROOT%SimpRetro4Learn"
"%PY%" "chapter_single_step\predict.py" %*
set "RC=%ERRORLEVEL%"
popd
exit /b %RC%
