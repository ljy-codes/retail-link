using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.ComponentModel;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

namespace RetailLink.Windows;

internal sealed record UninstallShortcut(string Path, string Label);

internal sealed record UninstallRegistrationSnapshot(
    string Name,
    string Version,
    string InstallLocation,
    string InstallManifest,
    string InstallManifestSha256,
    string Token);

internal interface IUninstallRegistration
{
    UninstallRegistrationSnapshot Read();
    void RemoveIfUnchanged(UninstallRegistrationSnapshot expected);
}

internal interface IUninstallRecovery
{
    // A successful return must leave source absent and all original content at
    // destination. No overwrite, permanent disposal, or system recycle fallback.
    void Move(string source, string destination, bool directory);
}

internal interface IUninstallShortcutReader
{
    string ReadTarget(string path);
}

internal sealed class UninstallEnvironment
{
    internal string ApplicationData { get; }
    internal string DocumentsDirectory { get; }
    internal string RecoveryDirectory { get; }
    internal IReadOnlyList<string> ProtectedDirectories { get; }
    internal IReadOnlyList<string> ProhibitedTrees { get; }
    internal IReadOnlyList<UninstallShortcut> Shortcuts { get; }
    internal IUninstallRecovery Recovery { get; }
    internal IUninstallShortcutReader ShortcutReader { get; }
    internal string? CurrentVersion { get; }
    internal bool VerifyApplicationProcesses { get; }

    // Explicit environments never discover default user folders/registry and
    // have no implicit shortcut paths or process inspection. Tests supply own
    // paths and an in-memory registration adapter, never a HKCU override.
    internal UninstallEnvironment(string applicationData, string documentsDirectory,
        IEnumerable<string> protectedDirectories, IEnumerable<UninstallShortcut>? shortcuts = null,
        IUninstallRecovery? recovery = null, IUninstallShortcutReader? shortcutReader = null,
        string? currentVersion = null, bool verifyApplicationProcesses = false,
        IEnumerable<string>? prohibitedTrees = null)
    {
        ApplicationData = Normalize(applicationData);
        DocumentsDirectory = Normalize(documentsDirectory);
        RecoveryDirectory = Normalize(Path.Combine(DocumentsDirectory, "零售通", "卸载记录"));
        ProtectedDirectories = protectedDirectories.Where(value => !string.IsNullOrWhiteSpace(value))
            .Select(Normalize).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
        ProhibitedTrees = (prohibitedTrees ?? Array.Empty<string>()).Select(Normalize).ToArray();
        Shortcuts = (shortcuts ?? Array.Empty<UninstallShortcut>())
            .Select(value => new UninstallShortcut(Normalize(value.Path), value.Label)).ToArray();
        Recovery = recovery ?? new DurableUninstallRecovery();
        ShortcutReader = shortcutReader ?? new NativeUninstallShortcutReader();
        CurrentVersion = currentVersion;
        VerifyApplicationProcesses = verifyApplicationProcesses;
        if (Within(RecoveryDirectory, ApplicationData) || Within(ApplicationData, RecoveryDirectory))
            throw new InvalidOperationException("卸载恢复位置不能与应用数据目录重叠。");
    }

    internal static UninstallEnvironment CurrentUser()
    {
        var local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var documents = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
        var desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        var startMenu = Environment.GetFolderPath(Environment.SpecialFolder.StartMenu);
        var windows = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
        var data = Path.Combine(local, "零售通");
        return new UninstallEnvironment(data, documents,
            new[] { local, documents, desktop, startMenu, windows,
                Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData) },
            new[] { new UninstallShortcut(Path.Combine(startMenu, "Programs", "零售通.lnk"), "开始菜单快捷方式"),
                new UninstallShortcut(Path.Combine(desktop, "零售通.lnk"), "桌面快捷方式") },
            currentVersion: Assembly.GetExecutingAssembly().GetName().Version?.ToString(3),
            verifyApplicationProcesses: true, prohibitedTrees: new[] { windows });
    }

    internal static string Normalize(string value) =>
        PathSafety.Normalize(Environment.ExpandEnvironmentVariables(value));

    internal static bool Same(string left, string right) =>
        string.Equals(Normalize(left), Normalize(right), StringComparison.OrdinalIgnoreCase);

    internal static bool Within(string path, string root) => PathSafety.IsWithin(Normalize(path), Normalize(root));
}

