using System.Security.Cryptography;
using System.Globalization;
using System.Text;
using System.Text.Json;

namespace RetailLink.Setup;

// Reassociates only an explicitly confirmed, current-version identity. Business files
// are neither opened nor traversed. Inspect/Prepare never create a directory or file.
internal static class InstallDataAssociation
{
    internal const string MarkerName = "desktop-install.json";
    internal const int MaximumMarkerBytes = 16384;

    internal static InstallDataAssociationSnapshot Inspect(string installDirectory, string version,
        string dataDirectory, string backupDirectory)
    {
        if (string.IsNullOrWhiteSpace(version)) throw new InvalidOperationException("无法确认当前安装包版本。");
        var target = SafePath(installDirectory);
        var data = SafePath(dataDirectory);
        var backup = SafePath(backupDirectory);
        InstallDirectoryGuard.ValidateProtectedTarget(target);
        RejectOverlap(data, target, "安装位置与本地数据目录不能重叠。");
        RejectOverlap(backup, data, "安装恢复目录与本地数据目录不能重叠。");
        RejectOverlap(backup, target, "安装恢复目录与安装位置不能重叠。");
        if (!Directory.Exists(data) || !Directory.EnumerateFileSystemEntries(data).Any())
            return new(target, version, data, backup, null, null);

        var bytes = ReadMarker(data);
        using var document = ParseIdentity(bytes, data, version);
        var oldInstall = SafePath(document.RootElement.GetProperty("installLocation").GetString()!);
        InstallDirectoryGuard.ValidateProtectedTarget(oldInstall);
        RejectOverlap(data, oldInstall, "原安装位置与本地数据目录不能重叠。");
        RejectOverlap(backup, oldInstall, "安装恢复目录与原安装位置不能重叠。");
        return new(target, version, data, backup, oldInstall, bytes);
    }

    internal static byte[] ReadMarker(string data)
    {
        var path = SafePath(Path.Combine(data, MarkerName));
        if (!File.Exists(path)) throw Conflict(data, "目录中没有有效的安装关联文件。");
        return ReadSmallFile(path);
    }

    internal static byte[] ReadSmallFile(string path)
    {
        SafePath(path);
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
        if (stream.Length == 0 || stream.Length > MaximumMarkerBytes)
            throw new IOException("安装关联文件为空或超过 16 KiB：" + path);
        var bytes = new byte[checked((int)stream.Length)];
        stream.ReadExactly(bytes);
        if (stream.ReadByte() != -1) throw new IOException("安装关联文件在检查时发生变化：" + path);
        SafePath(path);
        return bytes;
    }

