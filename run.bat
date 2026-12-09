@echo off
title Otome CD Collection
cd /d "%~dp0"
rem Windows adds a hidden "downloaded from the internet" mark to files that come out of a zip or
rem a browser. While it is there, every double-click asks "are you sure you want to run this
rem software?" (Unknown Publisher) - about Windows, not about this app. Clear it for good.
dir /r "%~dp0*.bat" "%~dp0*.cmd" "%~dp0*.py" 2>nul | findstr /i /c:":Zone.Identifier" >nul && powershell -NoProfile -Command "Get-ChildItem -LiteralPath '%~dp0' -Recurse -Depth 2 -File | Where-Object { $_.Extension -match '^\.(bat|cmd|py|pyw|ps1|lnk)$' } | Unblock-File -ErrorAction SilentlyContinue"
rem Find a Python that really runs (the Microsoft Store "python.exe" stub exists but does nothing).
set "PY="
python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY (
  echo Python wasn't found. Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^),
  echo then run this again. If Windows opened the Microsoft Store instead, turn off the python.exe
  echo entries in Settings ^> Apps ^> Advanced app settings ^> App execution aliases.
  pause
  exit /b 1
)
%PY% -c "import requests, bs4, mutagen" >nul 2>nul
if errorlevel 1 (
  echo Installing requirements...
  %PY% -m pip install -r requirements.txt
)
rem The app's "Restart" button stops it with exit code 75, and this starts it again in this same
rem window (never a second window, and no "press any key" under the running app). Any other exit
rem code falls through to pause, as before.
set "OTOME_SUPERVISED=1"
:otome_run
%PY% app.py %*
if not "%ERRORLEVEL%"=="75" goto otome_done
set "OTOME_RESTARTED=1"
goto otome_run
:otome_done
pause
