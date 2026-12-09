param([string]$PgBin = "$env:LOCALAPPDATA\ZFXX\pgsql\bin", [int]$Port = 55439)
$ErrorActionPreference = 'Stop'
$runtime = Join-Path $env:LOCALAPPDATA 'ZFXX\local-instance'
$data = Join-Path $runtime 'postgres'
$secretFile = Join-Path $runtime 'credentials.xml'
New-Item -ItemType Directory -Force $runtime | Out-Null
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
& icacls.exe $runtime /inheritance:r /grant:r "*${sid}:(OI)(CI)F" '*S-1-5-18:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Cannot protect the local data directory.' }
function New-Password {
    $buf = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($buf); return [Convert]::ToBase64String($buf).Replace('/','_').Replace('+','-').TrimEnd('=') } finally { $rng.Dispose() }
}
function Run-Pg([string]$Tool, [string[]]$Arguments) {
    & (Join-Path $PgBin ($Tool + '.exe')) @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Tool failed ($LASTEXITCODE)." }
}
if (-not (Test-Path (Join-Path $PgBin 'initdb.exe'))) { throw 'Pass the PostgreSQL bin directory using -PgBin.' }
if (-not (Test-Path $secretFile)) {
    if (Test-Path (Join-Path $data 'PG_VERSION')) { throw 'Existing instance has no matching credentials file.' }
    $creds = @{
        postgres = ConvertTo-SecureString (New-Password) -AsPlainText -Force
        app = ConvertTo-SecureString (New-Password) -AsPlainText -Force
    }
    $creds | Export-Clixml -LiteralPath $secretFile
}
$creds = Import-Clixml -LiteralPath $secretFile
$pgpw = [Net.NetworkCredential]::new('', $creds.postgres).Password
$apppw = [Net.NetworkCredential]::new('', $creds.app).Password
if (-not (Test-Path (Join-Path $data 'PG_VERSION'))) {
    $pwPath = Join-Path $runtime ([guid]::NewGuid().ToString() + '.tmp')
    try {
        [IO.File]::WriteAllText($pwPath, $pgpw, [Text.UTF8Encoding]::new($false))
        Run-Pg 'initdb' @('-D',$data,'-U','postgres','-A','scram-sha-256','--encoding=UTF8','--locale=C','--pwfile',$pwPath)
    } finally { if (Test-Path -LiteralPath $pwPath) { Remove-Item -LiteralPath $pwPath } }
}
& (Join-Path $PgBin 'pg_ctl.exe') status -D $data *> $null
if ($LASTEXITCODE -ne 0) {
    Run-Pg 'pg_ctl' @('start','-D',$data,'-l',(Join-Path $runtime 'postgres.log'),'-o',"-h 127.0.0.1 -p $Port",'-w')
}
$oldPw = $env:PGPASSWORD
try {
    $env:PGPASSWORD = $pgpw
    $argsPg = @('-h','127.0.0.1','-p',"$Port",'-U','postgres','-d','postgres','-X','-v','ON_ERROR_STOP=1','-At')
    $role = & (Join-Path $PgBin 'psql.exe') @argsPg -c "SELECT 1 FROM pg_roles WHERE rolname='zfxx_app'"
    if ($LASTEXITCODE -ne 0) { throw 'Database authentication failed.' }
    if ($role -ne '1') {
        "CREATE ROLE zfxx_app LOGIN PASSWORD '$apppw'" | & (Join-Path $PgBin 'psql.exe') @argsPg | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Database role creation failed.' }
    }
    $exists = & (Join-Path $PgBin 'psql.exe') @argsPg -c "SELECT 1 FROM pg_database WHERE datname='zfxx'"
    if ($exists -ne '1') { Run-Pg 'createdb' @('-h','127.0.0.1','-p',"$Port",'-U','postgres','-O','zfxx_app','zfxx') }
} finally { $env:PGPASSWORD = $oldPw }
$env:ZFXX_DATABASE_URL = "postgresql+psycopg://zfxx_app:$apppw@127.0.0.1:$Port/zfxx"
$env:ZFXX_DATA_DIR = Join-Path $runtime 'service'
Write-Host "PostgreSQL ready on 127.0.0.1:$Port (database zfxx)."
