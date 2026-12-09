@echo off
rem Starts JARVIS automatically when you sign in to Windows.
rem   JARVIS-Autostart.cmd          turn on, with real PC control (like "JARVIS (live)")
rem   JARVIS-Autostart.cmd dry      turn on, safe dry run (actions are only shown)
rem   JARVIS-Autostart.cmd off      turn off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (echo JARVIS is not set up yet. Run JARVIS-Setup.cmd first. & pause & exit /b 1)
set "MODE=live"
if /i "%1"=="dry" set "MODE=on"
if /i "%1"=="off" set "MODE=off"
".venv\Scripts\python.exe" -m brain.app --autostart %MODE%
pause
