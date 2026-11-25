@echo off
rem  Creates "Otome CD Collection" shortcuts (rabbit icon) on your Desktop and in this folder.
rem  Move or copy them anywhere; they keep working as long as this folder stays where it is.
cd /d "%~dp0"
powershell -NoProfile -Command "$d=(Get-Location).Path; $w=New-Object -ComObject WScript.Shell; foreach($p in @([Environment]::GetFolderPath('Desktop'),$d)){ $s=$w.CreateShortcut((Join-Path $p 'Otome CD Collection.lnk')); $s.TargetPath=Join-Path $d 'run.bat'; $s.WorkingDirectory=$d; $s.IconLocation=(Join-Path $d 'rabbit.ico'); $s.Save() }"
echo Shortcut made on your Desktop and in this folder.
pause
