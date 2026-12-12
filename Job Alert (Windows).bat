@echo off
rem Double-click to see today's jobs (the first time, it asks a few questions).
cd /d "%~dp0"
where py >nul 2>nul && (py -3 job_alert.py %* & goto done)
where python >nul 2>nul && (python job_alert.py %* & goto done)
echo Python isn't installed. Install it from https://www.python.org/downloads/
echo During install, tick "Add python.exe to PATH". Then double-click this again.
:done
echo.
pause
