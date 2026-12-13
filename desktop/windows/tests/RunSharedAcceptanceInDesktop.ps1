param(
 [Parameter(Mandatory=$true)][string]$Repo,
 [Parameter(Mandatory=$true)][string]$RuntimePath,
 [Parameter(Mandatory=$true)][string]$OutputDirectory,
 [ValidateRange(60,900)][int]$DeadlineSeconds=900
)
$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue'
$session=(Get-Process -Id $PID).SessionId
if($session -eq 0){throw '共享门禁必须在已登录的 Windows 桌面会话执行；请在 Windows 登录终端运行本命令，或使用当前用户 Interactive 登录类型的计划任务。SSH/session0 被拒绝，不会自动重试。'}
$Repo=[IO.Path]::GetFullPath($Repo);$RuntimePath=[IO.Path]::GetFullPath($RuntimePath);$OutputDirectory=[IO.Path]::GetFullPath($OutputDirectory)
if(-not(Test-Path -LiteralPath (Join-Path $Repo 'scripts\run_windows_acceptance.py') -PathType Leaf)){throw 'Repo 缺少既有共享门禁入口'}
if(-not(Test-Path -LiteralPath $RuntimePath -PathType Leaf)){throw 'RuntimePath 必须指向完整候选载荷内的 python.exe'}
if(Test-Path -LiteralPath $OutputDirectory){throw 'OutputDirectory 必须是尚不存在的新目录，禁止覆盖既有证据'}
[IO.Directory]::CreateDirectory($OutputDirectory)|Out-Null
$report=Join-Path $OutputDirectory 'shared-gates.json'
$contextPath=Join-Path $OutputDirectory 'controller.json'
$bootstrap=Join-Path $OutputDirectory 'run-shared-once.py'
$repoLiteral=ConvertTo-Json -InputObject $Repo -Compress
$reportLiteral=ConvertTo-Json -InputObject $report -Compress
$pythonContextLiteral=ConvertTo-Json -InputObject (Join-Path $OutputDirectory 'python-context.json') -Compress
$source=@"
import ctypes, hashlib, json, os, pathlib, runpy, sys
repo=pathlib.Path($repoLiteral)
session=ctypes.c_ulong()
ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(),ctypes.byref(session))
if session.value == 0:
    raise SystemExit('Session0 is forbidden: use a logged-in Windows terminal or an Interactive scheduled task')
