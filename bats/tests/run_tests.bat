@echo off
title Otome CD tests
cd /d "%~dp0..\.."
rem  Runs every tests\test_*.py on its own and lists the ones that fail.
set PYTHONUTF8=1
set FAILED=
for %%f in (tests\test_*.py) do (
  python "%%f" >nul 2>&1 || (echo FAILED  %%f & set PYTHONUTF8=1
set FAILED=1)
)
if not defined FAILED echo All tests passed.
pause
