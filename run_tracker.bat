@echo off
REM Checks OLX once, then opens the HTML report.
cd /d "%~dp0"
python cpu_tracker.py
if exist report.html start "" report.html
pause
