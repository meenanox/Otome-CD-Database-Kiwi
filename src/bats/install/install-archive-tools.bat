@echo off
title Install archive tools
rem  Optional add-on. .zip works without it; .7z / .rar CDs need 7-Zip (or WinRAR).
where 7z >nul 2>nul && goto done
if exist "%ProgramFiles%\7-Zip\7z.exe" goto done
if exist "%ProgramFiles%\WinRAR\UnRAR.exe" goto done
echo 7-Zip wasn't found. Installing it with winget...
winget install --id 7zip.7zip -e --accept-source-agreements --accept-package-agreements
if errorlevel 1 (
  echo.
  echo Couldn't install automatically. Download 7-Zip from https://www.7-zip.org/ ^(or install WinRAR^).
  pause
  exit /b 1
)
:done
echo.
echo Archive tools are ready. Restart tools\run.bat if it was open.
pause