internal sealed class DurableUninstallRecovery : IUninstallRecovery
{
    public void Move(string source, string destination, bool directory)
    {
        NativeUninstallFiles.Safe(source);
        NativeUninstallFiles.Safe(destination);
        if (File.Exists(destination) || Directory.Exists(destination))
            throw new IOException("恢复位置已存在，不会覆盖。");
        var sameVolume = string.Equals(Path.GetPathRoot(source), Path.GetPathRoot(destination), StringComparison.OrdinalIgnoreCase);
        if (sameVolume)
        {
            if (directory) Directory.Move(source, destination);
            else File.Move(source, destination, overwrite: false);
        }
        else if (!directory)
        {
            var snapshot = NativeUninstallFiles.Snapshot(source);
            var expected = snapshot.Files.Single().Value;
            using var input = OpenExactFile(source, deleteAccess: true);
            CopyExactFile(input, destination, expected);
            snapshot.Verify(destination);
            MarkExactFileForDeletion(input, source, expected);
        }
        else
        {
            // Copy the entire original tree before touching a source file. A
            // partial copy/delete failure intentionally leaves recovery bytes
            // at destination; the caller reports both locations for recovery.
            var expected = NativeUninstallFiles.Snapshot(source);
            CreateExactDirectory(destination);
            foreach (var relative in expected.Directories.Where(value => value != ".").OrderBy(value => value.Length))
                CreateExactDirectory(Path.Combine(destination, relative));
            foreach (var entry in expected.Files)
            {
                using var input = OpenExactFile(Path.Combine(source, entry.Key), deleteAccess: false);
                CopyExactFile(input, Path.Combine(destination, entry.Key), entry.Value);
            }
            expected.Verify(destination);
            expected.Verify(source);
            foreach (var entry in expected.Files)
            {
                var path = Path.Combine(source, entry.Key);
                using var input = OpenExactFile(path, deleteAccess: true);
                MarkExactFileForDeletion(input, path, entry.Value);
            }
            // Never recurse over unknown files created since the snapshot.
            foreach (var relative in expected.Directories.OrderByDescending(value => value.Length))
            {
                var path = NativeUninstallFiles.Safe(relative == "." ? source : Path.Combine(source, relative));
                Directory.Delete(path, recursive: false);
            }
        }
    }

