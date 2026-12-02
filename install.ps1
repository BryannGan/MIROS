# Install MIROS on Windows. Paste this line into PowerShell:
#
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/BryannGan/MIROS/main/install.ps1 | iex"
#
# Nothing needs to be on the machine first and nothing needs administrator rights. It
# installs uv (which brings its own Python), then MIROS with the window and segmentation
# in an environment of its own, then the 1D solver and the SeqSeg weights. About 3 GB.
# Run the same line again to update.

$ErrorActionPreference = 'Stop'

# MIROS_SOURCE is for testing a branch or commit; users never set it
$Source = if ($env:MIROS_SOURCE) { $env:MIROS_SOURCE } else { 'https://github.com/BryannGan/MIROS/archive/refs/heads/main.zip' }

function Say($Message) { Write-Host "`n==> $Message" -ForegroundColor Cyan }

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Say 'Installing uv, which installs MIROS and its Python'
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}

Say 'Installing MIROS (a few minutes the first time: torch alone is large)'
uv tool install --python 3.12 --with pip --reinstall-package miros "miros[all] @ $Source"
if ($LASTEXITCODE -ne 0) { throw 'MIROS did not install; the messages above say why' }
# so a new terminal finds `miros`. Not redirected: Windows PowerShell turns a redirected line
# that a program writes to stderr into an error, and 'Stop' makes that error end the script
uv tool update-shell
$Miros = Join-Path (uv tool dir --bin) 'miros.exe'

Say 'Fetching the 1D solver and the segmentation weights'
& $Miros install all
if ($LASTEXITCODE -ne 0) {
    Say 'MIROS is installed, but the pieces marked FAILED above are not. Run this installer again;'
    Write-Host '    if it fails the same way, see https://github.com/BryannGan/MIROS/blob/main/docs/troubleshooting.md'
    throw 'some pieces did not install'
}

Say 'Done. Open a new PowerShell window and start MIROS with:  miros gui'
