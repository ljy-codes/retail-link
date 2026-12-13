param([Parameter(Mandatory=$true)][string]$OutputDirectory)
$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue'
$python='D:\专用工具\运营商管理平台\retail-link\desktop\build\windows-supplement-20261205\payload\runtime\python.exe'
[IO.Directory]::CreateDirectory($OutputDirectory)|Out-Null
$result=Join-Path $OutputDirectory 'probe.json'
$p=New-Object Diagnostics.Process
$p.StartInfo.FileName=$python
$p.StartInfo.Arguments='"'+(Join-Path $PSScriptRoot 'ProcessStartupProbe.py')+'" "'+$result+'"'
$p.StartInfo.UseShellExecute=$false;$p.StartInfo.CreateNoWindow=$true
$p.StartInfo.RedirectStandardOutput=$true;$p.StartInfo.RedirectStandardError=$true
$p.StartInfo.WorkingDirectory=$PSScriptRoot
$timer=[Diagnostics.Stopwatch]::StartNew()
[void]$p.Start();$created=$timer.Elapsed.TotalSeconds
$stdout=$p.StandardOutput.ReadToEndAsync();$stderr=$p.StandardError.ReadToEndAsync()
$rows=@();$observed=$false;$parentInfo=$null;$childInfo=$null
while(-not $p.HasExited -and $timer.Elapsed.TotalSeconds -lt 75){
 if(Test-Path -LiteralPath $result){
  try{$j=Get-Content -LiteralPath $result -Raw|ConvertFrom-Json;$cp=@($j.events|Where-Object name -eq 'popenReturned')[0].childPid
   if($cp){if(-not $observed){$parentInfo=Get-CimInstance Win32_Process -Filter "ProcessId=$($p.Id)"|Select ProcessId,ParentProcessId,SessionId,ExecutablePath,CommandLine;$childInfo=Get-CimInstance Win32_Process -Filter "ProcessId=$cp"|Select ProcessId,ParentProcessId,SessionId,ExecutablePath,CommandLine;$observed=$true};$c=Get-Process -Id $cp -ErrorAction SilentlyContinue;if($c){$rows+=@{seconds=$timer.Elapsed.TotalSeconds;childPid=$cp;cpu=$c.CPU;threads=@($c.Threads|ForEach-Object{$w=$null;if($_.ThreadState -eq 'Wait'){$w=$_.WaitReason.ToString()};@{id=$_.Id;state=$_.ThreadState.ToString();wait=$w}})}}}
  }catch{}
 }
 Start-Sleep -Milliseconds 500
}
$timedOut=-not $p.HasExited
if($timedOut){$p.Kill()};$p.WaitForExit()
[ordered]@{started=(Get-Date -Format o);controllerPid=$PID;controllerSession=(Get-Process -Id $PID).SessionId;parentPid=$p.Id;parentCreateSeconds=$created;elapsedSeconds=$timer.Elapsed.TotalSeconds;deadlineSeconds=75;parentTimedOut=$timedOut;actualExitCode=$p.ExitCode;stdout=$stdout.Result;stderr=$stderr.Result;parent=$parentInfo;child=$childInfo;samples=$rows}|ConvertTo-Json -Depth 8|Set-Content -LiteralPath (Join-Path $OutputDirectory 'controller.json') -Encoding UTF8
