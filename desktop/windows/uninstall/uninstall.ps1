param(
    [string]$InstallDir = '',
    [ValidateSet('Prompt', 'Normal', 'Complete')]
    [string]$Mode = 'Prompt',
    [switch]$Yes
)

$ErrorActionPreference = 'Stop'
# Windows PowerShell's host is otherwise DPI-unaware and clips native dialogs on scaled displays.
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class RetailLinkUninstallDpi {
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("shell32.dll", CharSet = CharSet.Unicode)] public static extern int SetCurrentProcessExplicitAppUserModelID(string appId);
}
'@
[void][RetailLinkUninstallDpi]::SetProcessDPIAware()
[void][RetailLinkUninstallDpi]::SetThreadDpiAwarenessContext([IntPtr](-2))
# Give the visible forms their own taskbar identity as well as the application icon.
[void][RetailLinkUninstallDpi]::SetCurrentProcessExplicitAppUserModelID('RetailLink.Uninstall')
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName Microsoft.VisualBasic
[System.Windows.Forms.Application]::EnableVisualStyles()

$applicationName = '零售通'
$localAppData = [Environment]::GetFolderPath('LocalApplicationData')
$applicationData = Join-Path $localAppData $applicationName
$documents = [Environment]::GetFolderPath('MyDocuments')
$startMenuShortcut = Join-Path ([Environment]::GetFolderPath('StartMenu')) 'Programs\零售通.lnk'
$desktopShortcut = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) '零售通.lnk'
$uninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\RetailLink'
$registryUninstallPath = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\RetailLink'
$timestamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$uninstallRecordDirectory = Join-Path $documents '零售通\卸载记录'
$logPath = Join-Path $uninstallRecordDirectory ("卸载-$timestamp.log")
$script:deleted = New-Object 'System.Collections.Generic.List[string]'
$script:retained = New-Object 'System.Collections.Generic.List[string]'
$script:failed = New-Object 'System.Collections.Generic.List[string]'
$script:selectedMode = $Mode
$script:logWritten = $false
$script:progressForm = $null
# Frozen LifecycleFiles.removableData, plus this installation's WebView2 cache.
$completeTargets = @(
    'history', 'history_deleted', 'daily.sqlite3', 'daily.sqlite3-wal', 'daily.sqlite3-shm',
    'preferences.json', 'import_templates.json', 'import_sessions', 'dataset_templates.json',
    'format_baselines.json', 'desktop_onboarding.json', 'desktop-install.json', 'logs',
    'operations\state.json', 'writeback\settings.json', 'writeback\templates.json', 'WebView2'
)

function Add-Result {
    param([ValidateSet('Deleted', 'Retained', 'Failed')][string]$Kind, [string]$Message)
    if ($Kind -eq 'Deleted') { $script:deleted.Add($Message) }
    elseif ($Kind -eq 'Retained') { $script:retained.Add($Message) }
    else { $script:failed.Add($Message) }
}

