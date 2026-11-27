@echo off
rem T25: double-click on Windows to open AutoApply.
cd /d "%~dp0"
if not exist venv\Scripts\activate.bat (
  echo No venv yet. Run once in this folder:
  echo   py -m venv venv ^&^& venv\Scripts\activate ^&^& pip install -r requirements.txt ^&^& playwright install chromium
  pause
  exit /b 1
)
call venv\Scripts\activate.bat
python web.py
pause
