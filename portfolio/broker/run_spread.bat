@echo off
REM Robo-Advisor: spread snapshot job (regular + odd lot) for Windows Task Scheduler.
REM Details and Chinese notes: sj_spread_job.py
cd /d "%~dp0"
"%~dp0..\..\..\.venv\Scripts\python.exe" sj_spread_job.py
