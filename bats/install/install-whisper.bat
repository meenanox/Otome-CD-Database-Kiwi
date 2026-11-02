@echo off
title Install Whisper transcription
cd /d "%~dp0..\.."
rem  Optional add-on. run.bat never installs any of this.
rem  install-whisper.bat              install faster-whisper, then ask which models to download
rem  install-whisper.bat kotoba-v2    install faster-whisper and just that model
echo Installing faster-whisper and the CUDA 12 runtime (about 1 GB)...
python -m pip install -r bats\install\requirements-whisper.txt
if errorlevel 1 (
  echo Install failed - see the messages above.
  pause
  exit /b 1
)
echo.
python -X utf8 -m audio.transcribe %*
echo.
echo Restart run.bat to use the models. Run this again any time to add another one.
pause
