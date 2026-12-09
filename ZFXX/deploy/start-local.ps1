param(
    [string]$Python = "$env:LOCALAPPDATA\ZFXX\app-venv\Scripts\python.exe",
    [string]$PgBin = "$env:LOCALAPPDATA\ZFXX\pgsql\bin",
    [int]$DbPort = 55439, [int]$HttpPort = 8586
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
. (Join-Path $PSScriptRoot 'local-postgres.ps1') -PgBin $PgBin -Port $DbPort
if (-not (Test-Path -LiteralPath $Python)) { throw 'Pass the path to the project virtual environment using -Python.' }
$env:ZFXX_ENV = 'local'
$env:ZFXX_MAX_SESSIONS = '2'
$env:PYTHONUTF8 = '1'
foreach ($pkg in @(@('ZFXX_TESSERACT','D:\Program Files\Tesseract-OCR\tesseract.exe'),@('ZFXX_ANTIWORD','D:\Program Files\Git\mingw64\bin\antiword.exe'))) {
    if (-not [Environment]::GetEnvironmentVariable($pkg[0]) -and (Test-Path -LiteralPath $pkg[1])) { [Environment]::SetEnvironmentVariable($pkg[0],$pkg[1]) }
}
$runtime = Join-Path $env:LOCALAPPDATA 'ZFXX\local-instance'
$endpoint = "http://127.0.0.1:$HttpPort"
$listening = Get-NetTCPConnection -State Listen -LocalPort $HttpPort -ErrorAction SilentlyContinue
if ($listening) {
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($listening[0].OwningProcess)"
    if ($process.CommandLine -like '*server.app:app*' -and (Invoke-RestMethod "$endpoint/api/health").status -eq 'ok') { Write-Host "Running at $endpoint"; return }
    throw "Port $HttpPort is occupied by another service."
}
$p = Start-Process -FilePath $Python -WorkingDirectory $root -ArgumentList @('-m','uvicorn','server.app:app','--host','127.0.0.1','--port',"$HttpPort",'--no-access-log') -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runtime 'web.log') -RedirectStandardError (Join-Path $runtime 'web-error.log')
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    if ($p.HasExited) { throw "Web process exited. See $runtime\web-error.log." }
    try { if ((Invoke-RestMethod "$endpoint/api/health" -TimeoutSec 2).status -eq 'ok') { Write-Host "Web and database ready at $endpoint"; return } } catch {}
    Start-Sleep -Milliseconds 500
}
throw "Health check timed out. See $runtime\web-error.log."
