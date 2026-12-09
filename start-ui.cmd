@echo off
rem Starts the JARVIS screen. Then open http://127.0.0.1:1420/ in Chrome.
cd /d "%~dp0ui"
if not exist node_modules (call npm install)
call npm run dev
pause
