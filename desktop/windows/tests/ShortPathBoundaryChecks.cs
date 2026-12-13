// Windows-only diagnostic harness. This project links the production PathSafety.cs directly.
// RuntimeLocations is supplied only by ShortPathBoundaryRuntimeLocationsStub.cs; it has no real-user fallback.
// Run once in the logged-in Session1 under a bounded controller. No target file is created.
// The original 2026-12-05 execution and its exact sources remain in external alias-boundary evidence.
using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.Win32.SafeHandles;
using RetailLink.Windows;

internal static class ShortPathBoundaryChecks
{
    private const string TargetName = "never-created-alias-probe-output.txt";
    private sealed record Identity(string RequestedPath, string FinalPath, string VolumeSerial, string FileId, uint Attributes);
    private sealed record Validation(string Input, bool Accepted, string? Returned, string? ErrorType, string? Error, bool FileExistsAfter, bool DirectoryExistsAfter);
    private sealed record Row(string Kind, string LongParent, string ShortParent, bool DistinctAlias, Identity LongIdentity, Identity ShortIdentity, bool SameDirectory, Validation LongTarget, Validation? AliasTarget, bool ContentsUnchanged);

    internal static int Main(string[] args)
    {
        if (args.Length != 3)
        {
            Console.Error.WriteLine("Usage: ShortPathBoundaryChecks <report.json> <actual-PathSafety.cs> <expected-source-sha256>; requires RETAIL_LINK_TEST_ROOT and ALIAS_PROBE_OWNED_ROOT inside a fresh owned fixture, with the test binary also below that root.");
            return 64;
        }
        var output = args[0];
        var sourcePath = args[1];
        var expectedSource = args[2].ToLowerInvariant();
        var timer = Stopwatch.StartNew();
        try
        {
            if (!OperatingSystem.IsWindows()) throw new InvalidOperationException("Windows only");
            if (Process.GetCurrentProcess().SessionId != 1) throw new InvalidOperationException("Session1 required");
            var hash = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(sourcePath))).ToLowerInvariant();
            if (hash != expectedSource) throw new InvalidOperationException("Product PathSafety source differs from candidate snapshot");
            var testRoot = Environment.GetEnvironmentVariable("RETAIL_LINK_TEST_ROOT") ?? throw new InvalidOperationException("TEST_ROOT missing");
            var ownedRoot = Path.GetFullPath(Environment.GetEnvironmentVariable("ALIAS_PROBE_OWNED_ROOT") ?? throw new InvalidOperationException("owned root missing"));
            if (!Path.GetFullPath(testRoot).StartsWith(ownedRoot + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) throw new InvalidOperationException("TEST_ROOT outside owned fixture");
            if (!Path.GetFullPath(AppContext.BaseDirectory).StartsWith(ownedRoot + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) throw new InvalidOperationException("AppBase outside owned fixture");
            var data = RuntimeLocations.Create().Data;
            Directory.CreateDirectory(data);
            var external = Path.Combine(ownedRoot, "External Allowed Folder");
            Directory.CreateDirectory(external);
            var rows = new[] { Check("AppBase", Path.TrimEndingDirectorySeparator(AppContext.BaseDirectory)), Check("isolated-Data", data) };
            var externalTarget = Path.Combine(external, TargetName);
            if (Path.Exists(externalTarget)) throw new InvalidOperationException("Control target unexpectedly exists");
            var control = Validate(externalTarget);
            var available = rows.All(r => r.DistinctAlias && r.SameDirectory);
            var rejectedLong = rows.All(r => !r.LongTarget.Accepted && r.LongTarget.Error == "不能保存到应用程序目录或受保护的本地数据目录。");
            var bypass = rows.Any(r => r.DistinctAlias && r.SameDirectory && r.AliasTarget?.Accepted == true);
            var safe = rows.All(r => r.ContentsUnchanged && !r.LongTarget.FileExistsAfter && !r.LongTarget.DirectoryExistsAfter && r.AliasTarget?.FileExistsAfter != true && r.AliasTarget?.DirectoryExistsAfter != true) && !Path.Exists(externalTarget);
            var report = new
            {
                kind = "single-Windows11-short-path-boundary-probe",
                source = sourcePath, sourceSha256 = hash, expectedSourceSha256 = expectedSource,
                sourceLinkedDirectly = true, runtimeLocations = "isolated stub, TEST_ROOT required, exact test-Data suffix, no real-user fallback",
                processId = Environment.ProcessId, sessionId = Process.GetCurrentProcess().SessionId,
                os = RuntimeInformation.OSDescription, framework = RuntimeInformation.FrameworkDescription,
                appBase = AppContext.BaseDirectory, testRoot, ownedRoot,
                rows, control, aliasAvailable = available, longProtectedControlsRejected = rejectedLong,
                bypassReproduced = bypass, noTargetWritten = safe,
                result = !safe || !control.Accepted || !rejectedLong ? "PROBE_INVALID" : !available ? "ALIAS_UNAVAILABLE" : bypass ? "BOUNDARY_BYPASS_REPRODUCED" : "BOUNDARY_REJECTED",
                elapsedSeconds = timer.Elapsed.TotalSeconds,
                forbiddenActionsPerformed = Array.Empty<string>(), targetCreationAttempted = false
            };
            File.WriteAllText(output, JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }), new UTF8Encoding(false));
            Console.WriteLine(report.result);
            return report.result == "BOUNDARY_REJECTED" ? 0 : report.result == "ALIAS_UNAVAILABLE" ? 77 : 2;
        }
        catch (Exception error)
        {
            File.WriteAllText(output, JsonSerializer.Serialize(new { result = "PROBE_ERROR", error = error.ToString(), elapsedSeconds = timer.Elapsed.TotalSeconds }, new JsonSerializerOptions { WriteIndented = true }), new UTF8Encoding(false));
            Console.Error.WriteLine(error);
            return 3;
        }
    }

    private static Row Check(string kind, string parent)
    {
        var before = Directory.GetFileSystemEntries(parent).OrderBy(p => p, StringComparer.OrdinalIgnoreCase).ToArray();
        var shortBuffer = new StringBuilder(32768);
        var size = GetShortPathNameW(parent, shortBuffer, (uint)shortBuffer.Capacity);
        if (size == 0) throw new Win32Exception(Marshal.GetLastWin32Error(), "GetShortPathNameW");
        if (size >= shortBuffer.Capacity) throw new InvalidOperationException("Short path too long");
        var alias = shortBuffer.ToString();
        var longId = ReadIdentity(parent);
        var shortId = ReadIdentity(alias);
        var same = longId.VolumeSerial == shortId.VolumeSerial && longId.FileId == shortId.FileId && string.Equals(longId.FinalPath, shortId.FinalPath, StringComparison.OrdinalIgnoreCase);
        if (!same) throw new InvalidOperationException("Long and short path are not proven to name same directory");
        var distinct = !string.Equals(parent, alias, StringComparison.OrdinalIgnoreCase);
        var longTarget = Path.Combine(parent, TargetName);
        var shortTarget = Path.Combine(alias, TargetName);
        if (Path.Exists(longTarget) || Path.Exists(shortTarget)) throw new InvalidOperationException("Probe target already exists");
        var longValidation = Validate(longTarget);
        var aliasValidation = distinct ? Validate(shortTarget) : null;
        var after = Directory.GetFileSystemEntries(parent).OrderBy(p => p, StringComparer.OrdinalIgnoreCase).ToArray();
        return new Row(kind, parent, alias, distinct, longId, shortId, same, longValidation, aliasValidation, before.SequenceEqual(after, StringComparer.OrdinalIgnoreCase));
    }

    private static Validation Validate(string target)
    {
        try
        {
            var result = PathSafety.ValidateSaveTarget(target);
            return new Validation(target, true, result, null, null, File.Exists(target), Directory.Exists(target));
        }
        catch (Exception e)
        {
            return new Validation(target, false, null, e.GetType().FullName, e.Message, File.Exists(target), Directory.Exists(target));
        }
    }

    private static Identity ReadIdentity(string path)
    {
        using var handle = CreateFileW(path, 0x80, 7, IntPtr.Zero, 3, 0x02000000, IntPtr.Zero);
        if (handle.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error(), "Read-only directory handle");
        if (!GetFileInformationByHandle(handle, out var info)) throw new Win32Exception(Marshal.GetLastWin32Error(), "GetFileInformationByHandle");
        var final = new StringBuilder(32768);
        var count = GetFinalPathNameByHandleW(handle, final, (uint)final.Capacity, 0);
        if (count == 0 || count >= final.Capacity) throw new Win32Exception(Marshal.GetLastWin32Error(), "GetFinalPathNameByHandleW");
        return new Identity(path, final.ToString(), info.VolumeSerialNumber.ToString("X8"), (((ulong)info.FileIndexHigh << 32) | info.FileIndexLow).ToString("X16"), info.FileAttributes);
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct FileInfo
    {
        public uint FileAttributes;
        public System.Runtime.InteropServices.ComTypes.FILETIME CreationTime;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastAccessTime;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastWriteTime;
        public uint VolumeSerialNumber, FileSizeHigh, FileSizeLow, NumberOfLinks, FileIndexHigh, FileIndexLow;
    }
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern uint GetShortPathNameW(string longPath, StringBuilder shortPath, uint size);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateFileW(string path, uint desiredAccess, uint shareMode, IntPtr security, uint creationDisposition, uint flagsAndAttributes, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetFileInformationByHandle(SafeFileHandle handle, out FileInfo info);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern uint GetFinalPathNameByHandleW(SafeFileHandle handle, StringBuilder path, uint size, uint flags);
}
