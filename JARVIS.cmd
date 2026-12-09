@echo off
rem Opens JARVIS in its own window. Safe by default: PC actions are only printed (dry run).
rem   JARVIS.cmd          dry run
rem   JARVIS.cmd live     real actions: volume, lock, apps, shutdown
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo JARVIS is not set up yet. Double-click JARVIS-Setup.cmd first.
  pause
  exit /b 1
)
if /i "%1"=="live" (set "ARGS=--live") else (set "ARGS=")
".venv\Scripts\python.exe" -m brain.app %ARGS%
if errorlevel 1 pause
