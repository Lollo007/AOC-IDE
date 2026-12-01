# Starts AoC Studio. The first start creates a virtual environment and installs dependencies.
# The venv lives in %LOCALAPPDATA%\AocStudio\venv so it isn't synced by OneDrive.
param(
    [int]$Port = 8023,
    [switch]$NoBrowser
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$venv = Join-Path $env:LOCALAPPDATA 'AocStudio\venv'
$python = Join-Path $venv 'Scripts\python.exe'

if (-not (Test-Path $python)) {
    Write-Host 'Creating virtual environment...'
    if (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m venv $venv } else { & python -m venv $venv }
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the virtual environment (is Python 3.11+ installed?).' }
}

$requirements = Join-Path $root 'requirements.txt'
$stamp = Join-Path $venv '.requirements.hash'
$hash = (Get-FileHash $requirements).Hash
if (-not (Test-Path $stamp) -or (Get-Content $stamp) -ne $hash) {
    Write-Host 'Installing dependencies...'
    & $python -m pip install --disable-pip-version-check -q -r $requirements
    if ($LASTEXITCODE -ne 0) { throw 'pip install failed.' }
    Set-Content -Path $stamp -Value $hash
}

Set-Location $root
$serverArgs = @('-m', 'server', '--port', $Port)
if ($NoBrowser) { $serverArgs += '--no-browser' }
& $python @serverArgs