    private static void CreateExactDirectory(string path)
    {
        path = NativeUninstallFiles.Safe(path);
        if (!CreateDirectoryW(@"\\?\" + path, IntPtr.Zero))
        {
            var error = Marshal.GetLastWin32Error();
            throw new Win32Exception(error, "无法独占创建持久恢复目录（Win32 " + error + "）：" + path);
        }
        NativeUninstallFiles.Safe(path);
    }

    internal static FileStream OpenExactFile(string path, bool deleteAccess)
    {
        path = NativeUninstallFiles.Safe(path);
        // Only this already-validated ordinary local path receives the native
        // extended prefix. User-supplied device/UNC paths remain rejected.
        var handle = CreateFileW(@"\\?\" + path, 0x80000000u | (deleteAccess ? 0x00010000u : 0u), 1, IntPtr.Zero, 3, 0x08200000, IntPtr.Zero);
        if (handle.IsInvalid)
        {
            var error = Marshal.GetLastWin32Error(); handle.Dispose();
            throw new Win32Exception(error, "无法锁定恢复源文件（Win32 " + error + "）：" + path);
        }
        try
        {
            if (!GetFileInformationByHandleEx(handle, 9, out var information, 8)) throw new Win32Exception(Marshal.GetLastWin32Error());
            if ((information.Attributes & ((uint)FileAttributes.ReparsePoint | (uint)FileAttributes.Directory)) != 0)
                throw new IOException("恢复源已变成目录或重解析点：" + path);
            VerifyHandlePath(handle, path);
            return new FileStream(handle, FileAccess.Read);
        }
        catch { handle.Dispose(); throw; }
    }

    private static void CopyExactFile(FileStream input, string destination, NativeUninstallFiles.FileSnapshot expected)
    {
        if (input.Length != expected.Bytes || input.Length > NativeUninstallEngine.MaximumFileBytes)
            throw new IOException("恢复源文件大小已变化，未读取。");
        NativeUninstallFiles.Safe(destination);
        using var output = new FileStream(destination, FileMode.CreateNew, FileAccess.Write, FileShare.None);
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        var buffer = new byte[65536];
        int count;
        long copied = 0;
        while ((count = input.Read(buffer, 0, buffer.Length)) != 0)
        {
            copied += count;
            if (copied > expected.Bytes || copied > NativeUninstallEngine.MaximumFileBytes)
                throw new IOException("恢复源文件在复制时增长，已停止。");
            output.Write(buffer, 0, count); hash.AppendData(buffer, 0, count);
        }
        output.Flush(flushToDisk: true);
        if (copied != expected.Bytes || !Convert.ToHexString(hash.GetHashAndReset()).Equals(expected.Hash, StringComparison.OrdinalIgnoreCase))
            throw new IOException("持久恢复副本与原文件摘要不一致，原文件已保留。");
    }

    private static void MarkExactFileForDeletion(FileStream input, string path, NativeUninstallFiles.FileSnapshot expected)
    {
        // This same locked handle is verified and marked for deletion. A path
        // replacement cannot make File.Delete target a newly-created file.
        VerifyHandlePath(input.SafeFileHandle, NativeUninstallFiles.Safe(path));
        if (input.Length != expected.Bytes || input.Length > NativeUninstallEngine.MaximumFileBytes)
            throw new IOException("删除源文件前大小已变化，原文件已保留。");
        input.Position = 0;
        if (!Convert.ToHexString(SHA256.HashData(input)).Equals(expected.Hash, StringComparison.OrdinalIgnoreCase))
            throw new IOException("删除源文件前摘要已变化，原文件已保留。");
        var delete = 1;
        if (!SetFileInformationByHandle(input.SafeFileHandle, 4, ref delete, 4))
            throw new Win32Exception(Marshal.GetLastWin32Error(), "源文件未能移除，完整副本仍在持久恢复位置：" + path);
    }

    private static void VerifyHandlePath(SafeFileHandle handle, string expected)
    {
        var value = new StringBuilder(32768);
        var length = GetFinalPathNameByHandleW(handle, value, (uint)value.Capacity, 0);
        if (length == 0 || length >= value.Capacity) throw new Win32Exception(Marshal.GetLastWin32Error());
        var final = value.ToString();
        if (final.StartsWith(@"\\?\", StringComparison.Ordinal)) final = final[4..];
        if (!UninstallEnvironment.Same(final, expected)) throw new IOException("恢复源句柄实际路径发生变化，未删除：" + expected);
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct AttributeTagInformation { internal uint Attributes; internal uint ReparseTag; }
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool CreateDirectoryW(string path, IntPtr securityAttributes);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateFileW(string path, uint access, uint share, IntPtr security, uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetFileInformationByHandleEx(SafeFileHandle handle, int informationClass, out AttributeTagInformation information, uint bufferSize);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetFileInformationByHandle(SafeFileHandle handle, int informationClass, ref int information, uint bufferSize);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern uint GetFinalPathNameByHandleW(SafeFileHandle handle, StringBuilder path, uint count, uint flags);
}

internal sealed class CurrentUserUninstallRegistration : IUninstallRegistration
{
    private const string KeyPath = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\RetailLink";

    public UninstallRegistrationSnapshot Read()
    {
        using var key = Registry.CurrentUser.OpenSubKey(KeyPath, writable: false)
            ?? throw new InvalidOperationException("没有找到本版安装登记。");
        if (key.SubKeyCount != 0)
            throw new InvalidOperationException("卸载登记包含未知子项，已保留登记与程序文件。");
        string Required(string name)
        {
            var kind = key.GetValueKind(name);
            if (kind is not RegistryValueKind.String and not RegistryValueKind.ExpandString
                || key.GetValue(name, null, RegistryValueOptions.DoNotExpandEnvironmentNames) is not string value
                || string.IsNullOrWhiteSpace(value))
                throw new InvalidDataException($"卸载登记字段无效：{name}");
            return value;
        }
        var name = Required("DisplayName");
        var version = Required("DisplayVersion");
        var install = Required("InstallLocation");
        var manifest = Required("InstallManifest");
        var manifestHash = Required("InstallManifestSha256");
        var values = key.GetValueNames().OrderBy(value => value, StringComparer.OrdinalIgnoreCase)
            .Select(value => new { Name = value, Kind = (int)key.GetValueKind(value),
                Value = key.GetValue(value, null, RegistryValueOptions.DoNotExpandEnvironmentNames) }).ToArray();
        var security = key.GetAccessControl(AccessControlSections.Access | AccessControlSections.Owner | AccessControlSections.Group)
            .GetSecurityDescriptorSddlForm(AccessControlSections.Access | AccessControlSections.Owner | AccessControlSections.Group);
        var token = Convert.ToHexString(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(new { values, security }))).ToLowerInvariant();
        return new UninstallRegistrationSnapshot(name, version, install, manifest, manifestHash, token);
    }

    public void RemoveIfUnchanged(UninstallRegistrationSnapshot expected)
    {
        var current = Read();
        if (current != expected) throw new InvalidOperationException("卸载登记在运行中已更改，已保留登记。");
        // Nonrecursive deletion refuses any concurrently added unknown subkey.
        // ACL refusals propagate; no DACL/owner modification or elevation occurs.
        Registry.CurrentUser.DeleteSubKey(KeyPath, throwOnMissingSubKey: true);
    }
}

internal sealed class NativeUninstallShortcutReader : IUninstallShortcutReader
{
    public string ReadTarget(string path)
    {
        var shell = (IShellLinkW)new ShellLink();
        try
        {
            ((IPersistFile)shell).Load(path, 0);
            var value = new StringBuilder(32768);
            shell.GetPath(value, value.Capacity, out _, 0);
            return value.ToString(); // Never Resolve/Save: no search, UI, or mutation.
        }
        finally { if (Marshal.IsComObject(shell)) Marshal.FinalReleaseComObject(shell); }
    }

    [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
    private class ShellLink { }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct FindData
    {
        public uint Attributes;
        public System.Runtime.InteropServices.ComTypes.FILETIME CreationTime, LastAccessTime, LastWriteTime;
        public uint SizeHigh, SizeLow, Reserved0, Reserved1;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)] public string FileName;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 14)] public string AlternateFileName;
    }

    [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IShellLinkW
    {
        void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder file, int maximum, out FindData data, uint flags);
        void GetIDList(out IntPtr value);
        void SetIDList(IntPtr value);
        void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder value, int maximum);
        void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string value);
        void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder value, int maximum);
        void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string value);
        void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder value, int maximum);
        void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string value);
        void GetHotkey(out short value);
        void SetHotkey(short value);
        void GetShowCmd(out int value);
        void SetShowCmd(int value);
        void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder value, int maximum, out int index);
        void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string value, int index);
        void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string value, uint reserved);
        void Resolve(IntPtr window, uint flags);
        void SetPath([MarshalAs(UnmanagedType.LPWStr)] string value);
    }
}
