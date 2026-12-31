@echo off
title pokedora.com backup scrape
cd /d "%~dp0..\..\.."
rem  Scrapes the archived pokedora.com (snapshots from Jan 2025 on) into data\JSONS\pokedora_all_cds.json.
rem  Safe to close at any time; run again to continue. Add --status to see progress.
chcp 65001 >nul
python tools\pokedora_scrape.py %*
pause
