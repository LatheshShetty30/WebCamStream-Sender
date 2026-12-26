@echo off
rem Double-click to install (first time) and start the sender app.
cd /d "%~dp0"
if not exist .venv (
  python -m venv .venv || goto :error
  .venv\Scripts\python -m pip install -r requirements.txt || goto :error
)
start "" .venv\Scripts\pythonw app.py
exit /b 0
:error
echo Setup failed. Delete the .venv folder and try again.
pause
