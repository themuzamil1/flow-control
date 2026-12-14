@echo off
title Flow Control Setup
cd /d "%~dp0"
python setup.py %*
if errorlevel 1 (
  echo.
  echo Setup failed. Read the message above or check README.md.
  pause
  exit /b 1
)
echo.
pause
