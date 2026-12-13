#requires -version 5.1
<#
Run this file from an interactive Session 1 scheduled task after reinstalling the
same version at the same location. It reads the default Data identity before
starting the app. It never deletes Data, installation files, or registry keys.

powershell.exe -NoProfile -ExecutionPolicy Bypass -File CheckReinstalledApp.ps1 -InstallDirectory "C:\Test\零售通" -OutputDirectory "C:\Test\reinstalled-app-evidence"

Wait for OutputDirectory\result.json with status=passed and exit-code.txt=0.
The JSON and
PNG files remain in OutputDirectory. Use a new output directory for each run.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$InstallDirectory,
    [Parameter(Mandatory = $true)][string]$OutputDirectory
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$utf8 = [System.Text.UTF8Encoding]::new($false)
$result = [ordered]@{
    schemaVersion = 1
    startedAt = [DateTimeOffset]::Now.ToString('O')
    status = 'running'
    passed = $false
    sessionId = (Get-Process -Id $PID).SessionId
    checks = @()
    error = $null
}
$exitCode = 1
$output = $null
$appProcess = $null
$readyFile = $null
$identityPath = $null
$identityHash = $null
$startedUtc = $null
$tracked = @{}

function Normalize-LocalPath([string]$Value) {
    if ([string]::IsNullOrWhiteSpace($Value) -or $Value -notmatch '^[A-Za-z]:[\\/]' -or $Value.StartsWith('\\')) {
        throw "Expected a full local drive path: $Value"
    }
    $full = [IO.Path]::GetFullPath($Value).TrimEnd('\', '/')
    if ($full.Length -le 2) { throw 'A drive root is not an application or output directory.' }
    return $full
}

function Assert-PlainPath([string]$Value) {
    $full = Normalize-LocalPath $Value
    $current = $full
    while (-not [string]::IsNullOrEmpty($current)) {
        if (Test-Path -LiteralPath $current) {
            if (((Get-Item -LiteralPath $current -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw "A path contains a link or reparse point: $current"
            }
        }
        $current = [IO.Path]::GetDirectoryName($current)
    }
    return $full
}

function Same-Path([string]$Left, [string]$Right) {
    return [string]::Equals((Normalize-LocalPath $Left), (Normalize-LocalPath $Right), [StringComparison]::OrdinalIgnoreCase)
}

function Is-Within([string]$Value, [string]$Root) {
    return [string]::Equals($Value, $Root, [StringComparison]::OrdinalIgnoreCase) -or $Value.StartsWith($Root + '\', [StringComparison]::OrdinalIgnoreCase)
}

function Save-Result {
    if ($null -ne $output) {
        $name = if ($result.status -eq 'running') { 'progress.json' } else { 'result.json' }
        $json = $result | ConvertTo-Json -Depth 12
        if ($name -eq 'result.json') {
            $temporary = Join-Path $output ('.result-' + [guid]::NewGuid().ToString('N') + '.tmp')
            [IO.File]::WriteAllText($temporary, $json, $utf8)
            [IO.File]::Move($temporary, (Join-Path $output $name))
        } else {
            [IO.File]::WriteAllText((Join-Path $output $name), $json, $utf8)
        }
    }
}

function Add-Check([string]$Name, [bool]$Passed, $Detail) {
    $result.checks += [pscustomobject]@{ name = $Name; passed = $Passed; detail = $Detail }
    Save-Result
    if (-not $Passed) { throw "Check failed: $Name" }
}

function Update-OwnedProcesses {
    if ($null -eq $appProcess -or $null -eq $startedUtc) { return @() }
    $rows = @(Get-CimInstance Win32_Process)
    $parents = [Collections.Generic.HashSet[int]]::new()
    [void]$parents.Add($appProcess.Id)
    foreach ($key in $tracked.Keys) { [void]$parents.Add([int]$key) }
    do {
        $added = $false
        foreach ($row in $rows) {
            if (($row.ProcessId -eq $appProcess.Id -or $parents.Contains([int]$row.ParentProcessId)) -and $row.CreationDate.ToUniversalTime() -ge $startedUtc.AddSeconds(-1)) {
                $key = [string]$row.ProcessId
                if (-not $tracked.ContainsKey($key)) {
                    $tracked[$key] = [pscustomobject]@{
                        id = [int]$row.ProcessId
                        parentId = [int]$row.ParentProcessId
                        name = $row.Name
                        executable = $row.ExecutablePath
                        createdAt = $row.CreationDate.ToUniversalTime().ToString('O')
                    }
                    $added = $true
                }
                [void]$parents.Add([int]$row.ProcessId)
            }
        }
    } while ($added)
    return @($rows | Where-Object {
        $key = [string]$_.ProcessId
        $tracked.ContainsKey($key) -and $_.CreationDate.ToUniversalTime().ToString('O') -eq $tracked[$key].createdAt
    })
}

function Close-OwnedApp {
    if ($null -eq $appProcess) { return @() }
    $appProcess.Refresh()
    if (-not $appProcess.HasExited) {
        [void]$appProcess.CloseMainWindow()
        [void]$appProcess.WaitForExit(12000)
    }
    $deadline = [DateTime]::UtcNow.AddSeconds(6)
    do {
        $remaining = @(Update-OwnedProcesses)
        if ($remaining.Count -eq 0) { break }
        Start-Sleep -Milliseconds 200
    } while ([DateTime]::UtcNow -lt $deadline)
    return $remaining
}

try {
    $install = Assert-PlainPath $InstallDirectory
    $data = Assert-PlainPath (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) '零售通')
    $output = Assert-PlainPath $OutputDirectory
    if ((Is-Within $output $install) -or (Is-Within $output $data)) {
        $output = $null
        throw 'OutputDirectory must be outside the installation and Data directories.'
    }
    [void][IO.Directory]::CreateDirectory($output)
    if ((Test-Path -LiteralPath (Join-Path $output 'exit-code.txt')) -or (Test-Path -LiteralPath (Join-Path $output 'result.json'))) {
        $output = $null
        throw 'OutputDirectory already contains a completed run. Choose a new directory.'
    }
    $result.installDirectory = $install
    $result.dataDirectory = $data
    $result.outputDirectory = $output
    Save-Result

    Add-Check 'interactive Session 1' ($result.sessionId -eq 1) $result.sessionId
    Add-Check 'default Data environment' ([string]::IsNullOrWhiteSpace($env:RETAIL_LINK_TEST_ROOT)) 'RETAIL_LINK_TEST_ROOT must be unset.'
    $app = Assert-PlainPath (Join-Path $install '零售通.exe')
    $metadataPath = Assert-PlainPath (Join-Path $install 'app\版本.json')
    if (-not (Test-Path -LiteralPath $app -PathType Leaf)) { throw "Installed executable is missing: $app" }
    $metadata = [IO.File]::ReadAllText($metadataPath, [Text.Encoding]::UTF8) | ConvertFrom-Json
    if ($metadata.version -isnot [string] -or [string]::IsNullOrWhiteSpace($metadata.version)) { throw 'Installed version metadata is invalid.' }
    $version = $metadata.version
    $result.version = $version
    $result.appSha256 = (Get-FileHash -LiteralPath $app -Algorithm SHA256).Hash.ToLowerInvariant()

    $identityPath = Assert-PlainPath (Join-Path $data 'desktop-install.json')
    if (-not (Test-Path -LiteralPath $identityPath -PathType Leaf)) { throw 'The retained Data identity is missing. The app was not started.' }
    if ((Get-Item -LiteralPath $identityPath).Length -gt 16384) { throw 'The Data identity is too large. The app was not started.' }
    $identity = [IO.File]::ReadAllText($identityPath, [Text.Encoding]::UTF8) | ConvertFrom-Json
    $owned = $identity.name -is [string] -and $identity.name -ceq '零售通' -and
        $identity.platform -is [string] -and $identity.platform -ceq 'windows' -and
        $identity.version -is [string] -and $identity.version -ceq $version -and
        $identity.installLocation -is [string] -and (Same-Path $identity.installLocation $install) -and
        $identity.dataLocation -is [string] -and (Same-Path $identity.dataLocation $data)
    Add-Check 'retained Data identity matches this version and both paths' $owned ([pscustomobject]@{
        name = $identity.name; platform = $identity.platform; version = $identity.version
        installLocation = $identity.installLocation; dataLocation = $identity.dataLocation
    })
    $identityHash = (Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash
    $existing = @(Get-Process -Name '零售通' -ErrorAction SilentlyContinue)
    Add-Check 'no pre-existing app process' ($existing.Count -eq 0) @($existing | Select-Object Id, SessionId)

    Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms, System.Drawing
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class RetailLinkReinstalledAppWindow {
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr handle, int command);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr handle);
}
'@
    $startedUtc = [DateTime]::UtcNow
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $appProcess = Start-Process -FilePath $app -WorkingDirectory $install -PassThru
    $result.appPid = $appProcess.Id
    $backend = $null
    $ready = $null
    $deadline = [DateTime]::UtcNow.AddSeconds(48)
    while ([DateTime]::UtcNow -lt $deadline) {
        $appProcess.Refresh()
        if ($appProcess.HasExited) { throw "App exited before readiness: $($appProcess.ExitCode)" }
        $ownedProcesses = @(Update-OwnedProcesses)
        $python = @($ownedProcesses | Where-Object { $_.ParentProcessId -eq $appProcess.Id -and $_.Name -eq 'python.exe' })
        if ($python.Count -gt 1) { throw 'The app started more than one Python backend.' }
        if ($python.Count -eq 1) {
            $candidate = $python[0]
            if (-not (Same-Path $candidate.ExecutablePath (Join-Path $install 'runtime\python.exe'))) { throw 'The backend is outside this installation.' }
            if ($candidate.CommandLine -match '--ready-file\s+(?:"([^"]+)"|(\S+))') {
                $candidateReady = if ($matches[1]) { $matches[1] } else { $matches[2] }
                $candidateReady = Assert-PlainPath $candidateReady
                $launchDirectory = [IO.Path]::GetDirectoryName($candidateReady)
                $tempBase = Normalize-LocalPath (Join-Path ([IO.Path]::GetTempPath()) '零售通')
                if (-not (Same-Path ([IO.Path]::GetDirectoryName($launchDirectory)) $tempBase) -or
                    [IO.Path]::GetFileName($launchDirectory) -notmatch '^retail-link-[0-9a-f]{32}$' -or
                    [IO.Path]::GetFileName($candidateReady) -cne 'backend-ready.json') { throw 'The backend ready path is not a dedicated launch directory.' }
                if (Test-Path -LiteralPath $candidateReady -PathType Leaf) {
                    if ((Get-Item -LiteralPath $candidateReady).Length -gt 16384) { throw 'Ready file is too large.' }
                    try { $candidateJson = [IO.File]::ReadAllText($candidateReady, [Text.Encoding]::UTF8) | ConvertFrom-Json } catch { Start-Sleep -Milliseconds 100; continue }
                    if (($candidateJson.pid -isnot [int] -and $candidateJson.pid -isnot [long]) -or [long]$candidateJson.pid -ne [long]$candidate.ProcessId -or $candidateJson.version -isnot [string] -or $candidateJson.version -cne $version) { throw 'Ready PID/version mismatch.' }
                    if ($candidateJson.url -isnot [string] -or $candidateJson.url -notmatch '^http://127\.0\.0\.1:([1-9][0-9]{0,4})/?$') { throw 'Ready URL is not an exact loopback origin.' }
                    $port = [int]$matches[1]
                    if ($port -gt 65535) { throw 'Ready URL port is invalid.' }
                    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Where-Object { $_.LocalAddress -eq '127.0.0.1' -and $_.OwningProcess -eq $candidate.ProcessId })
                    if ($listeners.Count -ne 1) { throw 'The ready listener does not belong to the backend PID.' }
                    $backend = $candidate
                    $ready = $candidateJson
                    $readyFile = $candidateReady
                    break
                }
            }
        }
        Start-Sleep -Milliseconds 150
    }
    Add-Check 'ready PID, version, exact origin and listener owner' ($null -ne $ready) $ready
    $result.readyFile = $readyFile
    $result.backendPid = [int]$backend.ProcessId
    $health = Invoke-RestMethod -Uri ($ready.url.TrimEnd('/') + '/api/health') -TimeoutSec 5 -UseBasicParsing
    Add-Check 'HTTP health reports this Windows desktop version' ($health.app -ceq '零售通' -and $health.version -ceq $version -and $health.platform -ceq 'windows' -and $health.desktop -eq $true) $health

    $visibleWeb = @()
    $visibleErrors = @()
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while ([DateTime]::UtcNow -lt $deadline) {
        $appProcess.Refresh()
        if ($appProcess.HasExited) { throw 'App exited before the workspace became visible.' }
        [void](Update-OwnedProcesses)
        if ($appProcess.MainWindowHandle -ne [IntPtr]::Zero) {
            $window = [Windows.Automation.AutomationElement]::FromHandle($appProcess.MainWindowHandle)
            $controls = $window.FindAll([Windows.Automation.TreeScope]::Descendants, [Windows.Automation.Condition]::TrueCondition)
            $visibleWeb = @($controls | Where-Object { $_.Current.Name.Contains('Web 内容') -and -not $_.Current.IsOffscreen -and -not $_.Current.BoundingRectangle.IsEmpty })
            $visibleErrors = @($controls | Where-Object { -not $_.Current.IsOffscreen -and $_.Current.Name -in @('本地数据目录不可用', '本地工作空间尚未就绪', '页面加载未完成', '启动超时', '本地服务已停止', '缺少 Microsoft Edge WebView2 运行环境') } | ForEach-Object { $_.Current.Name })
            if ($visibleErrors.Count -gt 0 -or $visibleWeb.Count -gt 0) { break }
        }
        Start-Sleep -Milliseconds 200
    }
    $result.readySeconds = [Math]::Round($watch.Elapsed.TotalSeconds, 3)
    Add-Check 'actual workspace visible without loading errors' ($visibleWeb.Count -gt 0 -and $visibleErrors.Count -eq 0) ([pscustomobject]@{ visibleWebPanes = $visibleWeb.Count; visibleErrors = $visibleErrors; seconds = $result.readySeconds })
    [void][RetailLinkReinstalledAppWindow]::ShowWindow($appProcess.MainWindowHandle, 9)
    [void][RetailLinkReinstalledAppWindow]::SetForegroundWindow($appProcess.MainWindowHandle)
    Start-Sleep -Milliseconds 350
    $screen = [Windows.Forms.Screen]::FromHandle($appProcess.MainWindowHandle).Bounds
    $bitmap = [Drawing.Bitmap]::new($screen.Width, $screen.Height)
    $graphics = [Drawing.Graphics]::FromImage($bitmap)
    try {
        $graphics.CopyFromScreen($screen.Location, [Drawing.Point]::Empty, $screen.Size)
        $bitmap.Save((Join-Path $output 'reinstalled-app.png'), [Drawing.Imaging.ImageFormat]::Png)
    } finally { $graphics.Dispose(); $bitmap.Dispose() }
    $result.screenshot = 'reinstalled-app.png'
    $result.observedProcesses = @($tracked.Values | Sort-Object id)
    $remaining = @(Close-OwnedApp)
    Add-Check 'normal close leaves no owned Python or WebView2 process' ($appProcess.HasExited -and $remaining.Count -eq 0) @($remaining | Select-Object ProcessId, ParentProcessId, Name)
    Add-Check 'launch ready file removed on close' (-not (Test-Path -LiteralPath $readyFile)) $readyFile
    Add-Check 'retained identity bytes unchanged' ((Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash -eq $identityHash) $identityHash
    $result.passed = $true
    $exitCode = 0
} catch {
    $result.error = $_.ToString()
    $result.errorLocation = $_.ScriptStackTrace
} finally {
    if ($null -ne $appProcess) {
        try {
            $remaining = @(Close-OwnedApp)
            $result.remainingOwnedProcesses = @($remaining | Select-Object ProcessId, ParentProcessId, Name)
            if ($remaining.Count -gt 0) {
                $result.passed = $false
                $exitCode = 1
                $result.cleanupError = 'Owned processes remain; no unrelated processes were terminated.'
            }
        } catch { $result.cleanupError = $_.ToString(); $result.passed = $false; $exitCode = 1 }
    }
    $result.finishedAt = [DateTimeOffset]::Now.ToString('O')
    $result.exitCode = $exitCode
    $result.status = if ($result.passed -and $exitCode -eq 0) { 'passed' } else { 'failed' }
    Save-Result
    if ($null -ne $output) { [IO.File]::WriteAllText((Join-Path $output 'exit-code.txt'), [string]$exitCode, $utf8) }
}
if ($null -eq $output) { [Console]::Error.WriteLine($result.error) }
exit $exitCode
