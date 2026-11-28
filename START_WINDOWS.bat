@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  python -m pip install -r requirements.txt
  if errorlevel 1 goto end
  start "" http://localhost:8000
  python server.py
) else (
  py -3 -m pip install -r requirements.txt
  if errorlevel 1 goto end
  start "" http://localhost:8000
  py -3 server.py
)
:end
pause
