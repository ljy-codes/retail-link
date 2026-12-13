namespace RetailLink.Windows;

// Pure values only. Read-only UI previews can link this file without loading
// the engine, user folders, registry, process inspection, or recovery adapters.
internal sealed record UninstallPreview(
    string InstallDirectory,
    string DataDirectory,
    IReadOnlyList<string> ProgramFiles,
    IReadOnlyList<string> CompleteTargets,
    IReadOnlyList<string> AlwaysRetained,
    string RecoveryDirectory,
    string IdentityRule);

internal sealed record UninstallProgress(string Stage, string Detail, int Completed, int Total);

internal sealed record UninstallResult(
    IReadOnlyList<string> Deleted,
    IReadOnlyList<string> Retained,
    IReadOnlyList<string> Failed,
    string? LogPath)
{
    internal bool Succeeded => Failed.Count == 0;
}
