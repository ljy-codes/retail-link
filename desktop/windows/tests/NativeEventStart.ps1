# Call only after coordinating exclusive access to the interactive test desktop.
param([Parameter(Mandatory=$true)][string]$Base,[string]$TaskName='RetailLink-Native-Security')
$ErrorActionPreference='Stop'
if(-not(Test-Path -LiteralPath (Join-Path $Base 'native-event-fixture.json'))){throw 'An explicitly prepared isolated fixture is required.'}
if(@(Get-Process -Name '零售通' -ErrorAction SilentlyContinue).Count){throw 'Close other application test runs before starting this fixture.'}
$script=Join-Path $Base 'NativeEventDesktop.ps1'
$arguments='-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "'+$script+'" -Base "'+$Base+'"'
$action=New-ScheduledTaskAction -Execute powershell.exe -Argument $arguments
$user=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Principal $principal -Force|Out-Null
Start-ScheduledTask -TaskName $TaskName
