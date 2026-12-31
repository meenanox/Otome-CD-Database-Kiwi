$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
Remove-Item Env:\ELECTRON_RUN_AS_NODE -ErrorAction SilentlyContinue

$env:npm_config_cache = Join-Path $root 'tools\cache\npm'
$env:ELECTRON_CACHE = Join-Path $root 'tools\cache\electron'
$env:ELECTRON_BUILDER_CACHE = Join-Path $root 'tools\cache\electron-builder'
$env:CSC_IDENTITY_AUTO_DISCOVERY = 'false'
# NSIS memory-maps its build block. DSH's redirected temp directory can fail that map,
# so keep build temporaries in the workspace.
$buildTemp = Join-Path $root 'tools\tmp\nsis'
New-Item -ItemType Directory -Force -Path $buildTemp | Out-Null
$env:TEMP = $buildTemp
$env:TMP = $buildTemp

Write-Host '== 1/4 portable Python =='
python desktop\scripts\prepare-python.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Write-Host '== 2/4 backend program files =='
python desktop\scripts\stage-backend.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Write-Host '== 3/4 shared catalog seed =='
python desktop\scripts\build-seed.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Write-Host '== 4/4 Electron installer =='
npm --prefix desktop run dist
exit $LASTEXITCODE
