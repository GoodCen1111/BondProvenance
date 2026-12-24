@echo off
setlocal
set "ROOT=%~dp0"
set "PY=%BP_PYTHON%"
if "%PY%"=="" if exist "D:\zuxue\.venv313\Scripts\python.exe" set "PY=D:\zuxue\.venv313\Scripts\python.exe"
if "%PY%"=="" set "PY=python"
if "%BP_HOST%"=="" set "BP_HOST=127.0.0.1"
if "%BP_PORT%"=="" set "BP_PORT=8000"
cd /d "%ROOT%"
echo.
echo BondProvenance Web  -^>  http://%BP_HOST%:%BP_PORT%
echo Press Ctrl+C to stop.
echo.
"%PY%" -m uvicorn app:app --host %BP_HOST% --port %BP_PORT% --workers 1
