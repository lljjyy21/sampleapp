[CmdletBinding()]
param(
    [string]$Serial,
    [string]$Adb,
    [string]$Python = "$env:LOCALAPPDATA/ZFXX/app-venv/Scripts/python.exe"
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$apk = Join-Path $root 'android/ZFXX-test.apk'
if (!(Test-Path -LiteralPath $apk -PathType Leaf)) { throw 'Extract the complete source and deployment archive before running this script.' }
if (!$Adb) {
    $found = Get-Command adb.exe -ErrorAction SilentlyContinue
    if ($found) { $Adb = $found.Source }
    else {
        $candidates = @("$env:ANDROID_HOME/platform-tools/adb.exe", "$env:LOCALAPPDATA/Android/Sdk/platform-tools/adb.exe", "$env:TEMP/zfxx-toolchain/sdk/platform-tools/adb.exe")
        $Adb = $candidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    }
}
if (!$Adb) { throw 'Install Android SDK Platform-Tools and pass -Adb with the path to adb.exe.' }
$rows = @(& $Adb devices)
if ($LASTEXITCODE) { throw 'adb devices failed.' }
$online = @($rows | ForEach-Object { if ($_ -match '^(\S+)\s+device$') { $Matches[1] } })
if (!$Serial) {
    $phones = @($online | Where-Object { $_ -notmatch '^emulator-\d+$' })
    if ($phones.Count -eq 1) { $Serial = $phones[0] }
    else { throw 'Connect one USB phone, enable USB debugging and approve this computer, or use -Serial from adb devices.' }
}
if ($online -notcontains $Serial) { throw 'The selected device is offline or has not authorized this computer.' }
$port = 8587
$status = "http://127.0.0.1:$port/__handset/status"
function Test-Handset {
    try { return ((Invoke-RestMethod $status -TimeoutSec 2).mode -eq 'handset-test') } catch { return $false }
}
if (!(Test-Handset)) {
    if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) { throw "Port $port is occupied by another service." }
    if (!(Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'Pass -Python with a Python interpreter containing server/requirements.txt.' }
    $instance = Join-Path $env:LOCALAPPDATA 'ZFXX/handset-logs'
    New-Item -ItemType Directory -Force $instance | Out-Null
    $proc = Start-Process -FilePath $Python -ArgumentList @('-m','checks.handset') -WorkingDirectory $root -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $instance 'stdout.log') -RedirectStandardError (Join-Path $instance 'stderr.log')
    for ($i = 0; $i -lt 30; $i++) {
        if (Test-Handset) { break }
        if ($proc.HasExited) { throw "Test service exited. See $instance/stderr.log." }
        Start-Sleep -Milliseconds 400
    }
    if (!(Test-Handset)) { throw "The isolated test service did not start. See $instance/stderr.log." }
}
$rules = @(& $Adb -s $Serial reverse --list)
if ($LASTEXITCODE) { throw 'Could not read USB forwarding rules.' }
$match = @($rules | Where-Object { $_ -match "\s+tcp:$port\s+" })
if ($match.Count -and $match[0] -notmatch "\s+tcp:$port\s+tcp:$port\s*$") { throw "Device port $port already has a different USB mapping." }
if (!$match.Count) {
    & $Adb -s $Serial reverse --no-rebind "tcp:$port" "tcp:$port"
    if ($LASTEXITCODE) { throw 'USB reverse forwarding failed.' }
}
& $Adb -s $Serial install -r $apk
if ($LASTEXITCODE) { throw 'APK update failed. Check the device installation prompt and the existing signature.' }
& $Adb -s $Serial shell am start -n org.zfxx.member.test/org.zfxx.member.ModeActivity
if ($LASTEXITCODE) { throw 'The APK was installed but Android could not open it.' }
Write-Host "Ready on $Serial. Open the test-server option in the app. Keep this computer running and the USB cable connected."
