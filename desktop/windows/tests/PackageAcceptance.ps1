param(
 [string]$SetupPath = (Join-Path $env:USERPROFILE '零售通-严格验收-setup.exe'),
 [string]$OutputDirectory = (Join-Path $env:USERPROFILE 'strict-evidence'),
 [string]$AppCheckScript = (Join-Path $PSScriptRoot 'CheckReinstalledApp.ps1'),
 [string]$InteractiveUser = ([Security.Principal.WindowsIdentity]::GetCurrent().Name)
)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$setup=[IO.Path]::GetFullPath($SetupPath)
$key='HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\RetailLink'
$data=Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) '零售通'
$menu=Join-Path ([Environment]::GetFolderPath('StartMenu')) 'Programs\零售通.lnk'
$desktop=Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) '零售通.lnk'
$evidence=[IO.Path]::GetFullPath($OutputDirectory)
[IO.Directory]::CreateDirectory($evidence)|Out-Null
$results=New-Object 'Collections.Generic.List[object]'
function Check([bool]$ok,[string]$name) { if(-not $ok) { throw "FAIL $name" }; Write-Output "PASS $name"; $results.Add(@{name=$name;status='passed'}) }
function Install([string]$target) {
 $p=Start-Process -FilePath $setup -ArgumentList @('/silent','/no-launch','/desktop-shortcut','/install-dir',('"'+$target+'"')) -Wait -PassThru
 Check ($p.ExitCode -eq 0) 'setup exit 0'
 $r=Get-ItemProperty -LiteralPath $key
 $m=Get-Content -LiteralPath (Join-Path $target 'install-manifest.json') -Raw -Encoding UTF8 | ConvertFrom-Json
 Check ($r.InstallLocation -eq $target -and $r.DisplayVersion -eq '0.2.26') 'registration exact path/version'
 Check ($r.InstallManifestSha256 -eq (Get-FileHash -LiteralPath $r.InstallManifest -Algorithm SHA256).Hash.ToLowerInvariant()) 'registered manifest digest'
 Check (@($m.files).Count -gt 300) 'complete payload file inventory'
 foreach($file in $m.files) { $path=Join-Path $target $file.path; if((Get-Item -LiteralPath $path).Length -ne $file.bytes -or (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $file.sha256) {throw "payload mismatch: $path"} }
 Check $true 'all installed file sizes and hashes match'
 Check ((Test-Path -LiteralPath $menu) -and (Test-Path -LiteralPath $desktop)) 'both shortcuts created'
}
function Uninstall([string]$target,[string]$mode) {
 $source=Join-Path $target 'uninstall\uninstall.ps1'
 $out=Join-Path $evidence ("uninstall-$mode-output.txt")
 $p=Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"'+$source+'"'),'-Mode',$mode,'-Yes') -Wait -PassThru -RedirectStandardOutput $out -RedirectStandardError ($out+'.err')
 Check ($p.ExitCode -eq 0) "$mode uninstall exit 0"
 Check (-not (Test-Path -LiteralPath $key)) "$mode registration removed"
 Check (-not (Test-Path -LiteralPath $menu) -and -not(Test-Path -LiteralPath $desktop)) "$mode shortcuts removed"
}
$root=Join-Path ([IO.Path]::GetTempPath()) ('RetailLink-Package-Strict-'+[guid]::NewGuid().ToString('N'))
try {
 Check (-not(Test-Path $key)) 'no pre-existing product registration'
 Check (-not(Test-Path -LiteralPath $data)) 'no pre-existing user Data; fixtures safe to create'
 Check (-not(Test-Path -LiteralPath $menu) -and -not(Test-Path -LiteralPath $desktop)) 'no pre-existing same-name shortcuts'
 [IO.Directory]::CreateDirectory($root)|Out-Null
 $target=Join-Path $root '中文 空格\零售通'
 Install $target
 [IO.Directory]::CreateDirectory($data)|Out-Null
 [IO.File]::WriteAllText((Join-Path $data 'unknown-normal.txt'),'normal-data-keep')
 [IO.File]::WriteAllText((Join-Path $target '用户文件.txt'),'keep-installed-unknown')
 $reject=Start-Process -FilePath $setup -ArgumentList @('/silent','/install-dir',('"'+$root+'"')) -Wait -PassThru
 Check ($reject.ExitCode -ne 0) 'nonempty target rejected'
 $script=Join-Path $target 'uninstall\uninstall.ps1'
 $manifest=Join-Path $target 'install-manifest.json'
 $original=[IO.File]::ReadAllBytes($manifest)
 [IO.File]::AppendAllText($manifest,' ')
 $bad=Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"'+$script+'"'),'-Mode','Normal','-Yes') -Wait -PassThru -RedirectStandardOutput (Join-Path $evidence 'tampered-manifest-output.txt') -RedirectStandardError (Join-Path $evidence 'tampered-manifest-errors.txt')
 Check ($bad.ExitCode -ne 0 -and (Test-Path -LiteralPath (Join-Path $target '零售通.exe'))) 'tampered manifest rejected before deleting program'
 [IO.File]::WriteAllBytes($manifest,$original)
 Uninstall $target 'Normal'
 Check ((Test-Path -LiteralPath (Join-Path $target '用户文件.txt')) -and -not(Test-Path -LiteralPath (Join-Path $target '零售通.exe'))) 'normal uninstall preserves unknown install file'
 Check ([IO.File]::ReadAllText((Join-Path $data 'unknown-normal.txt')) -eq 'normal-data-keep') 'normal uninstall preserves all Data'
 Remove-Item -LiteralPath $target -Recurse -Force
 Remove-Item -LiteralPath $data -Recurse -Force
 $target=Join-Path $root '彻底卸载 中文 空格\零售通'
 Install $target
 [IO.Directory]::CreateDirectory($data)|Out-Null
 @{name='零售通';platform='windows';version='0.2.26';installLocation=$target;dataLocation=$data}|ConvertTo-Json|Set-Content -LiteralPath (Join-Path $data 'desktop-install.json') -Encoding UTF8
 $delete=@('history\sentinel','logs\sentinel','preferences.json','daily.sqlite3','operations\state.json','writeback\settings.json','WebView2\sentinel')
 $keep=@('原始资料\sentinel','exports\sentinel','writeback\backups\sentinel','writeback\operations\sentinel','unknown.bin')
 foreach($relative in @($delete+$keep)) { $p=Join-Path $data $relative; [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($p))|Out-Null; [IO.File]::WriteAllText($p,'sentinel-content') }
 $identityHash=(Get-FileHash -LiteralPath (Join-Path $data 'desktop-install.json') -Algorithm SHA256).Hash
 Uninstall $target 'Complete'
 foreach($p in $delete) { Check (-not(Test-Path -LiteralPath (Join-Path $data $p))) "Complete removes $p" }
 foreach($p in $keep) { Check ([IO.File]::ReadAllText((Join-Path $data $p)) -eq 'sentinel-content') "Complete preserves $p hash/content" }
 Check (-not(Test-Path -LiteralPath $target)) 'clean install directory removed'
 Check (Test-Path -LiteralPath (Join-Path $data 'desktop-install.json')) 'Complete preserves valid identity for retained Data'
 Check ((Get-FileHash -LiteralPath (Join-Path $data 'desktop-install.json') -Algorithm SHA256).Hash -eq $identityHash) 'Complete keeps ownership marker byte-for-byte'
 Install $target
 $reinstallOutput=Join-Path $evidence ('reinstalled-app-'+[guid]::NewGuid().ToString('N'))
 $helper=[IO.Path]::GetFullPath($AppCheckScript)
 $arguments='-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "'+$helper+'" -InstallDirectory "'+$target+'" -OutputDirectory "'+$reinstallOutput+'"'
 $action=New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments
 $principal=New-ScheduledTaskPrincipal -UserId $InteractiveUser -LogonType Interactive -RunLevel Limited
 $taskName='RetailLink-Strict-ReinstalledApp-20261204'
 Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Force|Out-Null
 try {
  Start-ScheduledTask -TaskName $taskName
  $deadline=[DateTime]::UtcNow.AddSeconds(150)
  $resultFile=Join-Path $reinstallOutput 'result.json'
  while(-not(Test-Path -LiteralPath $resultFile) -and [DateTime]::UtcNow -lt $deadline){Start-Sleep -Milliseconds 250}
  Check (Test-Path -LiteralPath $resultFile) 'reinstalled App writes actual desktop startup result'
  $appResult=Get-Content -LiteralPath $resultFile -Raw -Encoding UTF8|ConvertFrom-Json
  Check ($appResult.status -eq 'passed') 'Complete then same-version same-path reinstall boots real WebView workspace and exits cleanly'
  Copy-Item -LiteralPath $resultFile -Destination (Join-Path $evidence 'reinstalled-app-result.json') -Force
 } finally {Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue}
 foreach($p in $keep){Check ([IO.File]::ReadAllText((Join-Path $data $p)) -eq 'sentinel-content') "Reinstall preserves $p hash/content"}
 Check ((Get-FileHash -LiteralPath (Join-Path $data 'desktop-install.json') -Algorithm SHA256).Hash -eq $identityHash) 'reinstalled App validates existing identity without rewriting it'
 Uninstall $target 'Normal'
 Check (-not(Test-Path -LiteralPath $target)) 'reinstalled program directory removed after final normal uninstall'
 # Remove only fixtures created after the absence precondition above.
 Remove-Item -LiteralPath $data -Recurse -Force
 Remove-Item -LiteralPath $root -Recurse -Force
 @{status='passed';setupSha256=(Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash;checks=$results.ToArray()}|ConvertTo-Json -Depth 5|Set-Content -LiteralPath (Join-Path $evidence 'package-acceptance.json') -Encoding UTF8
 Write-Output "RESULT $($results.Count) passed"
} catch {
 @{status='failed';error=$_.Exception.Message;checks=$results.ToArray()}|ConvertTo-Json -Depth 5|Set-Content -LiteralPath (Join-Path $evidence 'package-acceptance.json') -Encoding UTF8
 throw
}
