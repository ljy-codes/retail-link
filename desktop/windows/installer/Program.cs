using System.Diagnostics;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Threading;
using Microsoft.Win32;

namespace RetailLink.Setup;

internal static class Program
{
    private const string DisplayName = "零售通";
    private const string Publisher = "零售通";
    private const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\RetailLink";
    private const string ApplicationExecutable = "零售通.exe";
    private const long FreeSpaceReserve = 64L * 1024 * 1024;

    [STAThread]
    private static int Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        using var installerMutex = new Mutex(true, @"Local\RetailLink.Setup", out var ownsInstaller);
        if (!ownsInstaller) return 3;
        try
        {
            var options = Options.Parse(args);
            if (options.ShowHelp)
            {
                var installerName = Path.GetFileName(Environment.ProcessPath) ?? "零售通-setup.exe";
                MessageBox.Show(
                    "零售通 Windows 安装程序\n\n" +
                    "双击打开时可选安装位置、启动和快捷方式。\n\n" +
                    $"{installerName} /silent [/install-dir <目录>] [/start] [/desktop-shortcut]\n" +
                    $"{installerName} /verify-only\n" +
                    $"{installerName} /no-registry /no-shortcuts",
                    "零售通安装程序", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return 0;
            }
            if (!options.Silent)
            {
                Application.Run(new InstallForm(options));
                return Environment.ExitCode;
            }

            var result = Install(options);
            if (options.LaunchAfterInstall && !options.VerifyOnly)
            {
                LaunchApplication(result.InstallDirectory);
            }
            return 0;
        }
        catch (Exception error)
        {
            WriteInstallerLog(error);
            if (args.Contains("/silent", StringComparer.OrdinalIgnoreCase)
                || args.Contains("--silent", StringComparer.OrdinalIgnoreCase))
            {
                try
                {
                    Console.Error.WriteLine(error);
                }
                catch
                {
                    // A windowed process may not own a console.
                }
            }
            else
            {
                MessageBox.Show(error.Message, "零售通安装未完成",
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            return 1;
        }
    }

    internal static InstallResult Install(Options options, IProgress<string>? progress = null)
    {
        // Read-only identity preflight precedes extraction or publication. A
        // changed installation path must carry the exact marker the user saw.
        var association = options.VerifyOnly ? null : InspectDataAssociation(options.InstallDirectory)
            .Prepare(options.DataReassociationHash);
        using var payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip")
            ?? throw new InvalidOperationException("安装包载荷缺失，请重新下载完整安装程序。");

        var payloadBytes = EstimatePayloadBytes(payload);
        var installDirectory = options.VerifyOnly
            ? Path.Combine(Path.GetTempPath(), $"RetailLink-Verify-{Guid.NewGuid():N}")
            : ValidateInstallDirectory(options.InstallDirectory, payloadBytes);
        var registered = RegisteredInstallDirectory();
        if (!options.VerifyOnly && !string.IsNullOrWhiteSpace(registered) && Directory.Exists(registered))
        {
            throw new InvalidOperationException(
                $"零售通已安装在：{registered}\n\n本期只支持全新安装。请先在 Windows 设置中卸载旧应用，再重新安装。");
        }

        if (!options.VerifyOnly) EnsureApplicationStopped(installDirectory, Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), DisplayName));
        payload.Position = 0;
        var parent = Path.GetDirectoryName(installDirectory)
            ?? throw new InvalidOperationException("安装目录无效。");
        var staging = Path.Combine(parent, $".零售通-安装-{Guid.NewGuid():N}");
        var published = false;
        var registrationStarted = false;
        var shortcutBackups = new Dictionary<string, byte[]?>();
        var registryBefore = CaptureRegistration();
        try
        {
            progress?.Report("正在解压内置运行环境…");
            Directory.CreateDirectory(staging);
            ExtractPayload(payload, staging);
            VerifyPayload(staging);
            var metadata = ReadMetadata(staging);
            if (options.VerifyOnly)
            {
                TryDeleteTree(staging);
                return new InstallResult(installDirectory, metadata.GetValueOrDefault("version", ""));
            }

            RetryIo("写入安装清单", () => WriteInstallManifest(staging, metadata, installDirectory));
            association?.ValidateUnchanged();
            foreach (var shortcut in new[] { options.CreateStartMenuShortcut ? StartMenuShortcut() : "", options.CreateDesktopShortcut ? DesktopShortcut() : "" }.Where(value => value.Length > 0))
            {
                InstallDirectoryGuard.ValidatePathChain(shortcut);
                if (File.Exists(shortcut) && new FileInfo(shortcut).Length > 314572800)
                    throw new InvalidOperationException("同名快捷方式大小异常，请自行检查。");
                shortcutBackups[shortcut] = File.Exists(shortcut) ? File.ReadAllBytes(shortcut) : null;
            }

            InstallDirectoryGuard.ValidatePathChain(installDirectory);
            if (Directory.Exists(installDirectory))
            {
                if (Directory.EnumerateFileSystemEntries(installDirectory).Any())
                {
                    throw new InvalidOperationException(
                        $"安装位置非空，本期只支持全新安装：{installDirectory}\n\n请选择空目录，或先卸载该目录中的零售通。");
                }
                RetryIo("清理目标安装目录", () => Directory.Delete(installDirectory));
            }
            RetryIo("发布安装文件", () => Directory.Move(staging, installDirectory));
            published = true;
            progress?.Report("正在创建快捷方式并登记卸载入口…");
            RetryIo("创建快捷方式", () => ApplyShortcutChoices(installDirectory, options));
            if (!options.NoRegistry)
            {
                registrationStarted = true;
                RetryIo("登记卸载入口", () => RegisterUninstall(installDirectory, metadata));
            }
            // This is the final commit action. It backs up the original marker
            // before an atomic replacement; business data never moves.
            association?.Apply();
            return new InstallResult(installDirectory, metadata.GetValueOrDefault("version", ""));
        }
        catch (Exception error)
        {
            if (published)
            {
                var cleanupErrors = new List<Exception>();
                try { association?.Rollback(); }
                catch (Exception cleanupError) { cleanupErrors.Add(cleanupError); }
                foreach (var backup in shortcutBackups)
                {
                    try { InstallDirectoryGuard.ValidatePathChain(backup.Key); if (backup.Value is null) File.Delete(backup.Key); else File.WriteAllBytes(backup.Key, backup.Value); }
                    catch (Exception cleanupError) { cleanupErrors.Add(cleanupError); }
                }
                try { if (registrationStarted) RestoreRegistration(registryBefore); }
                catch (Exception cleanupError) { cleanupErrors.Add(cleanupError); }
                try { RetryIo("收回安装文件", () => RollbackPublishedFiles(installDirectory)); }
                catch (Exception cleanupError) { cleanupErrors.Add(cleanupError); }
                if (cleanupErrors.Count > 0)
                {
                    cleanupErrors.Insert(0, error);
                    throw new InvalidOperationException($"{error.Message}\n\n部分安装变更未能收回，请检查：{installDirectory}。未知或修改过的文件已保留，详细原因见诊断日志。", new AggregateException(cleanupErrors));
                }
            }
            TryDeleteTree(staging);
            throw;
        }
    }