context={'pid':os.getpid(),'parentPid':os.getppid(),'sessionId':session.value,'executable':sys.executable,'version':sys.version,'sourceHashes':{str(p.relative_to(repo)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [repo/'scripts/run_windows_acceptance.py',repo/'tests/test_desktop_host.py',repo/'server.py',repo/'backend/task_log.py',repo/'backend/export_service.py',repo/'backend/profit_store.py',repo/'backend/dataset_service.py',repo/'web/dataset.js']}}
pathlib.Path($pythonContextLiteral).write_text(json.dumps(context,ensure_ascii=False,indent=2),encoding='utf-8')
sys.path[:0]=[str(repo),str(repo/'tests')]
sys.argv=['run_windows_acceptance.py','--shared','--verbose','--report',$reportLiteral]
runpy.run_path(str(repo/'scripts/run_windows_acceptance.py'),run_name='__main__')
"@
[IO.File]::WriteAllText($bootstrap,$source,(New-Object Text.UTF8Encoding($false)))
$context=[ordered]@{schemaVersion=1;scope='single shared gate run in logged-in Windows session';startedUtc=[DateTime]::UtcNow.ToString('o');controllerPid=$PID;sessionId=$session;repo=$Repo;runtimePath=$RuntimePath;runtimeSha256=(Get-FileHash -LiteralPath $RuntimePath -Algorithm SHA256).Hash;runnerSha256=(Get-FileHash -LiteralPath $PSCommandPath -Algorithm SHA256).Hash;outputDirectory=$OutputDirectory;deadlineSeconds=$DeadlineSeconds;internalBudgets='unchanged';attempts=1;status='starting';exitCode=$null;validationErrors=@()}
function SaveContext {$context|ConvertTo-Json -Depth 8|Set-Content -LiteralPath $contextPath -Encoding UTF8}
SaveContext
$stdoutPath=Join-Path $OutputDirectory 'stdout.log';$stderrPath=Join-Path $OutputDirectory 'stderr.log'
$stdoutFile=[IO.File]::Open($stdoutPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::ReadWrite)
$stderrFile=[IO.File]::Open($stderrPath,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::ReadWrite)
$process=New-Object Diagnostics.Process
$process.StartInfo.FileName=$RuntimePath;$process.StartInfo.Arguments='-B "'+$bootstrap+'"'
$process.StartInfo.WorkingDirectory=$Repo;$process.StartInfo.UseShellExecute=$false;$process.StartInfo.CreateNoWindow=$true
$process.StartInfo.RedirectStandardOutput=$true;$process.StartInfo.RedirectStandardError=$true
$process.StartInfo.EnvironmentVariables['PYTHONUTF8']='1'
$timer=[Diagnostics.Stopwatch]::StartNew();$timedOut=$false;$streamsFinished=$false
try{
 if(-not$process.Start()){throw 'Process.Start returned false'}
 $context.processId=$process.Id;$context.createSeconds=$timer.Elapsed.TotalSeconds;$context.status='running';SaveContext
 $copyOut=$process.StandardOutput.BaseStream.CopyToAsync($stdoutFile)
 $copyErr=$process.StandardError.BaseStream.CopyToAsync($stderrFile)
 while(-not$process.WaitForExit(250)){
  if($timer.Elapsed.TotalSeconds -ge $DeadlineSeconds){
   $timedOut=$true;$context.status='timed_out';$context.lastPhase=@(Get-Content -LiteralPath $stderrPath -Encoding UTF8 -Tail 20 -ErrorAction SilentlyContinue)
   $all=@(Get-CimInstance Win32_Process);$ownedIds=@($process.Id)
   do{$found=@($all|Where-Object{$_.ParentProcessId-in$ownedIds-and$_.ProcessId-notin$ownedIds});$ownedIds+=@($found.ProcessId)}while($found.Count-ne0)
   $context.processSnapshot=@($all|Where-Object{$_.ProcessId-in$ownedIds}|Select Name,ProcessId,ParentProcessId,SessionId,ExecutablePath)
   SaveContext
   # The live root PID is this runner's process. /T is restricted to its descendants.
   $kill=New-Object Diagnostics.Process;$kill.StartInfo.FileName=Join-Path $env:SystemRoot 'System32\taskkill.exe';$kill.StartInfo.Arguments='/PID '+$process.Id+' /T /F';$kill.StartInfo.UseShellExecute=$false;$kill.StartInfo.CreateNoWindow=$true;$kill.StartInfo.RedirectStandardOutput=$true;$kill.StartInfo.RedirectStandardError=$true
   [void]$kill.Start();$killOut=$kill.StandardOutput.ReadToEndAsync();$killErr=$kill.StandardError.ReadToEndAsync()
   if(-not$kill.WaitForExit(15000)){throw '本轮进程树回收未在15秒内结束'}
   $kill.WaitForExit();$context.treeTermination=@{exitCode=$kill.ExitCode;stdout=$killOut.Result;stderr=$killErr.Result}
   break
  }
 }
 if(-not$process.WaitForExit(10000)){throw '本轮根进程尚未退出'}
 $process.WaitForExit();$context.exitCode=$process.ExitCode
 if(-not[Threading.Tasks.Task]::WaitAll([Threading.Tasks.Task[]]@($copyOut,$copyErr),10000)){throw '进程退出后输出流仍未关闭'}
 $streamsFinished=$true
 if($timedOut){throw '本轮达到总截止，原门禁预算未更改；不会自动重试'}
 if($null-eq$context.exitCode){throw '实际进程ExitCode为空，不能登记通过'}
 if(-not(Test-Path -LiteralPath $report -PathType Leaf)){throw '门禁未写出机器JSON，不能登记通过'}
 $gate=Get-Content -LiteralPath $report -Raw -Encoding UTF8|ConvertFrom-Json
 $cases=@($gate.python.tests);$selected=@($gate.selectedPythonTests)
 if($context.exitCode-ne0){$context.validationErrors+=('实际进程退出码为 '+$context.exitCode)}
 if($gate.status-ne'shared_passed_native_pending'-or$gate.python.status-ne'passed'-or$gate.javascript.status-ne'passed'){$context.validationErrors+='门禁JSON记录失败或阻塞'}
 if($cases.Count-ne$gate.python.run-or$selected.Count-ne$cases.Count-or@($cases.id|Select-Object -Unique).Count-ne$cases.Count){$context.validationErrors+='逐case数量/唯一ID/选中清单不一致'}
 if(@(Compare-Object ($selected|Sort-Object) ($cases.id|Sort-Object)).Count-ne0){$context.validationErrors+='逐case ID与选中清单不同'}
 if(@($cases|Where-Object{$_.status-notin@('passed','skipped')}).Count-ne0){$context.validationErrors+='逐case包含失败、错误或未完成'}
 if($gate.python.failed-ne0-or$gate.python.errors-ne0-or$gate.python.expectedFailures-ne0-or$gate.python.unexpectedSuccesses-ne0){$context.validationErrors+='Python失败/错误/预期失败计数不为0'}
 if(@($cases|Where-Object status -eq 'passed').Count-ne$gate.python.passed-or@($cases|Where-Object status -eq 'skipped').Count-ne$gate.python.skipped){$context.validationErrors+='Python逐case与汇总状态数不一致'}
 $syntax=@($gate.javascript.syntax.files);$modules=@($gate.javascript.modules.files)
 if($syntax.Count-ne$gate.javascript.syntax.run-or$modules.Count-ne$gate.javascript.modules.run-or$syntax.Count-ne$gate.javascript.syntax.passed-or$modules.Count-ne$gate.javascript.modules.passed-or$syntax.Count-eq0-or$modules.Count-eq0){$context.validationErrors+='JavaScript逐项与汇总计数不一致或未执行'}
 if(@(($syntax+$modules)|Where-Object status -ne 'passed').Count-ne0){$context.validationErrors+='JavaScript逐项结果未全部通过'}
 $context.pythonSummary=$gate.python|Select status,run,passed,skipped,failed,errors
 $context.gateStatus=$gate.status
 if($context.validationErrors.Count-ne0){throw ($context.validationErrors -join '; ')}
 $context.status='shared_passed_native_pending'
}catch{
 $context.error=$_.Exception.ToString()
 if(-not$timedOut){$context.status='failed'}
}finally{
 if($context.Contains('processId')-and-not$process.HasExited){
  $cleanup=New-Object Diagnostics.Process;$cleanup.StartInfo.FileName=Join-Path $env:SystemRoot 'System32\taskkill.exe';$cleanup.StartInfo.Arguments='/PID '+$process.Id+' /T /F';$cleanup.StartInfo.UseShellExecute=$false;$cleanup.StartInfo.CreateNoWindow=$true
  [void]$cleanup.Start();[void]$cleanup.WaitForExit(15000);[void]$process.WaitForExit(10000)
 }
 $stdoutFile.Dispose();$stderrFile.Dispose()
 $context.finishedUtc=[DateTime]::UtcNow.ToString('o');$context.elapsedSeconds=$timer.Elapsed.TotalSeconds;SaveContext
}
if($context.status-ne'shared_passed_native_pending'){throw ('共享门禁未通过；证据 '+$contextPath+'；'+$context.error)}
Write-Output ('共享门禁通过；原生专项仍单独验收。证据：'+$report)