function Get-NormalPath {
    param([string]$Path)
    if ([string]::IsNullOrWhiteSpace($Path)) { throw '路径不能为空。' }
    $expanded = [Environment]::ExpandEnvironmentVariables($Path)
    if ($expanded -notmatch '^[A-Za-z]:[\\/]') { throw "需要本地磁盘的绝对路径：$Path" }
    $full = [IO.Path]::GetFullPath($expanded)
    if ($full.Length -eq 3) { return $full }
    return $full.TrimEnd('\')
}

function Test-SamePath {
    param([string]$Left, [string]$Right)
    return [string]::Equals((Get-NormalPath $Left), (Get-NormalPath $Right), [StringComparison]::OrdinalIgnoreCase)
}

function Assert-SafePath {
    param([string]$Path)
    $current = Get-NormalPath $Path
    if ($current.Substring(2).Contains(':')) { throw "不支持备用数据流路径：$Path" }
    while (-not [string]::IsNullOrEmpty($current)) {
        $item = Get-Item -LiteralPath $current -Force -ErrorAction SilentlyContinue
        if ($null -ne $item -and (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0)) {
            throw "路径包含链接、目录联接或重解析点：$current"
        }
        $current = [IO.Path]::GetDirectoryName($current)
    }
}

function Assert-SafeTree {
    param([string]$Path)
    Assert-SafePath $Path
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($null -eq $item -or -not $item.PSIsContainer) { return }
    # Inspect only an explicitly allowlisted subtree; never follow a link.
    foreach ($child in @(Get-ChildItem -LiteralPath $Path -Force -ErrorAction Stop)) {
        if (($child.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "待清理目录内包含链接或重解析点：$($child.FullName)"
        }
        if ($child.PSIsContainer) { Assert-SafeTree $child.FullName }
    }
}

function Write-UninstallRecord {
    param([string]$Text)
    try {
        Assert-SafePath $uninstallRecordDirectory
        [IO.Directory]::CreateDirectory($uninstallRecordDirectory) | Out-Null
        Assert-SafePath $logPath
        Add-Content -LiteralPath $logPath -Value $Text -Encoding UTF8
        $script:logWritten = $true
    } catch {
        $script:logWritten = $false
    }
}

function Test-ProtectedPath {
    param([string]$Path)
    $full = Get-NormalPath $Path
    $root = [IO.Path]::GetPathRoot($full)
    $protected = @($root, $documents, $applicationData, $localAppData,
        [Environment]::GetFolderPath('UserProfile'), [Environment]::GetFolderPath('DesktopDirectory'),
        [Environment]::GetFolderPath('Windows'), [Environment]::GetFolderPath('ProgramFiles'),
        [Environment]::GetFolderPath('ProgramFilesX86'))
    foreach ($value in $protected) {
        if (-not [string]::IsNullOrWhiteSpace($value) -and (Test-SamePath $full $value)) { return $true }
    }
    return $false
}

function Get-InstallRegistration {
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey($registryUninstallPath, $false)
    if ($null -eq $key) { throw '没有找到本版安装登记。请从 Windows 设置中的应用列表重新运行卸载。' }
    try {
        $result = @{}
        foreach ($name in @('DisplayName', 'DisplayVersion', 'InstallLocation', 'InstallManifest', 'InstallManifestSha256')) {
            $result[$name] = [string]$key.GetValue($name, $null, [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
        }
        return $result
    } finally { $key.Close() }
}

function Get-RegisteredInstallDirectory {
    if (-not [string]::IsNullOrWhiteSpace($InstallDir)) { return Get-NormalPath $InstallDir }
    $registered = Get-InstallRegistration
    return Get-NormalPath $registered.InstallLocation
}

function Get-InstallManifest {
    param([string]$InstallDirectory)
    Assert-SafePath $InstallDirectory
    if (Test-ProtectedPath $InstallDirectory) { throw "安装位置是受保护目录：$InstallDirectory" }
    if (-not (Test-Path -LiteralPath $InstallDirectory -PathType Container)) { throw "安装目录不存在：$InstallDirectory" }
    $registration = Get-InstallRegistration
    if ($registration.DisplayName -ne $applicationName -or -not (Test-SamePath $registration.InstallLocation $InstallDirectory)) {
        throw '传入安装位置与零售通的本机安装登记不一致。'
    }
    $manifestPath = Join-Path $InstallDirectory 'install-manifest.json'
    if (-not (Test-SamePath $registration.InstallManifest $manifestPath)) { throw '登记的安装清单位于程序目录之外。' }
    Assert-SafePath $manifestPath
    if (-not (Test-Path -LiteralPath $manifestPath -PathType Leaf)) { throw '安装清单缺失；不会根据目录内容猜测删除。' }
    if ((Get-Item -LiteralPath $manifestPath).Length -gt 16777216) { throw '安装清单超过允许大小。' }
    $expectedHash = $registration.InstallManifestSha256
    if ($expectedHash -notmatch '^[a-fA-F0-9]{64}$' -or (Get-FileHash -LiteralPath $manifestPath -Algorithm SHA256).Hash -ne $expectedHash) {
        throw '安装清单校验失败，或本版安装登记缺少清单校验值。请保留程序目录与数据，联系支持。'
    }
    $data = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($data.schemaVersion -ne 1 -or $data.name -ne $applicationName -or
        [string]::IsNullOrWhiteSpace([string]$data.version) -or $data.version -ne $registration.DisplayVersion -or
        -not (Test-SamePath ([string]$data.installLocation) $InstallDirectory) -or @($data.files).Count -eq 0) {
        throw '安装清单的应用身份、版本或位置与登记不一致。'
    }
    # Validate the entire list before the first move, including late malicious entries.
    $seen = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    $root = (Get-NormalPath $InstallDirectory) + '\'
    foreach ($entry in @($data.files)) {
        $relative = [string]$entry.path
        if ([string]::IsNullOrWhiteSpace($relative) -or [IO.Path]::IsPathRooted($relative) -or
            $relative.Contains(':') -or $relative -match '(^|[\\/])\.{1,2}([\\/]|$)' -or
            $relative -match '(^|[\\/])[^\\/]*[ .]([\\/]|$)' -or
            $relative -match '(^|[\\/])(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|[\\/]|$)' -or
            $entry.sha256 -notmatch '^[a-fA-F0-9]{64}$' -or $null -eq $entry.bytes -or $entry.bytes -lt 0) {
            throw "安装清单包含无效的文件记录：$relative"
        }
        $full = Get-NormalPath (Join-Path $InstallDirectory ($relative -replace '/', '\'))
        if (-not $full.StartsWith($root, [StringComparison]::OrdinalIgnoreCase) -or
            (Test-SamePath $full $manifestPath) -or -not $seen.Add($full)) { throw "清单路径越界或重复：$relative" }
        Assert-SafePath $full
        if (Test-Path -LiteralPath $full -PathType Container) { throw "清单文件被替换为目录：$relative" }
    }
    return $data
}

function Assert-OwnedData {
    param([string]$InstallDirectory, [string]$Version)
    Assert-SafePath $applicationData
    if (-not (Test-Path -LiteralPath $applicationData)) { return }
    if (-not (Test-Path -LiteralPath $applicationData -PathType Container)) { throw "应用数据位置不是目录：$applicationData" }
    if (@(Get-ChildItem -LiteralPath $applicationData -Force).Count -eq 0) { return }
    $identityPath = Join-Path $applicationData 'desktop-install.json'
    Assert-SafePath $identityPath
    if (-not (Test-Path -LiteralPath $identityPath -PathType Leaf)) { throw "应用数据缺少本版身份关联，已停止彻底卸载：$applicationData" }
    if ((Get-Item -LiteralPath $identityPath).Length -gt 65536) { throw '应用数据身份文件超过允许大小。' }
    $identity = Get-Content -LiteralPath $identityPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($identity.name -ne $applicationName -or $identity.platform -ne 'windows' -or
        $identity.version -ne $Version -or -not (Test-SamePath ([string]$identity.installLocation) $InstallDirectory) -or
        -not (Test-SamePath ([string]$identity.dataLocation) $applicationData)) {
        throw "应用数据不属于当前版本与安装位置，已停止彻底卸载：$applicationData"
    }
    foreach ($relative in $completeTargets) { Assert-SafeTree (Join-Path $applicationData $relative) }
}

function Complete-DataCleanup {
    param([string]$InstallDirectory, [string]$Version)
    # Keep the original valid ownership marker whenever anything remains, including empty
    # directories. This permits only the same version at the same installation location
    # to reopen the retained Data. Never reconstruct an identity or adopt unknown Data.
    if ($script:failed.Count -gt 0) { return }
    Assert-OwnedData $InstallDirectory $Version
    if (-not (Test-Path -LiteralPath $applicationData -PathType Container)) { return }
    $identityPath = Join-Path $applicationData 'desktop-install.json'
    $remaining = @(Get-ChildItem -LiteralPath $applicationData -Force -ErrorAction Stop |
        Where-Object { $_.Name -ine 'desktop-install.json' })
    if ($remaining.Count -gt 0) {
        Add-Result 'Retained' '保留资料及原有归属标记 desktop-install.json，支持同版本在原安装位置重新安装；其他版本或位置不会接管。'
        return
    }
    Assert-SafePath $identityPath
    $failureCount = $script:failed.Count
    Move-ToRecoverableLocation -Path $identityPath -Label '无保留资料时的应用归属标记：desktop-install.json'
    if ($script:failed.Count -gt $failureCount) { return }
    Assert-SafePath $applicationData
    if (@(Get-ChildItem -LiteralPath $applicationData -Force -ErrorAction Stop).Count -eq 0) {
        [IO.Directory]::Delete($applicationData, $false)
        Add-Result 'Deleted' '已空的应用数据目录'
    } else {
        Add-Result 'Failed' '归属标记移除期间数据目录出现新内容，已保留新内容并停止清理。'
    }
}

function Move-ToRecoverableLocation {
    param([string]$Path, [string]$Label, [switch]$Directory)
    if (-not (Test-Path -LiteralPath $Path)) { return }
    try {
        if ($Directory) { Assert-SafeTree $Path } else { Assert-SafePath $Path }
        if ($Yes) { throw '静默卸载使用明确可恢复位置，避免回收站交互窗口。' }
        if ($Directory) {
            [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($Path,
                [Microsoft.VisualBasic.FileIO.UIOption]::OnlyErrorDialogs, [Microsoft.VisualBasic.FileIO.RecycleOption]::SendToRecycleBin)
        } else {
            [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($Path,
                [Microsoft.VisualBasic.FileIO.UIOption]::OnlyErrorDialogs, [Microsoft.VisualBasic.FileIO.RecycleOption]::SendToRecycleBin)
        }
        Add-Result 'Deleted' "$Label（已移入回收站）"
        Write-UninstallRecord "已删除：$Path（回收站）"
    } catch {
        try {
            # A durable, visible recovery location, never a temporary cache.
            if ($Directory) { Assert-SafeTree $Path } else { Assert-SafePath $Path }
            $holding = Join-Path $uninstallRecordDirectory ("可恢复文件\$timestamp\" + [Guid]::NewGuid().ToString('N'))
            Assert-SafePath $holding
            [IO.Directory]::CreateDirectory($holding) | Out-Null
            $destination = Join-Path $holding (Split-Path -Leaf $Path)
            Move-Item -LiteralPath $Path -Destination $destination -ErrorAction Stop
            Add-Result 'Deleted' "$Label（可恢复位置：$destination）"
            Write-UninstallRecord "已删除：$Path（可恢复位置：$destination）"
        } catch {
            Add-Result 'Failed' "${Label}：$($_.Exception.Message)"
        }
    }
}

function Remove-ManifestFiles {
    param([string]$InstallDirectory, $Manifest)
    $parents = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
    foreach ($entry in @($Manifest.files)) {
        $full = Join-Path $InstallDirectory ($entry.path -replace '/', '\')
        try {
            Assert-SafePath $full
            if (-not (Test-Path -LiteralPath $full)) { continue }
            $item = Get-Item -LiteralPath $full -Force
            if ($item.PSIsContainer) { throw '文件已变成目录。' }
            if ($item.Length -gt 314572800 -or $item.Length -ne $entry.bytes -or
                (Get-FileHash -LiteralPath $full -Algorithm SHA256).Hash -ne $entry.sha256) {
                Add-Result 'Retained' "已修改的程序文件：$($entry.path)"
                continue
            }
            Move-ToRecoverableLocation -Path $full -Label "程序文件：$($entry.path)"
            $parent = [IO.Path]::GetDirectoryName($full)
            while (-not (Test-SamePath $parent $InstallDirectory)) {
                [void]$parents.Add($parent)
                $parent = [IO.Path]::GetDirectoryName($parent)
            }
        } catch { Add-Result 'Failed' "程序文件 $($entry.path)：$($_.Exception.Message)" }
    }
    # The entry point removes identity/manifest/registration only after every selected move succeeds.
    if ($script:failed.Count -gt 0) { return }
    foreach ($parent in @($parents | Sort-Object Length -Descending)) {
        try {
            Assert-SafePath $parent
            if ((Test-Path -LiteralPath $parent -PathType Container) -and
                @(Get-ChildItem -LiteralPath $parent -Force -ErrorAction Stop).Count -eq 0) {
                [IO.Directory]::Delete($parent, $false)
            }
        } catch { Add-Result 'Retained' "未移除目录：$parent" }
    }
    try {
        Assert-SafePath $InstallDirectory
        if (@(Get-ChildItem -LiteralPath $InstallDirectory -Force).Count -eq 0) {
            [IO.Directory]::Delete($InstallDirectory, $false)
        } else { Add-Result 'Retained' "程序目录中的未知或已修改文件：$InstallDirectory" }
    } catch { Add-Result 'Retained' "程序目录：$InstallDirectory" }
}

function Stop-ApplicationForUninstall {
    param([string]$InstallDirectory)
    $expected = Join-Path $InstallDirectory '零售通.exe'
    $blocked = $false
    foreach ($process in @(Get-Process -Name $applicationName -ErrorAction SilentlyContinue)) {
        try {
            if ($process.HasExited) { continue }
            if ([string]::IsNullOrWhiteSpace($process.Path)) { throw '无法读取进程路径。' }
            if (-not (Test-SamePath $process.Path $expected)) { continue }
            if ($Yes) {
                Add-Result 'Failed' '零售通仍在运行。请保存工作并退出应用，再重新卸载。'
                $blocked = $true
                continue
            }
            # Only after the user has pressed the final uninstall action. Request
            # ordinary close on this exact process; never force-kill or close a
            # same-name application installed elsewhere.
            $started = $process.StartTime.ToUniversalTime().Ticks
            $process.Refresh()
            if ($process.HasExited) { continue }
            if ($process.StartTime.ToUniversalTime().Ticks -ne $started -or
                -not (Test-SamePath $process.Path $expected)) { throw '进程身份已变化。' }
            $wait = [Diagnostics.Stopwatch]::StartNew()
            [void]$process.CloseMainWindow()
            while (-not $process.HasExited -and $wait.ElapsedMilliseconds -lt 8000) {
                $remaining = [Math]::Max(1, [Math]::Min(100, 8000 - [int]$wait.ElapsedMilliseconds))
                [void]$process.WaitForExit($remaining)
                if ($null -ne $script:progressForm) { [Windows.Forms.Application]::DoEvents() }
            }
            if (-not $process.HasExited) {
                Add-Result 'Failed' '零售通尚未退出。请先保存工作并关闭应用，再重新卸载；没有强制结束进程。'
                $blocked = $true
            }
        } catch {
            if ($process.HasExited) { continue }
            Add-Result 'Failed' "无法验证同名进程 $($process.Id) 的所属位置，已停止卸载。请先关闭应用后重试。"
            $blocked = $true
        }
    }
    return -not $blocked
}
function Remove-OwnedShortcut {
    param([string]$Path, [string]$InstallDirectory, [string]$Label)
    if (-not (Test-Path -LiteralPath $Path)) { return }
    try {
        Assert-SafePath $Path
        $shell = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut($Path)
        if (Test-SamePath $shortcut.TargetPath (Join-Path $InstallDirectory '零售通.exe')) {
            Move-ToRecoverableLocation -Path $Path -Label $Label
        } else { Add-Result 'Retained' "目标已改变的快捷方式：$Path" }
    } catch { Add-Result 'Failed' "${Label}：$($_.Exception.Message)" }
}

function New-UninstallLabel {
    param([string]$Text, [int]$Size = 10, [bool]$Strong = $false, [Drawing.Color]$Color = [Drawing.Color]::FromArgb(37, 61, 65))
    $label = New-Object Windows.Forms.Label
    $label.Text = $Text; $label.AutoSize = $true; $label.UseMnemonic = $false
    $label.MaximumSize = New-Object Drawing.Size(644, 0)
    $label.Margin = New-Object Windows.Forms.Padding(0, 0, 0, 12)
    $style = if ($Strong) { [Drawing.FontStyle]::Bold } else { [Drawing.FontStyle]::Regular }
    $label.Font = New-Object Drawing.Font('Microsoft YaHei UI', $Size, $style)
    $label.ForeColor = $Color
    return $label
}

function New-UninstallForm {
    param([string]$Title, [string]$Heading, [string]$Subtitle, [string]$Step = '')
    $form = New-Object Windows.Forms.Form
    $form.Text = $Title
    if ($null -ne $script:uninstallIcon) { $form.Icon = $script:uninstallIcon }
    $form.StartPosition = 'CenterScreen'; $form.SuspendLayout()
    $form.AutoScaleMode = 'None'; $form.ClientSize = New-Object Drawing.Size(720, 460)
    $form.MinimumSize = New-Object Drawing.Size(560, 430)
    $form.Font = New-Object Drawing.Font('Microsoft YaHei UI', 10)
    $form.BackColor = [Drawing.Color]::FromArgb(241, 246, 245)
    $form.ForeColor = [Drawing.Color]::FromArgb(37, 61, 65); $form.MaximizeBox = $false
    $header = New-Object Windows.Forms.FlowLayoutPanel
    $header.Dock = 'Top'; $header.Height = 172
    $header.FlowDirection = 'TopDown'; $header.WrapContents = $false
    $header.Padding = New-Object Windows.Forms.Padding(26, 18, 26, 14)
    $header.BackColor = [Drawing.Color]::FromArgb(9, 76, 72)
    $brand = New-Object Windows.Forms.FlowLayoutPanel
    $brand.AutoSize = $true; $brand.WrapContents = $false
    $brand.Margin = New-Object Windows.Forms.Padding(0, 0, 0, 12)
    if ($null -ne $script:uninstallIcon) {
        $mark = New-Object Windows.Forms.PictureBox
        $mark.Image = $script:uninstallIcon.ToBitmap(); $mark.SizeMode = 'Zoom'
        $mark.Size = New-Object Drawing.Size(42, 42)
        $mark.Margin = New-Object Windows.Forms.Padding(0, 0, 12, 0)
        $mark.AccessibleName = '零售通标识'; $brand.Controls.Add($mark)
    }
    $wordmark = New-Object Windows.Forms.FlowLayoutPanel
    $wordmark.AutoSize = $true; $wordmark.FlowDirection = 'TopDown'; $wordmark.WrapContents = $false
    $wordmark.Margin = New-Object Windows.Forms.Padding(0)
    $name = New-UninstallLabel '零售通' 16 $true ([Drawing.Color]::White)
    $name.Margin = New-Object Windows.Forms.Padding(0, 0, 0, 1)
    $wordmark.Controls.Add($name)
    $intro = New-UninstallLabel '本地经营工作空间  ·  看板 / 库存 / 利润' 9 $false ([Drawing.Color]::FromArgb(191, 230, 221))
    $intro.Margin = New-Object Windows.Forms.Padding(0)
    $wordmark.Controls.Add($intro); $brand.Controls.Add($wordmark); $header.Controls.Add($brand)
    $headingLabel = New-UninstallLabel $Heading 18 $true ([Drawing.Color]::White)
    $headingLabel.Margin = New-Object Windows.Forms.Padding(0, 0, 0, 6); $header.Controls.Add($headingLabel)
    $subtitleLabel = New-UninstallLabel $Subtitle 9 $false ([Drawing.Color]::FromArgb(221, 243, 237))
    $subtitleLabel.Margin = New-Object Windows.Forms.Padding(0); $header.Controls.Add($subtitleLabel)
    $body = New-Object Windows.Forms.FlowLayoutPanel
    $body.Dock = 'Fill'; $body.AutoScroll = $true
    $body.FlowDirection = 'TopDown'; $body.WrapContents = $false
    $body.Padding = New-Object Windows.Forms.Padding(26, 20, 26, 12)
    $footer = New-Object Windows.Forms.FlowLayoutPanel
    $footer.Dock = 'Bottom'; $footer.Height = 72
    $footer.FlowDirection = 'RightToLeft'; $footer.WrapContents = $false
    $footer.Padding = New-Object Windows.Forms.Padding(22, 15, 22, 12)
    $footer.BackColor = [Drawing.Color]::FromArgb(229, 241, 237)
    $form.Tag = @{ Header = $header; Body = $body; Footer = $footer; Selection = $null; Subtitle = $subtitleLabel }
    $resizeBody = {
        $available = [Math]::Max(260, $body.ClientSize.Width - $body.Padding.Horizontal - 22)
        foreach ($child in $body.Controls) {
            if ($child -is [Windows.Forms.ProgressBar]) {
                # A top-down FlowLayoutPanel can otherwise collapse a bar whose
                # cross-axis maximum is configured without an explicit height.
                $barHeight = [Math]::Max(12, $child.MinimumSize.Height)
                $child.MaximumSize = New-Object Drawing.Size($available, $barHeight)
                $child.Size = New-Object Drawing.Size($available, $barHeight)
            } else {
                $child.MaximumSize = New-Object Drawing.Size($available, 0)
                if ($child -is [Windows.Forms.TextBox]) { $child.Width = $available }
            }
        }
        foreach ($child in $header.Controls) { $child.MaximumSize = New-Object Drawing.Size([Math]::Max(260, $header.ClientSize.Width - $header.Padding.Horizontal), 0) }
    }.GetNewClosure()
    $body.add_SizeChanged($resizeBody); $body.add_ControlAdded($resizeBody); $form.add_Shown($resizeBody)
    return $form
}

function Initialize-UninstallLayout {
    param($Form)
    # PowerShell 5's DeviceDpi may stay at 96: preserve the tested one-time GDI scale.
    $graphics = $Form.CreateGraphics()
    try { $factor = $graphics.DpiX / 96.0 } finally { $graphics.Dispose() }
    if ($factor -ne 1) { $Form.Scale((New-Object Drawing.SizeF($factor, $factor))) }
    $Form.ResumeLayout($true)
    $area = [Windows.Forms.Screen]::FromControl($Form).WorkingArea
    $width = [Math]::Min($Form.Width, $area.Width - 32); $height = [Math]::Min($Form.Height, $area.Height - 32)
    $Form.MinimumSize = New-Object Drawing.Size([Math]::Min($Form.MinimumSize.Width, $width), [Math]::Min($Form.MinimumSize.Height, $height))
    $Form.Size = New-Object Drawing.Size($width, $height)
    $Form.Add_Shown({
        foreach ($control in $this.Tag.Body.Controls) {
            if ($control -is [Windows.Forms.TextBox]) { $control.SelectionStart = 0; $control.SelectionLength = 0 }
        }
        if ($this.Tag.Footer.Controls.Count -gt 0) { $this.ActiveControl = $this.Tag.Footer.Controls[0] }
    })
}

function New-ActionButton {
    param([string]$Text, [bool]$Primary = $false)
    $button = New-Object Windows.Forms.Button
    $button.Text = $Text; $button.AutoSize = $true; $button.UseMnemonic = $false
    $button.MinimumSize = New-Object Drawing.Size(108, 40)
    $button.Padding = New-Object Windows.Forms.Padding(14, 4, 14, 4)
    $button.Margin = New-Object Windows.Forms.Padding(8, 0, 0, 0)
    $button.FlatStyle = 'Flat'; $button.FlatAppearance.BorderSize = 1
    $button.BackColor = if ($Primary) { [Drawing.Color]::FromArgb(10, 112, 101) } else { [Drawing.Color]::White }
    $button.ForeColor = if ($Primary) { [Drawing.Color]::White } else { [Drawing.Color]::FromArgb(37, 61, 65) }
    $button.FlatAppearance.BorderColor = if ($Primary) { [Drawing.Color]::FromArgb(10, 112, 101) } else { [Drawing.Color]::FromArgb(191, 212, 205) }
    return $button
}

function New-DetailBox {
    param([string]$Text, [int]$Height = 110)
    $box = New-Object Windows.Forms.TextBox
    $box.Text = $Text; $box.Multiline = $true; $box.ReadOnly = $true
    $box.ScrollBars = 'Vertical'; $box.BorderStyle = 'FixedSingle'
    $box.BackColor = [Drawing.Color]::FromArgb(248, 251, 250)
    $box.ForeColor = [Drawing.Color]::FromArgb(66, 82, 89)
    $box.Size = New-Object Drawing.Size(644, $Height)
    $box.Margin = New-Object Windows.Forms.Padding(0, 0, 0, 14)
    return $box
}

function Get-UninstallScopeText {
    param([string]$ResolvedInstall, [bool]$Complete)
    $text = "应用位置：$ResolvedInstall`r`n`r`n移除：本版应用、仍指向它的快捷方式与卸载登记。"
    if ($Complete) {
        $text += "`r`n`r`n同时清理本机应用数据：`r`n" + (($completeTargets | Where-Object { $_ -ne 'desktop-install.json' } | ForEach-Object { Join-Path $applicationData $_ }) -join "`r`n")
        $text += "`r`n`r`n归属标记与空目录：仍有保留内容时，原desktop-install.json保持原字节；仅清理成功且其余内容为空时，才回收该标记并移除空的数据根目录。"
    } else { $text += "`r`n`r`n全部本机应用数据继续保留。" }
    $text += "`r`n`r`n始终保留：原始文件、生成文件、备份、恢复记录及未知内容。移除项进入回收站；回收不可用时保存在明确可恢复位置。"
    return $text
}

function Show-ScopeForm {
    param([string]$ResolvedInstall)
    $form = New-UninstallForm '零售通 · 卸载' '卸载零售通' '移除应用，保留你的本机资料。'
    $body = $form.Tag.Body; $footer = $form.Tag.Footer; $header = $form.Tag.Header
    $body.Controls.Add((New-UninstallLabel '你的资料会继续保留' 12 $true))
    $body.Controls.Add((New-UninstallLabel '默认保留历史、设置和全部业务资料。确认卸载后，零售通会正常退出。' 10))
    $complete = New-Object Windows.Forms.CheckBox
    $complete.Text = '同时清理本机应用数据'; $complete.AutoSize = $true; $complete.UseMnemonic = $false
    $complete.AccessibleName = '同时清理本机应用数据'; $complete.Checked = $false
    $complete.Margin = New-Object Windows.Forms.Padding(0, 2, 0, 8); $body.Controls.Add($complete)
    $clearInfo = New-UninstallLabel ("将清理：历史与日常记录、设置、日志和缓存。`r`n应用数据位置：$applicationData") 9 $false ([Drawing.Color]::FromArgb(150, 63, 43))
    $clearInfo.Visible = $false; $body.Controls.Add($clearInfo)
    $body.Controls.Add((New-UninstallLabel '原始表格、生成文件和备份始终保留。' 9 $true ([Drawing.Color]::FromArgb(10, 112, 101))))
    $detailsLink = New-Object Windows.Forms.LinkLabel
    $detailsLink.Text = '查看卸载范围'; $detailsLink.AutoSize = $true
    $detailsLink.LinkColor = [Drawing.Color]::FromArgb(10, 112, 101)
    $detailsLink.Margin = New-Object Windows.Forms.Padding(0, 0, 0, 10)
    $normalScopeText = Get-UninstallScopeText $ResolvedInstall $false
    $completeScopeText = Get-UninstallScopeText $ResolvedInstall $true
    $details = New-DetailBox $normalScopeText 210
    $details.Visible = $false; $body.Controls.Add($detailsLink); $body.Controls.Add($details)
    $detailsLink.Add_LinkClicked({ $details.Visible = -not $details.Visible; $detailsLink.Text = if ($details.Visible) { '收起卸载范围' } else { '查看卸载范围' } }.GetNewClosure())
    $remove = New-ActionButton '卸载' $true
    $cancel = New-ActionButton '取消'; $cancel.DialogResult = [Windows.Forms.DialogResult]::Cancel
    $complete.Add_CheckedChanged({
        $clearInfo.Visible = $complete.Checked
        $details.Text = if ($complete.Checked) { $completeScopeText } else { $normalScopeText }
        if ($complete.Checked) { $details.Visible = $true; $detailsLink.Text = '收起卸载范围' }
        $remove.Text = if ($complete.Checked) { '清理并卸载' } else { '卸载' }
        $remove.BackColor = if ($complete.Checked) { [Drawing.Color]::FromArgb(158, 64, 48) } else { [Drawing.Color]::FromArgb(10, 112, 101) }
        $remove.FlatAppearance.BorderColor = $remove.BackColor
    }.GetNewClosure())
    $remove.Add_Click({
        if ($complete.Checked) {
            $answer = [Windows.Forms.MessageBox]::Show($form, "将清理零售通的本机历史、日常记录、设置、日志和缓存。`r`n`r`n原始表格、生成文件和备份仍保留。`r`n`r`n确认继续？", '清理本机数据并卸载', [Windows.Forms.MessageBoxButtons]::YesNo, [Windows.Forms.MessageBoxIcon]::Warning, [Windows.Forms.MessageBoxDefaultButton]::Button2)
            if ($answer -ne [Windows.Forms.DialogResult]::Yes) { return }
        }
        $form.Tag.Selection = if ($complete.Checked) { 'Complete' } else { 'Normal' }
        $form.DialogResult = [Windows.Forms.DialogResult]::OK; $form.Close()
    }.GetNewClosure())
    $footer.Controls.Add($remove); $footer.Controls.Add($cancel)
    $form.AcceptButton = $remove; $form.CancelButton = $cancel
    $form.Controls.Add($body); $form.Controls.Add($footer); $form.Controls.Add($header)
    Initialize-UninstallLayout $form
    $answer = $form.ShowDialog(); $selection = $form.Tag.Selection; $form.Dispose()
    if ($answer -ne [Windows.Forms.DialogResult]::OK) { return $null }
    return $selection
}

function Show-ConfirmForm {
    param([string]$ResolvedInstall, [string]$SelectedMode)
    # Explicit command-line modes still require confirmation unless -Yes is used.
    $text = Get-UninstallScopeText $ResolvedInstall ($SelectedMode -eq 'Complete')
    $answer = [Windows.Forms.MessageBox]::Show($text, '确认卸载零售通', [Windows.Forms.MessageBoxButtons]::YesNo, [Windows.Forms.MessageBoxIcon]::Question, [Windows.Forms.MessageBoxDefaultButton]::Button2)
    if ($answer -eq [Windows.Forms.DialogResult]::Yes) { return [Windows.Forms.DialogResult]::OK }
    return [Windows.Forms.DialogResult]::Cancel
}

function Show-ProgressForm {
    param([string]$Status = '正在处理应用文件，请稍候。')
    $form = New-UninstallForm '零售通 · 卸载' '正在卸载' $Status
    $body = $form.Tag.Body; $footer = $form.Tag.Footer; $header = $form.Tag.Header
    $bar = New-Object Windows.Forms.ProgressBar
    $bar.Style = 'Marquee'; $bar.MinimumSize = New-Object Drawing.Size(1, 12); $bar.Size = New-Object Drawing.Size(644, 12)
    $body.Controls.Add($bar); $body.Controls.Add((New-UninstallLabel '原始文件、生成文件和备份会保留。' 10))
    $form.ControlBox = $false; $form.Tag.Busy = $true
    $form.Add_FormClosing({ param($sender, $eventArgs) if ($sender.Tag.Busy) { $eventArgs.Cancel = $true } })
    $form.Controls.Add($body); $form.Controls.Add($footer); $form.Controls.Add($header)
    $script:progressForm = $form
    Initialize-UninstallLayout $form
    $form.Show(); [Windows.Forms.Application]::DoEvents()
}

function Show-ResultForm {
    param([string]$ResolvedInstall, [string]$SelectedMode)
    $ok = $script:failed.Count -eq 0
    $heading = if ($ok) { '卸载完成' } else { '有内容需要处理' }
    $subtitle = if ($ok) { '原始文件、生成文件和备份仍在。' } else { '已保留重试所需的信息，请查看原因后重试。' }
    $form = New-UninstallForm '零售通 · 卸载结果' $heading $subtitle
    $body = $form.Tag.Body; $footer = $form.Tag.Footer; $header = $form.Tag.Header
    if ($ok) {
        $body.Controls.Add((New-UninstallLabel '已完成所选卸载操作' 14 $true ([Drawing.Color]::FromArgb(10, 112, 101))))
        $text = if ($SelectedMode -eq 'Normal') { '你的历史、设置和业务资料已保留。受保护或已修改的内容可在卸载记录中查看。' } else { '已完成所选数据清理，受保护的资料和备份继续保留。' }
        $body.Controls.Add((New-UninstallLabel $text 10))
    } else {
        $body.Controls.Add((New-UninstallLabel $script:failed[0] 11 $true ([Drawing.Color]::FromArgb(150, 63, 43))))
    }
    $summary = "已移除 $($script:deleted.Count) 项 · 已保留 $($script:retained.Count) 项 · 失败 $($script:failed.Count) 项`r`n`r`n"
    $summary += "失败项`r`n" + ($script:failed -join "`r`n") + "`r`n`r`n已保留`r`n" + ($script:retained -join "`r`n") + "`r`n`r`n已移除`r`n" + ($script:deleted -join "`r`n")
    $logText = if ($script:logWritten) { "卸载记录：$logPath" } else { '卸载记录未能写入磁盘，请复制结果以备排查。' }
    $detailsLink = New-Object Windows.Forms.LinkLabel
    $detailsLink.Text = '查看卸载记录'; $detailsLink.AutoSize = $true; $detailsLink.LinkColor = [Drawing.Color]::FromArgb(10, 112, 101)
    $details = New-DetailBox ($summary + "`r`n`r`n" + $logText) 230; $details.Visible = $false
    $detailsLink.Add_LinkClicked({ $details.Visible = -not $details.Visible; $detailsLink.Text = if ($details.Visible) { '收起卸载记录' } else { '查看卸载记录' } }.GetNewClosure())
    $body.Controls.Add($detailsLink); $body.Controls.Add($details)
    $close = New-ActionButton '完成' $true; $close.DialogResult = [Windows.Forms.DialogResult]::OK
    $footer.Controls.Add($close); $form.AcceptButton = $close; $form.CancelButton = $close
    $form.Controls.Add($body); $form.Controls.Add($footer); $form.Controls.Add($header)
    Initialize-UninstallLayout $form
    [void]$form.ShowDialog(); $form.Dispose()
}

# Entry point. Tests load function ASTs only and never execute this section.
$resolvedInstall = ''
try {
    $resolvedInstall = Get-RegisteredInstallDirectory
    $installManifest = Get-InstallManifest -InstallDirectory $resolvedInstall
    try { $script:uninstallIcon = [Drawing.Icon]::ExtractAssociatedIcon((Join-Path $resolvedInstall '零售通.exe')) } catch {}
    if ($Mode -eq 'Prompt' -and -not $Yes) {
        $selection = Show-ScopeForm $resolvedInstall
        if ($null -eq $selection) { exit 0 }
        $script:selectedMode = $selection
    } elseif ($Mode -eq 'Prompt') { $script:selectedMode = 'Normal' }
    elseif (-not $Yes) {
        if ((Show-ConfirmForm $resolvedInstall $script:selectedMode) -ne [Windows.Forms.DialogResult]::OK) { exit 0 }
    }
    if ($script:selectedMode -eq 'Complete') { Assert-OwnedData $resolvedInstall $installManifest.version }
    # Re-check after the user has had a chance to change files while reviewing.
    $installManifest = Get-InstallManifest -InstallDirectory $resolvedInstall
    if (-not $Yes) { Show-ProgressForm '正在关闭零售通，请稍候。' }
    if (-not (Stop-ApplicationForUninstall $resolvedInstall)) { throw $script:failed[0] }
    if ($null -ne $script:progressForm) { $script:progressForm.Tag.Subtitle.Text = '正在处理应用文件，请稍候。'; [Windows.Forms.Application]::DoEvents() }
    Write-UninstallRecord "开始卸载：$resolvedInstall，方式：$($script:selectedMode)，时间：$timestamp"
    if ($script:selectedMode -eq 'Complete' -and (Test-Path -LiteralPath $applicationData -PathType Container)) {
        foreach ($relative in $completeTargets) {
            if ($relative -eq 'desktop-install.json') { continue }
            $target = Join-Path $applicationData $relative
            if (Test-Path -LiteralPath $target) {
                Move-ToRecoverableLocation -Path $target -Label "应用数据：$relative" -Directory:(Test-Path -LiteralPath $target -PathType Container)
                if ($null -ne $script:progressForm) { [Windows.Forms.Application]::DoEvents() }
            }
        }
        Add-Result 'Retained' '原始资料、导入文件、生成文件、Documents 用户文件、写回原件备份与恢复记录、未列入白名单的内容'
    } else { Add-Result 'Retained' '全部应用数据（历史、设置、日志与业务资料）' }
    Remove-OwnedShortcut $startMenuShortcut $resolvedInstall '开始菜单快捷方式'
    Remove-OwnedShortcut $desktopShortcut $resolvedInstall '桌面快捷方式'
    Remove-ManifestFiles -InstallDirectory $resolvedInstall -Manifest $installManifest
    if ($script:failed.Count -eq 0) {
        if ($script:selectedMode -eq 'Complete') {
            Complete-DataCleanup -InstallDirectory $resolvedInstall -Version $installManifest.version
        }
        if ($script:failed.Count -eq 0) {
            $currentRegistration = Get-InstallRegistration
            if (-not (Test-SamePath $currentRegistration.InstallLocation $resolvedInstall) -or
                $currentRegistration.DisplayVersion -ne $installManifest.version) { throw '卸载登记在运行中已更改，已保留登记。' }
            Move-ToRecoverableLocation -Path (Join-Path $resolvedInstall 'install-manifest.json') -Label '安装清单'
            if ($script:failed.Count -gt 0) { throw '安装清单未能移入可恢复位置，卸载登记已保留。' }
            Remove-Item -LiteralPath $uninstallKey -Recurse -Force
            Add-Result 'Deleted' 'HKCU 卸载登记'
            if ((Test-Path -LiteralPath $resolvedInstall -PathType Container) -and
                @(Get-ChildItem -LiteralPath $resolvedInstall -Force).Count -eq 0) {
                Assert-SafePath $resolvedInstall
                [IO.Directory]::Delete($resolvedInstall, $false)
            }
        }
    }
} catch {
    if (-not $script:failed.Contains($_.Exception.Message)) { Add-Result 'Failed' $_.Exception.Message }
    if ($Yes) { [Console]::Error.WriteLine($_.Exception.Message) }
} finally {
    if ($null -ne $script:progressForm) { $script:progressForm.Tag.Busy = $false; $script:progressForm.Close(); $script:progressForm.Dispose() }
}
foreach ($item in $script:retained) { Write-UninstallRecord "已保留：$item" }
foreach ($item in $script:failed) { Write-UninstallRecord "失败项：$item" }
Write-UninstallRecord "结束：已删除 $($script:deleted.Count) 项，已保留 $($script:retained.Count) 项，失败 $($script:failed.Count) 项"
if (-not $Yes) { Show-ResultForm $resolvedInstall $script:selectedMode }
if ($script:failed.Count -gt 0) { exit 1 }
exit 0
