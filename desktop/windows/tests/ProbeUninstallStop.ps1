# Test only. Run once in an explicitly released Interactive Session1 desktop.
# Loads exactly four function ASTs; never executes the uninstall entry point.
param(
 [Parameter(Mandatory=$true)][string]$FixtureExecutable,
 [Parameter(Mandatory=$true)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$ExpectedFixtureSha256,
 [Parameter(Mandatory=$true)][string]$UninstallScriptPath,
 [Parameter(Mandatory=$true)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$ExpectedUninstallSha256,
 [Parameter(Mandatory=$true)][string]$Root
)
$ErrorActionPreference='Stop'
if((Get-Process -Id $PID).SessionId  -ne  1){throw 'Real Session1 required; no automatic dispatch or retry'}
$applicationName=[string][char]0x96f6+[char]0x552e+[char]0x901a
$fixtureName=$applicationName+'.exe'
function Assert-Ordinary([string]$Path){
 if($Path -notmatch '^[A-Za-z]:\\'  -or  $Path  -match  '[\x00-\x1f"]'){throw 'Full ordinary local path required'}
 $full=[IO.Path]::GetFullPath($Path).TrimEnd('\')
 for($p=$full;$p;$p=[IO.Path]::GetDirectoryName($p)){if(Test-Path -LiteralPath $p){if(((Get-Item -Force -LiteralPath $p).Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0){throw ('Linked path refused: '+$p)}}}
 return $full
}
function Hash([string]$Path){$f=Get-Item -LiteralPath $Path;if($f.PSIsContainer -or $f.Length -gt 314572800){throw 'Metadata only for invalid/oversized source'};(Get-FileHash -LiteralPath $Path).Hash.ToLowerInvariant()}
function Save([string]$Name,$Value){[IO.File]::WriteAllText((Join-Path $Root $Name),($Value|ConvertTo-Json -Depth 12),[Text.UTF8Encoding]::new($false))}
function Assert-NoForeignProcess([int]$AllowedPid=0){
 $foreign=@(Get-Process -Name $applicationName -ErrorAction SilentlyContinue|Where-Object{$_.Id -ne $AllowedPid})
 if($foreign.Count){throw 'A nonfixture same-name app exists; no fixture/function execution allowed'}
}
$FixtureExecutable=Assert-Ordinary $FixtureExecutable;$UninstallScriptPath=Assert-Ordinary $UninstallScriptPath;$Root=Assert-Ordinary $Root
if((Split-Path -Parent $Root).TrimEnd('\') -ine ([IO.Path]::GetTempPath()).TrimEnd('\') -or (Split-Path -Leaf $Root) -notlike  'RetailLink-UninstallStop-*'){throw 'Use a new dedicated system-temp fixture root'}
if(Test-Path -LiteralPath $Root){throw 'Fresh root required; never reuse or overwrite evidence'}
if((Hash $FixtureExecutable) -ne $ExpectedFixtureSha256.ToLowerInvariant() -or (Hash $UninstallScriptPath) -ne $ExpectedUninstallSha256.ToLowerInvariant()){throw 'Explicit source/binary hash mismatch'}
if([Diagnostics.FileVersionInfo]::GetVersionInfo($FixtureExecutable).ProductName -ne 'RetailLink Uninstall Stop Fixture'){throw 'Expected synthetic fixture product identity; real product binaries prohibited'}
Assert-NoForeignProcess
Add-Type -AssemblyName System.Windows.Forms
$source=[IO.File]::ReadAllText($UninstallScriptPath,[Text.Encoding]::UTF8)
$tokens=$null;$parseErrors=$null;$ast=[Management.Automation.Language.Parser]::ParseInput($source,[ref]$tokens,[ref]$parseErrors)
if($parseErrors.Count){throw 'Uninstall source parse failed; no fixture execution'}
$required=@('Add-Result','Get-NormalPath','Test-SamePath','Stop-ApplicationForUninstall')
$definitions=@($ast.FindAll({param($n)$n -is [Management.Automation.Language.FunctionDefinitionAst]},$true)|Where-Object{$_.Name -in $required})
if($definitions.Count -ne 4 -or @($definitions.Name|Select-Object -Unique).Count -ne 4){throw 'Expected exactly four selected function definitions'}
foreach($definition in $definitions){. ([ScriptBlock]::Create($definition.Extent.Text))}
$ownerToken=[Guid]::NewGuid().ToString();[IO.Directory]::CreateDirectory($Root)|Out-Null
Save 'fixture-owner.json' @{kind='uninstall-stop-fixture-v1';token=$ownerToken;root=$Root}
Save 'source-binding.json' @{fixtureExecutable=$FixtureExecutable;fixtureSha256=$ExpectedFixtureSha256;uninstallScript=$UninstallScriptPath;uninstallSha256=$ExpectedUninstallSha256;loadedFunctions=$required;entryPointExecuted=$false;driverPid=$PID;driverSessionId=1;noProductDataOrRegistryOperation=$true}
$rows=New-Object 'Collections.Generic.List[object]';$owned=@();$failure=$null
try{
 foreach($case in @(@{name='normal';mode='normal';yes=$false;expect=$true},@{name='hidden';mode='hidden';yes=$false;expect=$true},@{name='refuse';mode='refuse';yes=$false;expect=$false},@{name='unattended';mode='normal';yes=$true;expect=$false})){
  Assert-NoForeignProcess
  $caseRoot=Join-Path $Root $case.name;$install=Join-Path $caseRoot 'install';$state=Join-Path $caseRoot 'state'
  [IO.Directory]::CreateDirectory($install)|Out-Null;[IO.Directory]::CreateDirectory($state)|Out-Null
  $exe=Join-Path $install $fixtureName;Copy-Item -LiteralPath $FixtureExecutable -Destination $exe
  if((Hash $exe) -ne $ExpectedFixtureSha256.ToLowerInvariant()){throw 'Copied fixture differs'}
  $p=[Diagnostics.Process]::new();$p.StartInfo=[Diagnostics.ProcessStartInfo]::new();$p.StartInfo.FileName=$exe
  $p.StartInfo.Arguments='--mode '+$case.mode+' --state-dir "'+$state+'" --token '+$ownerToken
  $p.StartInfo.UseShellExecute=$false;$p.StartInfo.CreateNoWindow=$true;$p.StartInfo.WorkingDirectory=$install
  $p.Start()|Out-Null;$handle=$p.Handle;$startedTicks=$p.StartTime.ToUniversalTime().Ticks
  $identity=@{process=$p;pid=$p.Id;startedTicks=$startedTicks;exe=$exe;cleanupKillRequested=$false};$owned+=,$identity
  $readyFile=Join-Path $state 'ready.json';$readyDeadline=[DateTimeOffset]::UtcNow.AddSeconds(10)
  while( -not (Test-Path -LiteralPath $readyFile) -and [DateTimeOffset]::UtcNow -lt $readyDeadline){if($p.HasExited){throw 'Fixture exited before ready'};Start-Sleep -Milliseconds 20}
  if( -not (Test-Path -LiteralPath $readyFile)){throw 'Single readiness deadline; no retry'}
  $ready=[IO.File]::ReadAllText($readyFile)|ConvertFrom-Json
  if($ready.kind -ne 'uninstall-stop-fixture-v1' -or $ready.token -ne $ownerToken -or $ready.pid -ne $p.Id -or $ready.startedUtcTicks -ne $startedTicks -or  -not (Test-SamePath $ready.executable $exe)){throw 'Fixture ready identity mismatch'}
  Assert-NoForeignProcess $p.Id
  $hiddenProbe=$null
  if($case.name -eq 'hidden'){$hiddenProbe=$p.CloseMainWindow();if($hiddenProbe){throw 'Hidden fixture unexpectedly had a closable window'}}
  $script:deleted=New-Object 'Collections.Generic.List[string]';$script:retained=New-Object 'Collections.Generic.List[string]';$script:failed=New-Object 'Collections.Generic.List[string]'
  $script:progressForm=$null;$Yes=[bool]$case.yes
  $clock=[Diagnostics.Stopwatch]::StartNew();$outcome=Stop-ApplicationForUninstall $install;$clock.Stop()
  $alive= -not $p.HasExited
  if($alive -and ($p.StartTime.ToUniversalTime().Ticks -ne $startedTicks -or  -not (Test-SamePath $p.Path $exe))){throw 'Original live fixture identity changed; no cleanup kill permitted'}
  $events=@();$eventsFile=Join-Path $state 'events.jsonl';if(Test-Path -LiteralPath $eventsFile){$events=@(Get-Content -LiteralPath $eventsFile -Encoding UTF8|ForEach-Object{$_|ConvertFrom-Json})}
  $exitCode=$null;if( -not $alive){$exitCode=$p.ExitCode}
  $passed=($outcome -eq [bool]$case.expect)
  if($case.name -in @('normal','hidden')){$passed=$passed -and  -not $alive -and $script:failed.Count -eq 0 -and $exitCode -eq 0 -and @($events|Where-Object{$_.name -eq 'closing'}).Count -gt 0 -and @($events|Where-Object{$_.name -eq 'closed'}).Count -eq 1}
  if($case.name -eq 'hidden'){$passed=$passed -and $hiddenProbe -eq $false -and @($events|Where-Object{$_.name -eq 'automatic-exit'}).Count -eq 1}
  if($case.name -eq 'refuse'){$passed=$passed -and $alive -and $script:failed.Count -gt 0 -and $clock.Elapsed.TotalMilliseconds -ge 8000 -and @($events|Where-Object{$_.name -eq 'closing' -and $_.detail.refused}).Count -gt 0}
  if($case.name -eq 'unattended'){$passed=$passed -and $alive -and $script:failed.Count -gt 0 -and @($script:failed|Where-Object{$_ -match '\u4ecd\u5728\u8fd0\u884c'}).Count -gt 0 -and @($events|Where-Object{$_.name -eq 'closing'}).Count -eq 0}
  $row=@{case=$case.name;pid=$p.Id;startedTicks=$startedTicks;exe=$exe;outcome=$outcome;expectedOutcome=$case.expect;elapsedMs=$clock.Elapsed.TotalMilliseconds;aliveAfterFunction=$alive;exitCode=$exitCode;failedMessages=@($script:failed.ToArray());hiddenCloseProbe=$hiddenProbe;eventsBeforeCleanup=$events;passed=$passed;noFunctionForcedKillConfirmed=$passed}
  $rows.Add($row);Save ($case.name+'.result.json') $row
  if($alive){$p.Kill();$identity.cleanupKillRequested=$true;if( -not $p.WaitForExit(3000)){throw 'Exact owned fixture cleanup deadline'}}
  $identity.stopped=$p.HasExited;Assert-NoForeignProcess
  if( -not $passed){throw ('Fixture case failed: '+$case.name+'; no retry')}
 }
}catch{$failure=$_.Exception.ToString()}
finally{
 foreach($identity in $owned){
  try{$p=$identity.process;if( -not $p.HasExited){if($p.Id -ne $identity.pid -or $p.StartTime.ToUniversalTime().Ticks -ne $identity.startedTicks -or  -not (Test-SamePath $p.Path $identity.exe)){throw 'Cleanup identity mismatch; foreign process untouched'};$p.Kill();$identity.cleanupKillRequested=$true;if( -not $p.WaitForExit(3000)){throw 'Exact owned fixture cleanup deadline'}};$identity.stopped=$p.HasExited;$p.Dispose()}catch{if( -not $identity.stopped){$failure=([string]$failure+'; '+[string]$_)}}
 }
 Save 'summary.json' @{scope='real synthetic WinForms process stop only; no uninstall entry, Data or registry operation';fixtureSha256=$ExpectedFixtureSha256;uninstallSha256=$ExpectedUninstallSha256;cases=@($rows.ToArray());passed=@($rows|Where-Object{$_.passed}).Count;error=$failure;ownedProcesses=@($owned|ForEach-Object{@{pid=$_.pid;exe=$_.exe;startedTicks=$_.startedTicks;stopped=$_.stopped;cleanupKillRequested=$_.cleanupKillRequested}});filesRetainedForEvidence=$true;noAutomaticRetry=$true}
}
if($failure){throw $failure}
