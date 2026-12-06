# Copies the replay scripts (and the sample trace) into a Lambda Wars install.
# Usage:  .\install.ps1 "C:\Program Files (x86)\Steam\steamapps\common\Lambda Wars"
param([Parameter(Mandatory=$true)][string]$GameDir)
$dest = Join-Path $GameDir 'lambdawars'
if (-not (Test-Path (Join-Path $GameDir 'lambdawars.exe'))) { Write-Error "lambdawars.exe not found in $GameDir"; exit 1 }
$src = Join-Path $PSScriptRoot 'lambdawars'
New-Item -ItemType Directory -Force (Join-Path $dest 'python\autorun_once') | Out-Null
New-Item -ItemType Directory -Force (Join-Path $dest 'traces') | Out-Null
Copy-Item (Join-Path $src 'python\autorun_once\*.py') (Join-Path $dest 'python\autorun_once') -Force
Copy-Item (Join-Path $src 'traces\*.jsonl') (Join-Path $dest 'traces') -Force
Write-Host "Installed to $dest"