    private static InstallDataAssociationSnapshot InspectDataAssociation(string installDirectory) =>
        InstallDataAssociation.Inspect(installDirectory,
            Assembly.GetExecutingAssembly().GetName().Version?.ToString(3) ?? "",
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), DisplayName),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), DisplayName, "安装恢复"));

    internal static ForceReinstallPlan PlanForceReinstall(string installDirectory)
    {
        var target = InstallDataAssociation.SafePath(installDirectory.Trim());
        InstallDirectoryGuard.ValidateProtectedTarget(target);
        if (File.Exists(target)) throw new IOException("安装位置是一个文件，请选择文件夹。");
        var data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), DisplayName);
        var registered = RegisteredInstallDirectory();
        var programs = new[] {target, registered}.Where(p => !string.IsNullOrWhiteSpace(p)).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
        foreach (var program in programs)
        {
            InstallDataAssociation.SafePath(program);
            InstallDirectoryGuard.ValidateProtectedTarget(program);
            if (!Directory.Exists(program) || !Directory.EnumerateFileSystemEntries(program).Any()) continue;
            // A selected unrelated folder is never moved merely to make room.
            var exe = Path.Combine(program, ApplicationExecutable);
            if (!File.Exists(exe)) throw new IOException("该文件夹包含其他文件，无法识别为零售通安装目录，请选择空目录：" + program);
            InstallDirectoryGuard.ValidatePathChain(exe);
            if (new FileInfo(exe).Length > 314572800) throw new IOException("原程序文件过大，请选择空目录并保留原文件。");
            var info = FileVersionInfo.GetVersionInfo(exe);
            if (info.ProductName != DisplayName) throw new IOException("安装目录中的程序身份无法确认，请另选空目录：" + program);
        }
        return new ForceReinstallPlan(target, string.IsNullOrWhiteSpace(registered) ? null : registered,
            programs.Append(data));
    }

    internal static InstallResult ForceReinstall(Options options, ForceReinstallPlan confirmedPlan, IProgress<string>? progress = null)
    {
        if (options.VerifyOnly) throw new InvalidOperationException("验证模式不能强制重装。");
        if (!InstallDataAssociation.SamePath(options.InstallDirectory.Trim(), confirmedPlan.InstallDirectory))
            throw new InvalidOperationException("安装位置已改变，请重新确认。");
        var current = PlanForceReinstall(options.InstallDirectory);
        if (!string.Equals(current.RegisteredDirectory, confirmedPlan.RegisteredDirectory, StringComparison.OrdinalIgnoreCase) ||
            !current.Backups.Select(p => p.DataDirectory).SequenceEqual(confirmedPlan.Backups.Select(p => p.DataDirectory), StringComparer.OrdinalIgnoreCase))
            throw new InvalidOperationException("安装或资料位置已变化，请重新确认强制重装。");
        // Validate package completeness before closing anything or moving old files.
        Install(new Options { VerifyOnly = true, NoRegistry = true, LaunchAfterInstall = false }, progress);
        try
        {
            progress?.Report("正在关闭零售通并保留旧资料…");
            CloseOwnedForForceReinstall(confirmedPlan);
            confirmedPlan.PreserveAfterApplicationClosed();
            return Install(options, progress);
        }
        catch (Exception original)
        {
            try { confirmedPlan.Rollback(); }
            catch (Exception rollback)
            { throw new AggregateException("强制重装未完成。部分文件未能放回，请保留以下备份：\n" + string.Join("\n", confirmedPlan.Backups.Select(p => p.BackupDirectory)), original, rollback); }
            throw new InvalidOperationException("强制重装未完成，已恢复原程序与资料。\n" + original.Message, original);
        }
    }

    private static void CloseOwnedForForceReinstall(ForceReinstallPlan plan)
    {
        var roots = new[] {plan.InstallDirectory, plan.RegisteredDirectory}.Where(p => !string.IsNullOrWhiteSpace(p))
            .Select(p => Path.GetFullPath(p!).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar).ToArray();
        foreach (var process in Process.GetProcesses())
        {
            using (process)
            {
                if (process.Id == Environment.ProcessId) continue;
                string? path; long started;
                try { path = process.MainModule?.FileName; started = process.StartTime.ToUniversalTime().Ticks; }
                catch { continue; }
                if (path is null || !roots.Any(root => path.StartsWith(root, StringComparison.OrdinalIgnoreCase))) continue;
                if (Path.GetFileName(path) == ApplicationExecutable)
                { process.CloseMainWindow(); if (process.WaitForExit(8000)) continue; }
                if (process.HasExited) continue;
                if (process.StartTime.ToUniversalTime().Ticks != started ||
                    !string.Equals(process.MainModule?.FileName, path, StringComparison.OrdinalIgnoreCase))
                    throw new IOException("进程身份已变化，未结束未知进程。");
                process.Kill(entireProcessTree: true);
                if (!process.WaitForExit(8000)) throw new IOException("零售通进程未能退出，请关闭后再重试。");
            }
        }
    }

    internal static (bool RequiresConfirmation, string OldLocation, string NewLocation,
        string MarkerSha256, string BackupDirectory) InspectDataForInstall(string installDirectory)
    {
        var snapshot = InspectDataAssociation(installDirectory);
        return (snapshot.RequiresReassociation, snapshot.OldInstallDirectory, snapshot.NewInstallDirectory,
            snapshot.MarkerSha256, snapshot.BackupDirectory);
    }

    internal static string ValidateInstallDirectory(string value, long requiredBytes, bool probe = true)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            throw new InvalidOperationException("请选择安装位置。");
        }
        value = Environment.ExpandEnvironmentVariables(value.Trim());
        if (!Path.IsPathFullyQualified(value) || value.StartsWith(@"\\") || value.StartsWith(@"\\?\")
            || value.Length < 3 || value[1] != ':' || value[2] != '\\' || value[2..].Contains(':'))
            throw new InvalidOperationException("请输入本机磁盘上的完整目录路径，例如 D:\\应用\\零售通。");
        var full = Path.TrimEndingDirectorySeparator(Path.GetFullPath(value));
        InstallDirectoryGuard.ValidatePathChain(full);
        InstallDirectoryGuard.ValidateProtectedTarget(full);
        InstallDirectoryGuard.ValidateExistingDirectory(full);
        var root = Path.GetPathRoot(full)?.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        if (string.IsNullOrWhiteSpace(root)
            || string.Equals(full.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar),
                root, StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException("不能把磁盘根目录作为安装位置，请选择子目录。");
        }
        if (File.Exists(full))
        {
            throw new InvalidOperationException("所选安装位置是一个文件，请选择目录。");
        }
        if (Directory.Exists(full)
            && File.GetAttributes(full).HasFlag(FileAttributes.ReparsePoint))
        {
            throw new InvalidOperationException("所选安装目录是链接或重解析目录，请选择普通目录。");
        }

        var parent = Path.GetDirectoryName(full)
            ?? throw new InvalidOperationException("安装目录无效。");
        if (probe)
        {
          try
          {
            Directory.CreateDirectory(parent);
        }
          catch (Exception error)
        {
            throw new InvalidOperationException($"无法创建安装位置：{error.Message}", error);
        }

        var probePath = Path.Combine(parent, $".零售通-写入检查-{Guid.NewGuid():N}.tmp");
        try
        {
            using var stream = new FileStream(
                probePath, FileMode.CreateNew, FileAccess.Write, FileShare.None, 4096,
                FileOptions.DeleteOnClose);
            stream.WriteByte(1);
        }
        catch (Exception error)
        {
            throw new InvalidOperationException(
                $"所选目录不可写，请选择当前用户可写的安装位置：{parent}", error);
        }

        try
        {
            InstallDirectoryGuard.VerifySiblingDirectoryRename(parent);
            InstallDirectoryGuard.ValidateExistingDirectory(full);
        }
        catch (InvalidOperationException)
        {
            throw;
        }
        catch (Exception error)
        {
            throw new InvalidOperationException(
                $"安装位置安全检查失败：{full}\n\n" +
                $"原因：{error.Message}\n\n" +
                "请关闭占用该目录的程序，或选择其他目录。",
                error);
        }
        }

        var driveRoot = Path.GetPathRoot(full);
        if (!string.IsNullOrWhiteSpace(driveRoot))
        {
            var drive = new DriveInfo(driveRoot);
            if (!drive.IsReady)
            {
                throw new InvalidOperationException("所选安装磁盘当前不可用。");
            }
            var needed = Math.Max(0, requiredBytes) + FreeSpaceReserve;
            if (drive.AvailableFreeSpace < needed)
            {
                throw new InvalidOperationException(
                    $"安装空间不足。预计需要至少 {FormatBytes(needed)}，当前可用 {FormatBytes(drive.AvailableFreeSpace)}。");
            }
        }
        return full;
    }

    internal static void LaunchApplication(string installDirectory)
    {
        var executable = Path.Combine(installDirectory, ApplicationExecutable);
        if (!File.Exists(executable))
        {
            throw new InvalidOperationException("安装目录中未找到零售通程序，无法启动。");
        }
        Process.Start(new ProcessStartInfo(executable)
        {
            WorkingDirectory = installDirectory,
            UseShellExecute = true,
        });
    }

    internal static string RegisteredInstallDirectory()
    {
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(UninstallKey, writable: false);
            var saved = key?.GetValue("InstallLocation") as string;
            if (!string.IsNullOrWhiteSpace(saved))
            {
                return Path.GetFullPath(Environment.ExpandEnvironmentVariables(saved));
            }
        }
        catch
        {
            // A broken legacy registration must not block a normal install.
        }
        return "";
    }

    internal static string ExistingInstallDirectory() => ExistingInstallDirectory(
        RegisteredInstallDirectory(),
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), DisplayName),
        Assembly.GetExecutingAssembly().GetName().Version?.ToString(3) ?? "",
        DefaultInstallDirectory());

    // Explicit inputs keep the read-only default selection testable without touching HKCU.
    internal static string ExistingInstallDirectory(string registeredDirectory, string dataDirectory,
        string expectedVersion, string fallbackDirectory)
    {
        if (!string.IsNullOrWhiteSpace(registeredDirectory)) return registeredDirectory;
        return OwnedReinstallDirectory(dataDirectory, expectedVersion) ?? fallbackDirectory;
    }

    private static string? OwnedReinstallDirectory(string dataDirectory, string expectedVersion)
    {
        try
        {
            if (string.IsNullOrWhiteSpace(expectedVersion)) return null;
            var data = IdentityPath(dataDirectory);
            InstallDirectoryGuard.ValidatePathChain(data);
            if (!Directory.Exists(data)) return null;
            var marker = Path.Combine(data, "desktop-install.json");
            InstallDirectoryGuard.ValidatePathChain(marker);
            if (!File.Exists(marker) || new FileInfo(marker).Length > 65536) return null;
            using var markerStream = new FileStream(marker, FileMode.Open, FileAccess.Read, FileShare.Read);
            if (markerStream.Length > 65536) return null;
            using var document = JsonDocument.Parse(markerStream);
            var identity = document.RootElement;
            static string Field(JsonElement root, string name) =>
                root.ValueKind == JsonValueKind.Object && root.TryGetProperty(name, out var value)
                    && value.ValueKind == JsonValueKind.String
                    ? value.GetString() ?? "" : throw new InvalidDataException("应用归属字段不完整。");
            if (Field(identity, "name") != DisplayName || Field(identity, "platform") != "windows"
                || Field(identity, "version") != expectedVersion
                || !SamePath(IdentityPath(Field(identity, "dataLocation")), data)) return null;
            var target = IdentityPath(Field(identity, "installLocation"));
            static bool Within(string child, string parent) => SamePath(child, parent)
                || child.StartsWith(Path.TrimEndingDirectorySeparator(parent) + Path.DirectorySeparatorChar,
                    StringComparison.OrdinalIgnoreCase);
            if (Within(target, data) || Within(data, target)) return null;
            // No filesystem mutation while opening the installer. The existing install
            // preflight repeats this check and probes write/rename capability on Install.
            return ValidateInstallDirectory(target, 0, probe: false);
        }
        catch
        {
            // Unknown, invalid, inaccessible or differently owned Data is never adopted.
            return null;
        }
    }

    private static string IdentityPath(string value)
    {
        if (string.IsNullOrWhiteSpace(value) || value != value.Trim() || value.Length < 3
            || !char.IsAsciiLetter(value[0]) || value[1] != ':' || value[2] != '\\'
            || !Path.IsPathFullyQualified(value) || value[2..].Contains(':'))
            throw new InvalidDataException("应用归属路径不是完整的本机磁盘路径。");
        return Path.TrimEndingDirectorySeparator(Path.GetFullPath(value));
    }

    internal static string DefaultInstallDirectory() => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "Programs",
        DisplayName);

    private static void ApplyShortcutChoices(string installDirectory, Options options)
    {
        var startMenu = StartMenuShortcut();
        var desktop = DesktopShortcut();
        if (options.CreateStartMenuShortcut)
        {
            CreateShortcut(startMenu, installDirectory);
        }
        if (options.CreateDesktopShortcut)
        {
            CreateShortcut(desktop, installDirectory);
        }
    }

    private static void EnsureApplicationStopped(string installDirectory, string dataDirectory)
    {
        var roots = new[] { installDirectory, dataDirectory }
            .Where(value => !string.IsNullOrWhiteSpace(value))
            .Select(value => Path.GetFullPath(value).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar)
            .ToArray();
        var offenders = new List<string>();
        foreach (var process in Process.GetProcesses())
        {
            try
            {
                var path = process.MainModule?.FileName;
                if (string.IsNullOrEmpty(path)) continue;
                var inTree = roots.Any(root => path.StartsWith(root, StringComparison.OrdinalIgnoreCase));
                var isApp = string.Equals(Path.GetFileNameWithoutExtension(path), DisplayName,
                    StringComparison.OrdinalIgnoreCase);
                if (inTree || isApp) offenders.Add($"{process.ProcessName}（PID {process.Id}）");
            }
            catch
            {
                // Access-denied for protected system processes is expected.
            }
            finally
            {
                process.Dispose();
            }
        }
        if (offenders.Count == 0) return;
        throw new InvalidOperationException(
            "零售通或其后台进程仍在运行，安装无法替换文件。\n\n仍在运行：" + string.Join("、", offenders.Distinct())
            + "\n\n请先退出零售通（必要时在任务管理器中结束以上进程），再重新安装。");
    }

    private static long EstimatePayloadBytes(Stream payload)
    {
        if (!payload.CanSeek)
        {
            return 0;
        }
        var original = payload.Position;
        try
        {
            using var archive = new ZipArchive(payload, ZipArchiveMode.Read, leaveOpen: true);
            return archive.Entries.Sum(entry => Math.Max(0, entry.Length));
        }
        finally
        {
            payload.Position = original;
        }
    }

    private static void ExtractPayload(Stream payload, string destination)
    {
        using var archive = new ZipArchive(payload, ZipArchiveMode.Read, leaveOpen: true);
        var root = Path.GetFullPath(destination) + Path.DirectorySeparatorChar;
        foreach (var entry in archive.Entries)
        {
            var target = Path.GetFullPath(Path.Combine(destination, entry.FullName));
            if (!target.StartsWith(root, StringComparison.OrdinalIgnoreCase))
            {
                throw new InvalidDataException("安装包包含不安全路径。");
            }
            if (string.IsNullOrEmpty(entry.Name))
            {
                Directory.CreateDirectory(target);
                continue;
            }
            Directory.CreateDirectory(Path.GetDirectoryName(target)!);
            RetryIo("解压安装文件", () => entry.ExtractToFile(target, overwrite: true));
        }
    }

    private static void VerifyPayload(string directory)
    {
        foreach (var relative in new[]
                 {
                     ApplicationExecutable,
                     Path.Combine("runtime", "python.exe"),
                     Path.Combine("app", "server.py"),
                     Path.Combine("app", "backend", "analyzer.py"),
                     Path.Combine("app", "web", "index.html"),
                     Path.Combine("app", "使用说明.html"),
                     Path.Combine("app", "版本.json"),
                 })
        {
            if (!File.Exists(Path.Combine(directory, relative)))
            {
                throw new InvalidDataException($"安装包缺少必要文件：{relative}");
            }
        }
    }

    private static Dictionary<string, string> ReadMetadata(string directory)
    {
        var path = Path.Combine(directory, "app", "版本.json");
        using var document = JsonDocument.Parse(File.ReadAllText(path, Encoding.UTF8));
        var metadata = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var property in document.RootElement.EnumerateObject())
        {
            if (property.Value.ValueKind == JsonValueKind.String)
            {
                metadata[property.Name] = property.Value.GetString() ?? "";
            }
        }
        if (!metadata.TryGetValue("version", out var version)
            || !Version.TryParse(version, out _))
        {
            throw new InvalidDataException("应用版本信息无效。");
        }
        if (metadata.GetValueOrDefault("name") != DisplayName || metadata.GetValueOrDefault("platform") != "windows"
            || version != Assembly.GetExecutingAssembly().GetName().Version?.ToString(3))
            throw new InvalidDataException("载荷名称、平台或版本与安装程序不匹配。");
        return metadata;
    }

    private static void RegisterUninstall(string installDirectory, Dictionary<string, string> metadata)
    {
        var executable = Path.Combine(installDirectory, ApplicationExecutable);
        if (!File.Exists(executable))
        {
            throw new InvalidOperationException("原生应用及卸载入口缺失，安装已中止。");
        }
        var manifest = Path.Combine(installDirectory, "install-manifest.json");
        var uninstall = UninstallCommand(installDirectory);
        using var key = Registry.CurrentUser.CreateSubKey(UninstallKey, writable: true)
            ?? throw new InvalidOperationException("无法写入当前用户卸载信息。");
        key.SetValue("DisplayName", DisplayName, RegistryValueKind.String);
        key.SetValue("DisplayVersion", metadata.GetValueOrDefault("version", ""), RegistryValueKind.String);
        key.SetValue("Publisher", Publisher, RegistryValueKind.String);
        key.SetValue("DisplayIcon", $"\"{executable}\",0", RegistryValueKind.String);
        key.SetValue("InstallLocation", installDirectory, RegistryValueKind.String);
        key.SetValue("InstallManifest", manifest, RegistryValueKind.String);
        key.SetValue("InstallManifestSha256", Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(manifest))).ToLowerInvariant(), RegistryValueKind.String);
        key.SetValue("UninstallString", uninstall, RegistryValueKind.String);
        key.DeleteValue("QuietUninstallString", throwOnMissingValue: false);
        key.SetValue("NoModify", 1, RegistryValueKind.DWord);
        key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
        key.SetValue("EstimatedSize", DirectorySizeKb(installDirectory), RegistryValueKind.DWord);
    }

    internal static string UninstallCommand(string installDirectory) =>
        $"\"{Path.Combine(installDirectory, ApplicationExecutable)}\" --uninstall";

    private static string WriteInstallManifest(string installDirectory, Dictionary<string, string> metadata, string? finalDirectory = null)
    {
        var root = Path.GetFullPath(installDirectory).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        var files = new List<object>();
        foreach (var path in Directory.EnumerateFiles(installDirectory, "*", SearchOption.AllDirectories)
                     .OrderBy(value => value, StringComparer.OrdinalIgnoreCase))
        {
            var relative = Path.GetRelativePath(installDirectory, path).Replace('\\', '/');
            if (string.Equals(relative, "install-manifest.json", StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }
            if (IsLink(path))
            {
                throw new InvalidOperationException($"安装目录包含链接文件，已中止：{relative}");
            }
            var hash = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))).ToLowerInvariant();
            files.Add(new { path = relative, bytes = new FileInfo(path).Length, sha256 = hash });
        }
        var manifest = new
        {
            schemaVersion = 1,
            name = DisplayName,
            version = metadata.GetValueOrDefault("version", ""),
            installLocation = finalDirectory ?? installDirectory,
            files,
        };
        var target = Path.Combine(installDirectory, "install-manifest.json");
        File.WriteAllText(target, JsonSerializer.Serialize(manifest, new JsonSerializerOptions { WriteIndented = true }),
            new UTF8Encoding(false));
        return target;
    }

    private static bool IsLink(string path)
    {
        try
        {
            return (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0;
        }
        catch
        {
            return true;
        }
    }

    private static int DirectorySizeKb(string directory)
    {
        var bytes = new DirectoryInfo(directory).EnumerateFiles("*", SearchOption.AllDirectories)
            .Sum(file => file.Length);
        return Math.Max(1, (int)Math.Min(int.MaxValue, bytes / 1024));
    }

    private static void CreateShortcut(string path, string installDirectory)
    {
        InstallDirectoryGuard.ValidatePathChain(path);
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var type = Type.GetTypeFromProgID("WScript.Shell")
            ?? throw new InvalidOperationException("无法创建快捷方式。");
        dynamic shell = Activator.CreateInstance(type)!;
        dynamic shortcut = shell.CreateShortcut(path);
        if (File.Exists(path) && !SamePath((string)shortcut.TargetPath, Path.Combine(installDirectory, ApplicationExecutable)))
            throw new InvalidOperationException($"同名快捷方式已被其他位置使用，请先自行处理：{path}");
        shortcut.TargetPath = Path.Combine(installDirectory, ApplicationExecutable);
        shortcut.WorkingDirectory = installDirectory;
        shortcut.IconLocation = Path.Combine(installDirectory, ApplicationExecutable) + ",0";
        shortcut.Description = "零售通本地经营工作空间";
        shortcut.Save();
    }

    private sealed record RegistrationSnapshot(bool Existed, Dictionary<string, (object Value, RegistryValueKind Kind)> Values);

    private static RegistrationSnapshot CaptureRegistration()
    {
        using var key = Registry.CurrentUser.OpenSubKey(UninstallKey);
        return new RegistrationSnapshot(key is not null, key?.GetValueNames().ToDictionary(name => name,
            name => (key.GetValue(name, null, RegistryValueOptions.DoNotExpandEnvironmentNames)!, key.GetValueKind(name)), StringComparer.OrdinalIgnoreCase) ?? new());
    }

    private static bool EqualRegistryValue(object left, object right) => left switch
    {
        byte[] bytes when right is byte[] other => bytes.SequenceEqual(other),
        string[] strings when right is string[] other => strings.SequenceEqual(other),
        _ => left.Equals(right),
    };

    private static void RestoreRegistration(RegistrationSnapshot before)
    {
        var current = CaptureRegistration();
        if (before.Existed == current.Existed && before.Values.Count == current.Values.Count
            && before.Values.All(pair => current.Values.TryGetValue(pair.Key, out var value)
                && pair.Value.Kind == value.Kind && EqualRegistryValue(pair.Value.Value, value.Value))) return;
        if (!before.Existed)
        {
            using (var key = Registry.CurrentUser.OpenSubKey(UninstallKey))
                if (key?.SubKeyCount > 0) throw new IOException("卸载登记出现额外子项，已保留供检查。");
            Registry.CurrentUser.DeleteSubKey(UninstallKey, throwOnMissingSubKey: false);
            return;
        }
        // Restore values in place: deleting the original key loses its ACL and subkeys.
        using var existing = Registry.CurrentUser.OpenSubKey(UninstallKey, writable: true)
            ?? throw new IOException("原有卸载登记已不存在，无法原位恢复。");
        foreach (var name in existing.GetValueNames())
            if (!before.Values.ContainsKey(name)) existing.DeleteValue(name, throwOnMissingValue: false);
        foreach (var entry in before.Values) existing.SetValue(entry.Key, entry.Value.Value, entry.Value.Kind);
    }

    private static void RollbackPublishedFiles(string directory)
    {
        InstallDirectoryGuard.ValidatePathChain(directory);
        var manifest = Path.Combine(directory, "install-manifest.json");
        using var document = JsonDocument.Parse(File.ReadAllText(manifest));
        var parents = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var file in document.RootElement.GetProperty("files").EnumerateArray())
        {
            var target = Path.GetFullPath(Path.Combine(directory, file.GetProperty("path").GetString()!));
            if (!target.StartsWith(directory + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("收回安装文件时检测到越界路径。");
            InstallDirectoryGuard.ValidatePathChain(target);
            if (File.Exists(target) && new FileInfo(target).Length <= 314572800 && Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(target))).Equals(file.GetProperty("sha256").GetString(), StringComparison.OrdinalIgnoreCase))
                File.Delete(target);
            for (var parent = Path.GetDirectoryName(target); parent is not null && parent.StartsWith(directory, StringComparison.OrdinalIgnoreCase); parent = Path.GetDirectoryName(parent))
                parents.Add(parent);
        }
        foreach (var parent in parents.OrderByDescending(value => value.Length))
            if (!SamePath(parent, directory) && Directory.Exists(parent) && !Directory.EnumerateFileSystemEntries(parent).Any()) Directory.Delete(parent);
        if (Directory.EnumerateFileSystemEntries(directory).Any(path => !SamePath(path, manifest)))
            throw new IOException("目录中有未知、修改过或被占用的文件，安装清单已保留。");
        File.Delete(manifest);
        Directory.Delete(directory);
    }

    private static string StartMenuShortcut() => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.StartMenu), "Programs", $"{DisplayName}.lnk");

    private static string DesktopShortcut() => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), $"{DisplayName}.lnk");

    private static void TryDelete(string path)
    {
        try
        {
            File.Delete(path);
        }
        catch
        {
            // A stale shortcut can be replaced on the next successful install.
        }
    }

    private static bool SamePath(string left, string right) => string.Equals(
        Path.GetFullPath(left).TrimEnd(Path.DirectorySeparatorChar),
        Path.GetFullPath(right).TrimEnd(Path.DirectorySeparatorChar),
        StringComparison.OrdinalIgnoreCase);

    private static string FormatBytes(long bytes) => bytes >= 1024L * 1024 * 1024
        ? $"{bytes / 1024d / 1024 / 1024:0.0} GB"
        : $"{Math.Max(1, bytes / 1024d / 1024):0} MB";

    internal static string InstallerLogPath() => Path.Combine(
        Path.GetTempPath(), "RetailLink-Setup.log");

    internal static void WriteInstallerLog(Exception error)
    {
        try
        {
            File.AppendAllText(
                InstallerLogPath(),
                $"[{DateTimeOffset.Now:O}] {error}{Environment.NewLine}",
                new UTF8Encoding(false));
        }
        catch
        {
            // The user-facing error remains available if the temp folder is read-only.
        }
    }

    /// <summary>Retries a file action that an antivirus scanner or slow handle may briefly lock.</summary>
    internal static void RetryIo(string description, Action action) =>
        RetryIo(description, () => { action(); return true; });

    internal static T RetryIo<T>(string description, Func<T> action)
    {
        const int attempts = 12;
        for (var attempt = 0; ; attempt++)
        {
            try
            {
                return action();
            }
            catch (Exception error) when (attempt < attempts - 1
                && (error is IOException || error is UnauthorizedAccessException))
            {
                Thread.Sleep(Math.Min(1200, 150 + attempt * 120));
            }
            catch (Exception error) when (error is IOException || error is UnauthorizedAccessException)
            {
                throw new IOException($"{description}失败：{error.Message}", error);
            }
        }
    }

    private static void TryDeleteTree(string directory)
    {
        if (!Directory.Exists(directory)) return;
        for (var attempt = 0; attempt < 12; attempt++)
        {
            try { Directory.Delete(directory, recursive: true); return; }
            catch (Exception error) when (error is IOException || error is UnauthorizedAccessException)
            {
                if (attempt == 11) return;
                Thread.Sleep(Math.Min(1200, 150 + attempt * 120));
            }
        }
    }

    internal static bool IsSharingViolation(Exception? error)
    {
        for (var current = error; current is not null; current = current.InnerException)
        {
            if (current is IOException && (current.HResult & 0xFFFF) == 32) return true;
            var message = current.Message ?? "";
            if (message.Contains("being used by another process", StringComparison.OrdinalIgnoreCase)
                || message.Contains("另一个进程", StringComparison.Ordinal)
                || message.Contains("正由另一进程使用", StringComparison.Ordinal))
                return true;
        }
        return false;
    }

    internal static string FriendlyError(Exception error)
    {
        if (!IsSharingViolation(error)) return error.Message;
        return "安装时文件被占用，未能完成。常见原因是杀毒软件正在扫描安装文件，或零售通（含后台进程）仍在运行。\n"
            + "请先退出零售通、暂时关闭杀毒软件的实时防护（或把“零售通”安装目录加入白名单），然后点“重试安装”。\n\n"
            + "技术信息：" + error.Message;
    }
}

