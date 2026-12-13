using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace RetailLink.Windows;

internal static class NativeUninstallEngine
{
    internal const long MaximumFileBytes = 314572800;
    internal const string ApplicationName = "零售通";
    internal static readonly IReadOnlyList<string> ExactCompleteTargets = Array.AsReadOnly(new[]
    {
        "history", "history_deleted", "daily.sqlite3", "daily.sqlite3-wal", "daily.sqlite3-shm",
        "preferences.json", "import_templates.json", "import_sessions", "dataset_templates.json",
        "format_baselines.json", "desktop_onboarding.json", "desktop-install.json", "logs",
        "operations/state.json", "writeback/settings.json", "writeback/templates.json", "WebView2",
    });

    internal static NativeUninstallSession Open(string installDirectory) =>
        Open(installDirectory, UninstallEnvironment.CurrentUser(), new CurrentUserUninstallRegistration());

    internal static NativeUninstallSession Open(string installDirectory, UninstallEnvironment environment,
        IUninstallRegistration registration)
    {
        ArgumentNullException.ThrowIfNull(environment);
        ArgumentNullException.ThrowIfNull(registration);
        var install = NativeUninstallFiles.Safe(installDirectory);
        ValidateInstallTarget(install, environment);
        var manifest = ReadManifest(install, environment, registration.Read());
        return new NativeUninstallSession(install, environment, registration, manifest);
    }

    private static void ValidateInstallTarget(string install, UninstallEnvironment environment)
    {
        if (!Directory.Exists(install)) throw new DirectoryNotFoundException($"安装目录不存在：{install}");
        if (UninstallEnvironment.Same(install, Path.GetPathRoot(install)!))
            throw new InvalidOperationException("安装位置不能是磁盘根目录。");
        foreach (var folder in environment.ProtectedDirectories)
            if (UninstallEnvironment.Within(folder, install))
                throw new InvalidOperationException($"安装位置是受保护目录或其上级：{install}");
        var productDocuments = Path.Combine(environment.DocumentsDirectory, ApplicationName);
        foreach (var folder in new[] { environment.ApplicationData, productDocuments })
            if (UninstallEnvironment.Within(install, folder) || UninstallEnvironment.Within(folder, install))
                throw new InvalidOperationException("安装位置不能与应用数据或业务资料目录重叠。");
        if (environment.ProhibitedTrees.Any(folder => UninstallEnvironment.Within(install, folder)))
            throw new InvalidOperationException("安装位置位于受保护的系统目录。");
    }

