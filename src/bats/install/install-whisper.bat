@echo off
title Install Whisper transcription
cd /d "%~dp0..\.."
rem  Optional add-on. tools\run.bat never installs any of this.
rem  install-whisper.bat              install faster-whisper, then ask which models to download
rem  install-whisper.bat kotoba-v2    install faster-whisper and just that model
set "PY=python"
if defined OTOME_PYTHON set "PY=%OTOME_PYTHON%"
echo Installing faster-whisper and the CUDA 12 runtime (about 1 GB)...
if defined OTOME_PYDEPS (
  "%PY%" -m pip install --target "%OTOME_PYDEPS%" -r bats\install\requirements-whisper.txt
) else (
  "%PY%" -m pip install -r bats\install\requirements-whisper.txt
)
if errorlevel 1 (
  echo Install failed - see the messages above.
  pause
  exit /b 1
)
echo.
"%PY%" -X utf8 -m audio.transcribe %*
echo.
echo Restart the app to use the models. Run this again any time to add another one.
pause
