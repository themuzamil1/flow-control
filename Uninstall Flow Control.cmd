@echo off
title Uninstall Flow Control
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0app\install.ps1" -Remove
pause
