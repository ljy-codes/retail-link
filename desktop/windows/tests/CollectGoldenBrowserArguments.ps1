#requires -version 5.1
# Read-only actual process evidence. No configured command string substitutes for CIM argv.
param(
 [Parameter(Mandatory=$true)][int]$AppPid,
 [Parameter(Mandatory=$true)][string]$OutputPath,
 [ValidatePattern('^[a-fA-F0-9]{64}$')][string]$ExpectedAppSha256='4e476c55436b942818b069bd51b4b5982fb10554bb26bac685c4043edd615b56'
)
$ErrorActionPreference='Stop'
if((Get-Process -Id $PID).SessionId -ne 1){throw 'Collector requires the logged-in Session 1'}
if(Test-Path -LiteralPath $OutputPath){throw 'Evidence already exists; refusing overwrite'}
if(-not ('GoldenArgvNative' -as [type])){Add-Type -TypeDefinition @'
using System;using System.Runtime.InteropServices;
public static class GoldenArgvNative {
 [DllImport("shell32.dll",SetLastError=true,CharSet=CharSet.Unicode)] public static extern IntPtr CommandLineToArgvW(string commandLine,out int argc);
 [DllImport("kernel32.dll")] public static extern IntPtr LocalFree(IntPtr memory);
}
'@}
function Convert-ActualArgv([string]$CommandLine){
 $argc=0;$pointer=[GoldenArgvNative]::CommandLineToArgvW($CommandLine,[ref]$argc)
 if($pointer -eq [IntPtr]::Zero -or $argc -lt 1 -or $argc -gt 4096){throw 'CommandLineToArgvW failed'}
 try{for($i=0;$i -lt $argc;$i++){[Runtime.InteropServices.Marshal]::PtrToStringUni([Runtime.InteropServices.Marshal]::ReadIntPtr($pointer,$i*[IntPtr]::Size))}}
 finally{[void][GoldenArgvNative]::LocalFree($pointer)}
}
$app=Get-CimInstance Win32_Process -Filter "ProcessId=$AppPid"
if($null -eq $app -or $app.SessionId -ne 1 -or [string]::IsNullOrWhiteSpace($app.ExecutablePath)){throw 'Bound app is absent or outside Session 1'}
$appFile=Get-Item -LiteralPath $app.ExecutablePath
if($appFile.Length -gt 314572800){throw 'Oversized executable; metadata only'}
$appHash=(Get-FileHash -LiteralPath $appFile.FullName).Hash.ToLowerInvariant()
if($appHash -ne $ExpectedAppSha256.ToLowerInvariant()){throw 'Bound app SHA differs'}
$roots=@()
foreach($candidate in @(Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'")){
 if($candidate.ParentProcessId -ne $AppPid -or $candidate.SessionId -ne 1 -or [string]::IsNullOrWhiteSpace($candidate.CommandLine)){continue}
 $argv=@(Convert-ActualArgv ([string]$candidate.CommandLine))
 if(@($argv|Where-Object{$_.StartsWith('--type',[StringComparison]::Ordinal)}).Count -ne 0){continue}
 $roots+=,[pscustomobject]@{process=$candidate;argv=$argv}
}
if($roots.Count -ne 1){throw "Expected one actual app-parented browser root, found $($roots.Count)"}
$browser=$roots[0].process;$arguments=@($roots[0].argv)
$colorFlags=@($arguments|Where-Object{$_.StartsWith('--force-color-profile',[StringComparison]::Ordinal)})
if($colorFlags.Count -ne 1 -or $colorFlags[0] -cne '--force-color-profile=srgb'){throw 'Actual browser argv does not contain exactly one sRGB flag'}
if(-not[IO.Path]::IsPathRooted($arguments[0]) -or -not[string]::Equals($arguments[0],[string]$browser.ExecutablePath,[StringComparison]::OrdinalIgnoreCase)){throw 'Actual argv executable differs from CIM executable'}
$result=[ordered]@{schemaVersion=1;method='windows-session1-cim-process-commandline';observedAt=[DateTimeOffset]::UtcNow.ToString('O');browserProcess=[ordered]@{pid=[int]$browser.ProcessId;parentPid=[int]$browser.ParentProcessId;sessionId=[int]$browser.SessionId;executable=$arguments[0];arguments=@($arguments)};osProcessTrace=[ordered]@{pid=[int]$browser.ProcessId;parentPid=[int]$browser.ParentProcessId;sessionId=[int]$browser.SessionId;commandLine=[string]$browser.CommandLine};appProcess=[ordered]@{pid=$AppPid;sha256=$appHash}}
$parent=Split-Path -Parent $OutputPath;[IO.Directory]::CreateDirectory($parent)|Out-Null
$temporary=$OutputPath+'.'+[Guid]::NewGuid().ToString()+'.tmp'
[IO.File]::WriteAllText($temporary,($result|ConvertTo-Json -Depth 10),[Text.UTF8Encoding]::new($false))
Move-Item -LiteralPath $temporary -Destination $OutputPath
