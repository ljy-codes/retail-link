# Call only after coordinating exclusive access to the interactive test desktop.
param([Parameter(Mandatory=$true)][string]$Base,[string]$TaskName='RetailLink-ColorProbe-SRGB-20261205',[Parameter(Mandatory=$true)][ValidateSet('srgb')][string]$ColorProfile)
$ErrorActionPreference='Stop'
if(-not(Test-Path -LiteralPath (Join-Path $Base 'color-srgb-fixture.json'))){throw 'An explicitly prepared isolated fixture is required.'}
if(@(Get-Process -Name '零售通' -ErrorAction SilentlyContinue).Count){throw 'Close other application test runs before starting this fixture.'}
$script=Join-Path $Base 'NativeColorDesktop.ps1'
$arguments='-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "'+$script+'" -Base "'+$Base+'" -ColorProfile '+$ColorProfile
$action=New-ScheduledTaskAction -Execute powershell.exe -Argument $arguments
$user=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Principal $principal -Force|Out-Null
Start-ScheduledTask -TaskName $TaskName
