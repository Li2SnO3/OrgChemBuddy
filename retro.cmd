@echo off
REM Retro-Learn engine launcher (single-step / multi-step beam search)
REM Usage examples:
REM   retro.cmd -s "CC(=O)C=C(C)C" -k 5 -o result.json
REM   retro.cmd -s "CC(=O)C=C(C)C" --steps 3 --per-step-top-k 3 --beam-width 8 -o route.json
REM   retro.cmd -s "CC(=O)C=C(C)C" --steps 5 -pr "c1ccccc1" -db emol_under_4_carbons -o route.json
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
"%PY%" "%ROOT%retro-learn-skill\scripts\run_retro.py" %*
