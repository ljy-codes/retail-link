using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Win32.SafeHandles;

namespace RetailLink.Windows;

// Only explicit fake environments and an in-memory registration adapter are used.
// No Install, production Open(string), HKCU mutation, GUI or real App is invoked.
internal static class NativeUninstallChecks
{
    private const long MaximumFile = 314572800;
    private static readonly List<object> Cases = new();
    private static readonly Dictionary<string, object?> NoChildEvidence = new();
    private static UninstallResult? LastResult;
    private static bool DiagnosticOnly;
    private static int assertions;
    private static readonly Stopwatch Total = Stopwatch.StartNew();
    private static string TestRoot = "";

    private static readonly string[] CompleteTargets =
    {
        "history", "history_deleted", "daily.sqlite3", "daily.sqlite3-wal", "daily.sqlite3-shm",
        "preferences.json", "import_templates.json", "import_sessions", "dataset_templates.json",
        "format_baselines.json", "desktop_onboarding.json", "logs", "operations/state.json",
        "writeback/settings.json", "writeback/templates.json", "WebView2",
    };

    [STAThread]
    public static int Main(string[] args)
    {
        if (!OperatingSystem.IsWindows()) throw new PlatformNotSupportedException("Windows native file tests required");
        DiagnosticOnly = args.SequenceEqual(new[] { "--diagnostic-one" });
        if (args.Length != 0 && !DiagnosticOnly) throw new ArgumentException("Unknown test arguments");
        TestRoot = Path.Combine(Path.GetTempPath(), "RetailLink-NativeUninstallChecks-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(TestRoot);
        var previousTestRoot = Environment.GetEnvironmentVariable("RETAIL_LINK_TEST_ROOT");
        Environment.SetEnvironmentVariable("RETAIL_LINK_TEST_ROOT", TestRoot);
        try
        {
            Run("normal-preserves-all-data-marker-and-recovers-program", () =>
            {
                using var f = new Fixture(); f.PopulateProtected(); var before = f.DataSnapshot(); var manifest = f.ManifestBytes;
                var result = f.Execute(false);
                Check(result.Succeeded && f.Registration.Removed, "Normal succeeds using in-memory registration");
                Check(before.SequenceEqual(f.DataSnapshot()), "Every Data file and marker retains original bytes");
                Check(!File.Exists(f.Program) && !File.Exists(f.Manifest), "Only owned program and manifest are removed");
                Check(f.Recovery.HasRecovered(f.Program, f.ProgramBytes), "Program bytes exist in durable own-temp recovery");
                Check(f.Recovery.HasRecovered(f.Manifest, manifest), "Manifest is recoverable");
            });
            Run("normal-unowned-data-is-retained-without-adoption", () =>
            {
                using var f = new Fixture(); File.WriteAllText(f.Marker, "unowned-marker"); var before = f.DataSnapshot();
                Check(f.Execute(false).Succeeded, "Normal does not require adopting unknown Data");
                Check(before.SequenceEqual(f.DataSnapshot()), "Unknown Data is untouched");
            });
            Run("normal-does-not-create-missing-data", () =>
            {
                using var f = new Fixture(); Directory.Delete(f.Data, true);
                Check(f.Execute(false).Succeeded && !Directory.Exists(f.Data), "Normal never creates missing Data");
            });
            Run("complete-white-list-and-protected-retention", () =>
            {
                using var f = new Fixture(); f.PopulateWhiteList(); f.PopulateProtected(); var protectedBefore = f.ProtectedSnapshot();
                var marker = File.ReadAllBytes(f.Marker); var result = f.Execute(true);
                Check(result.Succeeded && f.Registration.Removed, "Complete succeeds with retained content");
                foreach (var relative in CompleteTargets)
                    Check(!File.Exists(f.DataPath(relative)) && !Directory.Exists(f.DataPath(relative)), "White-listed target removed: " + relative);
                Check(protectedBefore.SequenceEqual(f.ProtectedSnapshot()), "Originals/exports/backups/price/profit/unknown/Documents unchanged");
                Check(File.ReadAllBytes(f.Marker).AsSpan().SequenceEqual(marker), "Retained Data preserves original ownership bytes");
                Check(Directory.Exists(f.DataPath("empty-unknown")), "Unknown empty directory preserved");
                var identity = JsonNode.Parse(File.ReadAllText(f.Marker))!;
                Check(identity["version"]!.GetValue<string>() == "0.2.26"
                    && identity["installLocation"]!.GetValue<string>() == f.Install
                    && identity["dataLocation"]!.GetValue<string>() == f.Data, "Retained marker still matches same-version/same-path reinstall");
                Check(f.Recovery.Moves.All(m => Within(m.Destination, f.Documents)), "All recovery destinations stay in own durable Documents");
            });
            Run("complete-keeps-marker-for-only-empty-unknown-directory", () =>
            {
                using var f = new Fixture(); Directory.CreateDirectory(f.DataPath("empty-unknown")); var marker = File.ReadAllBytes(f.Marker);
                Check(f.Execute(true).Succeeded, "Complete can retain an empty unknown directory");
                Check(File.ReadAllBytes(f.Marker).AsSpan().SequenceEqual(marker), "Empty directory still requires original marker");
            });
            Run("complete-only-marker-is-recovered-and-empty-root-removed", () =>
            {
                using var f = new Fixture(); var marker = File.ReadAllBytes(f.Marker);
                Check(f.Execute(true).Succeeded, "Complete marker-only Data succeeds");
                Check(!Directory.Exists(f.Data), "Empty Data root removed nonrecursively");
                Check(f.Recovery.HasRecovered(f.Marker, marker), "Ownership marker remains recoverable");
            });
            Run("cancelled-close-does-not-recreate-concurrently-moved-identity", () =>
            {
                using var f = new Fixture(); var marker = File.ReadAllBytes(f.Marker);
                var concurrentLocation = Path.Combine(f.Root, "identity-moved-by-callback.json");
                var result = f.Open().Execute(true, normalCloseCallback: () => { File.Move(f.Marker, concurrentLocation); return false; });
                Check(!result.Succeeded, "Cancelled close callback prevents uninstall");
                Check(f.Recovery.Moves.Count == 0 && !f.Registration.Removed, "Cancel before mutation performs no recovery or registration removal");
                Check(!File.Exists(f.Marker), "Cancel does not recreate an identity moved externally during callback");
                Check(File.ReadAllBytes(concurrentLocation).AsSpan().SequenceEqual(marker), "Externally moved original identity remains unchanged");
                f.AssertRetryable();
            });
            Run("identity-replaced-before-first-data-move-is-never-adopted", () =>
            {
                using var f = new Fixture(); f.PopulateWhiteList(); var replacement = Encoding.UTF8.GetBytes("unknown-concurrent-identity");
                var replaced = false;
                var result = f.Open().Execute(true, new SynchronousProgress(progress =>
                {
                    if (replaced || progress.Stage != "清理应用数据") return;
                    File.WriteAllBytes(f.Marker, replacement); replaced = true;
                }), normalCloseCallback: () => true);
                Check(replaced && !result.Succeeded, "Changed identity immediately before data recovery stops uninstall");
                Check(f.Recovery.Moves.Count == 0 && !f.Registration.Removed, "No data or program move follows identity replacement");
                Check(File.ReadAllBytes(f.Marker).AsSpan().SequenceEqual(replacement), "Unknown concurrent identity is neither adopted nor overwritten");
                f.AssertRetryable();
            });
            Run("modified-and-unknown-program-files-retained", () =>
            {
                using var f = new Fixture(); var changed = Encoding.UTF8.GetBytes("modified-user-content"); File.WriteAllBytes(f.Payload, changed);
                var unknown = f.WriteInstall("unknown.txt", "unknown"); var result = f.Execute(false);
                Check(result.Succeeded, "Modified program retention is not silent deletion");
                Check(File.ReadAllBytes(f.Payload).AsSpan().SequenceEqual(changed) && File.ReadAllText(unknown) == "unknown", "Modified and unknown files preserved");
                Check(result.Retained.Count > 0 && Directory.Exists(f.Install), "Retained program directory is reported");
            });

            foreach (var relative in new[] { "../outside.txt", "C:/outside.txt", "app:stream", "CON", "app/payload.", "install-manifest.json", "APP/PAYLOAD.DAT" })
            {
                var late = relative;
                Run("late-malicious-manifest-entry-" + relative, () =>
                {
                    using var f = new Fixture(); f.EditManifest(node => node["files"]!.AsArray().Add(new JsonObject
                    { ["path"] = late, ["bytes"] = 1, ["sha256"] = new string('0', 64) }));
                    AssertOpenRejected(f, () => f.Open(), "Entire list must be validated before any earlier valid move");
                });
            }
            foreach (var field in new[] { "name", "version", "installLocation", "schemaVersion" })
            {
                var invalidField = field;
                Run("manifest-identity-" + field, () =>
                {
                    using var f = new Fixture(); f.EditManifest(node => node[invalidField] = invalidField == "schemaVersion"
                        ? JsonValue.Create(999) : JsonValue.Create(invalidField == "version" ? "0.2.28" : "invalid"));
                    AssertOpenRejected(f, () => f.Open(), "Manifest identity mismatch rejected");
                });
            }
            foreach (var field in new[] { "name", "version", "install", "manifest", "digest" })
            {
                var invalidField = field;
                Run("registration-identity-" + field, () =>
                {
                    using var f = new Fixture(); var r = f.Registration.Current;
                    f.Registration.Current = invalidField switch
                    {
                        "name" => r with { Name = "Other" }, "version" => r with { Version = "0.2.28" },
                        "install" => r with { InstallLocation = Path.Combine(f.Root, "other") },
                        "manifest" => r with { InstallManifest = Path.Combine(f.Root, "outside-manifest.json") },
                        _ => r with { InstallManifestSha256 = new string('0', 64) },
                    };
                    AssertOpenRejected(f, () => f.Open(), "Registration mismatch rejected before moves");
                });
            }
            Run("explicit-current-version-rejects-consistently-future-registration", () =>
            {
                using var f = new Fixture(); f.EditManifest(node => node["version"] = "0.2.28");
                f.Registration.Current = f.Registration.Current with { Version = "0.2.28" };
                AssertOpenRejected(f, () => f.Open(currentVersion: "0.2.26"), "Current worker cannot adopt future version");
            });
            foreach (var field in new[] { "name", "platform", "version", "installLocation", "dataLocation" })
            {
                var invalidField = field;
                Run("complete-data-identity-" + field, () =>
                {
                    using var f = new Fixture(); var node = JsonNode.Parse(File.ReadAllText(f.Marker))!.AsObject(); node[invalidField] = "invalid";
                    File.WriteAllText(f.Marker, node.ToJsonString()); AssertExecuteRejectedWithoutMoves(f, true, "Wrong Data identity cannot be cleaned");
                });
            }
            Run("protected-install-root-rejected", () =>
            {
                using var f = new Fixture(); AssertOpenRejected(f,
                    () => NativeUninstallEngine.Open(f.Install, f.Environment(extraProtected: new[] { f.Install }), f.Registration), "Protected directory refused");
            });
            Run("listed-file-became-directory-rejected-before-move", () =>
            {
                using var f = new Fixture(); File.Delete(f.Payload); Directory.CreateDirectory(f.Payload);
                AssertOpenRejected(f, () => f.Open(), "Late listed path that became directory rejected before valid program move");
            });
            Run("install-root-junction-rejected", () =>
            {
                using var f = new Fixture(); var external = Path.Combine(f.Root, "external-install"); Directory.Move(f.Install, external); Native.MakeJunction(f.Install, external);
                AssertOpenRejected(f, () => f.Open(), "Linked installation root rejected");
                Check(File.Exists(Path.Combine(external, "零售通.exe")), "External junction content preserved");
            });
            Run("listed-ancestor-junction-rejected-before-first-move", () =>
            {
                using var f = new Fixture(); var app = Path.GetDirectoryName(f.Payload)!; var external = Path.Combine(f.Root, "external-app"); Directory.Move(app, external); Native.MakeJunction(app, external);
                AssertOpenRejected(f, () => f.Open(), "Linked listed ancestor rejected");
                Check(File.ReadAllText(Path.Combine(external, "payload.dat")) == "payload-v1", "External linked content preserved");
            });
            Run("late-complete-target-junction-blocks-all-data-and-program-moves", () =>
            {
                using var f = new Fixture(); f.WriteData("history/one.json", "keep-until-preflight");
                var outside = Path.Combine(f.Root, "outside-cache"); Directory.CreateDirectory(outside); File.WriteAllText(Path.Combine(outside, "keep"), "keep");
                Native.MakeJunction(f.DataPath("WebView2"), outside);
                AssertExecuteRejectedWithoutMoves(f, true, "All white-listed subtrees preflight before any move");
                Check(File.ReadAllText(Path.Combine(outside, "keep")) == "keep", "Reparse target preserved");
            });
            Run("locked-program-keeps-manifest-and-registration", () =>
            {
                using var f = new Fixture(); UninstallResult? result = null;
                using (var hold = new FileStream(f.Payload, FileMode.Open, FileAccess.Read, FileShare.None)) result = f.Execute(false);
                Check(result is not null && !result.Succeeded, "Locked program produces failure"); f.AssertRetryable();
                Check(File.ReadAllText(f.Payload) == "payload-v1", "Locked file untouched");
            });
            Run("recovery-failure-keeps-manifest-and-registration", () =>
            {
                using var f = new Fixture(); f.Recovery.Fail = source => Same(source, f.Payload);
                Check(!f.Execute(false).Succeeded, "Recovery failure reported"); f.AssertRetryable();
                Check(File.ReadAllText(f.Payload) == "payload-v1", "No permanent fallback deletion");
            });
            Run("partial-directory-recovery-failure-reports-both-locations", () =>
            {
                using var f = new Fixture(); var source = f.DataPath("history");
                var original = Encoding.UTF8.GetBytes("original-partial-recovery");
                f.WriteData("history/one.json", Encoding.UTF8.GetString(original)); f.WriteData("history/two.json", "still-at-source");
                string? partialDestination = null;
                f.Recovery.BeforeMove = (current, destination, directory) =>
                {
                    if (!Same(current, source)) return;
                    Check(directory, "Partial fault target is a directory"); partialDestination = destination;
                    Directory.CreateDirectory(destination); File.Move(Path.Combine(current, "one.json"), Path.Combine(destination, "one.json"));
                    throw new IOException("Injected partial directory recovery failure");
                };
                var result = f.Execute(true); Check(!result.Succeeded, "Partial recovery failure cannot report success"); f.AssertRetryable();
                Check(partialDestination is not null && File.ReadAllText(Path.Combine(source, "two.json")) == "still-at-source", "Unmoved content remains at source");
                Check(File.ReadAllBytes(Path.Combine(partialDestination!, "one.json")).AsSpan().SequenceEqual(original), "Already moved original bytes remain recoverable");
                var failures = string.Join("\n", result.Failed);
                Check(failures.Contains(source, StringComparison.OrdinalIgnoreCase) && failures.Contains(partialDestination!, StringComparison.OrdinalIgnoreCase), "Failure names both source and partial recovery destination");
            });
            Run("manifest-recovery-failure-keeps-registration-and-marker", () =>
            {
                using var f = new Fixture(); var marker = File.ReadAllBytes(f.Marker); f.Recovery.Fail = source => Same(source, f.Manifest);
                Check(!f.Execute(true).Succeeded, "Manifest move failure reported"); f.AssertRetryable();
                Check(File.ReadAllBytes(f.Marker).AsSpan().SequenceEqual(marker), "Marker restored after failed finalization");
            });
            Run("registration-delete-failure-restores-original-manifest-and-marker", () =>
            {
                using var f = new Fixture(); var marker = File.ReadAllBytes(f.Marker); f.Registration.ThrowOnRemove = true;
                Check(!f.Execute(true).Succeeded, "Registration removal failure reported"); f.AssertRetryable();
                Check(File.ReadAllBytes(f.Marker).AsSpan().SequenceEqual(marker), "Original marker restored byte-for-byte");
            });
            Run("registration-token-change-is-not-deleted", () =>
            {
                using var f = new Fixture(); f.Recovery.AfterMove = (source, _) => { if (Same(source, f.Program)) f.Registration.Current = f.Registration.Current with { Token = "changed" }; };
                Check(!f.Execute(false).Succeeded, "Changed registration rejected"); f.AssertRetryable();
            });
            Run("changed-shortcut-target-preserved-owned-target-recovered", () =>
            {
                using var f = new Fixture(); var changed = f.Write("desktop/changed.lnk", "changed-link"); var owned = f.Write("start/owned.lnk", "owned-link");
                f.ShortcutReader.Targets[changed] = Path.Combine(f.Root, "foreign.exe"); f.ShortcutReader.Targets[owned] = f.Program;
                f.Shortcuts.Add(new(changed, "changed")); f.Shortcuts.Add(new(owned, "owned"));
                Check(f.Execute(false).Succeeded, "Shortcut cleanup succeeds");
                Check(File.ReadAllText(changed) == "changed-link", "Changed shortcut target retained");
                Check(!File.Exists(owned) && f.Recovery.HasRecovered(owned, Encoding.UTF8.GetBytes("owned-link")), "Owned shortcut recoverable");
            });
            Run("oversized-locked-shortcut-is-metadata-only", () =>
            {
                using var f = new Fixture(); var shortcut = f.Write("desktop/oversized.lnk", "placeholder");
                f.Shortcuts.Add(new(shortcut, "oversized")); using var hold = Native.Sparse(shortcut, MaximumFile + 1);
                Check(f.Execute(false).Succeeded, "Oversized locked shortcut does not invoke the unconfigured reader");
                Check(File.Exists(shortcut) && new FileInfo(shortcut).Length == MaximumFile + 1, "Oversized shortcut is preserved using metadata only");
                Check(!f.Recovery.Moves.Any(move => Same(move.Source, shortcut)), "Oversized shortcut is not read, hashed, or recovered");
            });
            Run("shortcut-changed-during-reader-is-not-moved", () =>
            {
                using var f = new Fixture(); var shortcut = f.Write("desktop/racing.lnk", "original-link");
                f.Shortcuts.Add(new(shortcut, "racing")); f.ShortcutReader.Targets[shortcut] = f.Program;
                f.ShortcutReader.BeforeRead = path => File.WriteAllText(path, "new-user-link");
                Check(!f.Execute(false).Succeeded, "Shortcut changed after initial hash prevents successful uninstall");
                Check(File.ReadAllText(shortcut) == "new-user-link" && !f.Recovery.Moves.Any(move => Same(move.Source, shortcut)), "Changed shortcut remains untouched");
                f.AssertRetryable();
            });
            Run("oversized-program-metadata-only-no-open-or-hash", () =>
            {
                using var f = new Fixture(); using var hold = Native.Sparse(f.Payload, MaximumFile + 1);
                var result = f.Execute(false);
                Check(result.Succeeded && File.Exists(f.Payload) && new FileInfo(f.Payload).Length == MaximumFile + 1, "Oversized locked program retained using metadata only");
                Check(!f.Recovery.Moves.Any(m => Same(m.Source, f.Payload)), "Oversized file was not moved/read/hashed");
            });
            Run("oversized-manifest-rejected-before-content-read", () =>
            {
                using var f = new Fixture(); using var hold = Native.Sparse(f.Manifest, MaximumFile + 1);
                var error = Rejection(() => f.Open());
                Check(error is not null && !IsSharingFailure(error), "Manifest size cap precedes locked content access");
                Check(f.Recovery.Moves.Count == 0 && !f.Registration.Removed, "Oversized manifest causes no changes");
            });
            Run("oversized-identity-rejected-before-content-read", () =>
            {
                using var f = new Fixture(); using var hold = Native.Sparse(f.Marker, MaximumFile + 1);
                var result = f.Execute(true);
                Check(!result.Succeeded && !result.Failed.Any(s => s.Contains("used by another process", StringComparison.OrdinalIgnoreCase)), "Identity size cap precedes content read");
                Check(f.Recovery.Moves.Count == 0 && !f.Registration.Removed && File.Exists(f.Manifest), "Oversized marker prevents all moves and remains unadopted");
            });
            Run("marker-move-failure-retains-original-identity", () =>
            {
                using var f = new Fixture(); var marker = File.ReadAllBytes(f.Marker); f.Recovery.Fail = source => Same(source, f.Marker);
                Check(!f.Execute(true).Succeeded, "Marker recovery failure reported"); f.AssertRetryable();
                Check(File.ReadAllBytes(f.Marker).AsSpan().SequenceEqual(marker), "Identity not lost on recovery failure");
            });
            Run("new-marker-during-cleanup-never-overwritten", () =>
            {
                using var f = new Fixture(); var marker = File.ReadAllBytes(f.Marker); var replacement = Encoding.UTF8.GetBytes("concurrently-created-unknown-marker");
                f.Recovery.AfterMove = (source, _) => { if (Same(source, f.Marker)) File.WriteAllBytes(f.Marker, replacement); };
                Check(!f.Execute(true).Succeeded, "New marker/content prevents successful finalization");
                Check(File.ReadAllBytes(f.Marker).AsSpan().SequenceEqual(replacement), "Unknown replacement marker not overwritten");
                Check(f.Recovery.HasRecovered(f.Marker, marker), "Original valid marker remains recoverable"); f.AssertRetryable();
            });
            // Irreversible for this test process only, so run after all other cases.
            Run("os-no-child-process-control-and-native-core-normal-complete", NoChildCore);
        }
        finally
        {
            Environment.SetEnvironmentVariable("RETAIL_LINK_TEST_ROOT", previousTestRoot);
            RemoveOwnedTree(TestRoot);
        }
        var failures = Cases.Count(row => !(bool)row.GetType().GetProperty("passed")!.GetValue(row)!);
        Console.WriteLine(JsonSerializer.Serialize(new { scope = "native uninstall core with own-temp files, memory registration and production durable move through a fault-injection adapter; no real install/HKCU/GUI", pid = Environment.ProcessId, sessionId = Process.GetCurrentProcess().SessionId, elapsedMs = Total.Elapsed.TotalMilliseconds, caseCount = Cases.Count, assertions, failed = failures, cases = Cases, noChildProcess = NoChildEvidence, fixtureRootRemoved = !Directory.Exists(TestRoot) }));
        return failures == 0 ? 0 : 1;
    }

    private static void Run(string name, Action action)
    {
        if (DiagnosticOnly && name is not "normal-preserves-all-data-marker-and-recovers-program" and not "complete-white-list-and-protected-retention") return;
        var start = assertions; var watch = Stopwatch.StartNew(); Exception? error = null;
        LastResult = null;
        try { action(); } catch (Exception e) { error = e; }
        Cases.Add(new { name, passed = error is null, assertions = assertions - start, elapsedMs = watch.Elapsed.TotalMilliseconds, error = error?.ToString(), uninstallResult = error is null ? null : LastResult });
    }
    private static void Check(bool value, string message) { assertions++; if (!value) throw new InvalidOperationException(message); }
    private static Exception? Rejection(Action action) { try { action(); return null; } catch (Exception error) { return error; } }
    private static bool IsSharingFailure(Exception error) => error is IOException io && (io.HResult & 0xffff) is 32 or 33;
    private static void AssertOpenRejected(Fixture f, Action action, string reason)
    {
        var before = Hash(f.Manifest); Check(Rejection(action) is not null, reason);
        Check(f.Recovery.Moves.Count == 0 && !f.Registration.Removed, "Rejected Open performed no move or registration removal");
        Check(File.Exists(f.Program) && Hash(f.Manifest) == before, "Rejected Open preserves program and manifest");
    }
    private static void AssertExecuteRejectedWithoutMoves(Fixture f, bool complete, string reason)
    {
        var before = Hash(f.Manifest); UninstallResult? result = null; var error = Rejection(() => result = f.Execute(complete));
        Check(error is not null || result is { Succeeded: false }, reason);
        Check(f.Recovery.Moves.Count == 0 && !f.Registration.Removed && Hash(f.Manifest) == before, "Invalid cleanup input precedes every move");
    }
    private static string Hash(string path)
    {
        if (new FileInfo(path).Length > MaximumFile) throw new InvalidOperationException("Test refuses to read/hash oversized input");
        using var stream = File.OpenRead(path); return Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
    }
    private static bool Same(string a, string b) => string.Equals(Path.GetFullPath(a).TrimEnd('\\'), Path.GetFullPath(b).TrimEnd('\\'), StringComparison.OrdinalIgnoreCase);
    private static bool Within(string a, string b) => Same(a, b) || Path.GetFullPath(a).StartsWith(Path.GetFullPath(b).TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase);
    private static void RemoveOwnedTree(string root)
    {
        if (!Directory.Exists(root)) return;
        foreach (var entry in Directory.EnumerateFileSystemEntries(root))
        {
            var attr = File.GetAttributes(entry);
            if ((attr & FileAttributes.ReparsePoint) != 0) { if ((attr & FileAttributes.Directory) != 0) Directory.Delete(entry); else File.Delete(entry); }
            else if ((attr & FileAttributes.Directory) != 0) RemoveOwnedTree(entry); else File.Delete(entry);
        }
        Directory.Delete(root);
    }

    private sealed class Fixture : IDisposable
    {
        public string Root { get; } = Path.Combine(TestRoot, Guid.NewGuid().ToString("N"));
        public string Install => Path.Combine(Root, "install"); public string Data => Path.Combine(Root, "Data");
        public string Documents => Path.Combine(Root, "Documents"); public string Program => Path.Combine(Install, "零售通.exe");
        public string Payload => Path.Combine(Install, "app", "payload.dat"); public string Manifest => Path.Combine(Install, "install-manifest.json");
        public string Marker => Path.Combine(Data, "desktop-install.json");
        public byte[] ProgramBytes { get; } = Encoding.UTF8.GetBytes("fictional-program-not-executable");
        public byte[] ManifestBytes => File.ReadAllBytes(Manifest);
        public MemoryRegistration Registration { get; } = new(); public MovingRecovery Recovery { get; }
        public FakeShortcutReader ShortcutReader { get; } = new(); public List<UninstallShortcut> Shortcuts { get; } = new();
        private readonly List<string> protectedFiles = new();
        public Fixture()
        {
            Directory.CreateDirectory(Install); Directory.CreateDirectory(Data); Directory.CreateDirectory(Documents);
            Recovery = new MovingRecovery(Root); File.WriteAllBytes(Program, ProgramBytes); WriteInstall("app/payload.dat", "payload-v1");
            File.WriteAllText(Marker, JsonSerializer.Serialize(new { name = "零售通", platform = "windows", version = "0.2.26", installLocation = Install, dataLocation = Data }));
            var entries = new[] { "零售通.exe", "app/payload.dat" }.Select(relative => new { path = relative, bytes = new FileInfo(Path.Combine(Install, relative)).Length, sha256 = Hash(Path.Combine(Install, relative)) });
            File.WriteAllText(Manifest, JsonSerializer.Serialize(new { schemaVersion = 1, name = "零售通", version = "0.2.26", installLocation = Install, files = entries }));
            Registration.Current = new("零售通", "0.2.26", Install, Manifest, Hash(Manifest), "initial-token");
        }
        public string Write(string relative, string value) { var path = Path.Combine(Root, relative.Replace('/', '\\')); Directory.CreateDirectory(Path.GetDirectoryName(path)!); File.WriteAllText(path, value, new UTF8Encoding(false)); return path; }
        public string WriteInstall(string relative, string value) => Write("install/" + relative, value);
        public string WriteData(string relative, string value) => Write("Data/" + relative, value);
        public string DataPath(string relative) => Path.Combine(Data, relative.Replace('/', '\\'));
        public UninstallEnvironment Environment(IEnumerable<string>? extraProtected = null, string? currentVersion = null) =>
            new(Data, Documents, new[] { Data, Documents, Path.Combine(Root, "protected") }.Concat(extraProtected ?? Array.Empty<string>()), Shortcuts, Recovery, ShortcutReader, currentVersion: currentVersion);
        public NativeUninstallSession Open(string? currentVersion = null) => NativeUninstallEngine.Open(Install, Environment(currentVersion: currentVersion), Registration);
        public UninstallResult Execute(bool complete) => LastResult = Open().Execute(complete, normalCloseCallback: () => true);
        public void EditManifest(Action<JsonObject> edit)
        {
            var node = JsonNode.Parse(File.ReadAllText(Manifest))!.AsObject(); edit(node); File.WriteAllText(Manifest, node.ToJsonString());
            Registration.Current = Registration.Current with { InstallManifestSha256 = Hash(Manifest) };
        }
        public string[] DataSnapshot() => Directory.EnumerateFiles(Data, "*", SearchOption.AllDirectories).OrderBy(p => p, StringComparer.Ordinal).Select(p => p + "=" + Hash(p)).ToArray();
        public string[] ProtectedSnapshot() => protectedFiles.OrderBy(p => p, StringComparer.Ordinal).Select(p => p + "=" + Hash(p)).ToArray();
        public void PopulateProtected()
        {
            foreach (var relative in new[] { "原始资料/original.xlsx", "exports/backup.xlsx", "writeback/backups/original.xlsx", "writeback/operations/restore.json", "unknown.bin", "价格监控.sqlite3", "利润核算.sqlite3" }) protectedFiles.Add(WriteData(relative, "protected:" + relative));
            protectedFiles.Add(Write("Documents/user-document.xlsx", "protected Documents")); Directory.CreateDirectory(DataPath("empty-unknown"));
        }
        public void PopulateWhiteList()
        {
            foreach (var relative in CompleteTargets)
                if (relative is "history" or "history_deleted" or "logs" or "WebView2" or "import_sessions") WriteData(relative + "/fixture", "removable");
                else WriteData(relative, "removable");
        }
        public void AssertRetryable()
        {
            Check(!Registration.Removed, "Registration remains for retry");
            Check(File.Exists(Manifest) && Hash(Manifest) == Registration.OriginalManifestHash, "Original manifest remains/restored for retry");
        }
        public void Dispose() => RemoveOwnedTree(Root);
    }

    private sealed class MemoryRegistration : IUninstallRegistration
    {
        private UninstallRegistrationSnapshot current = null!;
        public UninstallRegistrationSnapshot Current { get => current; set { current = value; OriginalManifestHash ??= value.InstallManifestSha256; } }
        public string? OriginalManifestHash { get; private set; } public bool Removed; public bool ThrowOnRemove;
        public UninstallRegistrationSnapshot Read() => Removed ? throw new InvalidOperationException("Removed fake registration") : Current;
        public void RemoveIfUnchanged(UninstallRegistrationSnapshot expected)
        {
            if (ThrowOnRemove) throw new UnauthorizedAccessException("Injected fake registration refusal");
            if (Current != expected) throw new InvalidOperationException("Fake registration changed"); Removed = true;
        }
    }
    private sealed record MoveRecord(string Source, string Destination, bool Directory);
    private sealed class MovingRecovery(string root) : IUninstallRecovery
    {
        public readonly List<MoveRecord> Moves = new(); public Func<string, bool>? Fail; public Action<string, string>? AfterMove;
        public Action<string, string, bool>? BeforeMove;
        public void Move(string source, string destination, bool directory)
        {
            if (!Within(source, root) || !Within(destination, root)) throw new InvalidOperationException("Test recovery refuses any foreign path");
            if (Fail?.Invoke(source) == true) throw new IOException("Injected native recovery refusal");
            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
            BeforeMove?.Invoke(source, destination, directory);
            new DurableUninstallRecovery().Move(source, destination, directory);
            Moves.Add(new(source, destination, directory)); AfterMove?.Invoke(source, destination);
        }
        public bool HasRecovered(string source, byte[] bytes) => Moves.Any(m => Same(m.Source, source) && File.Exists(m.Destination)
            && new FileInfo(m.Destination).Length <= MaximumFile && File.ReadAllBytes(m.Destination).AsSpan().SequenceEqual(bytes));
    }
    private sealed class FakeShortcutReader : IUninstallShortcutReader
    {
        public readonly Dictionary<string, string> Targets = new(StringComparer.OrdinalIgnoreCase);
        public Action<string>? BeforeRead;
        public string ReadTarget(string path) { BeforeRead?.Invoke(path); return Targets[path]; }
    }
    private sealed class SynchronousProgress(Action<UninstallProgress> action) : IProgress<UninstallProgress>
    {
        public void Report(UninstallProgress value) => action(value);
    }

    private static void NoChildCore()
    {
        var command = Path.Combine(System.Environment.GetFolderPath(System.Environment.SpecialFolder.System), "where.exe");
        NoChildEvidence["controlExecutable"] = command;
        Check(File.Exists(command), "Known child creation control exists");
        using (var baseline = Process.Start(new ProcessStartInfo(command, "/?") { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true })!)
        {
            _ = baseline.Handle; var stdout = baseline.StandardOutput.ReadToEndAsync(); var stderr = baseline.StandardError.ReadToEndAsync();
            if (!baseline.WaitForExit(10000)) { baseline.Kill(); throw new TimeoutException("Baseline control deadline"); }
            Check(Task.WaitAll(new Task[] { stdout, stderr }, 1000) && baseline.ExitCode == 0, "Same valid child control starts before mitigation");
            NoChildEvidence["baselineExitCode"] = baseline.ExitCode;
        }
        NoChildEvidence["activePolicyFlags"] = Native.EnableNoChildren();
        Win32Exception? denial = null;
        try
        {
            using var child = Process.Start(new ProcessStartInfo(command, "/?") { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true });
            if (child is not null && !child.WaitForExit(10000)) { child.Kill(); throw new TimeoutException("Post-mitigation control deadline"); }
        }
        catch (Win32Exception error) { denial = error; }
        NoChildEvidence["childDenied"] = denial is not null;
        NoChildEvidence["nativeErrorCode"] = denial?.NativeErrorCode;
        NoChildEvidence["denialMessage"] = denial?.Message;
        Check(denial is Win32Exception, "OS denies the previously successful same child creation control");
        foreach (var complete in new[] { false, true })
        {
            using var f = new Fixture(); f.PopulateWhiteList(); f.PopulateProtected();
            var before = f.DataSnapshot(); var protectedBefore = f.ProtectedSnapshot(); var marker = File.ReadAllBytes(f.Marker);
            var result = f.Execute(complete);
            Check(result.Succeeded && f.Registration.Removed && f.Recovery.HasRecovered(f.Program, f.ProgramBytes), "Native core succeeds with child processes OS-blocked: " + complete);
            Check(protectedBefore.SequenceEqual(f.ProtectedSnapshot()), "Protected content survives with child processes OS-blocked: " + complete);
            Check(File.ReadAllBytes(f.Marker).AsSpan().SequenceEqual(marker), "Retained Data identity remains original with child processes OS-blocked: " + complete);
            if (complete)
                foreach (var relative in CompleteTargets)
                    Check(!File.Exists(f.DataPath(relative)) && !Directory.Exists(f.DataPath(relative)), "Complete target recovered without any child process: " + relative);
            else Check(before.SequenceEqual(f.DataSnapshot()), "Normal Data snapshot stays unchanged with child processes OS-blocked");
            NoChildEvidence[complete ? "completeSucceeded" : "normalSucceeded"] = result.Succeeded;
        }
        var crossVolumeRoot = Environment.GetEnvironmentVariable("RETAIL_LINK_TEST_CROSS_VOLUME_ROOT")
            ?? throw new InvalidOperationException("Explicit own cross-volume test root is required");
        Check(!Directory.Exists(crossVolumeRoot) && !File.Exists(crossVolumeRoot), "Cross-volume test root must be new");
        Check(!string.Equals(Path.GetPathRoot(crossVolumeRoot), Path.GetPathRoot(TestRoot), StringComparison.OrdinalIgnoreCase), "Cross-volume probe actually uses different volumes");
        Directory.CreateDirectory(crossVolumeRoot);
        try
        {
            using var f = new Fixture(); var source = Path.Combine(crossVolumeRoot, "source-directory");
            Directory.CreateDirectory(Path.Combine(source, "nested")); Directory.CreateDirectory(Path.Combine(source, "empty-directory"));
            var bytes = Encoding.UTF8.GetBytes("cross-volume-original-bytes");
            File.WriteAllBytes(Path.Combine(source, "nested", "original.bin"), bytes);
            var destination = Path.Combine(f.Documents, "cross-volume-recovered");
            new DurableUninstallRecovery().Move(source, destination, directory: true);
            Check(!Directory.Exists(source), "Cross-volume directory source removed after durable verification");
            Check(File.ReadAllBytes(Path.Combine(destination, "nested", "original.bin")).AsSpan().SequenceEqual(bytes), "Cross-volume directory content is unchanged");
            Check(Directory.Exists(Path.Combine(destination, "empty-directory")), "Cross-volume recovery preserves empty directory");
            var fileSource = Path.Combine(crossVolumeRoot, "single-file.bin"); File.WriteAllBytes(fileSource, bytes);
            var fileDestination = Path.Combine(f.Documents, "cross-volume-file.bin");
            new DurableUninstallRecovery().Move(fileSource, fileDestination, directory: false);
            Check(!File.Exists(fileSource) && File.ReadAllBytes(fileDestination).AsSpan().SequenceEqual(bytes), "Cross-volume file recovery retains original bytes");
            NoChildEvidence["crossVolumeSourceRoot"] = Path.GetPathRoot(crossVolumeRoot);
            NoChildEvidence["crossVolumeDestinationRoot"] = Path.GetPathRoot(TestRoot);
            NoChildEvidence["crossVolumeDirectoryAndFileSucceeded"] = true;
        }
        finally { RemoveOwnedTree(crossVolumeRoot); }
        NoChildEvidence["crossVolumeFixtureRootRemoved"] = !Directory.Exists(crossVolumeRoot);
    }

    private static class Native
    {
        // PROCESS_MITIGATION_POLICY SDK order gives ProcessChildProcessPolicy=13.
        // https://learn.microsoft.com/en-us/windows/win32/api/winnt/ne-winnt-process_mitigation_policy
        [DllImport("kernel32.dll", SetLastError = true)] private static extern bool SetProcessMitigationPolicy(int policy, ref uint buffer, nuint length);
        [DllImport("kernel32.dll", SetLastError = true)] private static extern bool GetProcessMitigationPolicy(IntPtr process, int policy, out uint buffer, nuint length);
        [DllImport("kernel32.dll")] private static extern IntPtr GetCurrentProcess();
        [DllImport("kernel32.dll", SetLastError = true)] private static extern bool DeviceIoControl(SafeFileHandle handle, uint code, byte[]? input, int inputSize, IntPtr output, int outputSize, out int bytes, IntPtr overlapped);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] private static extern SafeFileHandle CreateFileW(string path, uint access, uint share, IntPtr security, uint disposition, uint flags, IntPtr template);
        public static uint EnableNoChildren()
        {
            uint flags = 1;
            if (!SetProcessMitigationPolicy(13, ref flags, 4)) throw new Win32Exception(Marshal.GetLastWin32Error());
            if (!GetProcessMitigationPolicy(GetCurrentProcess(), 13, out flags, 4) || (flags & 1) == 0) throw new InvalidOperationException("No-child policy was not observed active");
            return flags;
        }
        public static FileStream Sparse(string path, long length)
        {
            var stream = new FileStream(path, FileMode.Open, FileAccess.ReadWrite, FileShare.None);
            if (!DeviceIoControl(stream.SafeFileHandle, 0x000900C4, null, 0, IntPtr.Zero, 0, out _, IntPtr.Zero)) { stream.Dispose(); throw new Win32Exception(Marshal.GetLastWin32Error()); }
            stream.SetLength(length); return stream;
        }
        public static void MakeJunction(string path, string target)
        {
            Directory.CreateDirectory(path);
            var substitute = Encoding.Unicode.GetBytes(@"\??\" + Path.GetFullPath(target)); var print = Encoding.Unicode.GetBytes(Path.GetFullPath(target));
            var data = new byte[16 + substitute.Length + 2 + print.Length + 2];
            BitConverter.GetBytes(0xA0000003u).CopyTo(data, 0); BitConverter.GetBytes((ushort)(data.Length - 8)).CopyTo(data, 4);
            BitConverter.GetBytes((ushort)substitute.Length).CopyTo(data, 10); BitConverter.GetBytes((ushort)(substitute.Length + 2)).CopyTo(data, 12); BitConverter.GetBytes((ushort)print.Length).CopyTo(data, 14);
            substitute.CopyTo(data, 16); print.CopyTo(data, 16 + substitute.Length + 2);
            using var handle = CreateFileW(path, 0x40000000, 7, IntPtr.Zero, 3, 0x02200000, IntPtr.Zero);
            if (handle.IsInvalid || !DeviceIoControl(handle, 0x000900A4, data, data.Length, IntPtr.Zero, 0, out _, IntPtr.Zero)) throw new Win32Exception(Marshal.GetLastWin32Error());
        }
    }
}
