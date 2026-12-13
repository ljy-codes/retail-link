# Prepare an isolated copy only. This never installs, registers, or opens an app.
param(
 [Parameter(Mandatory=$true)][string]$PayloadDirectory,
 [Parameter(Mandatory=$true)][string]$Base,
 [Parameter(Mandatory=$true)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$ExpectedAppSha256
)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object Text.UTF8Encoding
$source=[IO.Path]::GetFullPath($PayloadDirectory).TrimEnd('\')
$baseFull=[IO.Path]::GetFullPath($Base).TrimEnd('\')
if($baseFull -notmatch '^[A-Za-z]:\\.+' -or (Test-Path -LiteralPath $baseFull)){throw 'Use a new, full local fixture directory; existing paths are never overwritten.'}
foreach($item in @(Get-ChildItem -LiteralPath $source -Force -Recurse)){
 if(($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0){throw "Linked payload entry: $($item.FullName)"}
 if(-not $item.PSIsContainer -and $item.Length -gt 314572800){throw "Oversized payload entry: $($item.FullName)"}
}
$destination=Join-Path $baseFull 'install'
[IO.Directory]::CreateDirectory($destination)|Out-Null
robocopy $source $destination /E /NFL /NDL /NJH /NJS /NP|Out-Null
if($LASTEXITCODE -gt 7){throw "Payload copy failed: $LASTEXITCODE"}
$app=Join-Path $destination '零售通.exe'
if((Get-FileHash -LiteralPath $app -Algorithm SHA256).Hash -ne $ExpectedAppSha256){throw 'Native executable differs from the explicitly selected candidate.'}
$server=Join-Path $destination 'app\server.py'
$originalHash=(Get-FileHash -LiteralPath $server -Algorithm SHA256).Hash
Move-Item -LiteralPath $server -Destination (Join-Path $destination 'app\native_original_server.py')
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'NativeEventFixture.py') -Destination $server
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'NativeEventDesktop.ps1') -Destination (Join-Path $baseFull 'NativeEventDesktop.ps1')
@{schemaVersion=1;base=$baseFull;originalServerSha256=$originalHash;appSha256=$ExpectedAppSha256;
 note='Unchanged native executable, unchanged copied backend loaded through a synthetic HTTP fixture wrapper. No production Data or registry is used.'}|
 ConvertTo-Json|Set-Content -LiteralPath (Join-Path $baseFull 'native-event-fixture.json') -Encoding UTF8