    internal static NativeUninstallManifest ReadManifest(string install, UninstallEnvironment environment,
        UninstallRegistrationSnapshot registration)
    {
        if (registration.Name != ApplicationName || string.IsNullOrWhiteSpace(registration.Version)
            || string.IsNullOrWhiteSpace(registration.Token)
            || !UninstallEnvironment.Same(registration.InstallLocation, install))
            throw new InvalidDataException("安装位置或应用身份与本机卸载登记不一致。");
        if (environment.CurrentVersion is not null && registration.Version != environment.CurrentVersion)
            throw new InvalidDataException("卸载登记版本与当前卸载程序不一致。");
        var path = NativeUninstallFiles.Safe(Path.Combine(install, "install-manifest.json"));
        if (!UninstallEnvironment.Same(registration.InstallManifest, path)
            || !Regex.IsMatch(registration.InstallManifestSha256, "^[a-fA-F0-9]{64}$"))
            throw new InvalidDataException("卸载登记的清单路径或摘要无效。");
        var bytes = NativeUninstallFiles.ReadBounded(path, 16777216);
        var hash = NativeUninstallFiles.Hash(bytes);
        if (!hash.Equals(registration.InstallManifestSha256, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("安装清单摘要与本机登记不一致。");
        using var document = NativeUninstallFiles.Json(bytes);
        var root = document.RootElement;
        NativeUninstallFiles.UniqueObject(root, "安装清单");
        if (!root.TryGetProperty("schemaVersion", out var schema) || !schema.TryGetInt32(out var version) || version != 1
            || NativeUninstallFiles.String(root, "name") != ApplicationName
            || NativeUninstallFiles.String(root, "version") != registration.Version
            || !UninstallEnvironment.Same(NativeUninstallFiles.String(root, "installLocation"), install)
            || !root.TryGetProperty("files", out var files) || files.ValueKind != JsonValueKind.Array
            || files.GetArrayLength() is < 1 or > 100000)
            throw new InvalidDataException("安装清单的应用、版本、位置或文件列表无效。");
        var entries = new List<NativeUninstallEntry>();
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        // Validate EVERY record before any move, including missing/late entries.
        foreach (var value in files.EnumerateArray())
        {
            NativeUninstallFiles.UniqueObject(value, "安装清单文件记录");
            var relative = NativeUninstallFiles.String(value, "path");
            var digest = NativeUninstallFiles.String(value, "sha256");
            if (string.IsNullOrWhiteSpace(relative) || Path.IsPathRooted(relative) || relative.Contains(':')
                || relative.Split('\\', '/').Any(part => part is "." or "..")
                || !Regex.IsMatch(digest, "^[a-fA-F0-9]{64}$")
                || !value.TryGetProperty("bytes", out var size) || !size.TryGetInt64(out var length) || length < 0)
                throw new InvalidDataException($"安装清单包含无效文件记录：{relative}");
            var full = NativeUninstallFiles.Safe(Path.Combine(install, relative.Replace('/', Path.DirectorySeparatorChar)));
            if (!UninstallEnvironment.Within(full, install) || UninstallEnvironment.Same(full, install)
                || UninstallEnvironment.Same(full, path) || !seen.Add(full))
                throw new InvalidDataException($"安装清单文件越界或重复：{relative}");
            if (NativeUninstallFiles.Attributes(full) is { } attributes && attributes.HasFlag(FileAttributes.Directory))
                throw new InvalidDataException($"安装清单文件已变成目录：{relative}");
            entries.Add(new NativeUninstallEntry(relative, full, length, digest.ToLowerInvariant()));
        }
        return new NativeUninstallManifest(path, bytes, hash, registration.Version, registration, entries.AsReadOnly());
    }
}

internal sealed record NativeUninstallEntry(string Relative, string FullPath, long Bytes, string Sha256);
internal sealed record NativeUninstallManifest(string Path, byte[] OriginalBytes, string Sha256,
    string Version, UninstallRegistrationSnapshot Registration, IReadOnlyList<NativeUninstallEntry> Entries);

internal sealed class NativeUninstallSession
{
    private readonly UninstallEnvironment environment;
    private readonly IUninstallRegistration registration;
    private readonly NativeUninstallManifest manifest;
    private int executed;
    internal string Version => manifest.Version;
    internal string InstallDirectory { get; }
    internal UninstallPreview Preview { get; }

    internal NativeUninstallSession(string install, UninstallEnvironment environment,
        IUninstallRegistration registration, NativeUninstallManifest manifest)
    {
        InstallDirectory = install;
        this.environment = environment;
        this.registration = registration;
        this.manifest = manifest;
        Preview = new UninstallPreview(install, environment.ApplicationData,
            manifest.Entries.Select(value => value.FullPath).ToArray(),
            NativeUninstallEngine.ExactCompleteTargets.Select(DataTarget).ToArray(),
            new[] { "业务原件、导入和导出文件", "exports 与写回备份、恢复记录", "Documents 用户资料", "未知或已修改的程序文件", "未列入精确白名单的应用数据" },
            environment.RecoveryDirectory,
            "仍有任意保留文件或子目录（包括空目录）时保留原身份文件原字节；仅剩身份且全部处理成功时，才将身份移入可恢复位置并移除空 Data 根。");
    }

    internal UninstallResult Execute(bool complete, IProgress<UninstallProgress>? progress = null,
        Func<bool>? normalCloseCallback = null)
    {
        if (Interlocked.Exchange(ref executed, 1) != 0)
            return new UninstallResult(Array.Empty<string>(), Array.Empty<string>(), new[] { "本次卸载已执行，不能重复提交。" }, null);
        var work = new Work(environment, progress, manifest.Entries.Count + environment.Shortcuts.Count + 22);
        Identity? identity = null;
        string? manifestBackup = null, identityBackup = null;
        var registrationRemoved = false;
        var mutationsStarted = false;
        try
        {
            work.Report("准备卸载", "正在核对安装身份和所选范围");
            VerifyManifestUnchanged();
            if (complete) identity = ValidateOwnedData();
            if (normalCloseCallback is not null && !normalCloseCallback())
                throw new InvalidOperationException("应用尚未正常退出，未开始卸载。");
            if (environment.VerifyApplicationProcesses) VerifyNoRunningApplication();
            VerifyManifestUnchanged();
            if (complete) identity = ValidateOwnedData();
            // Everything above is read-only. Durable records are created only
            // after the caller explicitly invokes confirmed Execute.
            work.Begin(InstallDirectory, complete);
            if (identity is not null) work.SaveOriginalIdentity(identity.Bytes);

            if (complete)
            {
                foreach (var relative in NativeUninstallEngine.ExactCompleteTargets)
                {
                    if (relative == "desktop-install.json") continue;
                    var target = DataTarget(relative);
                    if (NativeUninstallFiles.Attributes(target) is null) continue;
                    work.Report("清理应用数据", $"正在处理：{relative}");
                    VerifyIdentityStillOriginal(identity);
                    mutationsStarted = true;
                    work.TryRecover(target, "应用数据：" + relative);
                }
                work.Retained.Add("业务原件、导出、写回备份、恢复记录、Documents 用户资料及白名单外内容均保留。");
            }
            else work.Retained.Add("全部应用数据、历史、设置、日志及原身份文件均保留。");

            foreach (var shortcut in environment.Shortcuts)
            {
                if (NativeUninstallFiles.Attributes(shortcut.Path) is null) continue;
                try
                {
                    work.Report("移除快捷方式", shortcut.Label);
                    NativeUninstallFiles.Safe(shortcut.Path);
                    if (Directory.Exists(shortcut.Path)) throw new IOException("快捷方式位置已变成目录。");
                    if (new FileInfo(shortcut.Path).Length > NativeUninstallEngine.MaximumFileBytes)
                    {
                        work.Retained.Add("超过 300MiB 的快捷方式（仅检查元数据）：" + shortcut.Path);
                        continue;
                    }
                    var shortcutHash = NativeUninstallFiles.HashFile(shortcut.Path);
                    var target = environment.ShortcutReader.ReadTarget(shortcut.Path);
                    if (!UninstallEnvironment.Same(target, Path.Combine(InstallDirectory, "零售通.exe")))
                        work.Retained.Add("目标已改变的快捷方式：" + shortcut.Path);
                    else
                    {
                        mutationsStarted = true;
                        work.TryRecover(shortcut.Path, shortcut.Label, shortcutHash);
                    }
                }
                catch (Exception error) { work.Fail(shortcut.Label, error); }
            }

            foreach (var entry in manifest.Entries)
            {
                try
                {
                    work.Report("移除程序文件", entry.Relative);
                    var path = NativeUninstallFiles.Safe(entry.FullPath);
                    if (NativeUninstallFiles.Attributes(path) is not { } attributes) continue;
                    if (attributes.HasFlag(FileAttributes.Directory)) throw new IOException("清单文件已变成目录。");
                    var length = new FileInfo(path).Length;
                    if (length > NativeUninstallEngine.MaximumFileBytes || length != entry.Bytes)
                    {
                        work.Retained.Add("未知大小或已修改的程序文件：" + entry.Relative);
                        continue; // Oversize is metadata only: never read/hash it.
                    }
                    if (!NativeUninstallFiles.HashFile(path).Equals(entry.Sha256, StringComparison.Ordinal))
                    {
                        work.Retained.Add("已修改的程序文件：" + entry.Relative);
                        continue;
                    }
                    mutationsStarted = true;
                    work.TryRecover(path, "程序文件：" + entry.Relative, entry.Sha256);
                }
                catch (Exception error) { work.Fail("程序文件：" + entry.Relative, error); }
            }

            if (work.Failed.Count == 0)
            {
                VerifyManifestUnchanged();
                if (complete) VerifyIdentityStillOriginal(identity);
                mutationsStarted = true;
                manifestBackup = work.Recover(manifest.Path, "安装清单", manifest.Sha256, record: false);
                if (complete) identityBackup = StageIdentityIfEmpty(identity, work);
                RemoveEmptyInstallDirectories(work);
                // This adapter independently re-reads the entire registration.
                // Unknown subkeys or ACL failures cannot become a fake success.
                registration.RemoveIfUnchanged(manifest.Registration);
                registrationRemoved = true;
                if (complete) PreserveIdentityForLateContents(identity, identityBackup, work);
                work.Deleted.Add("安装清单（已移入可恢复位置：" + manifestBackup + "）");
                work.Deleted.Add("HKCU 本版卸载登记");
                if (identityBackup is not null && !File.Exists(DataTarget("desktop-install.json")))
                    work.Deleted.Add("无保留资料时的原身份文件（可恢复位置：" + identityBackup + "）");
            }
        }
        catch (Exception error) { work.Fail("卸载未完成", error); }
        finally
        {
            if (mutationsStarted && !registrationRemoved && work.Failed.Count > 0)
            {
                if (identity is not null) RestoreOriginalIdentity(identity, work);
                if (manifestBackup is not null) RestoreMetadata(manifestBackup, manifest.Path, manifest.Sha256, work, "安装清单");
            }
            work.Finish();
        }
        return new UninstallResult(work.Deleted.ToArray(), work.Retained.ToArray(), work.Failed.ToArray(), work.LogPath);
    }

    private string DataTarget(string relative) => Path.Combine(environment.ApplicationData, relative.Replace('/', Path.DirectorySeparatorChar));

    private void VerifyManifestUnchanged()
    {
        NativeUninstallFiles.Safe(InstallDirectory);
        var current = NativeUninstallEngine.ReadManifest(InstallDirectory, environment, registration.Read());
        if (current.Registration != manifest.Registration || current.Sha256 != manifest.Sha256)
            throw new InvalidOperationException("安装登记或清单在确认期间已更改，未继续清理。");
    }

    private sealed record Identity(string Path, byte[] Bytes, string Hash);

    private Identity? ValidateOwnedData()
    {
        var data = NativeUninstallFiles.Safe(environment.ApplicationData);
        if (NativeUninstallFiles.Attributes(data) is not { } attributes) return null;
        if (!attributes.HasFlag(FileAttributes.Directory)) throw new IOException("应用数据位置不是目录。");
        if (!Directory.EnumerateFileSystemEntries(data).Any()) return null;
        var path = NativeUninstallFiles.Safe(DataTarget("desktop-install.json"));
        var bytes = NativeUninstallFiles.ReadBounded(path, 65536);
        using var document = NativeUninstallFiles.Json(bytes);
        var root = document.RootElement;
        NativeUninstallFiles.UniqueObject(root, "应用数据身份");
        if (NativeUninstallFiles.String(root, "name") != NativeUninstallEngine.ApplicationName
            || !NativeUninstallFiles.String(root, "platform").Equals("windows", StringComparison.OrdinalIgnoreCase)
            || NativeUninstallFiles.String(root, "version") != Version
            || !UninstallEnvironment.Same(NativeUninstallFiles.String(root, "installLocation"), InstallDirectory)
            || !UninstallEnvironment.Same(NativeUninstallFiles.String(root, "dataLocation"), data))
            throw new InvalidDataException("应用数据不属于当前版本、安装位置和数据路径，已停止彻底卸载。");
        foreach (var relative in NativeUninstallEngine.ExactCompleteTargets)
            NativeUninstallFiles.ValidateTree(DataTarget(relative));
        return new Identity(path, bytes, NativeUninstallFiles.Hash(bytes));
    }

    private void VerifyIdentityStillOriginal(Identity? original)
    {
        var data = NativeUninstallFiles.Safe(environment.ApplicationData);
        if (!Directory.Exists(data))
        {
            if (original is not null) throw new IOException("应用数据目录在卸载期间意外消失。");
            return;
        }
        var entries = Directory.EnumerateFileSystemEntries(data).ToArray();
        if (original is null)
        {
            if (entries.Length != 0) throw new IOException("原为空的数据目录出现新内容，未接管其身份。");
        }
        else if (!File.Exists(original.Path) || NativeUninstallFiles.Hash(NativeUninstallFiles.ReadBounded(original.Path, 65536)) != original.Hash)
            throw new IOException("原应用身份文件已变化，未覆盖或重新关联。");
    }

    private string? StageIdentityIfEmpty(Identity? original, Work work)
    {
        VerifyIdentityStillOriginal(original);
        var data = environment.ApplicationData;
        if (!Directory.Exists(data)) return null;
        if (Directory.EnumerateFileSystemEntries(data).Any(path => !UninstallEnvironment.Same(path, DataTarget("desktop-install.json"))))
        {
            work.Retained.Add("保留资料及原身份文件原字节；仅同版本、原安装位置可重新使用。");
            return null;
        }
        string? backup = null;
        if (original is not null) backup = work.Recover(original.Path, "原应用身份文件", original.Hash, record: false);
        if (Directory.EnumerateFileSystemEntries(data).Any())
        {
            if (original is not null) RestoreOriginalIdentity(original, work);
            work.Retained.Add("数据目录出现保留内容，已保留原身份和新内容。");
            return backup;
        }
        NativeUninstallFiles.Safe(data);
        Directory.Delete(data, recursive: false); // Only an observed empty root.
        return backup;
    }

    private void PreserveIdentityForLateContents(Identity? original, string? backup, Work work)
    {
        if (original is null || backup is null) return;
        var data = NativeUninstallFiles.Safe(environment.ApplicationData);
        if (Directory.Exists(data) && Directory.EnumerateFileSystemEntries(data).Any())
        {
            RestoreOriginalIdentity(original, work);
            work.Retained.Add("最终登记处理期间出现保留内容，原身份文件原字节已恢复。");
        }
    }

    private void RestoreOriginalIdentity(Identity original, Work work)
    {
        try
        {
            NativeUninstallFiles.Safe(environment.ApplicationData);
            NativeUninstallFiles.Safe(original.Path);
            if (File.Exists(original.Path))
            {
                if (NativeUninstallFiles.Hash(NativeUninstallFiles.ReadBounded(original.Path, 65536)) != original.Hash)
                    throw new IOException("身份位置已有不同内容，未覆盖；原字节保存在卸载恢复记录中。");
                return;
            }
            if (Directory.Exists(original.Path)) throw new IOException("身份位置已变成目录，未覆盖。");
            Directory.CreateDirectory(environment.ApplicationData);
            NativeUninstallFiles.Safe(original.Path);
            using (var stream = new FileStream(original.Path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            { stream.Write(original.Bytes); stream.Flush(flushToDisk: true); }
            work.Retained.Add("已恢复原身份文件原字节，未重新生成身份。");
        }
        catch (Exception error) { work.Fail("恢复原身份文件失败（原字节仍在持久恢复记录）", error); }
    }

    private static void RestoreMetadata(string backup, string target, string expected, Work work, string label)
    {
        try
        {
            NativeUninstallFiles.Safe(target);
            if (File.Exists(target))
            {
                if (NativeUninstallFiles.HashFile(target) != expected) throw new IOException("原位置已有不同文件，未覆盖。");
                return;
            }
            if (Directory.Exists(target)) throw new IOException("原文件位置已变成目录，未覆盖。");
            if (NativeUninstallFiles.HashFile(backup) != expected) throw new IOException("持久备份摘要不符，未恢复。");
            var parent = NativeUninstallFiles.Safe(Path.GetDirectoryName(target)!);
            Directory.CreateDirectory(parent);
            NativeUninstallFiles.Safe(target);
            File.Move(backup, target, overwrite: false);
            work.Retained.Add(label + "已按原字节恢复，保留登记供处理后重试。");
        }
        catch (Exception error) { work.Fail(label + "恢复失败；持久备份：" + backup, error); }
    }

    private void RemoveEmptyInstallDirectories(Work work)
    {
        var parents = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var entry in manifest.Entries)
            for (var path = Path.GetDirectoryName(entry.FullPath); path is not null && !UninstallEnvironment.Same(path, InstallDirectory); path = Path.GetDirectoryName(path))
                parents.Add(path);
        foreach (var path in parents.OrderByDescending(value => value.Length).Append(InstallDirectory))
        {
            NativeUninstallFiles.Safe(path);
            if (!Directory.Exists(path)) continue;
            if (!Directory.EnumerateFileSystemEntries(path).Any()) Directory.Delete(path, recursive: false);
            else if (UninstallEnvironment.Same(path, InstallDirectory)) work.Retained.Add("程序目录中的未知或已修改文件：" + path);
        }
    }

    private void VerifyNoRunningApplication()
    {
        foreach (var process in Process.GetProcessesByName(NativeUninstallEngine.ApplicationName))
        {
            using (process)
            {
                try
                {
                    if (process.HasExited) continue;
                    var path = process.MainModule?.FileName;
                    if (string.IsNullOrWhiteSpace(path)) throw new IOException("无法读取同名进程路径。");
                    if (UninstallEnvironment.Same(path, Path.Combine(InstallDirectory, "零售通.exe")))
                        throw new InvalidOperationException("零售通仍在运行。请保存工作并正常退出后再卸载。");
                }
                catch (Exception error)
                {
                    if (!process.HasExited) throw new InvalidOperationException("应用未退出或同名进程归属无法验证；未强制终止任何进程。", error);
                }
            }
        }
    }

    private sealed class Work(UninstallEnvironment environment, IProgress<UninstallProgress>? progress, int total)
    {
        internal List<string> Deleted { get; } = new();
        internal List<string> Retained { get; } = new();
        internal List<string> Failed { get; } = new();
        internal string? LogPath { get; private set; }
        private string? recoveryRoot;
        private int completed;

        internal void Report(string stage, string detail) => progress?.Report(new UninstallProgress(stage, detail, completed++, total));

        internal void Begin(string install, bool complete)
        {
            var records = NativeUninstallFiles.Safe(environment.RecoveryDirectory);
            Directory.CreateDirectory(records);
            NativeUninstallFiles.Safe(records);
            var id = DateTimeOffset.Now.ToString("yyyyMMdd-HHmmss-fff") + "-" + Guid.NewGuid().ToString("N");
            recoveryRoot = NativeUninstallFiles.Safe(Path.Combine(records, "可恢复文件", id));
            Directory.CreateDirectory(recoveryRoot);
            LogPath = NativeUninstallFiles.Safe(Path.Combine(records, "卸载-" + id + ".log"));
            using (var stream = new FileStream(LogPath, FileMode.CreateNew, FileAccess.Write, FileShare.Read))
            using (var writer = new StreamWriter(stream, new UTF8Encoding(false)))
            { writer.WriteLine($"开始卸载：{install}；范围：{(complete ? "彻底卸载" : "普通卸载")}"); writer.Flush(); stream.Flush(true); }
        }

        internal void SaveOriginalIdentity(byte[] bytes)
        {
            var path = NativeUninstallFiles.Safe(Path.Combine(recoveryRoot!, "identity-original.bin"));
            using var stream = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None);
            stream.Write(bytes); stream.Flush(true);
        }

        internal void TryRecover(string path, string label, string? expectedHash = null)
        {
            try { Recover(path, label, expectedHash); }
            catch (Exception error) { Fail(label, error); }
        }

        internal string Recover(string path, string label, string? expectedHash = null, bool record = true)
        {
            path = NativeUninstallFiles.Safe(path);
            var snapshot = NativeUninstallFiles.Snapshot(path);
            if (expectedHash is not null && (snapshot.Directory || snapshot.Files.Single().Value.Hash != expectedHash))
                throw new IOException("文件在校验后发生变化，未移走。");
            var folder = NativeUninstallFiles.Safe(Path.Combine(recoveryRoot ?? throw new InvalidOperationException("持久恢复记录尚未建立。"), Guid.NewGuid().ToString("N")));
            Directory.CreateDirectory(folder);
            var destination = NativeUninstallFiles.Safe(Path.Combine(folder, Path.GetFileName(path)));
            try
            {
                if (NativeUninstallFiles.Attributes(destination) is not null) throw new IOException("恢复目标已存在，不会覆盖。");
                // Revalidate paths/tree immediately before the adapter can move.
                NativeUninstallFiles.ValidateTree(path);
                environment.Recovery.Move(path, destination, snapshot.Directory);
                if (NativeUninstallFiles.Attributes(path) is not null) throw new IOException("原位置仍存在，未把清理登记为成功。");
                snapshot.Verify(destination);
                Log("已移入持久恢复位置：" + path + " -> " + destination);
                if (record) Deleted.Add(label + "（可恢复位置：" + destination + "）");
                return destination;
            }
            catch (Exception moveError)
            {
                // Cross-volume failures may leave some source entries and a
                // partial or complete destination. Always report both exact
                // locations; neither tree may be merged or overwritten.
                var recoveryFailure = "持久恢复未完成；源位置：" + path + "；恢复位置：" + destination + "；" + moveError.Message;
                Failed.Add(recoveryFailure);
                try { Log(recoveryFailure); }
                catch (Exception logError) { Failed.Add("恢复失败位置未能写入日志：" + logError.Message); }
                // Never overwrite newly created user content during rollback.
                if (NativeUninstallFiles.Attributes(path) is null && NativeUninstallFiles.Attributes(destination) is not null)
                {
                    try
                    {
                        NativeUninstallFiles.Safe(path); NativeUninstallFiles.Safe(destination);
                        if (snapshot.Directory) Directory.Move(destination, path);
                        else File.Move(destination, path, overwrite: false);
                    }
                    catch (Exception rollback) { Failed.Add("移走内容未能原位恢复，仍保留持久副本：" + destination + "；" + rollback.Message); }
                }
                throw;
            }
        }

        internal void Fail(string label, Exception error) => Failed.Add(label + "：" + error.Message);

        private void Log(string line)
        {
            if (LogPath is null) return;
            NativeUninstallFiles.Safe(LogPath);
            using var stream = new FileStream(LogPath, FileMode.Append, FileAccess.Write, FileShare.Read);
            using var writer = new StreamWriter(stream, new UTF8Encoding(false));
            writer.WriteLine(line); writer.Flush(); stream.Flush(true);
        }

        internal void Finish()
        {
            if (LogPath is null) return;
            try
            {
                foreach (var value in Retained) Log("已保留：" + value);
                foreach (var value in Failed.ToArray()) Log("失败项：" + value);
                Log($"结束：已移走 {Deleted.Count} 项，已保留 {Retained.Count} 项，失败 {Failed.Count} 项");
            }
            catch (Exception error) { Failed.Add("卸载记录未能完整写入：" + error.Message); }
        }
    }
}

internal static class NativeUninstallFiles
{
    internal static string Safe(string path) => PathSafety.RejectLinks(UninstallEnvironment.Normalize(path));
    internal static FileAttributes? Attributes(string path)
    {
        Safe(path);
        try { return File.GetAttributes(path); }
        catch (FileNotFoundException) { return null; }
        catch (DirectoryNotFoundException) { return null; }
    }
    internal static byte[] ReadBounded(string path, long maximum)
    {
        path = Safe(path);
        var metadata = new FileInfo(path);
        if (!metadata.Exists || metadata.Length > maximum) throw new IOException("文件缺失或超过允许大小：" + path);
        using var stream = DurableUninstallRecovery.OpenExactFile(path, deleteAccess: false);
        if (stream.Length > maximum) throw new IOException("文件在读取前超过允许大小。");
        using var memory = new MemoryStream(); stream.CopyTo(memory); return memory.ToArray();
    }
    internal static string Hash(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    internal static string HashFile(string path)
    {
        path = Safe(path);
        var metadata = new FileInfo(path);
        if (!metadata.Exists || metadata.Length > NativeUninstallEngine.MaximumFileBytes)
            throw new IOException("文件缺失或超过 300MiB，仅检查元数据，未读取：" + path);
        using var stream = DurableUninstallRecovery.OpenExactFile(path, deleteAccess: false);
        if (stream.Length > NativeUninstallEngine.MaximumFileBytes) throw new IOException("文件大小已变化，未读取。");
        return Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
    }
    internal static JsonDocument Json(byte[] bytes) => JsonDocument.Parse(Encoding.UTF8.GetString(bytes).TrimStart('\uFEFF'));
    internal static void UniqueObject(JsonElement value, string label)
    {
        if (value.ValueKind != JsonValueKind.Object
            || value.EnumerateObject().Select(item => item.Name).Distinct(StringComparer.Ordinal).Count() != value.EnumerateObject().Count())
            throw new InvalidDataException(label + "必须是无重复字段的对象。");
    }
    internal static string String(JsonElement value, string name)
    {
        if (!value.TryGetProperty(name, out var property) || property.ValueKind != JsonValueKind.String
            || string.IsNullOrWhiteSpace(property.GetString())) throw new InvalidDataException("缺少有效字段：" + name);
        return property.GetString()!;
    }
    internal static void ValidateTree(string path)
    {
        var pending = new Stack<string>(); pending.Push(Safe(path));
        var count = 0;
        while (pending.Count != 0)
        {
            if (++count > 1000000) throw new IOException("所选数据目录条目过多，未继续清理。");
            var current = Safe(pending.Pop());
            if (Attributes(current) is not { } attributes) continue;
            if (attributes.HasFlag(FileAttributes.ReparsePoint)) throw new IOException("所选清理范围包含重解析点。");
            if (attributes.HasFlag(FileAttributes.Directory))
                foreach (var child in Directory.EnumerateFileSystemEntries(current)) pending.Push(child);
            else if (new FileInfo(current).Length > NativeUninstallEngine.MaximumFileBytes)
                throw new IOException("所选清理范围包含超过 300MiB 的文件，仅检查元数据，未读取。");
        }
    }

    internal sealed record FileSnapshot(long Bytes, string Hash);
    internal sealed record TreeSnapshot(bool Directory, IReadOnlyDictionary<string, FileSnapshot> Files, IReadOnlyList<string> Directories)
    {
        internal void Verify(string destination)
        {
            var after = Snapshot(destination);
            if (Directory != after.Directory || !Directories.Order().SequenceEqual(after.Directories.Order())
                || Files.Count != after.Files.Count || Files.Any(item => !after.Files.TryGetValue(item.Key, out var other) || other != item.Value))
                throw new IOException("持久恢复副本未通过完整字节/空目录核对，未登记成功。");
        }
    }
    internal static TreeSnapshot Snapshot(string path)
    {
        path = Safe(path); ValidateTree(path);
        var attributes = Attributes(path) ?? throw new FileNotFoundException("待移走文件已消失。", path);
        if (!attributes.HasFlag(FileAttributes.Directory))
            return new TreeSnapshot(false, new Dictionary<string, FileSnapshot> { [""] = new(new FileInfo(path).Length, HashFile(path)) }, Array.Empty<string>());
        var files = new Dictionary<string, FileSnapshot>(StringComparer.OrdinalIgnoreCase);
        var directories = new List<string>();
        var pending = new Stack<string>(); pending.Push(path);
        while (pending.Count != 0)
        {
            var directory = Safe(pending.Pop()); directories.Add(Path.GetRelativePath(path, directory));
            foreach (var child in Directory.EnumerateFileSystemEntries(directory))
            {
                Safe(child);
                var childAttributes = Attributes(child) ?? throw new IOException("清理目录在核对时变化。");
                if (childAttributes.HasFlag(FileAttributes.Directory)) pending.Push(child);
                else files.Add(Path.GetRelativePath(path, child), new FileSnapshot(new FileInfo(child).Length, HashFile(child)));
            }
        }
        return new TreeSnapshot(true, files, directories);
    }
}
