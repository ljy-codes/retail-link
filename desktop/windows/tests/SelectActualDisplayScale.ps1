#requires -version 5.1
# Run only in the logged-in desktop session. Selects the observed Windows Settings
# scale option and records GetDpiForWindow of a newly created physical window.
# This is a real display preference change. Call again with the original scale
# in the caller's finally block; the command does not sign out or edit registry.
param(
    [ValidateSet(100,125,150,175,200,225,250,300)][int]$Percent=200,
    [string]$EvidenceDirectory=(Join-Path $env:USERPROFILE 'RetailLink-DPI-Matrix')
)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,System.Windows.Forms,System.Drawing
Add-Type -TypeDefinition @'
using System;using System.Runtime.InteropServices;
public static class DpiSelectionProbe {
 [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
 [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr hwnd);
}
'@
[void][DpiSelectionProbe]::SetThreadDpiAwarenessContext([IntPtr](-4))
$top=[Windows.Automation.AutomationElement]::RootElement
$condition=[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::AutomationIdProperty,'SystemSettings_Display_Scaling_ItemSizeOverride_ComboBox')
$combo=$top.FindFirst([Windows.Automation.TreeScope]::Descendants,$condition)
if($null -eq $combo){Start-Process 'ms-settings:display';Start-Sleep -Seconds 2;$combo=$top.FindFirst([Windows.Automation.TreeScope]::Descendants,$condition)}
if($null -eq $combo){throw 'Display scale ComboBox not found'}
$combo.GetCurrentPattern([Windows.Automation.ExpandCollapsePattern]::Pattern).Expand()
Start-Sleep -Milliseconds 300
$option=@($top.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::ListItem))|Where-Object{$_.Current.Name -match ('^'+$Percent+'%') -and -not $_.Current.IsOffscreen})
if($option.Count -ne 1){throw "Scale option $Percent% is ambiguous or unavailable"}
$option[0].GetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern).Select()
Start-Sleep -Seconds 3
$combo=$top.FindFirst([Windows.Automation.TreeScope]::Descendants,$condition)
$selected=$combo.GetCurrentPattern([Windows.Automation.SelectionPattern]::Pattern).Current.GetSelection()[0].Current.Name
$probe=[Windows.Forms.Form]::new();$probe.Text='DPI measurement';$probe.Show();[Windows.Forms.Application]::DoEvents()
$dpi=[DpiSelectionProbe]::GetDpiForWindow($probe.Handle)
$probe.Close();$probe.Dispose()
$messages=@($top.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::Text))|Where-Object{-not $_.Current.IsOffscreen -and $_.Current.Name -match '注销|sign out'}|ForEach-Object{$_.Current.Name})
$report=[pscustomobject]@{percent=$Percent;selected=$selected;actualWindowDpi=$dpi;expectedDpi=($Percent*96/100);signOutMessages=$messages;screen=[Windows.Forms.Screen]::PrimaryScreen.Bounds.ToString();timestamp=[DateTimeOffset]::Now.ToString('O')}
$report|ConvertTo-Json -Depth 4|Set-Content -Encoding UTF8 -LiteralPath (Join-Path $EvidenceDirectory ('selected-'+$Percent+'.json'))
if($dpi -ne ($Percent*96/100) -or $selected -notmatch ('^'+$Percent+'%')){throw 'System DPI did not change to the requested value'}
