#requires -version 5.1
# TEST ONLY. Root dispatches this one -File entry in logged-in Session 1.
# No scheduler/global environment/production source changes are made by this file.
# SupportDirectory is flat: seed_golden_fixture.py, input.json, web-order.json,
# Windows共享修复授权-20261205.json, SelectActualDisplayScale.ps1,
# SelectActualTextScale.ps1, CollectGoldenBrowserArguments.ps1,
# capture_windows_golden_watcher.ps1. Watcher must support the v2 evidence parameters.
param(
 [Parameter(Mandatory=$true)][string]$Base,
 [Parameter(Mandatory=$true)][string]$SupportDirectory,
 [Parameter(Mandatory=$true)][ValidatePattern('^[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}$')][string]$SessionId,
 [string]$PayloadDirectory='D:\专用工具\运营商管理平台\retail-link\desktop\build\windows-resume-candidate-20261205-02\payload',
 [ValidatePattern('^[a-fA-F0-9]{64}$')][string]$ExpectedAppSha256='4e476c55436b942818b069bd51b4b5982fb10554bb26bac685c4043edd615b56',
 [ValidateRange(180,600)][int]$DeadlineSeconds=600,
 [ValidateRange(1,360)][int]$WatcherDeadlineSeconds=360,
 [int]$ExpectedStartDisplayPercent=200,
 [int]$ExpectedStartTextPercent=105
)
$ErrorActionPreference='Stop'
$started=[DateTimeOffset]::UtcNow
$overallDeadline=$started.AddSeconds($DeadlineSeconds)
$workDeadline=$overallDeadline.AddSeconds(-120)
$expectedApp=$ExpectedAppSha256.ToLowerInvariant()
$baseCommit='3f0383c7c23dd6a626755b8cf6b42aa4f74cb34e'
$grants=[ordered]@{'backend/task_log.py'='c58e944b2a57748e63fd73a4be7e31f21126dac23995852b61675f9a21a6039a';'backend/export_service.py'='ad47b4351f91bb0ad69eb5372e1d49e8d8d121b40b97ee8e51a3d667c0d60b9b';'backend/profit_store.py'='20dcff9e43e1fb491e697608a80f42b6e77b4bf8cea31fc2b559881ce130b9b8';'backend/dataset_service.py'='c61a4774cd7063bf80bb0a09f15e746a09c8812d08ce64687db32ed0c6a0c203';'web/dataset.js'='a8c82b6c41033e5c170a1a1461235ae373873d472c842b0f3d595ebea681aae0'}
$originalDisplay=$null;$originalText=$null;$originalPointer=$null;$settingsMayHaveChanged=$false;$baseCreated=$false
$ownedApp=$null;$ownedDescendants=@();$failure=$null;$cleanupErrors=New-Object 'Collections.Generic.List[string]'
$oldTestRoot=$env:RETAIL_LINK_TEST_ROOT;$oldBrowserArgs=$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS
function Assert-OrdinaryPath([string]$Value){
 if($Value -notmatch '^[A-Za-z]:\\' -or $Value -match '[\x00-\x1f"]'){throw 'Use a full ordinary local path'}
 $full=[IO.Path]::GetFullPath($Value).TrimEnd('\')
 for($part=$full;$part;$part=[IO.Path]::GetDirectoryName($part)){
  if(Test-Path -LiteralPath $part){if(((Get-Item -Force -LiteralPath $part).Attributes -band [IO.FileAttributes]::ReparsePoint)-ne 0){throw "Linked path: $part"}}
 }
 return $full
}
function Save-Json([string]$Name,$Value){
 $target=Join-Path $Base $Name;$parent=Split-Path -Parent $target;[IO.Directory]::CreateDirectory($parent)|Out-Null
 $temp=$target+'.'+[Guid]::NewGuid().ToString()+'.tmp'
 [IO.File]::WriteAllText($temp,($Value|ConvertTo-Json -Depth 16),[Text.UTF8Encoding]::new($false))
 Move-Item -LiteralPath $temp -Destination $target -Force
}
function Get-Hash([string]$Path){
 $file=Get-Item -LiteralPath $Path
 if($file.PSIsContainer -or $file.Length -gt 314572800){throw "Not an allowed-size regular file: $Path"}
 return (Get-FileHash -LiteralPath $Path).Hash.ToLowerInvariant()
}
function Get-OrdinaryFiles([string]$Root){
 $pending=New-Object 'Collections.Generic.Stack[string]';$pending.Push($Root)
 while($pending.Count){foreach($entry in @(Get-ChildItem -Force -LiteralPath $pending.Pop())){
  if(($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)-ne 0){throw "Linked source: $($entry.FullName)"}
  if($entry.PSIsContainer){$pending.Push($entry.FullName)}else{if($entry.Length -gt 314572800){throw "Oversized file; metadata only: $($entry.FullName)"};$entry}
 }}
}
function Quote-Arg([string]$Value){if($Value.Contains('"')){throw 'Unexpected quote in argument'};'"'+$Value+'"'}
function Remaining([int]$Requested,[bool]$Restoring=$false){
 $limit=$workDeadline;if($Restoring){$limit=$overallDeadline}
 $left=[int][Math]::Floor(($limit-[DateTimeOffset]::UtcNow).TotalSeconds)
 if($left -lt 1){throw 'Fixed session budget exhausted; no retry'}
 return [Math]::Min($Requested,$left)
}
function Invoke-Bounded([string]$Executable,[string]$Arguments,[int]$Seconds,[string]$Label,[bool]$Restoring=$false,[int[]]$AcceptedExitCodes=@(0)){
 $budget=Remaining $Seconds $Restoring
 $out=Join-Path $Base ('evidence\'+$Label+'.stdout.log');$err=Join-Path $Base ('evidence\'+$Label+'.stderr.log')
 $startInfo=[Diagnostics.ProcessStartInfo]::new()
 $startInfo.FileName=$Executable;$startInfo.Arguments=$Arguments
 $startInfo.UseShellExecute=$false;$startInfo.CreateNoWindow=$true
 $startInfo.RedirectStandardOutput=$true;$startInfo.RedirectStandardError=$true
 $child=[Diagnostics.Process]::new();$child.StartInfo=$startInfo
 $outStream=[IO.File]::Open($out,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::Read)
 $errStream=[IO.File]::Open($err,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::Read)
 try {
 if(-not $child.Start()){throw "Could not create owned child: $Label"}
 $retainedHandle=$child.Handle
 if($retainedHandle -eq [IntPtr]::Zero){throw "Missing original process handle: $Label"}
 # Process.Start retains the original process handle even if this child exits
 # before CIM can observe it. Copy raw bytes so native log encodings survive.
 $outTask=$child.StandardOutput.BaseStream.CopyToAsync($outStream)
 $errTask=$child.StandardError.BaseStream.CopyToAsync($errStream)
 $identity=Get-CimInstance Win32_Process -Filter "ProcessId=$($child.Id)"
 $child.Refresh()
 $exitedBeforeObservation=($null -eq $identity -and $child.HasExited)
 if($null -ne $identity -and $identity.SessionId -ne 1){throw "Observed child is outside Session 1: $Label"}
 if($null -eq $identity -and -not $exitedBeforeObservation){
  Save-Json ('evidence\'+$Label+'.process.json') @{pid=$child.Id;childSessionObserved=$null;observation='CIM identity unavailable while original child handle is live';parentSessionId=(Get-Process -Id $PID).SessionId;deadlineSeconds=$budget;noRetry=$true}
  $child.Kill()
  throw "Live child identity unavailable: $Label; stopped original owned process handle"
 }
 if(-not $child.WaitForExit($budget*1000)){
  $current=Get-CimInstance Win32_Process -Filter "ProcessId=$($child.Id)"
  if($current -and $current.CreationDate -eq $identity.CreationDate -and $current.SessionId -eq 1 -and $current.ExecutablePath -eq $identity.ExecutablePath){Stop-Process -Id $child.Id -Force}
  Save-Json ('evidence\'+$Label+'.process.json') @{pid=$child.Id;sessionId=$identity.SessionId;deadlineSeconds=$budget;timedOut=$true;noRetry=$true}
  throw "Deadline in $Label; fixed budget=$budget seconds"
 }
 $child.Refresh();$actualExit=$child.ExitCode
 if($null -eq $actualExit){throw "Missing actual child exit code: $Label"}
 $observedSession=$null;$observation='exited before CIM identity observation; child session not independently observed'
 if($null -ne $identity){$observedSession=[int]$identity.SessionId;$observation='live CIM process identity observed'}
 if(-not $outTask.Wait(1000) -or -not $errTask.Wait(1000)){throw "Owned child output did not close: $Label"}
 Save-Json ('evidence\'+$Label+'.process.json') @{pid=$child.Id;sessionId=$observedSession;childSessionObserved=$observedSession;observation=$observation;exitedBeforeObservation=$exitedBeforeObservation;parentSessionId=(Get-Process -Id $PID).SessionId;creationMethod='System.Diagnostics.Process.Start retained handle; no alternate credentials or session';deadlineSeconds=$budget;exitCode=$actualExit;timedOut=$false;rawOutputPreserved=$true}
 if($AcceptedExitCodes -notcontains [int]$actualExit){throw "$Label failed with exit $actualExit; see captured output"}
 } finally {
  try{if($child.Id -and -not $child.HasExited){$child.Kill();[void]$child.WaitForExit(2000)}}catch{}
  if($outTask){try{[void]$outTask.Wait(1000)}catch{}}
  if($errTask){try{[void]$errTask.Wait(1000)}catch{}}
  $outStream.Dispose();$errStream.Dispose();$child.Dispose()
 }
}
function Invoke-Support([string]$Name,[string]$Arguments,[int]$Seconds,[string]$Label,[bool]$Restoring=$false){
 $exe=Join-Path $PSHOME 'powershell.exe';$file=Join-Path $stagedSupport $Name
 Invoke-Bounded $exe ('-NoProfile -ExecutionPolicy Bypass -File '+(Quote-Arg $file)+' '+$Arguments) $Seconds $Label $Restoring
}
function Read-TextPercent{return [int](Get-ItemProperty 'HKCU:\Software\Microsoft\Accessibility' -Name TextScaleFactor).TextScaleFactor}
function Read-DisplayPercent{
 $probe=[Windows.Forms.Form]::new();$probe.Text='Golden actual DPI probe';$probe.StartPosition='Manual';$probe.Location=[Drawing.Point]::new(0,0);$probe.Size=[Drawing.Size]::new(80,80)
 try{$probe.Show();[Windows.Forms.Application]::DoEvents();$dpi=[GoldenSrgbNative]::GetDpiForWindow($probe.Handle);if($dpi -le 0){throw 'GetDpiForWindow returned zero'};return [int][Math]::Round($dpi*100.0/96)}finally{$probe.Close();$probe.Dispose()}
}
function Read-WebPane{
 $ownedApp.Refresh();if($ownedApp.HasExited){throw 'Owned App exited'}
 if($ownedApp.MainWindowHandle -eq [IntPtr]::Zero){return $null}
 $root=[Windows.Automation.AutomationElement]::FromHandle($ownedApp.MainWindowHandle)
 $panes=@($root.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::Pane))|Where-Object{-not $_.Current.IsOffscreen -and $_.Current.Name -like '*Web 内容*'})
 if($panes.Count -gt 1){throw 'Ambiguous visible Web content pane'}
 if($panes.Count -eq 1){return $panes[0]};return $null
}
function Verify-OwnProcess($Snapshot){
 $current=Get-CimInstance Win32_Process -Filter "ProcessId=$($Snapshot.ProcessId)"
 if($current -and $current.SessionId -eq 1 -and $current.CreationDate -eq $Snapshot.CreationDate -and $current.ExecutablePath -eq $Snapshot.ExecutablePath -and ($current.CommandLine -like ('*'+$Base+'*'))){return $current};return $null
}
function Get-OwnedDescendants{
 if($null -eq $ownedApp){return @()}
 $all=@(Get-CimInstance Win32_Process);$ids=New-Object 'Collections.Generic.HashSet[int]';[void]$ids.Add($ownedApp.Id)
 do{$added=$false;foreach($proc in $all){if($ids.Contains([int]$proc.ParentProcessId) -and -not $ids.Contains([int]$proc.ProcessId) -and $proc.SessionId -eq 1 -and $proc.CommandLine -like ('*'+$Base+'*')){[void]$ids.Add([int]$proc.ProcessId);$added=$true}}}while($added)
 return @($all|Where-Object{$ids.Contains([int]$_.ProcessId) -and $_.SessionId -eq 1 -and $_.CommandLine -like ('*'+$Base+'*')})
}
try{
 if((Get-Process -Id $PID).SessionId -ne 1){throw 'Golden entry must run in logged-in Session 1'}
 $Base=Assert-OrdinaryPath $Base;$SupportDirectory=Assert-OrdinaryPath $SupportDirectory;$PayloadDirectory=Assert-OrdinaryPath $PayloadDirectory
 if(Test-Path -LiteralPath $Base){throw 'Fresh Base required; no reuse and no restart'}
 if(@(Get-Process -Name '零售通' -ErrorAction SilentlyContinue).Count){throw 'Another App is running; do not compete for the desktop'}
 [IO.Directory]::CreateDirectory($Base)|Out-Null;$baseCreated=$true;[IO.Directory]::CreateDirectory((Join-Path $Base 'evidence'))|Out-Null
 Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,System.Windows.Forms,System.Drawing
 if(-not('GoldenSrgbNative' -as [type])){Add-Type -TypeDefinition @'
using System;using System.Runtime.InteropServices;
public static class GoldenSrgbNative {
 [StructLayout(LayoutKind.Sequential)] public struct RECT {public int Left,Top,Right,Bottom;}
 [StructLayout(LayoutKind.Sequential)] public struct POINT {public int X,Y;}
 [DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT point);
 [DllImport("user32.dll")] public static extern bool SetCursorPos(int x,int y);
 [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
 [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr hwnd);
 [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hwnd,out RECT rect);
 [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr hwnd,IntPtr after,int x,int y,int width,int height,uint flags);
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hwnd);
}
'@}
 [void][GoldenSrgbNative]::SetThreadDpiAwarenessContext([IntPtr](-4))
 $originalPointer=[GoldenSrgbNative+POINT]::new();if(-not[GoldenSrgbNative]::GetCursorPos([ref]$originalPointer)){throw 'Could not observe actual initial pointer'}
 $originalDisplay=Read-DisplayPercent;$originalText=Read-TextPercent
 Save-Json 'original-settings.json' @{displayPercent=$originalDisplay;textPercent=$originalText;pointerPhysical=@{x=$originalPointer.X;y=$originalPointer.Y};observedAt=[DateTimeOffset]::UtcNow.ToString('O');method='actual probe HWND GetDpiForWindow; read-only TextScaleFactor'}
 if($originalDisplay -ne $ExpectedStartDisplayPercent -or $originalText -ne $ExpectedStartTextPercent){throw 'Actual start display/text differs from preflight expectation; no preference changed'}
 $stagedSupport=Join-Path $Base 'support';[IO.Directory]::CreateDirectory($stagedSupport)|Out-Null
 $supportNames=@('seed_golden_fixture.py','input.json','web-order.json','Windows共享修复授权-20261205.json','SelectActualDisplayScale.ps1','SelectActualTextScale.ps1','CollectGoldenBrowserArguments.ps1','capture_windows_golden_watcher.ps1')
 $supportHashes=[ordered]@{}
 foreach($name in $supportNames){$path=Assert-OrdinaryPath (Join-Path $SupportDirectory $name);$supportHashes[$name]=Get-Hash $path;Copy-Item -LiteralPath $path -Destination (Join-Path $stagedSupport $name)}
 Save-Json 'support-hashes.json' $supportHashes
 $authorization=Get-Content -LiteralPath (Join-Path $stagedSupport 'Windows共享修复授权-20261205.json') -Raw -Encoding UTF8|ConvertFrom-Json
 if($authorization.baseSourceCommit -ne $baseCommit -or @($authorization.files.PSObject.Properties).Count -ne $grants.Count){throw 'Authorization baseline/file set differs'}
 foreach($name in $grants.Keys){if($authorization.files.$name.sha256 -ne $grants[$name]){throw "Authorization SHA differs: $name"}}
 [void]@(Get-OrdinaryFiles $PayloadDirectory)
 $install=Join-Path $Base 'install';[IO.Directory]::CreateDirectory($install)|Out-Null
 $budget=Remaining 35
 Invoke-Bounded (Join-Path $env:SystemRoot 'System32\robocopy.exe') ((Quote-Arg $PayloadDirectory)+' '+(Quote-Arg $install)+' /E /NFL /NDL /NJH /NJS /NP') $budget 'payload-copy' $false @(0,1,2,3,4,5,6,7)
 # robocopy's documented success codes 0..7 are accepted above; no copy retry loop.
 $appExe=Join-Path $install '零售通.exe';if((Get-Hash $appExe) -ne $expectedApp){throw 'Candidate2 exact App SHA differs'}
 $appRoot=Join-Path $install 'app';$grantEvidence=[ordered]@{}
 foreach($name in $grants.Keys){$actual=Get-Hash (Join-Path $appRoot $name);if($actual -ne $grants[$name]){throw "Payload authorized source differs: $name"};$grantEvidence[$name]=@{authorizationSha256=$grants[$name];actualSha256=$actual}}
 $webOrder=Get-Content -Raw -Encoding UTF8 (Join-Path $stagedSupport 'web-order.json')|ConvertFrom-Json
 $actualWeb=@(Get-OrdinaryFiles (Join-Path $appRoot 'web')|Where-Object{$_.Extension -cmatch '^\.(js|css|html|svg)$'}|ForEach-Object{$_.FullName.Substring($appRoot.Length+1).Replace('\','/')})
 $orderedPaths=@($webOrder.paths)
 if($webOrder.schemaVersion -ne 1 -or $webOrder.comparison -ne 'relative.localeCompare(en)' -or $orderedPaths.Count -ne $actualWeb.Count -or @($orderedPaths|Select-Object -Unique).Count -ne $actualWeb.Count -or @(Compare-Object $actualWeb $orderedPaths).Count){throw 'Actual Windows web asset set differs from supplied en collation list'}
 $webLines=@();$webHashes=[ordered]@{}
 foreach($relative in $orderedPaths){if($relative -notmatch '^web/[a-zA-Z0-9_./-]+$' -or $relative -match '(^|/)\.\.(/|$)'){throw 'Invalid relative web path'};$digest=Get-Hash (Join-Path $appRoot $relative);$webHashes[$relative]=$digest;$webLines+=($relative+[char]0+$digest)}
 $sha=[Security.Cryptography.SHA256]::Create();try{$webSha=([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes(($webLines -join "`n"))))).Replace('-','').ToLowerInvariant()}finally{$sha.Dispose()}
 Save-Json 'backend-provenance.json' @{schemaVersion=1;kind='frozen-base-plus-explicit-authorized-patches';baseSourceCommit=$baseCommit;sourceCommit=$null;baselineClaim='base commit precedes the five authorized updates; current full backend is not claimed to equal base commit';payloadDirectory=$PayloadDirectory;appSha256=$expectedApp;authorizationDocumentSha256=$supportHashes['Windows共享修复授权-20261205.json'];files=$grantEvidence;serverSha256=(Get-Hash (Join-Path $appRoot 'server.py'));sourceWebSha256=$webSha;webFiles=$webHashes;sourceWebHashMethod='actual Windows clone bytes; relative paths from verified complete set in Mac localeCompare(en) order; UTF8(path+NUL+sha256) joined with LF'}
 [IO.Directory]::CreateDirectory((Join-Path $appRoot 'scripts'))|Out-Null;[IO.Directory]::CreateDirectory((Join-Path $appRoot 'docs\设计\golden\fixture'))|Out-Null
 Copy-Item (Join-Path $stagedSupport 'seed_golden_fixture.py') (Join-Path $appRoot 'scripts\seed_golden_fixture.py')
 Copy-Item (Join-Path $stagedSupport 'input.json') (Join-Path $appRoot 'docs\设计\golden\fixture\input.json')
 $seedRoot=Join-Path $Base 'golden-seed';$python=Join-Path $install 'runtime\python.exe'
 Invoke-Bounded $python ('-B '+(Quote-Arg (Join-Path $appRoot 'scripts\seed_golden_fixture.py'))+' '+(Quote-Arg $seedRoot)) 30 'seed'
 $seedMeta=Get-Content -Raw -Encoding UTF8 (Join-Path $seedRoot 'fixture.json')|ConvertFrom-Json
 if($seedMeta.inputSha256 -ne $supportHashes['input.json'] -or -not(Test-Path -LiteralPath $seedMeta.workbook) -or $seedMeta.workbook -notlike ($seedRoot+'\inputs\*')){throw 'Seed metadata/workbook path differs'}
 $testRoot=Join-Path $Base 'fixture';$dataRoot=Join-Path $testRoot 'AppData\Local\零售通';[IO.Directory]::CreateDirectory($dataRoot)|Out-Null
 [void]@(Get-OrdinaryFiles (Join-Path $seedRoot 'data'))
 foreach($seedItem in @(Get-ChildItem -Force -LiteralPath (Join-Path $seedRoot 'data'))){Copy-Item -LiteralPath $seedItem.FullName -Destination $dataRoot -Recurse}
 Save-Json 'fixture\AppData\Local\零售通\desktop-install.json' @{name='零售通';platform='windows';version='0.2.26';installLocation=$install;dataLocation=$dataRoot;updatedAt=[DateTimeOffset]::UtcNow.ToString('O')}
 $settingsMayHaveChanged=$true
 Invoke-Support 'SelectActualDisplayScale.ps1' ('-Percent 100 -EvidenceDirectory '+(Quote-Arg (Join-Path $Base 'evidence'))) 30 'display-100'
 Invoke-Support 'SelectActualTextScale.ps1' ('-Percent 100 -DeadlineSeconds 20 -EvidenceDirectory '+(Quote-Arg (Join-Path $Base 'evidence'))) 25 'text-100'
 if((Read-DisplayPercent) -ne 100 -or (Read-TextPercent) -ne 100){throw 'Real 100% display/text verification failed'}
 $env:RETAIL_LINK_TEST_ROOT=$testRoot
 $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS='--force-color-profile=srgb --remote-debugging-port=9225 --remote-debugging-address=127.0.0.1 --lang=zh-CN'
 try{$ownedApp=Start-Process -FilePath $appExe -PassThru}finally{$env:RETAIL_LINK_TEST_ROOT=$oldTestRoot;$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=$oldBrowserArgs}
 $appIdentity=Get-CimInstance Win32_Process -Filter "ProcessId=$($ownedApp.Id)";if($null -eq $appIdentity -or $appIdentity.SessionId -ne 1 -or $appIdentity.ExecutablePath -ne $appExe){throw 'Owned App identity/session differs'}
 Save-Json 'started.json' @{pid=$ownedApp.Id;sessionId=1;appSha256=$expectedApp;captureSession=$SessionId;testRoot=$testRoot;startedAt=[DateTimeOffset]::UtcNow.ToString('O')}
 $readyLimit=[DateTimeOffset]::UtcNow.AddSeconds((Remaining 45));$pane=$null;$backendReady=$null
 while([DateTimeOffset]::UtcNow -lt $readyLimit){
  $pane=Read-WebPane
  $readyFiles=@(Get-ChildItem -LiteralPath (Join-Path $testRoot 'Temporary\RetailLink') -Filter backend-ready.json -Recurse -ErrorAction SilentlyContinue)
  if($readyFiles.Count -gt 1){throw 'Ambiguous owned backend ready file'}
  if($readyFiles.Count -eq 1){$backendReady=Get-Content -Raw -Encoding UTF8 $readyFiles[0].FullName|ConvertFrom-Json}
  if($pane -and $backendReady -and $backendReady.url -match '^http://127\.0\.0\.1:\d+/$'){break};Start-Sleep -Milliseconds 200
 }
 if($null -eq $pane -or $null -eq $backendReady){throw 'App/owned backend readiness deadline; no restart'}
 $before=$pane.Current.BoundingRectangle;$window=[GoldenSrgbNative+RECT]::new();if(-not[GoldenSrgbNative]::GetWindowRect($ownedApp.MainWindowHandle,[ref]$window)){throw 'GetWindowRect failed'}
 $width=$window.Right-$window.Left+1440-[int][Math]::Round($before.Width);$height=$window.Bottom-$window.Top+900-[int][Math]::Round($before.Height)
 $area=[Windows.Forms.Screen]::FromHandle($ownedApp.MainWindowHandle).WorkingArea
 if($width -gt $area.Width -or $height -gt $area.Height){throw 'Requested real viewport cannot fit working area'}
 $x=$area.Left+[int](($area.Width-$width)/2);$y=$area.Top+[int](($area.Height-$height)/2)
 if(-not[GoldenSrgbNative]::SetWindowPos($ownedApp.MainWindowHandle,[IntPtr]::Zero,$x,$y,$width,$height,0x0044)){throw 'Single physical resize failed'}
 Start-Sleep -Milliseconds 350
 $pane=Read-WebPane;$bounds=$pane.Current.BoundingRectangle;$dpi=[GoldenSrgbNative]::GetDpiForWindow($ownedApp.MainWindowHandle);$textPercent=Read-TextPercent
 Save-Json 'actual-viewport.json' @{before=[string]$before;after=[string]$bounds;dpi=$dpi;textScale=$textPercent;physicalOuterRequested=@{x=$x;y=$y;width=$width;height=$height};resizeCalls=1;deviceEmulation=$false;method='actual UIA Web pane + one SetWindowPos + GetDpiForWindow'}
 if($bounds.Width -ne 1440 -or $bounds.Height -ne 900 -or $dpi -ne 96 -or $textPercent -ne 100){throw 'Single physical adjustment did not produce actual 1440x900/96DPI/text100; no repeated resize'}
 [void][GoldenSrgbNative]::SetForegroundWindow($ownedApp.MainWindowHandle)
 Invoke-Support 'CollectGoldenBrowserArguments.ps1' ('-AppPid '+$ownedApp.Id+' -ExpectedAppSha256 '+$expectedApp+' -OutputPath '+(Quote-Arg (Join-Path $Base 'browser-arguments.json'))) 15 'browser-arguments'
 $nativeRoot=Join-Path $Base 'native';$watchBudget=Remaining $WatcherDeadlineSeconds
 Save-Json 'ready.json' @{url=$backendReady.url;AppPid=$ownedApp.Id;appSha256=$expectedApp;SessionId=$SessionId;nativeRoot=$nativeRoot;fixturePath=(Join-Path $seedRoot 'fixture.json');browserEvidencePath=(Join-Path $Base 'browser-arguments.json');backendProvenancePath=(Join-Path $Base 'backend-provenance.json');watcherDeadlineSeconds=$watchBudget;overallDeadline=$overallDeadline.ToString('O')}
 $ownedDescendants=Get-OwnedDescendants
 & (Join-Path $stagedSupport 'capture_windows_golden_watcher.ps1') -AppPid $ownedApp.Id -Root $nativeRoot -SessionId $SessionId -DeadlineSeconds $watchBudget -BrowserEvidencePath (Join-Path $Base 'browser-arguments.json') -BackendProvenancePath (Join-Path $Base 'backend-provenance.json') -HistoryDirectory (Join-Path $dataRoot 'history')
 if([DateTimeOffset]::UtcNow -gt $workDeadline){throw 'Work budget exhausted before restoration'}
}catch{$failure=$_.Exception.ToString();if($baseCreated){Save-Json 'failure.json' @{error=$failure;scriptStack=$_.ScriptStackTrace;failedAt=[DateTimeOffset]::UtcNow.ToString('O');noRetry=$true}}}
finally{
 $env:RETAIL_LINK_TEST_ROOT=$oldTestRoot;$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=$oldBrowserArgs
 if($ownedApp){
  try{$ownedDescendants=@($ownedDescendants)+@(Get-OwnedDescendants);$ownedApp.Refresh();if(-not $ownedApp.HasExited){[void]$ownedApp.CloseMainWindow();[void]$ownedApp.WaitForExit(8000)}}catch{$cleanupErrors.Add('Normal App close: '+[string]$_)}
  foreach($snapshot in @($ownedDescendants|Sort-Object ProcessId -Unique)){
   try{$current=Verify-OwnProcess $snapshot;if($current){Stop-Process -Id $current.ProcessId -Force;Save-Json ('evidence\terminated-owned-'+$current.ProcessId+'.json') @{pid=$current.ProcessId;creationDate=[string]$current.CreationDate;sessionId=$current.SessionId;reason='remaining exact owned process after normal close'}}}catch{$cleanupErrors.Add('Owned process cleanup: '+[string]$_)}
  }
 }
 if($settingsMayHaveChanged -and $null -ne $originalDisplay -and $null -ne $originalText){
  try{Invoke-Support 'SelectActualTextScale.ps1' ('-Percent '+$originalText+' -DeadlineSeconds 20 -EvidenceDirectory '+(Quote-Arg (Join-Path $Base 'evidence'))) 25 'restore-text' $true}catch{$cleanupErrors.Add('Text restoration: '+[string]$_)}
  try{Invoke-Support 'SelectActualDisplayScale.ps1' ('-Percent '+$originalDisplay+' -EvidenceDirectory '+(Quote-Arg (Join-Path $Base 'evidence'))) 30 'restore-display' $true}catch{$cleanupErrors.Add('Display restoration: '+[string]$_)}
 }
 if($baseCreated){
  $displayAfter=$null;$textAfter=$null;$appClosed=$true
  try{$displayAfter=Read-DisplayPercent;$textAfter=Read-TextPercent}catch{$cleanupErrors.Add('Final settings measurement: '+[string]$_)}
  if($ownedApp){try{$ownedApp.Refresh();$appClosed=$ownedApp.HasExited}catch{$appClosed=$true}}
  $pointerAfter=$null
  if($null -ne $originalPointer){try{if(-not[GoldenSrgbNative]::SetCursorPos($originalPointer.X,$originalPointer.Y)){throw 'SetCursorPos failed'};$point=[GoldenSrgbNative+POINT]::new();if(-not[GoldenSrgbNative]::GetCursorPos([ref]$point)){throw 'GetCursorPos failed'};$pointerAfter=@{x=$point.X;y=$point.Y};if($point.X -ne $originalPointer.X -or $point.Y -ne $originalPointer.Y){throw 'Pointer differs after restore'}}catch{$cleanupErrors.Add('Pointer restoration: '+[string]$_)}}
  Save-Json 'finished.json' @{SessionId=$SessionId;finishedAt=[DateTimeOffset]::UtcNow.ToString('O');elapsedSeconds=([DateTimeOffset]::UtcNow-$started).TotalSeconds;error=$failure;cleanupErrors=@($cleanupErrors.ToArray());appClosed=$appClosed;originalDisplayPercent=$originalDisplay;originalTextPercent=$originalText;currentDisplayPercent=$displayAfter;currentTextPercent=$textAfter;restored=($displayAfter -eq $originalDisplay -and $textAfter -eq $originalText);pointerPhysical=$pointerAfter;pointerRestored=($null -ne $pointerAfter -and $pointerAfter.x -eq $originalPointer.X -and $pointerAfter.y -eq $originalPointer.Y);processEnvironmentRestored=$true;noRetry=$true}
 }
}
if($failure -or $cleanupErrors.Count){throw 'Golden run failed or cleanup incomplete; see failure.json / finished.json. No automatic retry.'}
