[CmdletBinding()]
param(
    [string]$Sdk = $env:ANDROID_HOME,
    [string]$Jdk = $env:JAVA_HOME,
    [ValidateSet('test','member','release')][string]$Variant = 'test',
    [string]$Keystore,
    [string]$KeyAlias,
    [ValidateSet('development','production')][string]$Environment = 'development',
    [string]$OutputPath
)
$ErrorActionPreference = 'Stop'
if (!$Sdk -or !$Jdk) { throw 'Set ANDROID_HOME and JAVA_HOME, or pass -Sdk and -Jdk.' }
function Run-Checked([string]$Command, [string[]]$Arguments) {
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Command exited with $LASTEXITCODE" }
}
$toolDir = Join-Path $Sdk 'build-tools/35.0.0'
$platform = Join-Path $Sdk 'platforms/android-35/android.jar'
$java = Join-Path $Jdk 'bin/java.exe'
$base = [IO.Path]::GetFullPath([IO.Path]::GetTempPath())
$work = Join-Path $base ('zfxx-apk-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $work | Out-Null
try {
    $classes = Join-Path $work 'classes'
    $dex = Join-Path $work 'dex'
    New-Item -ItemType Directory $classes,$dex | Out-Null
    $compiled = Join-Path $work 'resources.zip'
    $unsigned = Join-Path $work 'unsigned.apk'
    $aligned = Join-Path $work 'aligned.apk'
    $signed = Join-Path $work 'signed.apk'
    $aapt = Join-Path $toolDir 'aapt2.exe'
    $config = Get-Content -LiteralPath (Join-Path $PSScriptRoot '../server/client-endpoints.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($Variant -eq 'release' -or ($Variant -eq 'member' -and !$PSBoundParameters.ContainsKey('Environment'))) { $Environment = 'production' }
    if ($Environment -eq 'production') { $site = $config.productionOrigin }
    elseif ($Variant -eq 'member') { $site = $config.development.androidMemberOrigin }
    else { $site = $config.development.androidOrigin }
    if ($site -match '^https?://member-ui\.invalid(?:[/:]|$)') { throw 'The offline UI origin is reserved.' }
    if (!$site -and $Variant -eq 'member' -and $Environment -eq 'production') { $site = 'https://member-ui.invalid' }
    $origin = $null
    if (!$site -or $site -notmatch '^https?://[a-z0-9.\-]+(?::[0-9]+)?/?$' -or
        ![Uri]::TryCreate($site, [UriKind]::Absolute, [ref]$origin) -or $origin.Port -le 0) {
        throw "Configure the $Environment service origin in server/client-endpoints.json."
    }
    $localHttp = $Environment -eq 'development' -and $origin.Scheme -eq 'http' -and $origin.Host -in @('10.0.2.2','127.0.0.1','localhost')
    if ($Variant -eq 'member' -and $Environment -eq 'development' -and $origin.Host -notin @('127.0.0.1','localhost')) { throw 'The USB member build requires a loopback host.' }
    if ($origin.Scheme -ne 'https' -and !$localHttp) { throw 'Only a development emulator or loopback host may use HTTP.' }
    $res = Join-Path $work 'res'
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'res') -Destination $res -Recurse
    New-Item -ItemType Directory -Force (Join-Path $res 'drawable-nodpi'),(Join-Path $res 'xml') | Out-Null
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot '../brand/AppIcon.png') -Destination (Join-Path $res 'drawable-nodpi/brand_art.png')
    $exception = ''
    if ($localHttp) {
        $exception = "<domain-config cleartextTrafficPermitted='true'><domain includeSubdomains='false'>$($origin.Host)</domain></domain-config>"
    }
    $network = "<network-security-config><base-config cleartextTrafficPermitted='false'/>$exception</network-security-config>"
    [IO.File]::WriteAllText((Join-Path $res 'xml/network_security.xml'),$network)
    Run-Checked $aapt @('compile','--dir',$res,'-o',$compiled)
    [xml]$xml = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'AndroidManifest.xml') -Raw -Encoding UTF8
    $entry = $xml.CreateElement('meta-data')
    $ns = 'http://schemas.android.com/apk/res/android'
    [void]$entry.SetAttribute('name',$ns,'org.zfxx.member.service')
    [void]$entry.SetAttribute('value',$ns,$origin.GetLeftPart([UriPartial]::Authority))
    [void]$xml.manifest.application.AppendChild($entry)
    if ($Variant -ne 'test') {
        [void]$xml.manifest.SetAttribute('versionCode',$ns,'7')
        [void]$xml.manifest.SetAttribute('versionName',$ns,'1.6.0')
    }
    if ($Variant -eq 'member' -and $Environment -eq 'development') {
        [void]$xml.manifest.application.SetAttribute('label',$ns,'浙服新享 USB')
    }
    if ($Variant -eq 'test') {
        [void]$xml.manifest.application.SetAttribute('name',$ns,'org.zfxx.member.TestApplication')
        [void]$xml.manifest.application.RemoveChild($xml.manifest.application.activity)
        [xml]$testManifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'test-client/activities.xml') -Raw -Encoding UTF8
        foreach ($activity in $testManifest.activities.activity) {
            [void]$xml.manifest.application.AppendChild($xml.ImportNode($activity,$true))
        }
    } else {
        $web = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../web')).Path
        $extensions = @('.html','.css','.js','.json','.txt','.svg','.png','.webp','.jpg','.jpeg','.woff','.woff2')
        $webFiles = @(Get-ChildItem -LiteralPath $web -File -Recurse | Where-Object { $_.Extension -in $extensions } | Sort-Object FullName)
        if (!(Test-Path -LiteralPath (Join-Path $web 'index.html') -PathType Leaf)) { throw 'Missing member web entry.' }
    }
    $manifest = Join-Path $work 'AndroidManifest.xml'
    $xml.Save($manifest)
    $link = @('link','-o',$unsigned,'-I',$platform,'--manifest',$manifest)
    $sources = @(Join-Path $PSScriptRoot 'src')
    if ($Variant -eq 'test') {
        if ($origin.Host -eq 'trial.invalid') { throw 'The local trial origin is reserved.' }
        $assets = Join-Path $work 'assets'
        New-Item -ItemType Directory $assets -Force | Out-Null
        foreach ($file in @('index.html','trial.js','trial.css','wordmark.png','silk.webp','icons.svg')) {
            Copy-Item -LiteralPath (Join-Path $PSScriptRoot "trial-assets/$file") -Destination $assets
        }
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot '../brand/AppIcon.png') -Destination $assets
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'trial-assets/agreement.txt'),(Join-Path $PSScriptRoot 'trial-assets/privacy.txt'),(Join-Path $PSScriptRoot '../web/public-example.json'),(Join-Path $PSScriptRoot '../web/silk-wide.webp') -Destination $assets
        $link += @('--rename-manifest-package','org.zfxx.member.test','-A',$assets)
        $sources += Join-Path $PSScriptRoot 'test-client/src'
    } elseif ($Variant -eq 'member') {
        $id = if ($Environment -eq 'development') { 'org.zfxx.member.ui.qa' } else { 'org.zfxx.member.ui' }
        $link += @('--rename-manifest-package',$id)
    }
    Run-Checked $aapt ($link + $compiled)
    $source = @(Get-ChildItem -LiteralPath $sources -Filter '*.java' -Recurse | Sort-Object FullName | ForEach-Object FullName)
    $boot = $platform + [IO.Path]::PathSeparator + (Join-Path $toolDir 'core-lambda-stubs.jar')
    Run-Checked (Join-Path $Jdk 'bin/javac.exe') (@('-encoding','UTF-8','-source','8','-target','8','-bootclasspath',$boot,'-d',$classes) + $source)
    $files = @(Get-ChildItem $classes -Recurse -Filter '*.class' | Sort-Object FullName | ForEach-Object FullName)
    Run-Checked $java (@('-cp',(Join-Path $toolDir 'lib/d8.jar'),'com.android.tools.r8.D8','--release','--min-api','26','--lib',$platform,'--output',$dex) + $files)
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [IO.Compression.ZipFile]::Open($unsigned,'Update')
    try {
        $item = [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip,(Join-Path $dex 'classes.dex'),'classes.dex',[IO.Compression.CompressionLevel]::NoCompression)
        $item.LastWriteTime = [DateTimeOffset]'2000-01-01T00:00:00+00:00'
        foreach ($file in $webFiles) {
            # Android AssetManager requires '/' in nested ZIP entries, including APKs built on Windows.
            $name = 'assets/member/' + $file.FullName.Substring($web.Length + 1).Replace('\','/')
            $asset = [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip,$file.FullName,$name,[IO.Compression.CompressionLevel]::Optimal)
            $asset.LastWriteTime = $item.LastWriteTime
        }
    } finally { $zip.Dispose() }
    Run-Checked (Join-Path $toolDir 'zipalign.exe') @('-P','16','-f','4',$unsigned,$aligned)
    $signArgs = @('sign','--v1-signing-enabled','false','--v2-signing-enabled','true','--v3-signing-enabled','true','--v4-signing-enabled','false')
    if ($Variant -ne 'release') {
        $testDir = Join-Path $env:LOCALAPPDATA 'ZFXX/test-signing'
        New-Item -Type Directory -Force $testDir | Out-Null
        $Keystore = Join-Path $testDir 'zfxx-test.p12'
        $KeyAlias = 'integration-test'
        if (!(Test-Path -LiteralPath $Keystore)) {
            Run-Checked (Join-Path $Jdk 'bin/keytool.exe') @('-genkeypair','-storetype','PKCS12','-keystore',$Keystore,'-alias',$KeyAlias,'-keyalg','RSA','-keysize','3072','-validity','3650','-storepass','android','-keypass','android','-dname','CN=ZFXX Integration Test Only')
        }
        $signArgs += @('--ks-pass','pass:android','--key-pass','pass:android')
    } elseif (!$Keystore -or !$KeyAlias -or !(Test-Path -LiteralPath $Keystore -PathType Leaf)) {
        throw 'Release signing requires -Keystore and -KeyAlias for an association-owned signing key.'
    }
    $signer = Join-Path $toolDir 'lib/apksigner.jar'
    Run-Checked $java (@('-jar',$signer) + $signArgs + @('--ks',$Keystore,'--ks-key-alias',$KeyAlias,'--out',$signed,$aligned))
    Run-Checked $java @('-jar',$signer,'verify','--verbose','--print-certs',$signed)
    Run-Checked (Join-Path $toolDir 'zipalign.exe') @('-c','-P','16','4',$signed)
    $out = if ($OutputPath) { $OutputPath } else { Join-Path $PSScriptRoot "ZFXX-$Variant.apk" }
    Copy-Item -LiteralPath $signed -Destination $out -Force
    Get-FileHash -Algorithm SHA256 -LiteralPath $out | Format-List Hash,Path
} finally {
    if ((Split-Path -Parent $work) -eq $base.TrimEnd('\','/') -and (Split-Path -Leaf $work) -match '^zfxx-apk-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $work -Recurse -Force
    }
}
