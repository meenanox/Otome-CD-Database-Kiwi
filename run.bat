@echo off
title Otome CD Collection
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python wasn't found. Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^).
  pause
  exit /b 1
)
python -c "import requests, bs4, mutagen, cryptography" >nul 2>nul
if errorlevel 1 (
  echo Installing requirements...
  python -m pip install -r requirements.txt
)
python app.py %*
pause
