# Test-only native capture protocol v2. Bind an already running isolated app.
# Does not start/stop the app, resize a window, or change display/text scaling.
param(
    [Parameter(Mandatory=$true)][int]$AppPid,
    [Parameter(Mandatory=$true)][string]$Root,
    [string]$SessionId = ([Guid]::NewGuid().ToString()),
    [string]$BrowserEvidencePath,
    [string]$BackendProvenancePath,
    [string]$HistoryDirectory,
    [ValidateRange(1,600)][int]$DeadlineSeconds = 240
)
$ErrorActionPreference = 'Stop'
if ($SessionId -notmatch '^[a-zA-Z0-9-]{16,80}$') { throw 'Invalid session token' }
if (Test-Path -LiteralPath $Root) { throw 'Watcher root already exists; refusing reuse' }
[void](New-Item -ItemType Directory -Path $Root)
$started = [DateTimeOffset]::UtcNow
$deadline = $started.AddSeconds($DeadlineSeconds)
$seen = [Collections.Generic.HashSet[string]]::new()
function Save-AtomicJson([string]$Name, $Value) {
    $target = Join-Path $Root $Name
    if (Test-Path -LiteralPath $target) { throw "Response already exists: $Name" }
    $temporary = $target + '.' + [Guid]::NewGuid().ToString() + '.tmp'
    [IO.File]::WriteAllText($temporary, ($Value | ConvertTo-Json -Depth 12), [Text.UTF8Encoding]::new($false))
    Move-Item -LiteralPath $temporary -Destination $target
}
try {
    if ((Get-Process -Id $PID).SessionId -ne 1) { throw 'Golden native capture requires the actual logged-in Session1' }
    Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,System.Windows.Forms,System.Drawing
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class GoldenCaptureV2 {
 [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr value);
 [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr hwnd);
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hwnd);
 [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] public static extern bool SetCursorPos(int x,int y);
 [DllImport("dwmapi.dll")] public static extern int DwmFlush();
}
'@
    # Per-thread API coordinate awareness only; system display settings stay unchanged.
    [void][GoldenCaptureV2]::SetThreadDpiAwarenessContext([IntPtr](-4))
    $app = Get-Process -Id $AppPid
    $app.Refresh()
    if ($app.MainWindowHandle -eq [IntPtr]::Zero) { throw 'App has no main HWND' }
    $dpi = [GoldenCaptureV2]::GetDpiForWindow($app.MainWindowHandle)
    $textScale = (Get-ItemProperty HKCU:\Software\Microsoft\Accessibility).TextScaleFactor
    if ($dpi -ne 96 -or $textScale -ne 100) { throw "Capture requires existing 96 DPI/text 100%; actual DPI=$dpi text=$textScale. No settings changed." }
    $appHash = (Get-FileHash -LiteralPath $app.Path -Algorithm SHA256).Hash.ToLowerInvariant()
    $environment=$null;$backend=$null
    if ($BrowserEvidencePath) {
        $proof=[IO.File]::ReadAllText($BrowserEvidencePath)|ConvertFrom-Json
        $flags=@($proof.browserProcess.arguments|Where-Object{$_ -like '--force-color-profile*'})
        if ($proof.method -ne 'windows-session1-cim-process-commandline' -or $proof.appProcess.pid -ne $AppPid -or $proof.appProcess.sha256 -ne $appHash -or $proof.browserProcess.parentPid -ne $AppPid -or $proof.browserProcess.sessionId -ne 1 -or $flags.Count -ne 1 -or $flags[0] -ne '--force-color-profile=srgb') { throw 'Actual owned browser sRGB process evidence failed' }
        Copy-Item -LiteralPath $BrowserEvidencePath -Destination (Join-Path $Root 'browser-arguments.json')
        $evidence=Get-Item -LiteralPath (Join-Path $Root 'browser-arguments.json')
        $environment=@{colorOutputSpace='srgb';rawPixelsUnmodified=$true;postprocessing='none';browserProcess=$proof.browserProcess;browserArgumentsEvidence=@{file='browser-arguments.json';bytes=$evidence.Length;sha256=(Get-FileHash -LiteralPath $evidence.FullName -Algorithm SHA256).Hash.ToLowerInvariant()}}
    }
    if ($BackendProvenancePath) { $backend=[IO.File]::ReadAllText($BackendProvenancePath)|ConvertFrom-Json }
    Save-AtomicJson 'capture-session.json' ([ordered]@{protocolVersion=2;sessionId=$SessionId;pid=$AppPid;appSha256=$appHash;dpi=$dpi;textScale=$textScale;startedAt=$started.ToString('O');deadline=$deadline.ToString('O');coordinateAwareness='per-thread-v2; no system scaling changes';captureEnvironment=$environment;backendProvenance=$backend})
    while ([DateTimeOffset]::UtcNow -lt $deadline) {
        $app.Refresh()
        if ($app.HasExited) { throw 'Bound app exited' }
        if (Test-Path -LiteralPath (Join-Path $Root 'capture-stop')) { break }
        $requestFile = Join-Path $Root 'capture-request.json'
        if (-not (Test-Path -LiteralPath $requestFile)) { Start-Sleep -Milliseconds 80; continue }
        # The client publishes this file with an atomic rename after writing it.
        $request = [IO.File]::ReadAllText($requestFile) | ConvertFrom-Json
        Remove-Item -LiteralPath $requestFile
        if ($request.protocolVersion -ne 2 -or $request.sessionId -ne $SessionId) { throw 'Request protocol/session mismatch' }
        if ($request.requestToken -notmatch '^[a-f0-9-]{36}$' -or $request.captureName -notmatch '^[a-z0-9-]+$') { throw 'Invalid request token/name' }
        if (-not $request.captureName.EndsWith('-' + $request.requestToken)) { throw 'Capture name does not bind request token' }
        if (-not $seen.Add($request.requestToken)) { throw 'Duplicate request token' }
        $requestTime = [DateTimeOffset]::Parse($request.requestedAt)
        if ($requestTime -lt $started -or $requestTime -gt [DateTimeOffset]::UtcNow.AddSeconds(5)) { throw 'Stale/future request timestamp' }
        $response = [ordered]@{protocolVersion=2;sessionId=$SessionId;requestToken=$request.requestToken;captureName=$request.captureName;requestedAt=$request.requestedAt;captureStartedAt=[DateTimeOffset]::UtcNow.ToString('O');pid=$AppPid;appSha256=$appHash}
        try {
            if ($request.action -eq 'resetHistory') {
                $fullRoot=[IO.Path]::GetFullPath((Split-Path -Parent $Root)).TrimEnd('\')
                $fullHistory=[IO.Path]::GetFullPath($HistoryDirectory)
                if (-not $fullHistory.StartsWith($fullRoot+'\',[StringComparison]::OrdinalIgnoreCase) -or -not (Test-Path -LiteralPath (Join-Path $fullHistory '202612020001.json'))) { throw 'Isolated synthetic fixture history ownership check failed' }
                $removed=@()
                foreach($file in @(Get-ChildItem -LiteralPath $fullHistory -Filter '*.json' -File)) {
                    if($file.Name -ne '202612020001.json') { $removed+=$file.Name;Remove-Item -LiteralPath $file.FullName }
                }
                $response.action='resetHistory';$response.removedSyntheticHistory=$removed
                Save-AtomicJson ($request.captureName + '.native.json') $response
                continue
            }
            if ($request.action -and $request.action -ne 'capture') { throw 'Unknown bounded native capture action' }
            $element = [Windows.Automation.AutomationElement]::FromHandle($app.MainWindowHandle)
            # ASCII source also parses correctly with Windows PowerShell 5.1 ANSI defaults.
            $contentPanePattern = '*Web ' + [char]0x5185 + [char]0x5BB9 + '*'
            $allPanes = @($element.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.PropertyCondition]::new([Windows.Automation.AutomationElement]::ControlTypeProperty,[Windows.Automation.ControlType]::Pane)))
            $panes = @($allPanes | Where-Object { -not $_.Current.IsOffscreen -and $_.Current.Name -like $contentPanePattern })
            if ($panes.Count -ne 1) {
                $response.paneSelection = @{requiredNamePattern=$contentPanePattern;expectedVisibleCount=1;actualVisibleCount=$panes.Count;panes=@($allPanes | ForEach-Object {
                    $current=$_.Current;$rectangle=$current.BoundingRectangle
                    @{name=$current.Name;isOffscreen=$current.IsOffscreen;bounds=@{x=$rectangle.X;y=$rectangle.Y;width=$rectangle.Width;height=$rectangle.Height}}
                })}
                throw 'Expected exactly one visible WebView content pane'
            }
            $bounds = $panes[0].Current.BoundingRectangle
            $dpi = [GoldenCaptureV2]::GetDpiForWindow($app.MainWindowHandle)
            $textScale = (Get-ItemProperty HKCU:\Software\Microsoft\Accessibility).TextScaleFactor
            if ($bounds.Width -ne 1440 -or $bounds.Height -ne 900 -or $dpi -ne 96 -or $textScale -ne 100) { throw "Native viewport/scaling changed: bounds=$bounds DPI=$dpi text=$textScale" }
            [void][GoldenCaptureV2]::SetForegroundWindow($app.MainWindowHandle)
            Start-Sleep -Milliseconds 180
            if ([GoldenCaptureV2]::GetForegroundWindow() -ne $app.MainWindowHandle) { throw 'Bound app could not become foreground; refusing occluded screenshot' }
            if (-not [GoldenCaptureV2]::SetCursorPos([int]$bounds.X,[int]$bounds.Y)) { throw 'Could not place the actual pointer at the neutral CSS origin' }
            Start-Sleep -Milliseconds 80
            [void][GoldenCaptureV2]::DwmFlush()
            $image = [Drawing.Bitmap]::new(1440,900)
            $graphics = [Drawing.Graphics]::FromImage($image)
            $png = Join-Path $Root ($request.captureName + '.png')
            if (Test-Path -LiteralPath $png) { throw 'PNG output exists; refusing overwrite' }
            try {
                $graphics.CopyFromScreen([Drawing.Point]::new([int]$bounds.X,[int]$bounds.Y),[Drawing.Point]::Empty,[Drawing.Size]::new(1440,900))
                $image.Save($png,[Drawing.Imaging.ImageFormat]::Png)
            } finally { $graphics.Dispose();$image.Dispose() }
            $response.width=1440;$response.height=900;$response.dpi=$dpi;$response.textScale=$textScale
            $response.actualWebBounds=$bounds.ToString();$response.nativeWindow=$element.Current.BoundingRectangle.ToString()
            $response.pointerScreen=@{x=[int]$bounds.X;y=[int]$bounds.Y};$response.pointerCss=@{x=0;y=0}
            $response.method='CopyFromScreen visible existing HWND; token-bound response; no DPI/window change'
            $response.pngSha256=(Get-FileHash -LiteralPath $png -Algorithm SHA256).Hash.ToLowerInvariant()
            $response.captureFinishedAt=[DateTimeOffset]::UtcNow.ToString('O')
        } catch { $response.error=$_.Exception.ToString();$response.scriptStack=$_.ScriptStackTrace }
        Save-AtomicJson ($request.captureName + '.native.json') $response
        if ($response.Contains('error')) { throw $response.error }
    }
    Save-AtomicJson 'watcher-finished.json' @{sessionId=$SessionId;finishedAt=[DateTimeOffset]::UtcNow.ToString('O');requests=$seen.Count;deadlineReached=([DateTimeOffset]::UtcNow -ge $deadline);appStopped=$false;systemScalingChanged=$false}
} catch {
    Save-AtomicJson 'watcher-failure.json' @{sessionId=$SessionId;failedAt=[DateTimeOffset]::UtcNow.ToString('O');error=$_.Exception.ToString();scriptStack=$_.ScriptStackTrace;appStopped=$false;systemScalingChanged=$false}
    throw
}
