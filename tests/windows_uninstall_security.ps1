param([Parameter(Mandatory=$true)][string]$Source)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding
$tokens = $null; $parseErrors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile($Source, [ref]$tokens, [ref]$parseErrors)
if ($parseErrors.Count -gt 0) { throw ($parseErrors | Out-String) }
foreach ($node in $ast.EndBlock.Statements) {
    if ($node -is [Management.Automation.Language.FunctionDefinitionAst]) {
        . ([scriptblock]::Create($node.Extent.Text))
    }
}
$fixture = Join-Path $env:TEMP ('RetailLink-Uninstall-Security-' + [Guid]::NewGuid().ToString('N'))
$install = Join-Path $fixture '程序 空格\零售通'
$applicationName = '零售通'
$documents = Join-Path $fixture 'Documents'
$localAppData = Join-Path $fixture 'Local'
$applicationData = Join-Path $localAppData '零售通'
$completeTargets = @('history', 'history_deleted', 'daily.sqlite3', 'daily.sqlite3-wal', 'daily.sqlite3-shm',
    'preferences.json', 'import_templates.json', 'import_sessions', 'dataset_templates.json',
    'format_baselines.json', 'desktop_onboarding.json', 'desktop-install.json', 'logs',
    'operations\state.json', 'writeback\settings.json', 'writeback\templates.json', 'WebView2')
