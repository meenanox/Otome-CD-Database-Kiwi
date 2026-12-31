@echo off
title otomex.net backup scrape
cd /d "%~dp0..\..\.."
rem  Scrapes the archived otomex.net into data\JSONS\otomex_all_cds.json (covers in data\scrape_covers), women's section first.
rem  Safe to close at any time; run again to continue. Add --status to see progress.
chcp 65001 >nul
python tools\otomex_scrape.py %*
pause
