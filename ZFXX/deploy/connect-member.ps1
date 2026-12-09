[CmdletBinding()]
param(
    [string]$Serial,
    [string]$Adb,
    [string]$Apk,
    [ValidateRange(1,65535)][int]$LocalPort = 8586
)
$ErrorActionPreference = 'Stop'
if (!$Apk) {
    $Apk = Join-Path $PSScriptRoot '浙服新享-真服务USB联调.apk'
    if (!(Test-Path -LiteralPath $Apk -PathType Leaf)) { throw '请用 -Apk 指定使用 development 配置构建的会员 USB 安装包。' }
}
$Apk = (Resolve-Path -LiteralPath $Apk).Path
if (!$Adb) {
    $cmd = Get-Command adb.exe -ErrorAction SilentlyContinue
    if ($cmd) { $Adb = $cmd.Source }
    else {
        $Adb = @("$env:ANDROID_HOME/platform-tools/adb.exe", "$env:LOCALAPPDATA/Android/Sdk/platform-tools/adb.exe", "$env:TEMP/zfxx-toolchain/sdk/platform-tools/adb.exe") |
            Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    }
}
if (!$Adb) { throw '请安装 Android SDK Platform-Tools，或通过 -Adb 指定 adb.exe。' }
$devices = @(& $Adb devices)
if ($LASTEXITCODE) { throw '无法读取 Android 设备列表。' }
$online = @($devices | ForEach-Object { if ($_ -match '^(\S+)\s+device\s*$') { $Matches[1] } })
if (!$Serial) {
    $phones = @($online | Where-Object { $_ -notmatch '^emulator-\d+$' })
    if ($phones.Count -eq 1) { $Serial = $phones[0] }
    elseif ($online.Count -eq 1) { $Serial = $online[0] }
    else { throw '请连接手机、开启 USB 调试并授权电脑。多台设备时，请用 -Serial 指定 adb devices 列出的设备。' }
}
if ($online -notcontains $Serial) { throw '指定设备尚未连接或授权。' }
try { $health = Invoke-RestMethod "http://127.0.0.1:$LocalPort/api/health" -TimeoutSec 4 }
catch { throw "电脑上的会员服务尚未就绪。请先启动后端，然后确认 TCP $LocalPort 的 /api/health 可访问。" }
if ($health.status -ne 'ok') { throw '会员服务健康检查未通过。' }
& $Adb -s $Serial install -r $Apk
if ($LASTEXITCODE) { throw '安装失败，请核对设备授权和安装包。' }
& $Adb -s $Serial reverse tcp:8586 "tcp:$LocalPort"
if ($LASTEXITCODE) { throw 'USB 端口转发失败，请重新连接设备。' }
& $Adb -s $Serial shell am start -W -n 'org.zfxx.member.ui.qa/org.zfxx.member.MainActivity'
if ($LASTEXITCODE) { throw '会员程序未能启动，请确认安装的是 USB 联调版本。' }
Write-Output "已连接。手机 TCP 8586 转至电脑会员服务 TCP $LocalPort。"
