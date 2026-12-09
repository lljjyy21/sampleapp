# Local operator console; supply server.cli arguments after the script name.
$ErrorActionPreference = 'Stop'
$cliArguments = $args
. (Join-Path $PSScriptRoot 'local-postgres.ps1')
$env:PYTHONUTF8 = '1'
$env:ZFXX_ENV = 'local'
$runtimePython = Join-Path $env:LOCALAPPDATA 'ZFXX/app-venv/Scripts/python.exe'
Push-Location (Split-Path $PSScriptRoot)
try {
    & $runtimePython -m server.cli @cliArguments
    if ($LASTEXITCODE -ne 0) { throw 'Command failed. See the operator-console output.' }
} finally { Pop-Location }
