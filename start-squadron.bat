@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (python squadron.py %*) else (py -3 squadron.py %*)
pause
