@echo off
title Update Otome CD Collection
cd /d "%~dp0"
rem  Updates this folder to the latest version on GitHub. Your library (data\) is never touched.
rem  update.bat --check   only says whether an update is available
rem  Everything runs from one block so the update can replace this file safely.
(
  where python >nul 2>nul || (echo Python wasn't found. Install it from https://www.python.org/downloads/ & pause & exit /b 1)
  python -c "import requests" >nul 2>nul || python -m pip install -q requests
  python update.py %*
  pause
  exit /b
)
