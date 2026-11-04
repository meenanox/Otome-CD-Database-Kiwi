@echo off
title Build CD catalogs
cd /d "%~dp0..\.."
python -c "import requests, bs4" >nul 2>nul
if errorlevel 1 python -m pip install -r requirements.txt
rem  No argument = build every catalog (hibiki, stellaplayer, rejet, otomex, otome18x). Or: build_catalog.bat otomex
python tools\build_catalog.py %*
pause
