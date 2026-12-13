// TEST ONLY. Executes the real published entry from a new owned Temp fixture.
// No registration writes, uninstall confirmation, engine link or real install.
using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.Json;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

namespace RetailLink.Windows.Tests;

internal static class NativeUninstallEntryChecks
{
    private const long MaximumFileBytes = 314572800;
    private const string Registration = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\RetailLink";
    private readonly record struct ProcessIdentity(int Id, long StartTimeUtcTicks, string Path);
    private sealed record ProcessRow(int Id, int ParentId, string Executable);
    private sealed record Observation(int Id, int ParentId, string Executable, long StartTimeUtcTicks, string? Path, string? Error);
    private static readonly List<object> Checks = [];
    private static readonly List<Observation> Observations = [];
    private static readonly object Gate = new();
    private static string? fixture;
    private static string? nonce;
    private static string? reportPath;
    private static int sampleCount;
    private static double maximumSampleGapMs;

    [STAThread]
    private static int Main(string[] args)
    {
        string? failure = null;
        Process? source = null, worker = null;
        ProcessIdentity? sourceIdentity = null, workerIdentity = null;
        object? markerBefore = null, markerAfter = null, dialog = null;
        object? registrationBefore = null, registrationAfter = null;
        string? sourceHash = null, workerHash = null, stage = null;
        string? cleanupError = null;
        int? sourceExit = null, workerExit = null;
        using var stopObserving = new CancellationTokenSource();
        Task? observer = null;
        var started = DateTimeOffset.UtcNow;
        var deadline = Stopwatch.StartNew();
        try
        {
            Check(args.Length == 2 && Path.IsPathFullyQualified(args[0]) && Path.IsPathFullyQualified(args[1]),
                "Explicit absolute App path and fresh report output are required");
            string app = Path.GetFullPath(args[0]);
            reportPath = Path.GetFullPath(args[1]);
            Check(!File.Exists(reportPath) && !Directory.Exists(reportPath), "No existing report overwritten");
            var current = Process.GetCurrentProcess();
            using var identity = WindowsIdentity.GetCurrent();
            bool elevated = new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
            Check(current.SessionId == 1 && !elevated, "Session1 Limited driver", new { current.SessionId, elevated });
            Check(File.Exists(app) && new FileInfo(app).Length is > 0 and <= MaximumFileBytes,
                "Source size checked before reading", new { app, bytes = File.Exists(app) ? new FileInfo(app).Length : -1 });
            sourceHash = Hash(app);
            registrationBefore = RegistrationSnapshot();
            nonce = Guid.NewGuid().ToString("N");
            fixture = Path.Combine(Path.GetTempPath(), "RetailLink-NativeEntry-" + nonce);
            Check(!Directory.Exists(fixture) && !File.Exists(fixture), "Fresh GUID fixture");
            Directory.CreateDirectory(fixture);
            File.WriteAllText(Path.Combine(fixture, ".owned-entry-fixture"), nonce, new UTF8Encoding(false));
            string install = Path.Combine(fixture, "中文 空格 & 原生入口");
            string temporary = Path.Combine(fixture, "temp");
            string testRoot = Path.Combine(fixture, "runtime-must-not-exist");
            string bundle = Path.Combine(fixture, "bundle");
            Directory.CreateDirectory(install);
            Directory.CreateDirectory(temporary);
            string copied = Path.Combine(install, "零售通.exe");
            File.Copy(app, copied, false);
            Check(Hash(copied) == sourceHash, "Fixture copy identity matches current App", new { sourceHash });
            Check(!File.Exists(Path.Combine(install, "install-manifest.json")), "No manifest installed for this error-only test");
            var info = new ProcessStartInfo(copied)
            {
                UseShellExecute = false, CreateNoWindow = true,
                WorkingDirectory = Environment.GetFolderPath(Environment.SpecialFolder.System),
            };
            info.ArgumentList.Add("--uninstall");
            info.Environment["TEMP"] = temporary;
            info.Environment["TMP"] = temporary;
            info.Environment["DOTNET_BUNDLE_EXTRACT_BASE_DIR"] = bundle;
            info.Environment["RETAIL_LINK_TEST_ROOT"] = testRoot;
            observer = Task.Run(() => Observe(current.Id, current.StartTime.ToUniversalTime().Ticks, stopObserving.Token));
            source = Process.Start(info) ?? throw new IOException("Actual App entry failed to start");
            sourceIdentity = Identify(source);
            Check(Same(sourceIdentity.Value.Path, copied), "Actual source process identity is fixture App", sourceIdentity);
            Check(source.WaitForExit(Remaining(deadline, 15000)), "Source App exits promptly after worker launch");
            sourceExit = source.ExitCode;
            Check(sourceExit == 0, "Source App entry returns zero", sourceExit);
            Check(deadline.ElapsedMilliseconds < 15000, "Early entry completes within 15 seconds", deadline.ElapsedMilliseconds);
            string stagingRoot = Path.Combine(temporary, "RetailLink-NativeUninstall");
            Check(Directory.Exists(stagingRoot), "Native worker staging root created in owned TEMP", stagingRoot);
            string[] stages = Directory.GetDirectories(stagingRoot);
            Check(stages.Length == 1, "Exactly one native stage", stages.Length);
            stage = stages[0];
            string stagedExecutable = Path.Combine(stage, "RetailLink.Uninstall.exe");
            string markerPath = Path.Combine(stage, "worker.json");
            Check(File.Exists(stagedExecutable) && new FileInfo(stagedExecutable).Length <= MaximumFileBytes,
                "Worker size checked before hashing");
            workerHash = Hash(stagedExecutable);
            using (var marker = ReadMarker(markerPath))
            {
                markerBefore = marker.RootElement.Clone();
                var m = marker.RootElement;
                Check(m.GetProperty("Protocol").GetString() == "RetailLink.NativeUninstall.Worker.v1"
                    && m.GetProperty("Token").GetString() == Path.GetFileName(stage)
                    && m.GetProperty("OwnerSid").GetString() == identity.User?.Value
                    && Same(m.GetProperty("InstallDirectory").GetString()!, install)
                    && m.GetProperty("ExecutableBytes").GetInt64() == new FileInfo(stagedExecutable).Length
                    && m.GetProperty("ExecutableSha256").GetString() == sourceHash
                    && workerHash == sourceHash && !m.GetProperty("Completed").GetBoolean(),
                    "Actual marker validates protocol/token/SID/path/size/hash before completion");
            }
            while (worker is null && deadline.ElapsedMilliseconds < 20000)
            {
                foreach (var row in Snapshot().Where(r => r.ParentId == source.Id && r.Executable.Equals("RetailLink.Uninstall.exe", StringComparison.OrdinalIgnoreCase)))
                {
                    var candidate = Process.GetProcessById(row.Id);
                    var candidateIdentity = Identify(candidate);
                    if (Same(candidateIdentity.Path, stagedExecutable) && candidateIdentity.StartTimeUtcTicks >= sourceIdentity.Value.StartTimeUtcTicks)
                    { worker = candidate; _ = worker.Handle; workerIdentity = candidateIdentity; break; }
                    candidate.Dispose();
                }
                if (worker is null) Thread.Sleep(20);
            }
            Check(worker is not null && workerIdentity is not null, "Actual worker PID/creation/path observed", workerIdentity);
            IntPtr errorWindow = IntPtr.Zero;
            string[] dialogText = [];
            while (deadline.ElapsedMilliseconds < 25000)
            {
                AssertIdentity(worker!, workerIdentity!.Value);
                foreach (var h in Windows(worker!.Id))
                {
                    if (ClassName(h) != "#32770" || WindowText(h) != "卸载零售通") continue;
                    var text = ChildTexts(h);
                    if (text.Any(t => t.Contains("无法打开卸载程序。", StringComparison.Ordinal))
                        && text.Any(t => t.Contains("安装文件和资料不会被自动清理。", StringComparison.Ordinal)))
                    { errorWindow = h; dialogText = text; break; }
                }
                if (errorWindow != IntPtr.Zero) break;
                if (worker!.HasExited) break;
                Thread.Sleep(20);
            }
            Check(errorWindow != IntPtr.Zero, "Owned native error dialog observed (no uninstall confirmation)");
            var controls = ChildWindows(errorWindow).Select(h => new
            {
                hwnd = h.ToInt64(), text = WindowText(h), nativeClass = ClassName(h),
                id = GetDlgCtrlID(h), visible = IsWindowVisible(h), enabled = IsWindowEnabled(h),
            }).ToArray();
            dialog = new { hwnd = errorWindow.ToInt64(), title = WindowText(errorWindow), nativeClass = ClassName(errorWindow), text = dialogText, controls };
            var buttons = controls.Where(c => c.nativeClass.Equals("Button", StringComparison.OrdinalIgnoreCase)
                && c.visible && c.enabled && (c.text.Replace("&", "") == "确定" || c.text.Replace("&", "") == "OK")).ToArray();
            Check(buttons.Length == 1, "Exactly one observed enabled error acknowledgement Button", buttons);
            IntPtr okay = new(buttons[0].hwnd);
            GetWindowThreadProcessId(okay, out uint okayOwner);
            Check(okay != IntPtr.Zero && okayOwner == worker!.Id,
                "Only exact worker observed error acknowledgement selected", new { okay = okay.ToInt64(), okayOwner, text = WindowText(okay), id = GetDlgCtrlID(okay) });
            AssertIdentity(worker!, workerIdentity!.Value);
            Check(PostMessage(okay, 0x00F5, IntPtr.Zero, IntPtr.Zero), "Dismiss owned error dialog via its OK button");
            Check(worker!.WaitForExit(Remaining(deadline, 4000)), "Native worker exits by original 30-second deadline");
            workerExit = worker.ExitCode;
            Check(workerExit == 1, "Missing manifest/registration fails closed with worker exit 1", workerExit);
            using (var marker = ReadMarker(markerPath))
            {
                markerAfter = marker.RootElement.Clone();
                Check(marker.RootElement.GetProperty("Completed").GetBoolean(), "Actual worker marker records Completed after error dismissal");
            }
            Check(Hash(copied) == sourceHash, "No fixture App removal on entry error");
            Check(!Directory.Exists(testRoot) && !Directory.Exists(Path.Combine(install, "Data"))
                && !Directory.Exists(Path.Combine(fixture, "Data")), "No App/Data initialization in fixture");
            Check(!Directory.EnumerateFileSystemEntries(fixture, "*backend-ready*", SearchOption.AllDirectories).Any(),
                "No backend-ready artifact in owned fixture");
            registrationAfter = RegistrationSnapshot();
            Check(JsonSerializer.Serialize(registrationBefore) == JsonSerializer.Serialize(registrationAfter),
                "Actual HKCU RetailLink registration unchanged (read-only hash snapshot)");
            stopObserving.Cancel();
            observer.Wait(2000);
            Observation[] observed;
            lock (Gate) observed = Observations.ToArray();
            Check(observed.Any(o => o.Id == source.Id) && observed.Any(o => o.Id == worker.Id), "ToolHelp observed both product processes");
            var products = ProductObservations(source.Id);
            Check(products.All(o => o.Id == source.Id || o.Id == worker.Id), "No other product descendants observed in ToolHelp sampling", products);
            Check(deadline.ElapsedMilliseconds <= 30000, "Entry test stayed within original 30-second deadline", deadline.ElapsedMilliseconds);
        }
        catch (Exception error) { failure = error.ToString(); Console.Error.WriteLine(error); }
        finally
        {
            // Only our exact source and worker identities are eligible for cleanup.
            try { CloseOwned(worker, workerIdentity); CloseOwned(source, sourceIdentity); }
            catch (Exception error) { cleanupError = error.ToString(); }
            stopObserving.Cancel();
            if (observer is not null) { try { observer.Wait(2000); } catch { } }
            worker?.Dispose(); source?.Dispose();
            var report = new
            {
                passed = failure is null && cleanupError is null,
                scope = "Actual published --uninstall entry, native staging and fail-closed error only; not installation/uninstallation acceptance",
                startedUtc = started, finishedUtc = DateTimeOffset.UtcNow, deadlineMs = 30000, elapsedMs = deadline.ElapsedMilliseconds,
                failure, cleanupError, fixture, fixtureRetainedForEvidence = true,
                sourceHash, workerHash, sourceIdentity, workerIdentity, sourceExit, workerExit, stage,
                markerBefore, markerAfter, dialog, registrationBefore, registrationAfter,
                observation = new { method = "ToolHelp snapshots from the .NET driver tree; management shell is an ancestor", sampleCount, maximumSampleGapMs,
                    limitation = "Polling can miss processes shorter than a sample gap. This is an observed descendant graph, not complete process event tracing.",
                    productProcesses = ProductObservations(sourceIdentity?.Id), driverDescendants = Observations.ToArray() },
                checks = Checks.ToArray(),
            };
            if (reportPath is not null && !File.Exists(reportPath))
            {
                Directory.CreateDirectory(Path.GetDirectoryName(reportPath)!);
                File.WriteAllText(reportPath, JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }), new UTF8Encoding(false));
            }
        }
        return failure is null && cleanupError is null ? 0 : 1;
    }

    private static void Check(bool passed, string name, object? detail = null)
    {
        Checks.Add(new { name, passed, detail });
        Console.WriteLine($"{(passed ? "PASS" : "FAIL")} {name}");
        if (!passed) throw new InvalidOperationException(name);
    }
    private static int Remaining(Stopwatch clock, int maximum)
    {
        int remaining = 30000 - (int)clock.ElapsedMilliseconds;
        if (remaining <= 0) throw new TimeoutException("Original 30-second entry deadline expired");
        return Math.Min(maximum, remaining);
    }
    private static string Hash(string path)
    {
        var file = new FileInfo(path);
        if (!file.Exists || file.Length is <= 0 or > MaximumFileBytes) throw new IOException("File size outside test read cap");
        using var stream = File.OpenRead(path);
        return Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
    }
    private static JsonDocument ReadMarker(string path)
    {
        if (!File.Exists(path) || new FileInfo(path).Length > 16384) throw new IOException("Marker not present/bounded");
        return JsonDocument.Parse(File.ReadAllBytes(path));
    }
    private static bool Same(string a, string b) => Path.GetFullPath(a).TrimEnd('\\').Equals(Path.GetFullPath(b).TrimEnd('\\'), StringComparison.OrdinalIgnoreCase);
    private static ProcessIdentity Identify(Process process) => new(process.Id, process.StartTime.ToUniversalTime().Ticks, process.MainModule?.FileName ?? throw new IOException("No process path"));
    private static void AssertIdentity(Process process, ProcessIdentity expected)
    {
        if (Identify(process) != expected) throw new IOException("Owned process identity changed; no action taken");
    }
    private static void CloseOwned(Process? process, ProcessIdentity? expected)
    {
        if (process is null || expected is null || process.HasExited) return;
        AssertIdentity(process, expected.Value);
        // Failure cleanup only. No other process or actual installed App can match.
        foreach (var window in Windows(process.Id)) PostMessage(window, 0x0010, IntPtr.Zero, IntPtr.Zero);
        if (!process.WaitForExit(500)) { AssertIdentity(process, expected.Value); process.Kill(); process.WaitForExit(1000); }
    }
    private static object RegistrationSnapshot()
    {
        using var key = Registry.CurrentUser.OpenSubKey(Registration, writable: false);
        if (key is null) return new { exists = false, valueCount = 0, sha256 = "absent" };
        static object Read(RegistryKey root) => new
        {
            values = root.GetValueNames().Order(StringComparer.Ordinal).Select(name => new
            {
                name, kind = root.GetValueKind(name).ToString(),
                value = root.GetValue(name, null, RegistryValueOptions.DoNotExpandEnvironmentNames),
            }).ToArray(),
            children = root.GetSubKeyNames().Order(StringComparer.Ordinal).Select(name =>
            { using var child = root.OpenSubKey(name, writable: false)!; return new { name, contents = Read(child) }; }).ToArray(),
        };
        byte[] bytes = JsonSerializer.SerializeToUtf8Bytes(Read(key));
        return new { exists = true, valueCount = key.ValueCount, sha256 = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant() };
    }
    private static void Observe(int driverPid, long driverTicks, CancellationToken cancellation)
    {
        var known = new HashSet<int> { driverPid };
        var captured = new HashSet<int>();
        var gap = Stopwatch.StartNew();
        while (!cancellation.IsCancellationRequested)
        {
            var rows = Snapshot();
            bool added;
            do
            {
                added = false;
                foreach (var row in rows)
                {
                    if (row.Id == driverPid || !known.Contains(row.ParentId) || known.Contains(row.Id)) continue;
                    known.Add(row.Id); added = true;
                }
            } while (added);
            foreach (var row in rows.Where(r => r.Id != driverPid && known.Contains(r.Id) && !captured.Contains(r.Id)))
            {
                try
                {
                    using var process = Process.GetProcessById(row.Id);
                    long ticks = process.StartTime.ToUniversalTime().Ticks;
                    if (ticks < driverTicks) continue;
                    string? path = null, error = null;
                    try { path = process.MainModule?.FileName; } catch (Exception e) { error = e.Message; }
                    lock (Gate) Observations.Add(new(row.Id, row.ParentId, row.Executable, ticks, path, error));
                    captured.Add(row.Id);
                }
                catch (ArgumentException) { }
                catch (InvalidOperationException) { }
            }
            sampleCount++;
            maximumSampleGapMs = Math.Max(maximumSampleGapMs, gap.Elapsed.TotalMilliseconds);
            gap.Restart();
            cancellation.WaitHandle.WaitOne(10);
        }
    }
    private static Observation[] ProductObservations(int? sourcePid)
    {
        if (sourcePid is null) return [];
        Observation[] observed;
        lock (Gate) observed = Observations.ToArray();
        var ids = new HashSet<int> { sourcePid.Value };
        bool added;
        do
        {
            added = false;
            foreach (var row in observed) if (ids.Contains(row.ParentId) && ids.Add(row.Id)) added = true;
        } while (added);
        return observed.Where(row => ids.Contains(row.Id)).ToArray();
    }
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
    private static ProcessRow[] Snapshot()
    {
        using var snapshot = CreateToolhelp32Snapshot(2, 0);
        if (snapshot.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error());
        var entry = new ProcessEntry { Size = (uint)Marshal.SizeOf<ProcessEntry>(), Executable = "" };
        var rows = new List<ProcessRow>();
        if (Process32First(snapshot, ref entry)) do { rows.Add(new((int)entry.ProcessId, (int)entry.ParentProcessId, entry.Executable)); } while (Process32Next(snapshot, ref entry));
        return rows.ToArray();
    }
    private static IntPtr[] Windows(int pid)
    {
        var result = new List<IntPtr>();
        EnumWindows((h, _) => { GetWindowThreadProcessId(h, out uint owner); if (owner == pid && IsWindowVisible(h)) result.Add(h); return true; }, IntPtr.Zero);
        return result.ToArray();
    }
    private static string[] ChildTexts(IntPtr h)
    {
        var values = new List<string>();
        EnumChildWindows(h, (child, _) => { string text = WindowText(child); if (!string.IsNullOrEmpty(text)) values.Add(text); return true; }, IntPtr.Zero);
        return values.ToArray();
    }
    private static IntPtr[] ChildWindows(IntPtr h)
    {
        var windows = new List<IntPtr>();
        EnumChildWindows(h, (child, _) => { windows.Add(child); return true; }, IntPtr.Zero);
        return windows.ToArray();
    }
    private static string WindowText(IntPtr h) { var b = new StringBuilder(16384); GetWindowText(h, b, b.Capacity); return b.ToString(); }
    private static string ClassName(IntPtr h) { var b = new StringBuilder(256); GetClassName(h, b, b.Capacity); return b.ToString(); }
    private delegate bool EnumProc(IntPtr hwnd, IntPtr parameter);
    [DllImport("kernel32.dll", SetLastError = true)] private static extern SafeFileHandle CreateToolhelp32Snapshot(uint flags, uint processId);
    [DllImport("kernel32.dll", EntryPoint = "Process32FirstW", CharSet = CharSet.Unicode, ExactSpelling = true)] private static extern bool Process32First(SafeFileHandle snapshot, ref ProcessEntry entry);
    [DllImport("kernel32.dll", EntryPoint = "Process32NextW", CharSet = CharSet.Unicode, ExactSpelling = true)] private static extern bool Process32Next(SafeFileHandle snapshot, ref ProcessEntry entry);
    [DllImport("user32.dll")] private static extern bool EnumWindows(EnumProc callback, IntPtr parameter);
    [DllImport("user32.dll")] private static extern bool EnumChildWindows(IntPtr parent, EnumProc callback, IntPtr parameter);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr h, out uint processId);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] private static extern bool IsWindowEnabled(IntPtr h);
    [DllImport("user32.dll")] private static extern int GetDlgCtrlID(IntPtr h);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetWindowText(IntPtr h, StringBuilder text, int maximum);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetClassName(IntPtr h, StringBuilder text, int maximum);
    [DllImport("user32.dll")] private static extern IntPtr GetDlgItem(IntPtr dialog, int id);
    [DllImport("user32.dll", SetLastError = true)] private static extern bool PostMessage(IntPtr h, uint message, IntPtr w, IntPtr l);
}
