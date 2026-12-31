@echo off
rem Optional tools for Otome CD Collection (FFmpeg, 7-Zip, WinRAR). Nothing here is required.
rem   install_tools.bat          shows each tool and asks before installing the missing ones
rem   install_tools.bat ffmpeg   just that tool (or 7zip, winrar)
cd /d "%~dp0..\.."
chcp 65001 >nul
set "PY=python"
if defined OTOME_PYTHON set "PY=%OTOME_PYTHON%"
"%PY%" --version >nul 2>nul
if errorlevel 1 (
  echo Python wasn't found. Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^),
  echo or restart the desktop app if this is its Tools button.
  pause
  exit /b 1
)
"%PY%" -m audio.optional_tools %*
echo.
pause
