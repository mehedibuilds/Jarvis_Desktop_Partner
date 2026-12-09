@echo off
rem Starts the JARVIS brain. Safe by default: actions are only printed (dry run).
rem   start-brain.cmd          dry run (nothing on the PC is changed)
rem   start-brain.cmd live     real actions: volume, lock, apps, shutdown
cd /d "%~dp0"
if not exist ".venv\Scripts\activate.bat" (
  echo The .venv folder is missing. Follow "Run it on Windows" in README.md first.
  pause
  exit /b 1
)
call ".venv\Scripts\activate.bat"
if /i "%1"=="live" (set JARVIS_DRY_RUN=0) else (set JARVIS_DRY_RUN=1)
if "%JARVIS_DRY_RUN%"=="1" (echo Dry run: nothing will be changed on this PC.) else (echo LIVE mode: real PC actions.)
python -m brain.serve
pause
