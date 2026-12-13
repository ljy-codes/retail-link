param(
    [Parameter(Mandatory=$true)][string]$Source,
    [Parameter(Mandatory=$true)][string]$OutputDirectory,
    [ValidateSet('Scope', 'Confirm', 'Result', 'Failure')][string]$View = 'Scope'
)
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class RetailLinkUninstallDpi {
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
}
'@
[void][RetailLinkUninstallDpi]::SetProcessDPIAware()
[void][RetailLinkUninstallDpi]::SetThreadDpiAwarenessContext([IntPtr](-2))
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$tokens = $null; $errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile($Source, [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
foreach ($node in $ast.EndBlock.Statements) {
    if ($node -is [Management.Automation.Language.FunctionDefinitionAst]) { . ([scriptblock]::Create($node.Extent.Text)) }
}
$iconPath = Join-Path (Split-Path -Parent $Source) 'RetailLink.ico'
if (Test-Path -LiteralPath $iconPath) { $script:uninstallIcon = New-Object Drawing.Icon($iconPath) }
$applicationData = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) '零售通'
$completeTargets = @('history', 'history_deleted', 'daily.sqlite3', 'daily.sqlite3-wal', 'daily.sqlite3-shm',
    'preferences.json', 'import_templates.json', 'import_sessions', 'dataset_templates.json',
    'format_baselines.json', 'desktop_onboarding.json', 'desktop-install.json', 'logs',
    'operations\state.json', 'writeback\settings.json', 'writeback\templates.json', 'WebView2')
$script:deleted = New-Object 'Collections.Generic.List[string]'
$script:retained = New-Object 'Collections.Generic.List[string]'
$script:failed = New-Object 'Collections.Generic.List[string]'
$script:deleted.Add('本版程序文件（已移入回收站）')
$script:retained.Add('业务原件、导入/导出、写回备份与恢复记录、Documents 用户资料、未知文件')
if ($View -eq 'Failure') { $script:failed.Add('示例：应用仍在运行。请保存工作并退出应用，再重新卸载。') }
$script:logWritten = $true
$logPath = Join-Path ([Environment]::GetFolderPath('MyDocuments')) '零售通\卸载记录\卸载-验收示例.log'
[IO.Directory]::CreateDirectory($OutputDirectory) | Out-Null
$timer = New-Object Windows.Forms.Timer
$timer.Interval = 1800
$timer.add_Tick({
    $timer.Stop()
    $form = [Windows.Forms.Application]::OpenForms | Select-Object -First 1
    if ($null -ne $form) {
        $bitmap = New-Object Drawing.Bitmap($form.Width, $form.Height)
        $graphics = [Drawing.Graphics]::FromImage($bitmap)
        $graphics.CopyFromScreen($form.Location, [Drawing.Point]::Empty, $form.Size)
        $bitmap.Save((Join-Path $OutputDirectory ("uninstall-$View.png")), [Drawing.Imaging.ImageFormat]::Png)
        $graphics.Dispose(); $bitmap.Dispose()
        $controls = New-Object 'Collections.Generic.List[object]'
        function Collect-Control($Parent) {
            foreach ($control in $Parent.Controls) {
                $controls.Add(@{ type = $control.GetType().Name; text = $control.Text;
                    left = $control.Left; top = $control.Top; width = $control.Width; height = $control.Height;
                    clientWidth = $control.Parent.ClientSize.Width; clientHeight = $control.Parent.ClientSize.Height; fontSize = $control.Font.Size; fontUnit = [string]$control.Font.Unit })
                Collect-Control $control
            }
        }
        Collect-Control $form
        @{ dpi = $form.DeviceDpi; autoScale = [string]$form.CurrentAutoScaleDimensions; fontSize = $form.Font.Size; width = $form.Width; height = $form.Height; controls = @($controls.ToArray()) } |
            ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $OutputDirectory ("uninstall-$View.json")) -Encoding UTF8
        $form.DialogResult = [Windows.Forms.DialogResult]::Cancel
        $form.Close()
    }
})
$timer.Start()
$example = 'D:\Program File\零售通'
switch ($View) {
    'Scope' { Show-ScopeForm $example | Out-Null }
    'Confirm' { Show-ConfirmForm $example 'Complete' | Out-Null }
    default { Show-ResultForm $example 'Normal' }
}
$timer.Dispose()
