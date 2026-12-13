#requires -version 5.1
# Real Settings slider + Apply only. Registry is read for independent verification, never written.
# Official page URI: https://learn.microsoft.com/windows/apps/develop/launch/launch-settings
param(
 [Parameter(Mandatory=$true)][ValidateRange(100,225)][int]$Percent,
 [Parameter(Mandatory=$true)][string]$EvidenceDirectory,
 [ValidateRange(5,30)][int]$DeadlineSeconds=20
)
$ErrorActionPreference='Stop'
if((Get-Process -Id $PID).SessionId -ne 1){throw 'Text size selection requires Session 1'}
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
[IO.Directory]::CreateDirectory($EvidenceDirectory)|Out-Null
$deadline=[DateTimeOffset]::UtcNow.AddSeconds($DeadlineSeconds)
$report=[ordered]@{requested=$Percent;startedAt=[DateTimeOffset]::UtcNow.ToString('O');method='Windows Settings real Slider RangeValue + Apply; registry read-only';before=(Get-ItemProperty 'HKCU:\Software\Microsoft\Accessibility' -Name TextScaleFactor).TextScaleFactor}
function Save-Report{[IO.File]::WriteAllText((Join-Path $EvidenceDirectory ('text-scale-'+$Percent+'.json')),($report|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))}
function Find-SettingsControls([Windows.Automation.ControlType]$ControlType){
 $processIds=@(Get-Process -Name SystemSettings -ErrorAction SilentlyContinue|ForEach-Object{$_.Id})
 $root=[Windows.Automation.AutomationElement]::RootElement
 @($root.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::ControlTypeProperty,$ControlType))|Where-Object{-not $_.Current.IsOffscreen -and $processIds -contains $_.Current.ProcessId})
}
try{
 if([int]$report.before -ne $Percent){
  Start-Process 'ms-settings:easeofaccess-display'
  $slider=$null
  while([DateTimeOffset]::UtcNow -lt $deadline){
   $observed=@(Find-SettingsControls ([Windows.Automation.ControlType]::Slider))
   $report.observedSliders=@($observed|ForEach-Object{@{name=$_.Current.Name;id=$_.Current.AutomationId;pid=$_.Current.ProcessId;rect=[string]$_.Current.BoundingRectangle}});Save-Report
   if($observed.Count -eq 1){$slider=$observed[0];break}
   if($observed.Count -gt 1){throw 'Visible text-size slider is ambiguous; no change made'}
   Start-Sleep -Milliseconds 200
  }
  if($null -eq $slider){throw 'Text-size Slider was not observed before deadline'}
  $range=$slider.GetCurrentPattern([Windows.Automation.RangeValuePattern]::Pattern)
  $report.observedRange=@{minimum=$range.Current.Minimum;maximum=$range.Current.Maximum;value=$range.Current.Value;readOnly=$range.Current.IsReadOnly}
  if($range.Current.IsReadOnly -or $Percent -lt $range.Current.Minimum -or $Percent -gt $range.Current.Maximum){throw 'Requested value outside observed slider range'}
  $range.SetValue($Percent)
  Start-Sleep -Milliseconds 150
  $buttons=@(Find-SettingsControls ([Windows.Automation.ControlType]::Button)|Where-Object{$_.Current.Name -match '^(应用|Apply)(\s*\(.+\))?$'})
  $report.observedApply=@($buttons|ForEach-Object{@{name=$_.Current.Name;id=$_.Current.AutomationId;enabled=$_.Current.IsEnabled}});Save-Report
  if($buttons.Count -ne 1 -or -not $buttons[0].Current.IsEnabled){throw 'Unique enabled Apply button not observed'}
  $buttons[0].GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
  while([DateTimeOffset]::UtcNow -lt $deadline){
   $actual=[int](Get-ItemProperty 'HKCU:\Software\Microsoft\Accessibility' -Name TextScaleFactor).TextScaleFactor
   if($actual -eq $Percent){break};Start-Sleep -Milliseconds 200
  }
 }
 $report.actualTextScaleFactor=[int](Get-ItemProperty 'HKCU:\Software\Microsoft\Accessibility' -Name TextScaleFactor).TextScaleFactor
 $report.finishedAt=[DateTimeOffset]::UtcNow.ToString('O');$report.passed=($report.actualTextScaleFactor -eq $Percent);Save-Report
 if(-not $report.passed){throw 'TextScaleFactor did not reach the requested value before deadline'}
}catch{$report.error=$_.Exception.ToString();$report.failedAt=[DateTimeOffset]::UtcNow.ToString('O');Save-Report;throw}
