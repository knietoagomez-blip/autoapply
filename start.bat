@echo off
rem T25: double-click on Windows to open HandsOff.
cd /d "%~dp0"
if not exist venv\Scripts\activate.bat (
  echo No venv yet. Run once in this folder:
  echo   py -m venv venv ^&^& venv\Scripts\activate ^&^& pip install -r requirements.txt ^&^& playwright install chromium
  pause
  exit /b 1
)
call venv\Scripts\activate.bat
rem web.py updates HandsOff before it starts (updater.py), which can change this file while it runs.
rem One bracketed line is read in full first, so the rest of the old file is never read after that.
(python web.py & pause & exit /b)
