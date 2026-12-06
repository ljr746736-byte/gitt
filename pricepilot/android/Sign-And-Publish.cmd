@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  python "%~dp0sign_on_windows.py" --publish
) else (
  py -3 "%~dp0sign_on_windows.py" --publish
)
pause
