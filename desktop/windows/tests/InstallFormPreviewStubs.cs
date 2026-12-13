// TEST ONLY: layout dependencies for the separate read-only preview executable.
// This file must never be compiled into RetailLink.Setup or a product package.
// The real InstallForm is linked unchanged; no production Program/guard is linked.
namespace RetailLink.Setup;

internal sealed class Options
{
    // Pure literals: no property initializer may inspect registry, folders,
    // environment variables, existing installations or application identities.
    public bool Silent { get; init; }
    public bool VerifyOnly { get; init; }
    public bool NoRegistry { get; init; }
    public bool LaunchAfterInstall { get; init; } = true;
    public bool CreateDesktopShortcut { get; init; }
    public bool CreateStartMenuShortcut { get; init; } = true;
    public bool ShowHelp { get; init; }
    public string? DataReassociationHash { get; init; }
    public string InstallDirectory { get; init; } = Program.PreviewInstallDirectory;
}

internal sealed record InstallResult(string InstallDirectory, string Version);

internal sealed record PreviewBackup(string DataDirectory, string BackupDirectory);
internal sealed record ForceReinstallPlan(IReadOnlyList<PreviewBackup> Backups);
internal static class Program
{
    internal static ForceReinstallPlan PlanForceReinstall(string directory) => throw Disabled(nameof(PlanForceReinstall));
    internal static InstallResult ForceReinstall(Options options, ForceReinstallPlan plan, IProgress<string>? progress = null) => throw Disabled(nameof(ForceReinstall));
    // A display string only. No code creates, inspects or removes this path.
    internal const string PreviewInstallDirectory = @"C:\Windows\Temp\RetailLink-UiPreview-Only\零售通";
    internal static string DefaultInstallDirectory() => PreviewInstallDirectory;

    internal static string ValidateInstallDirectory(string directory, long requiredBytes, bool probe = true) =>
        throw Disabled(nameof(ValidateInstallDirectory));

    internal static string RegisteredInstallDirectory() =>
        throw Disabled(nameof(RegisteredInstallDirectory));

    internal static (bool RequiresConfirmation, string OldLocation, string NewLocation,
        string MarkerSha256, string BackupDirectory) InspectDataForInstall(string directory) =>
        throw Disabled(nameof(InspectDataForInstall));

    internal static InstallResult Install(Options options, IProgress<string>? progress = null) =>
        throw Disabled(nameof(Install));

    internal static void LaunchApplication(string directory) =>
        throw Disabled(nameof(LaunchApplication));

    internal static string FriendlyError(Exception error) => error.Message;

    internal static void WriteInstallerLog(Exception error) =>
        throw Disabled(nameof(WriteInstallerLog));

    internal static string InstallerLogPath() =>
        throw Disabled(nameof(InstallerLogPath));

    private static InvalidOperationException Disabled(string operation) =>
        new($"TEST ONLY: {operation} is disabled in the read-only layout preview.");
}