    internal static JsonDocument ParseIdentity(byte[] bytes, string data, string version)
    {
        JsonDocument? document = null;
        try
        {
            document = JsonDocument.Parse(bytes);
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object || !UniqueProperties(root))
                throw new InvalidOperationException("安装关联记录不是有效对象，或包含重复字段。");
            if (RequiredString(root, "name") != "零售通")
                throw new InvalidOperationException("本地资料的应用名称与零售通不一致。");
            if (RequiredString(root, "platform") != "windows")
                throw new InvalidOperationException("本地资料不属于零售通 Windows 版。");
            var savedVersion = RequiredString(root, "version");
            if (savedVersion != version)
                throw new InvalidOperationException($"本地资料版本为 {savedVersion}，本安装包版本为 {version}。本版不直接接入其他版本的资料。");
            if (!SamePath(SafePath(RequiredString(root, "dataLocation")), data))
                throw new InvalidOperationException("安装关联记录中的数据位置与当前电脑不一致，可能复制自其他位置。");
            if (!DateTimeOffset.TryParse(RequiredString(root, "updatedAt"), CultureInfo.InvariantCulture, DateTimeStyles.None, out _))
                throw new InvalidOperationException("安装关联记录缺少有效的更新时间。");
            SafePath(RequiredString(root, "installLocation"));
            return document;
        }
        catch (Exception error)
        {
            document?.Dispose();
            throw Conflict(data, "安装关联文件无效：" + error.Message);
        }
    }

    private static string RequiredString(JsonElement root, string name) =>
        root.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String
        && !string.IsNullOrWhiteSpace(value.GetString()) ? value.GetString()!
        : throw new InvalidOperationException("缺少有效字段 " + name + "。");

    private static bool UniqueProperties(JsonElement value)
    {
        if (value.ValueKind == JsonValueKind.Object)
        {
            var names = new HashSet<string>(StringComparer.Ordinal);
            foreach (var property in value.EnumerateObject())
                if (!names.Add(property.Name) || !UniqueProperties(property.Value)) return false;
        }
        else if (value.ValueKind == JsonValueKind.Array)
            foreach (var item in value.EnumerateArray()) if (!UniqueProperties(item)) return false;
        return true;
    }

    internal static string SafePath(string path)
    {
        if (string.IsNullOrWhiteSpace(path) || !Path.IsPathFullyQualified(path)
            || path.StartsWith(@"\\", StringComparison.Ordinal) || path.Contains('%'))
            throw new InvalidOperationException("安装关联只支持完整的本机普通路径。");
        // GetFullPath can silently trim trailing dots/spaces on Windows. Reject the
        // original spelling first so a malformed marker cannot alias another path.
        ValidateSegments(path[Path.GetPathRoot(path)!.Length..]);
        var full = Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
        var root = Path.GetPathRoot(full)!;
        if (SamePath(full, root) || full[root.Length..].Contains(':'))
            throw new InvalidOperationException("安装关联路径不能是磁盘根目录、设备路径或备用数据流。");
        ValidateSegments(full[root.Length..]);
        for (var current = full; !string.IsNullOrEmpty(current); current = Path.GetDirectoryName(current))
        {
            try
            {
                var attributes = File.GetAttributes(current);
                if ((attributes & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidOperationException("安装关联路径包含链接或重解析点：" + current);
                if (!SamePath(current, full) && (attributes & FileAttributes.Directory) == 0)
                    throw new InvalidOperationException("安装关联路径的上级不是文件夹：" + current);
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }
        return full;
    }

    private static void ValidateSegments(string relative)
    {
        foreach (var segment in relative.Split(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar))
        {
            var stem = segment.Split('.')[0];
            if (segment.EndsWith(' ') || segment.EndsWith('.') || segment.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0
                || System.Text.RegularExpressions.Regex.IsMatch(stem, @"^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])$", System.Text.RegularExpressions.RegexOptions.IgnoreCase))
                throw new InvalidOperationException("安装关联路径包含 Windows 不支持的名称。");
        }
    }

    internal static void RequireDirectoryOrMissing(string path)
    {
        SafePath(path);
        if (File.Exists(path)) throw new InvalidOperationException("所需文件夹的位置已被文件占用：" + path);
    }

    internal static bool SamePath(string left, string right) => string.Equals(
        Path.TrimEndingDirectorySeparator(left), Path.TrimEndingDirectorySeparator(right), StringComparison.OrdinalIgnoreCase);

    private static void RejectOverlap(string left, string right, string message)
    {
        static bool Inside(string a, string b) => SamePath(a, b) ||
            a.StartsWith(Path.TrimEndingDirectorySeparator(b) + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);
        if (Inside(left, right) || Inside(right, left)) throw new InvalidOperationException(message);
    }

    internal static string Hash(byte[] bytes) => Convert.ToHexStringLower(SHA256.HashData(bytes));
    internal static InstallDataConflictException Conflict(string data, string reason) => new(data, reason,
        "不能安装到所选位置：本地数据目录需要先确认。\n" + data + "\n" + reason +
        "\n安装尚未修改该目录。可点击「强制重装」，原程序和资料会完整保留到旁边的备份文件夹。");
}

internal sealed class InstallDataConflictException(string directory, string reason, string message)
    : InvalidOperationException(message)
{
    internal string DataDirectory { get; } = directory;
    internal string Reason { get; } = reason;
}

// Separate from reassociation: preserve the whole previous workspace and let the
// product create a fresh one. Never rewrite or adopt an invalid identity.
internal sealed class FreshDataBackupPlan
{
    internal string DataDirectory { get; }
    internal string BackupDirectory { get; }
    private readonly string fingerprint;
    private readonly long creationTicks;
    private bool applied;

    private FreshDataBackupPlan(string data, string backup, string fingerprint)
    { DataDirectory = data; BackupDirectory = backup; this.fingerprint = fingerprint; creationTicks = Directory.GetCreationTimeUtc(data).Ticks; }

    internal static FreshDataBackupPlan Inspect(string dataDirectory)
    {
        var data = InstallDataAssociation.SafePath(dataDirectory);
        if (!Directory.Exists(data)) throw new InvalidOperationException("旧资料目录已不存在，请重新检查后安装。");
        var backup = InstallDataAssociation.SafePath(data + "-安装前备份-" +
            DateTime.Now.ToString("yyyyMMdd-HHmmss", CultureInfo.InvariantCulture) + "-" + Guid.NewGuid().ToString("N"));
        if (Directory.Exists(backup) || File.Exists(backup)) throw new IOException("备份位置已存在，未移动任何资料。");
        return new(data, backup, Fingerprint(data));
    }

    internal void Preserve(bool confirmed)
    {
        if (!confirmed) throw new InvalidOperationException("尚未确认保留旧资料，未移动任何文件。");
        if (applied) throw new InvalidOperationException("旧资料已保留，请返回安装页面继续。");
        InstallDataAssociation.SafePath(DataDirectory);
        InstallDataAssociation.SafePath(BackupDirectory);
        if (Fingerprint(DataDirectory) != fingerprint)
            throw new InvalidOperationException("旧资料在确认期间发生变化，请退出零售通并重新确认。尚未移动资料。");
        if (Directory.Exists(BackupDirectory) || File.Exists(BackupDirectory))
            throw new IOException("备份位置已存在，未覆盖任何文件。");
        // Same-parent rename preserves every file, ACL and nested item as-is.
        // No traversal, copy, overwrite or permanent deletion of business data.
        Directory.Move(DataDirectory, BackupDirectory);
        applied = true;
        if (!Directory.Exists(BackupDirectory) || Directory.Exists(DataDirectory))
            throw new IOException("请核对资料目录。旧资料保留位置：" + BackupDirectory);
    }

    // Force-reinstall may first close the product, which flushes logs/databases.
    // Keep the confirmed paths, but snapshot the final files after shutdown.
    internal FreshDataBackupPlan AfterApplicationClosed()
    {
        InstallDataAssociation.SafePath(DataDirectory);
        if (!Directory.Exists(DataDirectory) || Directory.GetCreationTimeUtc(DataDirectory).Ticks != creationTicks)
            throw new IOException("原文件夹已被替换，请重新确认强制重装。");
        return new(DataDirectory, BackupDirectory, Fingerprint(DataDirectory));
    }

    internal void Restore()
    {
        if (!applied) return;
        InstallDataAssociation.SafePath(DataDirectory);
        InstallDataAssociation.SafePath(BackupDirectory);
        if (Directory.Exists(DataDirectory) || File.Exists(DataDirectory))
            throw new IOException("原位置出现新文件，未覆盖。旧文件完整保留在：" + BackupDirectory);
        Directory.Move(BackupDirectory, DataDirectory);
        applied = false;
    }

    private static string Fingerprint(string data)
    {
        InstallDataAssociation.SafePath(data);
        if (!Directory.Exists(data)) throw new IOException("旧资料目录在确认期间消失。");
        var info = new DirectoryInfo(data);
        var lines = new List<string> { info.CreationTimeUtc.Ticks.ToString(CultureInfo.InvariantCulture) };
        foreach (var path in Directory.EnumerateFileSystemEntries(data).Order(StringComparer.OrdinalIgnoreCase))
        {
            var attributes = File.GetAttributes(path);
            // Record direct-entry metadata only; never follow nested links or read business files.
            var value = new FileInfo(path);
            var size = attributes.HasFlag(FileAttributes.Directory) || attributes.HasFlag(FileAttributes.ReparsePoint)
                ? -1L : value.Length;
            lines.Add(JsonSerializer.Serialize(new {name = Path.GetFileName(path), attributes, size, modified = value.LastWriteTimeUtc.Ticks}));
        }
        var marker = Path.Combine(data, InstallDataAssociation.MarkerName);
        if (File.Exists(marker))
        {
            InstallDataAssociation.SafePath(marker);
            var size = new FileInfo(marker).Length;
            if (size > 0 && size <= InstallDataAssociation.MaximumMarkerBytes)
                lines.Add(InstallDataAssociation.Hash(InstallDataAssociation.ReadSmallFile(marker)));
        }
        return InstallDataAssociation.Hash(Encoding.UTF8.GetBytes(string.Join("\n", lines)));
    }
}

internal sealed class ForceReinstallPlan
{
    internal string InstallDirectory { get; }
    internal string? RegisteredDirectory { get; }
    internal IReadOnlyList<FreshDataBackupPlan> Backups => plans;
    private readonly List<FreshDataBackupPlan> plans;
    private readonly List<FreshDataBackupPlan> moved = [];

    internal ForceReinstallPlan(string install, string? registered, IEnumerable<string> directories)
    {
        InstallDirectory = install; RegisteredDirectory = registered;
        var paths = directories.Where(Directory.Exists).Select(InstallDataAssociation.SafePath)
            .Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
        for (var i = 0; i < paths.Length; i++)
            for (var j = i + 1; j < paths.Length; j++)
                if (paths[i].StartsWith(paths[j] + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase) ||
                    paths[j].StartsWith(paths[i] + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                    throw new IOException("程序和资料目录存在包含关系，不能强制移动。请核对路径。");
        plans = paths.Select(FreshDataBackupPlan.Inspect).ToList();
    }

    internal void PreserveAfterApplicationClosed()
    {
        if (moved.Count != 0) throw new InvalidOperationException("本次强制重装已开始，不能重复提交。");
        var refreshed = plans.Select(p => p.AfterApplicationClosed()).ToArray();
        foreach (var p in refreshed)
        {
            p.Preserve(confirmed: true);
            moved.Add(p);
        }
    }

    internal void Rollback()
    {
        var errors = new List<Exception>();
        foreach (var plan in moved.AsEnumerable().Reverse())
            try { plan.Restore(); } catch (Exception error) { errors.Add(error); }
        if (errors.Count != 0) throw new AggregateException("部分原文件无法放回，备份仍保留。", errors);
        moved.Clear();
    }
}

internal sealed class InstallDataAssociationSnapshot
{
    internal string NewInstallDirectory { get; }
    internal string? OldInstallDirectory { get; }
    internal string Version { get; }
    internal string DataDirectory { get; }
    internal string BackupDirectory { get; }
    internal string? MarkerSha256 { get; }
    internal bool RequiresReassociation => OldInstallDirectory is not null &&
        !InstallDataAssociation.SamePath(OldInstallDirectory, NewInstallDirectory);
    private readonly byte[]? originalBytes;

    internal InstallDataAssociationSnapshot(string target, string version, string data, string backup, string? oldInstall, byte[]? bytes)
    {
        NewInstallDirectory = target; Version = version; DataDirectory = data; BackupDirectory = backup;
        OldInstallDirectory = oldInstall; originalBytes = bytes; MarkerSha256 = bytes is null ? null : InstallDataAssociation.Hash(bytes);
        InstallDataAssociation.RequireDirectoryOrMissing(data);
        InstallDataAssociation.RequireDirectoryOrMissing(target);
        InstallDataAssociation.RequireDirectoryOrMissing(backup);
    }

    internal InstallDataAssociationTransaction Prepare(string? confirmedHash = null)
    {
        if (RequiresReassociation && (confirmedHash is null ||
            !string.Equals(confirmedHash, MarkerSha256, StringComparison.OrdinalIgnoreCase)))
            throw InstallDataAssociation.Conflict(DataDirectory,
                "资料关联的原安装位置为：" + OldInstallDirectory + "\n需要明确确认保留资料并关联到：" + NewInstallDirectory +
                "\n静默安装必须提供 /reassociate-data " + MarkerSha256);
        var transaction = new InstallDataAssociationTransaction(this, originalBytes);
        transaction.ValidateUnchanged();
        return transaction;
    }
}

internal sealed class InstallDataAssociationTransaction
{
    private readonly InstallDataAssociationSnapshot snapshot;
    private readonly byte[]? originalBytes;
    private byte[]? replacementBytes;
    private string? replacementHash;
    internal string? BackupPath { get; private set; }
    internal bool IsApplied { get; private set; }

    internal InstallDataAssociationTransaction(InstallDataAssociationSnapshot snapshot, byte[]? originalBytes)
    { this.snapshot = snapshot; this.originalBytes = originalBytes; }

    internal void ValidateUnchanged()
    {
        if (IsApplied) throw new InvalidOperationException("安装关联已经更新，不能重复执行安装前检查。");
        var current = InstallDataAssociation.Inspect(snapshot.NewInstallDirectory, snapshot.Version, snapshot.DataDirectory, snapshot.BackupDirectory);
        if (!string.Equals(current.MarkerSha256, snapshot.MarkerSha256, StringComparison.Ordinal))
            throw InstallDataAssociation.Conflict(snapshot.DataDirectory, "安装关联文件在确认后发生变化，请重新确认后安装。");
    }

    internal void Apply()
    {
        ValidateUnchanged();
        if (!snapshot.RequiresReassociation) return;
        if (originalBytes is null) throw new InvalidOperationException("缺少原安装关联记录。");
        using var document = InstallDataAssociation.ParseIdentity(originalBytes, snapshot.DataDirectory, snapshot.Version);
        using var buffer = new MemoryStream();
        using (var writer = new Utf8JsonWriter(buffer, new JsonWriterOptions { Indented = true }))
        {
            writer.WriteStartObject();
            foreach (var property in document.RootElement.EnumerateObject())
            {
                if (property.NameEquals("installLocation")) writer.WriteString(property.Name, snapshot.NewInstallDirectory);
                else if (property.NameEquals("updatedAt")) writer.WriteString(property.Name, DateTimeOffset.Now.ToString("O"));
                else property.WriteTo(writer);
            }
            writer.WriteEndObject();
        }
        replacementBytes = buffer.ToArray();
        if (replacementBytes.Length > InstallDataAssociation.MaximumMarkerBytes)
            throw new InvalidOperationException("更新后的安装关联记录超过 16 KiB，安装未修改原记录。");
        replacementHash = InstallDataAssociation.Hash(replacementBytes);

        // A visible, durable backup is a prerequisite, never a best-effort step.
        InstallDataAssociation.RequireDirectoryOrMissing(snapshot.BackupDirectory);
        var recovery = Path.Combine(snapshot.BackupDirectory, DateTime.Now.ToString("yyyyMMdd-HHmmss") + "-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(recovery);
        InstallDataAssociation.SafePath(recovery);
        BackupPath = Path.Combine(recovery, InstallDataAssociation.MarkerName);
        WriteNew(BackupPath, originalBytes);
        if (!InstallDataAssociation.ReadSmallFile(BackupPath).AsSpan().SequenceEqual(originalBytes))
            throw new IOException("安装关联备份校验失败，安装未修改原记录：" + BackupPath);
        ValidateUnchanged();
        ReplaceMarker(replacementBytes, snapshot.MarkerSha256!, appliedAfterSuccess: true);
        if (InstallDataAssociation.Hash(InstallDataAssociation.ReadMarker(snapshot.DataDirectory)) != replacementHash)
            throw new IOException("安装关联更新后的校验失败；请查看安装恢复备份：" + BackupPath);
    }

    internal void Rollback()
    {
        if (!IsApplied || originalBytes is null || replacementHash is null) return;
        ReplaceMarker(originalBytes, replacementHash, appliedAfterSuccess: false);
        if (InstallDataAssociation.Hash(InstallDataAssociation.ReadMarker(snapshot.DataDirectory)) != snapshot.MarkerSha256)
            throw new IOException("安装关联恢复后的校验失败；原记录备份位于：" + BackupPath);
    }

    private void ReplaceMarker(byte[] bytes, string expectedCurrentHash, bool appliedAfterSuccess)
    {
        var marker = Path.Combine(snapshot.DataDirectory, InstallDataAssociation.MarkerName);
        var temporary = marker + "." + Guid.NewGuid().ToString("N") + ".tmp";
        var displaced = marker + "." + Guid.NewGuid().ToString("N") + ".replaced";
        var originalAppliedState = IsApplied;
        var keepDisplaced = false;
        try
        {
            InstallDataAssociation.SafePath(marker);
            WriteNew(temporary, bytes);
            // Deny ordinary concurrent writers while allowing our atomic replacement.
            // Capture the displaced file too, so an external atomic rename cannot lose bytes.
            using var held = new FileStream(marker, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
            if (held.Length == 0 || held.Length > InstallDataAssociation.MaximumMarkerBytes)
                throw new IOException("安装关联文件在检查后改变了大小，已停止。");
            var heldBytes = new byte[checked((int)held.Length)]; held.ReadExactly(heldBytes);
            if (InstallDataAssociation.Hash(heldBytes) != expectedCurrentHash)
                throw new IOException("安装关联文件已被其他程序更改，已停止以免覆盖。原记录备份：" + BackupPath);
            InstallDataAssociation.SafePath(marker);
            File.Replace(temporary, marker, displaced);
            IsApplied = appliedAfterSuccess;
            keepDisplaced = true;
            var displacedBytes = InstallDataAssociation.ReadSmallFile(displaced);
            if (InstallDataAssociation.Hash(displacedBytes) != expectedCurrentHash)
            {
                // This is the narrow atomic-rename race after validation. Preserve its
                // actual bytes visibly, and restore only while our new marker remains.
                string recovery = displaced;
                if (BackupPath is not null)
                {
                    recovery = Path.Combine(Path.GetDirectoryName(BackupPath)!, "desktop-install.concurrent-" + Guid.NewGuid().ToString("N") + ".json");
                    WriteNew(recovery, displacedBytes);
                }
                using var current = new FileStream(marker, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
                if (current.Length <= InstallDataAssociation.MaximumMarkerBytes)
                {
                    var currentBytes = new byte[checked((int)current.Length)]; current.ReadExactly(currentBytes);
                    if (InstallDataAssociation.Hash(currentBytes) == InstallDataAssociation.Hash(bytes))
                    {
                        // Keep a second displaced copy if another atomic writer wins again.
                        var second = displaced + ".conflict";
                        File.Replace(displaced, marker, second);
                        IsApplied = originalAppliedState;
                        keepDisplaced = false;
                        if (InstallDataAssociation.Hash(InstallDataAssociation.ReadSmallFile(second)) == InstallDataAssociation.Hash(bytes))
                            File.Delete(second);
                    }
                }
                throw new IOException("安装关联文件被其他程序同时替换，安装已停止；并发记录已保留：" + recovery);
            }
            keepDisplaced = false;
        }
        finally
        {
            InstallDataAssociation.SafePath(temporary);
            if (File.Exists(temporary)) File.Delete(temporary);
            if (!keepDisplaced)
            {
                InstallDataAssociation.SafePath(displaced);
                if (File.Exists(displaced)) File.Delete(displaced);
            }
        }
    }

    private static void WriteNew(string path, byte[] bytes)
    {
        InstallDataAssociation.SafePath(path);
        using var stream = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None, 4096, FileOptions.WriteThrough);
        stream.Write(bytes);
        stream.Flush(flushToDisk: true);
    }
}
