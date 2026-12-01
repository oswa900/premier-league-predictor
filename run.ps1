# Uso: .\run.ps1 <comando>. Para ver los comandos: .\run.ps1 --help
# Este archivo no lleva acentos: PowerShell 5.1 podria leerlos mal.
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $python)) {
    Write-Host 'Falta instalar el proyecto. Sigue los pasos de README.md.'
    exit 1
}

$previousPath = $env:PYTHONPATH
$previousUtf8 = $env:PYTHONUTF8
$code = 1
try {
    $env:PYTHONPATH = Join-Path $root 'src'
    $env:PYTHONUTF8 = '1'
    & $python -m plp @args
    $code = $LASTEXITCODE
} finally {
    # No cambia la configuracion de la ventana.
    $env:PYTHONPATH = $previousPath
    $env:PYTHONUTF8 = $previousUtf8
}
exit $code
