@echo off
rem Checks this PC and tells you exactly what is wrong. Saves the report to %USERPROFILE%\.jarvis\doctor.txt
rem   JARVIS-Doctor.cmd            check only
rem   JARVIS-Doctor.cmd repair     also try older versions of packages Windows blocked
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe" & goto run)
where py >nul 2>nul
if not errorlevel 1 (set "PY=py -3" & goto run)
set "PY=python"
:run
if /i "%1"=="repair" (%PY% -m brain.doctor --repair) else (%PY% -m brain.doctor)
echo.
pause
