@echo off
rem  Creates "Otome CD Collection" shortcuts (rabbit icon) on your Desktop and in the tools folder.
rem  Move or copy them anywhere; they keep working as long as the project folder stays where it is.
rem
rem  The icon is copied to %LOCALAPPDATA%\Otome CD Collection\ and the shortcuts point at that
rem  copy. Windows will not draw a shortcut icon that sits inside THIS folder: the .ico is fine
rem  and the shortcut property is fine, but Explorer falls back to the blank "unknown file" page.
rem  The same bytes anywhere else (even a folder named the same, on C:) draw normally. So: keep
rem  editing rabbit.ico here, then re-run this file to reinstall it.
cd /d "%~dp0"
powershell -NoProfile -Command "$tools=(Get-Location).Path; $d=Split-Path -Parent $tools; $dir=Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Otome CD Collection'; New-Item -ItemType Directory -Force -Path $dir | Out-Null; Copy-Item (Join-Path $tools 'rabbit.ico') (Join-Path $dir 'rabbit.ico') -Force; $ico=(Join-Path $dir 'rabbit.ico')+',0'; $w=New-Object -ComObject WScript.Shell; foreach($p in @([Environment]::GetFolderPath('Desktop'),$tools)){ $s=$w.CreateShortcut((Join-Path $p 'Otome CD Collection.lnk')); $s.TargetPath=Join-Path $tools 'run.bat'; $s.WorkingDirectory=$d; $s.IconLocation=$ico; $s.Save() }"
echo Shortcut made on your Desktop and in this folder.
pause
