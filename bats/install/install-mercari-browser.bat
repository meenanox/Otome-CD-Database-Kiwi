@echo off
title Install the Mercari browser
cd /d "%~dp0..\.."
rem  Optional add-on. Second-hand search reads Mercari through a background browser (Playwright's
rem  Chromium, about 150 MB). Without it Mercari just gets an "open search" link.
python -m pip install -q "playwright>=1.40"
if errorlevel 1 goto failed
python -m playwright install chromium
if errorlevel 1 goto failed
echo.
echo The Mercari browser is ready. Search again in Second-hand (no restart needed).
pause
exit /b 0
:failed
echo Install failed - see the messages above.
pause
exit /b 1
