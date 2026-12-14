@echo off
title Install Flow Control
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0app\install.ps1"
if errorlevel 1 (
  echo.
  echo Install failed. Check that Python 3.10+ is on PATH and see README.md for troubleshooting.
  pause
  exit /b 1
)
timeout /t 3 >nul