$script:passed = New-Object 'Collections.Generic.List[string]'
function Check([bool]$Condition, [string]$Name) {
    if (-not $Condition) { throw "FAIL $Name" }
    $script:passed.Add($Name)
}
function Reject([scriptblock]$Action, [string]$Name) {
    $rejected = $false
    try { & $Action | Out-Null } catch { $rejected = $true }
    Check $rejected $Name
}
function Get-InstallRegistration { return $script:registration }
function Write-UninstallRecord { param([string]$Text) }
function Set-Manifest($Data) {
    $Data | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $script:manifestPath -Encoding UTF8
    $script:registration.InstallManifestSha256 = (Get-FileHash -LiteralPath $script:manifestPath -Algorithm SHA256).Hash
}
function Reset-Results {
    $script:deleted = New-Object 'Collections.Generic.List[string]'
    $script:retained = New-Object 'Collections.Generic.List[string]'
    $script:failed = New-Object 'Collections.Generic.List[string]'
}
try {
    [IO.Directory]::CreateDirectory($install) | Out-Null
    [IO.Directory]::CreateDirectory($documents) | Out-Null
    [IO.Directory]::CreateDirectory($applicationData) | Out-Null
    $file = Join-Path $install 'program.bin'
    [IO.File]::WriteAllText($file, 'original program')
    $script:manifestPath = Join-Path $install 'install-manifest.json'
    $script:registration = @{ DisplayName = $applicationName; DisplayVersion = '0.2.26';
        InstallLocation = $install; InstallManifest = $script:manifestPath; InstallManifestSha256 = '' }
    $manifest = @{ schemaVersion = 1; name = $applicationName; version = '0.2.26'; installLocation = $install;
        files = @(@{ path = 'program.bin'; bytes = (Get-Item -LiteralPath $file).Length;
            sha256 = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash }) }
    Set-Manifest $manifest
    $valid = Get-InstallManifest $install
    Check ($valid.files.Count -eq 1) 'valid_manifest_chinese_space_path'
    Check (Test-ProtectedPath ([Environment]::GetFolderPath('UserProfile'))) 'reject_user_profile_root'
    Check (Test-ProtectedPath $documents) 'reject_documents_root'
    Check (Test-ProtectedPath $applicationData) 'reject_data_root'
    $original = [IO.File]::ReadAllText($script:manifestPath)
    Add-Content -LiteralPath $script:manifestPath -Value ' '
    Reject { Get-InstallManifest $install } 'reject_tampered_manifest_before_moves'
    [IO.File]::WriteAllText($script:manifestPath, $original)
    $script:registration.InstallLocation = $documents
    Reject { Get-InstallManifest $install } 'reject_explicit_directory_registration_mismatch'
    $script:registration.InstallLocation = $install
    $script:registration.InstallManifest = Join-Path $documents 'manifest.json'
    Reject { Get-InstallManifest $install } 'reject_manifest_outside_install'
    $script:registration.InstallManifest = $script:manifestPath
    foreach ($bad in @('../victim.bin', 'C:\victim.bin', 'program.bin:stream', 'alias.\victim', 'NUL.txt')) {
        $manifest.files += @{ path = $bad; bytes = 1; sha256 = ('a' * 64) }
        Set-Manifest $manifest
        Reject { Get-InstallManifest $install } "reject_late_unsafe_entry_$bad"
        Check ((Get-Content -LiteralPath $file -Raw) -eq 'original program') "no_partial_delete_$bad"
        $manifest.files = @($manifest.files[0])
    }
    $manifest.files += $manifest.files[0]
    Set-Manifest $manifest
    Reject { Get-InstallManifest $install } 'reject_duplicate_paths'
    $manifest.files = @($manifest.files[0]); Set-Manifest $manifest
    [IO.Directory]::CreateDirectory((Join-Path $fixture 'outside')) | Out-Null
    $link = Join-Path $install 'linked'
    & cmd.exe /c mklink /J $link (Join-Path $fixture 'outside') | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Cannot create junction fixture' }
    Reject { Assert-SafePath (Join-Path $link 'victim.bin') } 'reject_ancestor_junction'
    Reject { Assert-SafeTree $install } 'reject_nested_junction'
    [IO.Directory]::Delete($link)
    [IO.File]::WriteAllText((Join-Path $applicationData 'unknown.bin'), 'unknown business file')
    Reject { Assert-OwnedData $install '0.2.26' } 'reject_unknown_nonempty_data'
    $identity = @{ name = $applicationName; platform = 'windows'; version = '0.2.26'; installLocation = $install; dataLocation = $applicationData }
    $identity | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $applicationData 'desktop-install.json') -Encoding UTF8
    Assert-OwnedData $install '0.2.26'
    Check $true 'accept_matching_data_identity'
    $identity.dataLocation = $documents
    $identity | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $applicationData 'desktop-install.json') -Encoding UTF8
    Reject { Assert-OwnedData $install '0.2.26' } 'reject_copied_data_identity'
    $identity.dataLocation = $applicationData
    $identity.version = '0.2.24'
    $identity | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $applicationData 'desktop-install.json') -Encoding UTF8
    Reject { Assert-OwnedData $install '0.2.26' } 'reject_different_data_version'
    $identity.version = '0.2.26'
    $identity | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $applicationData 'desktop-install.json') -Encoding UTF8
    $logs = Join-Path $applicationData 'logs'
    [IO.Directory]::CreateDirectory($logs) | Out-Null
    & cmd.exe /c mklink /J (Join-Path $logs 'escape') (Join-Path $fixture 'outside') | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Cannot create data junction fixture' }
    Reject { Assert-OwnedData $install '0.2.26' } 'reject_link_in_allowlisted_data_tree'
    [IO.Directory]::Delete((Join-Path $logs 'escape'))
    $realMove = ${function:Move-ToRecoverableLocation}
    Reset-Results
    $Yes = $true
    $uninstallRecordDirectory = Join-Path $documents '零售通\卸载记录'
    $timestamp = 'test'
    $lockedPath = Join-Path $install 'locked.bin'
    [IO.File]::WriteAllText($lockedPath, 'locked')
    $lock = [IO.File]::Open($lockedPath, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
    try { & $realMove -Path $lockedPath -Label 'locked fixture' } finally { $lock.Dispose() }
    Check (Test-Path -LiteralPath $lockedPath) 'locked_file_retained_after_recycle_and_recovery_fail'
    Check ($script:failed.Count -eq 1) 'locked_file_reports_failure'
    function Move-ToRecoverableLocation {
        param([string]$Path, [string]$Label, [switch]$Directory)
        if (-not (Test-Path -LiteralPath $Path)) { return }
        $full = Get-NormalPath $Path
        if (-not $full.StartsWith($fixture + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'Fixture escape' }
        $holding = Join-Path $fixture 'holding'
        [IO.Directory]::CreateDirectory($holding) | Out-Null
        Move-Item -LiteralPath $full -Destination (Join-Path $holding ([Guid]::NewGuid().ToString('N')))
        Add-Result 'Deleted' $Label
    }
    Reset-Results
    $shell = New-Object -ComObject WScript.Shell
    $shortcutPath = Join-Path $fixture 'test.lnk'
    $shortcut = $shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = Join-Path $fixture 'other-app.exe'; $shortcut.Save()
    Remove-OwnedShortcut $shortcutPath $install 'test shortcut'
    Check (Test-Path -LiteralPath $shortcutPath) 'preserve_shortcut_to_other_application'
    $shortcut = $shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = Join-Path $install '零售通.exe'; $shortcut.Save()
    Remove-OwnedShortcut $shortcutPath $install 'test shortcut'
    Check (-not (Test-Path -LiteralPath $shortcutPath)) 'remove_shortcut_only_for_matching_install'
    Reset-Results
    [IO.File]::WriteAllText($file, 'user modification')
    Remove-ManifestFiles $install $valid
    Check (Test-Path -LiteralPath $file) 'preserve_modified_program_file'
    Check ($script:retained.Count -gt 0) 'report_modified_program_file'
    Check (Test-Path -LiteralPath $script:manifestPath) 'defer_manifest_until_scope_succeeds'
    [IO.File]::WriteAllText($file, 'original program')
    [IO.File]::WriteAllText((Join-Path $install 'unknown.txt'), 'user-owned')
    Reset-Results
    Remove-ManifestFiles $install $valid
    Check (-not (Test-Path -LiteralPath $file)) 'remove_only_verified_program_file'
    Check ((Get-Content -LiteralPath (Join-Path $install 'unknown.txt') -Raw) -eq 'user-owned') 'preserve_unknown_install_file'
    Check ((Get-Content -LiteralPath (Join-Path $applicationData 'unknown.bin') -Raw) -eq 'unknown business file') 'preserve_unknown_business_file'
    Check ($script:failed.Count -eq 0) 'normal_removal_no_failures'
    $removed = @('history/sentinel', 'history_deleted/sentinel', 'daily.sqlite3', 'daily.sqlite3-wal',
        'daily.sqlite3-shm', 'preferences.json', 'import_templates.json', 'import_sessions/sentinel',
        'dataset_templates.json', 'format_baselines.json', 'desktop_onboarding.json', 'logs/sentinel',
        'operations/state.json', 'writeback/settings.json', 'writeback/templates.json', 'WebView2/sentinel')
    $expectedRetained = @('原始资料/sentinel', 'exports/sentinel', 'writeback/backups/sentinel',
        'writeback/operations/sentinel', 'operation.sqlite3', 'unknown.bin')
    foreach ($relative in ($removed + $expectedRetained)) {
        $target = Join-Path $applicationData $relative
        [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target)) | Out-Null
        [IO.File]::WriteAllText($target, $relative)
    }
    $cleanup = @($ast.FindAll({param($n)
        $n -is [Management.Automation.Language.IfStatementAst] -and
        $n.Extent.Text.StartsWith("if (`$script:selectedMode -eq 'Complete' -and (Test-Path ")
    }, $true))
    if ($cleanup.Count -ne 1) { throw 'Expected one actual complete-cleanup block' }
    $script:selectedMode = 'Complete'; $script:progressForm = $null
    . ([scriptblock]::Create($cleanup[0].Extent.Text))
    foreach ($relative in $removed) { Check (-not (Test-Path -LiteralPath (Join-Path $applicationData $relative))) "complete_removes_$relative" }
    foreach ($relative in $expectedRetained) { Check (([IO.File]::ReadAllText((Join-Path $applicationData $relative))) -eq $relative) "complete_preserves_$relative" }
    Check (Test-Path -LiteralPath (Join-Path $applicationData 'desktop-install.json')) 'defer_data_identity_until_all_scope_moves_succeed'
    Reset-Results
    $identityPath = Join-Path $applicationData 'desktop-install.json'
    $identityHash = (Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash
    Complete-DataCleanup $install '0.2.26'
    Check ((Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash -eq $identityHash) 'complete_with_retained_data_keeps_identity_original_bytes'
    Check ($script:retained.Count -eq 1) 'complete_reports_retained_identity_for_same_version_same_location'
    foreach ($relative in $expectedRetained) {
        Check (([IO.File]::ReadAllText((Join-Path $applicationData $relative))) -eq $relative) "finalize_preserves_$relative"
    }
    function Start-DataCase([string]$Name, [string]$IdentityVersion = '0.2.26', [string]$IdentityInstall = $install) {
        Reset-Results
        $script:applicationData = Join-Path $fixture ('data-finalize-' + $Name)
        [IO.Directory]::CreateDirectory($script:applicationData) | Out-Null
        $caseIdentity = @{ name = $applicationName; platform = 'windows'; version = $IdentityVersion;
            installLocation = $IdentityInstall; dataLocation = $script:applicationData; untouched = 'original marker' }
        $caseIdentity | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $script:applicationData 'desktop-install.json') -Encoding UTF8
    }
    Start-DataCase 'empty-child'
    $identityPath = Join-Path $applicationData 'desktop-install.json'
    $identityHash = (Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash
    [IO.Directory]::CreateDirectory((Join-Path $applicationData 'empty-unknown-directory')) | Out-Null
    Complete-DataCleanup $install '0.2.26'
    Check ((Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash -eq $identityHash) 'empty_unknown_directory_keeps_original_identity'
    Check (Test-Path -LiteralPath (Join-Path $applicationData 'empty-unknown-directory') -PathType Container) 'empty_unknown_directory_is_preserved'
    Start-DataCase 'only-identity'
    Complete-DataCleanup $install '0.2.26'
    Check (-not (Test-Path -LiteralPath $applicationData)) 'pure_identity_moved_then_empty_data_root_removed'
    Check ($script:failed.Count -eq 0) 'pure_identity_cleanup_succeeds'
    Start-DataCase 'fully-empty'
    Remove-Item -LiteralPath (Join-Path $applicationData 'desktop-install.json')
    Complete-DataCleanup $install '0.2.26'
    Check (-not (Test-Path -LiteralPath $applicationData)) 'already_empty_data_root_removed_without_creating_identity'
    Start-DataCase 'wrong-version' '0.2.24'
    $identityPath = Join-Path $applicationData 'desktop-install.json'
    $identityHash = (Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash
    Reject { Complete-DataCleanup $install '0.2.26' } 'finalize_rejects_different_version_identity'
    Check ((Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash -eq $identityHash) 'different_version_identity_is_not_rewritten'
    Start-DataCase 'wrong-install' '0.2.26' $documents
    $identityPath = Join-Path $applicationData 'desktop-install.json'
    $identityHash = (Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash
    Reject { Complete-DataCleanup $install '0.2.26' } 'finalize_rejects_different_install_identity'
    Check ((Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash -eq $identityHash) 'different_install_identity_is_not_rewritten'
    Start-DataCase 'unknown-data'
    Remove-Item -LiteralPath (Join-Path $applicationData 'desktop-install.json')
    [IO.File]::WriteAllText((Join-Path $applicationData 'unknown.bin'), 'untouched')
    Reject { Complete-DataCleanup $install '0.2.26' } 'finalize_does_not_adopt_unknown_data'
    Check (([IO.File]::ReadAllText((Join-Path $applicationData 'unknown.bin'))) -eq 'untouched') 'unknown_data_bytes_preserved'
    Check (-not (Test-Path -LiteralPath (Join-Path $applicationData 'desktop-install.json'))) 'unknown_data_identity_not_created'
    Start-DataCase 'linked-child'
    $identityPath = Join-Path $applicationData 'desktop-install.json'
    $identityHash = (Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash
    [IO.Directory]::CreateDirectory((Join-Path $applicationData 'logs')) | Out-Null
    $link = Join-Path $applicationData 'logs\escape'
    & cmd.exe /c mklink /J $link (Join-Path $fixture 'outside') | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Cannot create finalize junction fixture' }
    Reject { Complete-DataCleanup $install '0.2.26' } 'finalize_rejects_allowlisted_junction_before_identity_move'
    Check ((Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash -eq $identityHash) 'junction_failure_preserves_identity_original_bytes'
    [IO.Directory]::Delete($link)
    Start-DataCase 'linked-root'
    $target = $applicationData
    $identityPath = Join-Path $target 'desktop-install.json'
    $identityHash = (Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash
    $link = Join-Path $fixture 'data-root-junction'
    & cmd.exe /c mklink /J $link $target | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Cannot create data-root junction fixture' }
    $applicationData = $link
    Reject { Complete-DataCleanup $install '0.2.26' } 'finalize_rejects_data_root_junction'
    Check ((Get-FileHash -LiteralPath $identityPath -Algorithm SHA256).Hash -eq $identityHash) 'data_root_junction_does_not_touch_target_identity'
    [IO.Directory]::Delete($link)
    Start-DataCase 'earlier-failure'
    $script:failed.Add('earlier cleanup failed')
    Complete-DataCleanup $install '0.2.26'
    Check (Test-Path -LiteralPath (Join-Path $applicationData 'desktop-install.json')) 'earlier_cleanup_failure_retains_identity'
    @{ passed = $script:passed.Count; checks = @($script:passed); source = $Source } | ConvertTo-Json -Depth 4
} finally {
    # Only the isolated test fixture is permanently removed; no production uninstall entry point ran.
    if (Test-Path -LiteralPath $fixture) { Remove-Item -LiteralPath $fixture -Recurse -Force }
}