internal sealed record InstallResult(string InstallDirectory, string Version);

internal sealed class Options
{
    public bool Silent { get; init; }
    public bool VerifyOnly { get; init; }
    public bool NoRegistry { get; init; }
    public bool LaunchAfterInstall { get; init; } = true;
    public bool CreateDesktopShortcut { get; init; }
    public bool CreateStartMenuShortcut { get; init; } = true;
    public bool ShowHelp { get; init; }
    public string? DataReassociationHash { get; init; }
    public string InstallDirectory { get; init; } = Program.ExistingInstallDirectory();

    public static Options Parse(string[] args)
    {
        var silent = false;
        var verifyOnly = false;
        var noRegistry = false;
        var launch = true;
        var desktop = false;
        var startMenu = true;
        var help = false;
        var installDirectory = Program.ExistingInstallDirectory();
        var launchSpecified = false;
        string? reassociationHash = null;
        for (var index = 0; index < args.Length; index++)
        {
            var argument = args[index];
            switch (argument.ToLowerInvariant())
            {
                case "/silent":
                case "--silent":
                    silent = true;
                    break;
                case "/verify-only":
                case "--verify-only":
                    verifyOnly = true;
                    silent = true;
                    break;
                case "/no-registry":
                case "--no-registry":
                    noRegistry = true;
                    break;
                case "/start":
                case "--start":
                    launch = true;
                    launchSpecified = true;
                    break;
                case "/no-launch":
                case "--no-launch":
                    launch = false;
                    launchSpecified = true;
                    break;
                case "/desktop-shortcut":
                case "--desktop-shortcut":
                    desktop = true;
                    break;
                case "/no-desktop-shortcut":
                case "--no-desktop-shortcut":
                    desktop = false;
                    break;
                case "/start-menu-shortcut":
                case "--start-menu-shortcut":
                    startMenu = true;
                    break;
                case "/no-start-menu":
                case "--no-start-menu":
                    startMenu = false;
                    break;
                case "/no-shortcuts":
                case "--no-shortcuts":
                    desktop = false;
                    startMenu = false;
                    break;
                case "/?":
                case "/help":
                case "--help":
                    help = true;
                    break;
                case "/install-dir":
                case "--install-dir":
                    if (++index >= args.Length)
                    {
                        throw new ArgumentException("缺少安装目录。");
                    }
                    installDirectory = args[index];
                    break;
                case "/reassociate-data":
                    if (++index >= args.Length || args[index].Length != 64 || !args[index].All(Uri.IsHexDigit))
                        throw new ArgumentException("保留资料确认令牌必须是当前关联标记的SHA-256。");
                    reassociationHash = args[index].ToLowerInvariant();
                    break;
                default:
                    throw new ArgumentException($"无法识别安装参数：{argument}");
            }
        }
        if (silent && !launchSpecified)
        {
            launch = false;
        }
        return new Options
        {
            Silent = silent,
            VerifyOnly = verifyOnly,
            NoRegistry = noRegistry,
            LaunchAfterInstall = launch,
            CreateDesktopShortcut = desktop,
            CreateStartMenuShortcut = startMenu,
            ShowHelp = help,
            InstallDirectory = installDirectory,
            DataReassociationHash = reassociationHash,
        };
    }
}
