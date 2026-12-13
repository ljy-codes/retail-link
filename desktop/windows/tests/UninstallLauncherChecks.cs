// TEST ONLY. Run once in an explicitly reserved Interactive/Limited desktop.
// Links the actual production BuildStartInfo and PathSafety. The only worker
// script is created here under our fresh Temp fixture and contains no uninstall,
// registration, deletion or application Data operations.
using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.Json;
using Microsoft.Win32.SafeHandles;

namespace RetailLink.Windows;

internal static class UninstallLauncherChecks
{
    private const long MaximumFileBytes = 314572800;
    private const uint FsctlSetSparse = 0x000900C4;
    private static readonly List<object> Checks = new();

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct ProcessEntry
    {
        public uint Size, Usage, ProcessId;
        public UIntPtr DefaultHeap;
        public uint ModuleId, ThreadCount, ParentProcessId;
        public int BasePriority;
        public uint Flags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)] public string Executable;
    }

    private sealed record ProcessRow(int Id, int ParentId, string Executable);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern SafeFileHandle CreateToolhelp32Snapshot(uint flags, uint processId);
    [DllImport("kernel32.dll", EntryPoint = "Process32FirstW", CharSet = CharSet.Unicode, ExactSpelling = true, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool Process32First(SafeFileHandle snapshot, ref ProcessEntry entry);
    [DllImport("kernel32.dll", EntryPoint = "Process32NextW", CharSet = CharSet.Unicode, ExactSpelling = true, SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool Process32Next(SafeFileHandle snapshot, ref ProcessEntry entry);

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool DeviceIoControl(SafeFileHandle file, uint controlCode,
        IntPtr input, uint inputLength, IntPtr output, uint outputLength,
        out uint bytesReturned, IntPtr overlapped);

    private static void Check(bool condition, string name, object? detail = null)
    {
        Checks.Add(new { name, passed = condition, detail });
        Console.WriteLine($"{(condition ? "PASS" : "FAIL")} {name}");
        if (!condition) throw new InvalidOperationException(name);
    }

    private static void Reject(Action action, string name, Type expected)
    {
        try { action(); }
        catch (Exception error)
        {
            Check(expected.IsInstanceOfType(error), name,
                new { type = error.GetType().FullName, error.Message });
            return;
        }
        Check(false, name, "Operation unexpectedly accepted");
    }

    [STAThread]
    private static int Main(string[] args)
    {
        var output = PathSafety.RejectLinks(args.Length == 0
            ? Path.Combine(Path.GetTempPath(), "RetailLink-UninstallLauncher-Evidence-" + Guid.NewGuid().ToString("N"))
            : args[0]);
        if (Directory.Exists(output) || File.Exists(output))
            throw new InvalidOperationException("Fresh evidence directory required; no overwrite or retry");
        Directory.CreateDirectory(output);

        var nonce = Guid.NewGuid().ToString("N");
        var temporaryParent = PathSafety.RejectLinks(Path.GetTempPath());
        var fixture = PathSafety.RejectLinks(Path.Combine(temporaryParent, "RetailLink-UninstallLauncher-" + nonce));
        var marker = Path.Combine(fixture, ".owned-test-fixture");
        var oldTestRoot = Environment.GetEnvironmentVariable("RETAIL_LINK_TEST_ROOT");
        Process? worker = null;
        string? failure = null;
        var cleanupErrors = new List<string>();
        var startedAt = DateTimeOffset.UtcNow;
        int? workerPid = null;
        DateTime? workerStartTime = null;
        var entryProcesses = new List<Process>();
        object? actualAppEntry = null;
        try
        {
            var current = Process.GetCurrentProcess();
            var identity = WindowsIdentity.GetCurrent();
            var administrator = new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
            Check(current.SessionId > 0 && !administrator,
                "Actual non-elevated interactive driver session",
                new { current.SessionId, user = identity.Name, isAdministrator = administrator });
            Check(!Directory.Exists(fixture), "Fresh private fixture path");
            Directory.CreateDirectory(fixture);
            File.WriteAllText(marker, nonce, new UTF8Encoding(false));
            Environment.SetEnvironmentVariable("RETAIL_LINK_TEST_ROOT", Path.Combine(fixture, "test-only-runtime"));

            var install = PathSafety.RejectLinks(Path.Combine(fixture, "中文 空格 & 启动验证"));
            var uninstall = Path.Combine(install, "uninstall");
            Directory.CreateDirectory(uninstall);
            var script = Path.Combine(uninstall, "uninstall.ps1");
            File.WriteAllText(script, ProbeScript, new UTF8Encoding(true));
            var info = UninstallLauncher.BuildStartInfo(install);
            var expectedEngine = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),
                "WindowsPowerShell", "v1.0", "powershell.exe");
            var expectedArguments = new[] { "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-File", script, "-InstallDir", install };
            Check(Path.IsPathFullyQualified(info.FileName)
                  && string.Equals(info.FileName, expectedEngine, StringComparison.OrdinalIgnoreCase),
                "Absolute System32 PowerShell engine", new { info.FileName });
            Check(!info.UseShellExecute && info.CreateNoWindow,
                "Actual production builder suppresses console without ShellExecute",
                new { info.UseShellExecute, info.CreateNoWindow });
            Check(info.WindowStyle == ProcessWindowStyle.Normal,
                "Native Forms are not hidden through startup WindowStyle");
            Check(string.Equals(info.WorkingDirectory, Path.GetDirectoryName(expectedEngine), StringComparison.OrdinalIgnoreCase)
                  && !PathSafety.IsWithin(info.WorkingDirectory, install),
                "System working directory does not hold installation directory", info.WorkingDirectory);
            Check(info.ArgumentList.SequenceEqual(expectedArguments) && string.IsNullOrEmpty(info.Arguments),
                "Exact separated ArgumentList including Chinese space ampersand install path", info.ArgumentList.ToArray());
            Check(info.ArgumentList[7] == install && install.Contains(" & "),
                "Special characters remain one literal installation argument");

            var missing = Path.Combine(fixture, "missing-script 中文 & 空格");
            Directory.CreateDirectory(missing);
            Reject(() => UninstallLauncher.BuildStartInfo(missing),
                "Missing script rejected without starting a worker", typeof(FileNotFoundException));

            var oversizedInstall = Path.Combine(fixture, "oversized-metadata-only");
            Directory.CreateDirectory(Path.Combine(oversizedInstall, "uninstall"));
            var oversized = Path.Combine(oversizedInstall, "uninstall", "uninstall.ps1");
            using (var stream = new FileStream(oversized, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                if (!DeviceIoControl(stream.SafeFileHandle, FsctlSetSparse, IntPtr.Zero, 0,
                        IntPtr.Zero, 0, out _, IntPtr.Zero))
                    throw new Win32Exception(Marshal.GetLastWin32Error(), "Could not create metadata-only sparse fixture");
                stream.SetLength(MaximumFileBytes + 1);
            }
            Check(new FileInfo(oversized).Length == MaximumFileBytes + 1
                  && (File.GetAttributes(oversized) & FileAttributes.SparseFile) != 0,
                "Oversize test uses only sparse file metadata; no content read/hash/copy",
                new { logicalBytes = new FileInfo(oversized).Length, contentRead = false });
            Reject(() => UninstallLauncher.BuildStartInfo(oversizedInstall),
                "Greater-than-300MiB script rejected by production builder", typeof(InvalidOperationException));
            File.Delete(oversized); // Own sparse fixture; no content is read.

            // Keep Add-Type/compiler temporary files inside this test fixture.
            // This is process-local isolation only; the production launch flags
            // and ArgumentList above remain exactly those under test.
            var workerTemporary = Path.Combine(fixture, "worker-temp");
            Directory.CreateDirectory(workerTemporary);
            info.Environment["TEMP"] = workerTemporary;
            info.Environment["TMP"] = workerTemporary;
            info.Environment["RETAIL_LINK_TEST_ROOT"] = Path.Combine(fixture, "test-only-runtime");
            worker = Process.Start(info) ?? throw new InvalidOperationException("Probe worker did not start");
            workerPid = worker.Id;
            workerStartTime = worker.StartTime;
            Check(worker.WaitForExit(30000), "One probe worker exits within fixed 30s observation bound");
            worker.WaitForExit();
            Check(worker.ExitCode == 0, "Probe worker actual exit code", worker.ExitCode);
            var tracePath = Path.Combine(install, "trace.json");
            Check(File.Exists(tracePath) && new FileInfo(tracePath).Length <= 1048576,
                "Own fixture trace exists within metadata bound");
            var traceBytes = File.ReadAllBytes(tracePath);
            File.WriteAllBytes(Path.Combine(output, "trace.json"), traceBytes);
            File.Copy(script, Path.Combine(output, "no-deletion-probe.ps1"));
            using var trace = JsonDocument.Parse(traceBytes);
            var row = trace.RootElement;
            Check(row.GetProperty("pid").GetInt32() == worker.Id,
                "Trace belongs to the exact launched worker PID");
            Check(row.GetProperty("installDirectory").GetString() == install,
                "Actual PowerShell parser preserves Chinese space ampersand argument");
            Check(row.GetProperty("consoleHandle").GetInt64() == 0,
                "Actual worker GetConsoleWindow is zero");
            var windows = row.GetProperty("windows").EnumerateArray().ToArray();
            Check(windows.Any(window => window.GetProperty("Visible").GetBoolean()
                    && window.GetProperty("ClassName").GetString()!.StartsWith("WindowsForms", StringComparison.Ordinal)
                    && window.GetProperty("Title").GetString() == "零售通 · 无删除启动验证"),
                "EnumWindows observes actual visible Forms owned by worker", windows.Select(window => window.Clone()).ToArray());
            Check(windows.All(window => !string.Equals(window.GetProperty("ClassName").GetString(),
                    "ConsoleWindowClass", StringComparison.OrdinalIgnoreCase)),
                "No ConsoleWindowClass among worker windows");
            Check(row.GetProperty("closeTimerMilliseconds").GetInt32() == 2000
                  && row.GetProperty("sampleTaken").GetBoolean()
                  && row.GetProperty("probeError").ValueKind == JsonValueKind.Null,
                "Native form is sampled then closes automatically with a 2s timer",
                new { elapsedShownMilliseconds = row.GetProperty("elapsedShownMilliseconds").GetDouble() });

            if (args.Length > 1)
                actualAppEntry = CheckActualAppEntry(args[1], fixture, install, tracePath, output, entryProcesses);
            else
                actualAppEntry = new { status = "not_requested", reason = "No actual App.exe second argument; helper-only scope" };
        }
        catch (Exception error)
        {
            failure = error.ToString();
            Console.Error.WriteLine(error);
        }
        finally
        {
            foreach (var process in entryProcesses.AsEnumerable().Reverse())
            {
                try { if (!process.HasExited) { process.Kill(entireProcessTree: true); if (!process.WaitForExit(5000)) cleanupErrors.Add("Owned App-entry process remains after cleanup"); } }
                catch (Exception error) { cleanupErrors.Add("Owned App-entry process cleanup: " + error.Message); }
                process.Dispose();
            }
            // Only the Process object started above can be terminated on timeout.
            if (worker is not null)
            {
                try { if (!worker.HasExited) { worker.Kill(entireProcessTree: true); if (!worker.WaitForExit(5000)) cleanupErrors.Add("Owned worker remains after cleanup"); } }
                catch (Exception error) { cleanupErrors.Add("Owned worker cleanup: " + error.Message); }
                worker.Dispose();
            }
            Environment.SetEnvironmentVariable("RETAIL_LINK_TEST_ROOT", oldTestRoot);
            try
            {
                if (Directory.Exists(fixture))
                {
                    PathSafety.RejectLinkedTree(fixture);
                    if (!File.Exists(marker) || new FileInfo(marker).Length > 1024 || File.ReadAllText(marker) != nonce)
                        throw new InvalidOperationException("Owned fixture marker differs; preserve all files");
                    Directory.Delete(fixture, recursive: true);
                }
            }
            catch (Exception error) { cleanupErrors.Add("Own fixture cleanup: " + error.Message); }
            var report = new
            {
                schemaVersion = 1,
                status = failure is null && cleanupErrors.Count == 0 ? "passed_native_no_deletion_probe" : "failed",
                scope = "Actual production BuildStartInfo and optional copied WinExe early entry; own Temp native Forms probe; not an uninstall lifecycle test",
                startedAt, finishedAt = DateTimeOffset.UtcNow, workerPid, workerStartTime,
                actualAppEntry,
                fixtureRoot = fixture, fixtureRemoved = !Directory.Exists(fixture),
                tests = Checks, failure, cleanupErrors,
                actualUninstallExecuted = false, registrationTouched = false, defaultApplicationDataTouched = false,
                processEnvironmentRestored = Environment.GetEnvironmentVariable("RETAIL_LINK_TEST_ROOT") == oldTestRoot,
            };
            File.WriteAllText(Path.Combine(output, "uninstall-launcher-checks.json"),
                JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }), new UTF8Encoding(false));
        }
        return failure is null && cleanupErrors.Count == 0 ? 0 : 1;
    }

    private static IReadOnlyList<ProcessRow> Processes()
    {
        using var snapshot = CreateToolhelp32Snapshot(0x00000002, 0);
        if (snapshot.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error());
        var entry = new ProcessEntry { Size = (uint)Marshal.SizeOf<ProcessEntry>() };
        var rows = new List<ProcessRow>();
        if (!Process32First(snapshot, ref entry)) throw new Win32Exception(Marshal.GetLastWin32Error());
        do { rows.Add(new ProcessRow((int)entry.ProcessId, (int)entry.ParentProcessId, entry.Executable ?? "")); }
        while (Process32Next(snapshot, ref entry));
        if (Marshal.GetLastWin32Error() != 18) throw new Win32Exception(Marshal.GetLastWin32Error());
        return rows;
    }

    private static string HashAllowedApp(string path)
    {
        var metadata = new FileInfo(path);
        if (!metadata.Exists || metadata.Length <= 0 || metadata.Length >= MaximumFileBytes)
            throw new InvalidOperationException("Actual App input must be an ordinary nonempty file smaller than 300MiB; oversized inputs are metadata only");
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
        if (stream.Length != metadata.Length || stream.Length >= MaximumFileBytes)
            throw new IOException("App size changed before hashing");
        return Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
    }

    private static object CheckActualAppEntry(string sourcePath, string fixture, string install,
        string previousTrace, string output, List<Process> ownedProcesses)
    {
        var source = PathSafety.RejectLinks(sourcePath);
        var metadata = new FileInfo(source);
        Check(metadata.Exists && metadata.Length > 0 && metadata.Length < MaximumFileBytes,
            "Actual App input size checked before content read/hash/copy",
            new { source, logicalBytes = metadata.Exists ? metadata.Length : 0 });
        var sourceHash = HashAllowedApp(source);
        var copied = Path.Combine(install, "零售通.exe");
        File.Copy(source, copied, overwrite: false);
        Check(new FileInfo(copied).Length == metadata.Length && HashAllowedApp(copied) == sourceHash,
            "Exact actual App bytes copied only into own fake installation",
            new { source, sourceSha256 = sourceHash, copied });
        // Preserve the helper trace and require a newly written trace for the
        // actual App phase. No file is deleted by the fake worker script.
        File.Move(previousTrace, Path.Combine(install, "helper-trace.json"));
        var testRoot = Path.Combine(fixture, "actual-app-test-only-runtime");
        var childTemporary = Path.Combine(fixture, "actual-app-worker-temp");
        Directory.CreateDirectory(childTemporary);
        var start = new ProcessStartInfo(copied)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            WorkingDirectory = Environment.GetFolderPath(Environment.SpecialFolder.System),
        };
        start.ArgumentList.Add("--uninstall");
        start.Environment["RETAIL_LINK_TEST_ROOT"] = testRoot;
        start.Environment["TEMP"] = childTemporary;
        start.Environment["TMP"] = childTemporary;
        start.Environment["DOTNET_BUNDLE_EXTRACT_BASE_DIR"] = Path.Combine(fixture, "actual-app-bundle");
        var watch = Stopwatch.StartNew();
        var app = Process.Start(start) ?? throw new InvalidOperationException("Copied App entry failed to start");
        ownedProcesses.Add(app);
        var rootPid = app.Id;
        var descendants = new HashSet<int> { rootPid };
        var observed = new Dictionary<int, ProcessRow>();
        var capturedPowerShell = new HashSet<int>();
        double? exitedAfterMilliseconds = null;
        byte[]? traceBytes = null;
        while (watch.ElapsedMilliseconds < 30000)
        {
            var snapshot = Processes();
            bool changed;
            do
            {
                changed = false;
                foreach (var row in snapshot)
                    if (descendants.Contains(row.ParentId) && descendants.Add(row.Id)) changed = true;
            } while (changed);
            foreach (var row in snapshot.Where(row => descendants.Contains(row.Id)))
            {
                observed.TryAdd(row.Id, row);
                if (row.Id != rootPid && row.Executable.StartsWith("python", StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException("Actual --uninstall unexpectedly started a Python descendant");
                if (row.ParentId == rootPid && row.Executable.Equals("powershell.exe", StringComparison.OrdinalIgnoreCase)
                    && capturedPowerShell.Add(row.Id))
                {
                    try
                    {
                        var process = Process.GetProcessById(row.Id);
                        var expectedEngine = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),
                            "WindowsPowerShell", "v1.0", "powershell.exe");
                        if (!process.HasExited && string.Equals(process.MainModule?.FileName, expectedEngine, StringComparison.OrdinalIgnoreCase))
                            ownedProcesses.Add(process);
                        else process.Dispose();
                    }
                    catch (ArgumentException) { } // Process exited between metadata snapshot and opening its handle.
                }
            }
            if (app.HasExited && exitedAfterMilliseconds is null) exitedAfterMilliseconds = watch.Elapsed.TotalMilliseconds;
            if (!app.HasExited && watch.ElapsedMilliseconds >= 10000)
                throw new TimeoutException("Actual --uninstall App entry did not exit within fixed 10s bound");
            if (app.HasExited && File.Exists(previousTrace)
                && ownedProcesses.Skip(1).All(process => process.HasExited))
            {
                // Only read after the observed own worker exits and its writer
                // has closed. Trace content is bounded before any read.
                using var stream = new FileStream(previousTrace, FileMode.Open, FileAccess.Read, FileShare.None);
                Check(stream.Length > 0 && stream.Length <= 1048576, "Actual entry trace size bounded before reading");
                using var memory = new MemoryStream();stream.CopyTo(memory);traceBytes = memory.ToArray();
                break;
            }
            Thread.Sleep(25); // Bounded observation only, never a second launch/retry.
        }
        Check(app.HasExited && app.ExitCode == 0 && exitedAfterMilliseconds.HasValue && exitedAfterMilliseconds.Value < 10000,
            "Actual copied WinExe early --uninstall entry exits promptly",
            new { pid = rootPid, exitCode = app.HasExited ? app.ExitCode : (int?)null, exitedAfterMilliseconds });
        Check(traceBytes is not null, "Actual App entry launches own no-deletion probe and produces a new trace");
        File.WriteAllBytes(Path.Combine(output, "actual-app-entry-trace.json"), traceBytes!);
        using var trace = JsonDocument.Parse(traceBytes!);
        var value = trace.RootElement;
        var probePid = value.GetProperty("pid").GetInt32();
        Check(probePid != rootPid && descendants.Contains(probePid),
            "New trace PID is an observed descendant of exact copied App", new { appPid = rootPid, probePid });
        Check(value.GetProperty("installDirectory").GetString() == install,
            "Actual App --uninstall passes its own fake-install root literally");
        Check(value.GetProperty("consoleHandle").GetInt64() == 0,
            "Actual App entry probe GetConsoleWindow is zero");
        var windows = value.GetProperty("windows").EnumerateArray().ToArray();
        Check(windows.Any(window => window.GetProperty("Visible").GetBoolean()
                && window.GetProperty("ProcessId").GetInt32() == probePid
                && window.GetProperty("ClassName").GetString()!.StartsWith("WindowsForms", StringComparison.Ordinal)
                && window.GetProperty("Title").GetString() == "零售通 · 无删除启动验证")
              && windows.All(window => window.GetProperty("ClassName").GetString() != "ConsoleWindowClass"),
            "Actual App entry produces visible own Forms and no console class", windows.Select(window => window.Clone()).ToArray());
        Check(!Directory.Exists(testRoot), "Actual early entry creates no application Data/backend test root");
        Check(!Directory.Exists(Path.Combine(testRoot, "Temporary", "RetailLink")),
            "Actual early entry writes no backend-ready workspace");
        Check(observed.Values.All(row => row.Id == rootPid || !row.Executable.StartsWith("python", StringComparison.OrdinalIgnoreCase)),
            "No Python descendant observed across actual App/probe lifetime",
            new { observationSleepMilliseconds = 25, processes = observed.Values.ToArray() });
        return new
        {
            status = "passed_actual_copied_app_entry_no_deletion_probe", source, sourceSha256 = sourceHash,
            copiedAppPath = copied, appPid = rootPid, probePid, exitedAfterMilliseconds,
            observedProcesses = observed.Values.ToArray(), observationSleepMilliseconds = 25,
            testRoot, dataRootCreated = Directory.Exists(testRoot), actualUninstallExecuted = false,
        };
    }

    private const string ProbeScript = """
param([string]$InstallDir)
$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public sealed class LauncherProbeWindow {
 public long Handle {get;set;} public int ProcessId {get;set;}
 public bool Visible {get;set;} public string ClassName {get;set;} public string Title {get;set;}
}
public static class LauncherProbeNative {
 public delegate bool Callback(IntPtr window,IntPtr value);
 [DllImport("kernel32.dll")] public static extern IntPtr GetConsoleWindow();
 [DllImport("user32.dll")] private static extern bool EnumWindows(Callback callback,IntPtr value);
 [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window,out uint processId);
 [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr window);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] private static extern int GetClassName(IntPtr window,StringBuilder text,int capacity);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] private static extern int GetWindowText(IntPtr window,StringBuilder text,int capacity);
 public static LauncherProbeWindow[] OwnWindows(int processId) {
  List<LauncherProbeWindow> result=new List<LauncherProbeWindow>();
  EnumWindows(delegate(IntPtr window,IntPtr value) {
   uint owner;GetWindowThreadProcessId(window,out owner);if(owner!=(uint)processId)return true;
   StringBuilder name=new StringBuilder(256),title=new StringBuilder(512);
   GetClassName(window,name,name.Capacity);GetWindowText(window,title,title.Capacity);
   result.Add(new LauncherProbeWindow{Handle=window.ToInt64(),ProcessId=(int)owner,Visible=IsWindowVisible(window),ClassName=name.ToString(),Title=title.ToString()});
   return true;
  },IntPtr.Zero);
  return result.ToArray();
 }
}
'@
[Windows.Forms.Application]::EnableVisualStyles()
$script:probeWindows=@();$script:sampleTaken=$false;$script:probeError=$null
$console=[LauncherProbeNative]::GetConsoleWindow().ToInt64()
$script:form=New-Object Windows.Forms.Form
$script:form.Text='零售通 · 无删除启动验证'
$script:form.StartPosition='CenterScreen'
$script:form.ClientSize=New-Object Drawing.Size(420,130)
$label=New-Object Windows.Forms.Label
$label.Text='仅验证原生窗口可见且无控制台；不执行卸载。'
$label.Dock='Fill';$label.TextAlign='MiddleCenter';$script:form.Controls.Add($label)
$watch=[Diagnostics.Stopwatch]::new()
$script:sampleTimer=New-Object Windows.Forms.Timer;$script:sampleTimer.Interval=250
$script:sampleTimer.Add_Tick({
 $script:sampleTimer.Stop()
 try{$script:probeWindows=@([LauncherProbeNative]::OwnWindows($PID));$script:sampleTaken=$true}catch{$script:probeError=$_.Exception.ToString()}
})
$script:closeTimer=New-Object Windows.Forms.Timer;$script:closeTimer.Interval=2000
$script:closeTimer.Add_Tick({$script:closeTimer.Stop();$script:form.Close()})
$script:form.Add_Shown({$watch.Start();$script:sampleTimer.Start();$script:closeTimer.Start()})
[Windows.Forms.Application]::Run($script:form)
$watch.Stop();$script:sampleTimer.Dispose();$script:closeTimer.Dispose();$script:form.Dispose()
$trace=Join-Path (Split-Path -Parent $PSScriptRoot) 'trace.json'
$result=@{pid=$PID;installDirectory=$InstallDir;consoleHandle=$console;windows=@($script:probeWindows);sampleTaken=$script:sampleTaken;probeError=$script:probeError;closeTimerMilliseconds=2000;elapsedShownMilliseconds=$watch.Elapsed.TotalMilliseconds;noDeletion=$true;noRegistration=$true}
[IO.File]::WriteAllText($trace,($result|ConvertTo-Json -Depth 8),[Text.UTF8Encoding]::new($false))
if($console-ne0-or-not$script:sampleTaken-or$script:probeError){exit 1}
exit 0
""";
}
