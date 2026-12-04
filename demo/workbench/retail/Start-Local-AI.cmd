@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 goto plainpython
py -3 assistant_server.py
goto finish
:plainpython
python assistant_server.py
:finish
if errorlevel 1 pause
