# Isolated actual app/WinForms/WebView2 event harness. Run in an interactive scheduled task.
param([Parameter(Mandatory=$true)][string]$Base,[ValidateSet('srgb')][string]$ColorProfile)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,System.Windows.Forms,System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class NativeEventWindows {
 public delegate bool EnumProc(IntPtr h, IntPtr l);
 [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
 [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
 [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr p);
 [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
 [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
 [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
 [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr SendMessage(IntPtr h, uint m, IntPtr w, string l);
 [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
}
'@
[void][NativeEventWindows]::SetProcessDPIAware()
[void][NativeEventWindows]::SetThreadDpiAwarenessContext([IntPtr](-2))
$utf8=New-Object Text.UTF8Encoding($false)
[IO.Directory]::CreateDirectory($Base)|Out-Null
$env:RETAIL_LINK_TEST_ROOT=Join-Path $Base 'fixture'
$env:RETAIL_NATIVE_FIXTURE_LOG=Join-Path $Base 'http-events.jsonl'
$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS='--remote-debugging-port=9226 --remote-debugging-address=127.0.0.1 --force-color-profile='+$ColorProfile
$app=Join-Path $Base 'install\零售通.exe'
$script:proc=$null
function Snapshot {
 $script:windows=New-Object 'Collections.Generic.List[object]'
 $callback=[NativeEventWindows+EnumProc]{param($handle,$unused)
  $ownerId=0
  [void][NativeEventWindows]::GetWindowThreadProcessId($handle,[ref]$ownerId)
  if($ownerId -eq $script:proc.Id -and [NativeEventWindows]::IsWindowVisible($handle)) {
   $text=New-Object Text.StringBuilder(512)
   [void][NativeEventWindows]::GetWindowText($handle,$text,512)
   $root=[Windows.Automation.AutomationElement]::FromHandle($handle)
   $items=$root.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
   $controls=New-Object 'Collections.Generic.List[object]'
   foreach($item in $items) {
    if($item.Current.IsOffscreen){continue}
    $value=$null
    try{$pattern=$item.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern);$value=$pattern.Current.Value}catch{}
    $controls.Add(@{name=$item.Current.Name; id=$item.Current.AutomationId; type=$item.Current.ControlType.ProgrammaticName;
      enabled=$item.Current.IsEnabled; nativeHandle=$item.Current.NativeWindowHandle; rect=[string]$item.Current.BoundingRectangle;value=$value})
   }
   $script:windows.Add(@{handle=$handle.ToInt64();title=$text.ToString();controls=@($controls.ToArray())})
  }
  return $true
 }
 [void][NativeEventWindows]::EnumWindows($callback,[IntPtr]::Zero)
 return @($script:windows.ToArray())
}
function Control($Command) {
 $root=[Windows.Automation.AutomationElement]::FromHandle([IntPtr]([long]$Command.handle))
 $condition=[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::AutomationIdProperty,[string]$Command.id)
 return $root.FindFirst([Windows.Automation.TreeScope]::Descendants,$condition)
}
function Capture([string]$Name) {
 $screen=[Windows.Forms.Screen]::PrimaryScreen.Bounds
 $bitmap=[Drawing.Bitmap]::new($screen.Width,$screen.Height)
 $graphics=[Drawing.Graphics]::FromImage($bitmap)
 $graphics.CopyFromScreen($screen.Location,[Drawing.Point]::Empty,$screen.Size)
 $bitmap.Save((Join-Path $Base ($Name+'.png')),[Drawing.Imaging.ImageFormat]::Png)
 $graphics.Dispose();$bitmap.Dispose()
}
try {
 $script:proc=Start-Process -FilePath $app -PassThru
 @{pid=$script:proc.Id;sha256=(Get-FileHash -LiteralPath $app -Algorithm SHA256).Hash;session=(Get-Process -Id $PID).SessionId}|
   ConvertTo-Json|Set-Content -LiteralPath (Join-Path $Base 'started.json') -Encoding UTF8
 $deadline=[DateTime]::UtcNow.AddMinutes(20)
 while([DateTime]::UtcNow -lt $deadline) {
  $path=Join-Path $Base 'command.json'
  if(-not(Test-Path -LiteralPath $path)){Start-Sleep -Milliseconds 80;continue}
  $command=Get-Content -LiteralPath $path -Raw -Encoding UTF8|ConvertFrom-Json
  Remove-Item -LiteralPath $path
  $response=@{nonce=$command.nonce;ok=$true}
  try {
   switch($command.action) {
    'snapshot' {$response.windows=@(Snapshot)}
    'capture' {Capture $command.name;$response.windows=@(Snapshot)}
    'setNativeText' {[void][NativeEventWindows]::SendMessage([IntPtr]([long]$command.nativeHandle),0x000C,[IntPtr]::Zero,[string]$command.value)}
    'setValue' {$control=Control $command;if($null -eq $control){throw 'Control missing'};$control.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern).SetValue([string]$command.value)}
    'postClick' {$control=Control $command;if($null -eq $control){throw 'Control missing'};$handle=$control.Current.NativeWindowHandle;if($handle -eq 0){throw 'Control has no native handle'};[void][NativeEventWindows]::PostMessage([IntPtr]$handle,0x00F5,[IntPtr]::Zero,[IntPtr]::Zero)}
    'invoke' {$control=Control $command;if($null -eq $control){throw 'Control missing'};$control.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()}
    'keys' {[NativeEventWindows]::SetForegroundWindow([IntPtr]([long]$command.handle))|Out-Null;[Windows.Forms.SendKeys]::SendWait([string]$command.keys)}
    'close' {[void]$script:proc.CloseMainWindow();$response.exited=$script:proc.WaitForExit(10000)}
    'finish' {$deadline=[DateTime]::UtcNow}
    default {throw 'Unknown command'}
   }
  }catch{$response.ok=$false;$response.error=$_|Out-String}
  [IO.File]::WriteAllText((Join-Path $Base ('reply-'+$command.nonce+'.json')),($response|ConvertTo-Json -Depth 14),$utf8)
 }
} catch {$_|Out-String|Set-Content -LiteralPath (Join-Path $Base 'desktop-error.log') -Encoding UTF8}
finally {
 if($null -ne $script:proc -and -not $script:proc.HasExited){[void]$script:proc.CloseMainWindow();[void]$script:proc.WaitForExit(10000)}
}
