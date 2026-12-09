@echo off
setlocal
rem One-time setup: installs what JARVIS needs and puts a JARVIS icon on your Desktop.
rem Needs Python 3.11 or newer and an internet connection. Safe to run again.
cd /d "%~dp0"
echo.
echo === JARVIS setup ===
echo.

rem use the first Python that is 3.11 or newer (the "py" launcher can point at an old one)
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" >nul 2>nul && set "PY=python"
if not defined PY goto nopython

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] Creating the private Python environment...
  %PY% -m venv .venv
  if errorlevel 1 goto failed
) else (
  echo [1/3] Python environment already exists.
)

echo [2/3] Installing JARVIS (this takes a few minutes the first time)...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --quiet -e .
if errorlevel 1 goto failed

echo [3/3] Putting JARVIS on your Desktop...
powershell -NoProfile -Command "$d=[Environment]::GetFolderPath('Desktop'); $w=New-Object -ComObject WScript.Shell; foreach($n in @(@('JARVIS','JARVIS.cmd'),@('JARVIS (live)','JARVIS-live.cmd'))){ $s=$w.CreateShortcut($d+'\'+$n[0]+'.lnk'); $s.TargetPath='%~dp0'+$n[1]; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0assets\jarvis.ico'; $s.WindowStyle=7; $s.Save() }"

echo.
echo Done. Double-click "JARVIS" on your Desktop.
echo ("JARVIS (live)" really controls this PC. Start with plain "JARVIS", which only pretends.)
echo.
choice /c YN /m "Open JARVIS now"
if errorlevel 2 goto end
call "%~dp0JARVIS.cmd"
goto end

:nopython
echo Python 3.11 or newer was not found.
echo Install it with:   winget install -e --id Python.Python.3.13
echo then close this window, open a new one, and run JARVIS-Setup.cmd again.
pause
exit /b 1

:failed
echo.
echo Something went wrong above. Send me that text and I will fix it.
pause
exit /b 1

:end
endlocal
