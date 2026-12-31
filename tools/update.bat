@echo off
title Update Otome CD Collection
cd /d "%~dp0.."
rem  Windows marks files that came out of a zip or a browser and then asks "are you sure you
rem  want to run this software?" on every launch. Clear that mark (see run.bat for the same line).
dir /r "%~dp0*.bat" "%~dp0*.cmd" "%~dp0..\*.py" 2>nul | findstr /i /c:":Zone.Identifier" >nul && powershell -NoProfile -Command "Get-ChildItem -LiteralPath '%~dp0..' -Recurse -Depth 3 -File | Where-Object { $_.Extension -match '^\.(bat|cmd|py|pyw|ps1|lnk)$' } | Unblock-File -ErrorAction SilentlyContinue"
rem  Updates this folder to the latest version on GitHub. Your library (data\) is never touched.
rem  update.bat --check   only says whether an update is available
rem  Everything runs from one block so the update can replace this file safely.
rem  Find a Python that really runs (the Microsoft Store "python.exe" stub does nothing).
set "PY="
python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY (echo Python wasn't found. Install it from https://www.python.org/downloads/ & pause & exit /b 1)
(
  %PY% -c "import requests" >nul 2>nul || %PY% -m pip install -q requests
  %PY% update.py %*
  pause
  exit /b
)
