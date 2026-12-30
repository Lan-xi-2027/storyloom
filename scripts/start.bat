@echo off
setlocal
cd /d "%~dp0\.."
if not exist .venv (
  py -3 -m venv .venv
  if errorlevel 1 exit /b 1
)
call .venv\Scripts\activate.bat
python -m pip install -e .
if errorlevel 1 exit /b 1
start "" http://127.0.0.1:8765
storyloom %*
