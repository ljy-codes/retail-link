using System.Diagnostics;
using System.Security.AccessControl;
using System.Text;
using System.Text.Json;

namespace RetailLink.Setup;

internal static class InstallDataAssociationChecks
{
    private static readonly List<object> Checks = new();
    private static readonly string Root = Path.Combine(Path.GetTempPath(), "RetailLink-Association-" + Guid.NewGuid().ToString("N"));
    private const string Version = "0.2.26";
    private static int next;
    private static void Check(bool value, string name)
    {
        Checks.Add(new { name, passed = value });
        if (!value) throw new InvalidOperationException(name);
    }
    private static bool Rejected(Action action)
    {
        try { action(); return false; } catch (Exception) { return true; }
    }

    private sealed class Fixture
    {
        internal string Home = Path.Combine(Root, (++next).ToString("D2"));
        internal string Data => Path.Combine(Home, "保留资料");
        internal string Marker => Path.Combine(Data, InstallDataAssociation.MarkerName);
        internal string Old => Path.Combine(Home, "旧位置 C", "零售通");
        internal string New => Path.Combine(Home, "新位置 D", "零售通");
        internal string Backups => Path.Combine(Home, "文档", "零售通", "安装恢复");
        internal byte[] Original = Array.Empty<byte>();
        internal Fixture(bool marker = true)
        {
            Directory.CreateDirectory(Home);
            if (!marker) return;
            Directory.CreateDirectory(Data);
            Save(Identity());
            Directory.CreateDirectory(Path.Combine(Data, "原始资料"));
            File.WriteAllText(Path.Combine(Data, "原始资料", "保留.txt"), "OWN TEMP BUSINESS SENTINEL", new UTF8Encoding(false));
            Original = File.ReadAllBytes(Marker);
        }
        internal Dictionary<string, object?> Identity() => new()
        {
            ["name"] = "零售通", ["platform"] = "windows", ["version"] = Version,
            ["installLocation"] = Old, ["dataLocation"] = Data,
            ["updatedAt"] = "2026-12-05T00:00:00+08:00",
            ["extension"] = new { enabled = true, value = "extra field preserved" },
        };
        internal void Save(Dictionary<string, object?> identity) => File.WriteAllText(Marker,
            JsonSerializer.Serialize(identity, new JsonSerializerOptions { WriteIndented = true }), new UTF8Encoding(false));
        internal InstallDataAssociationSnapshot Inspect(string? target = null) =>
            InstallDataAssociation.Inspect(target ?? New, Version, Data, Backups);
        internal bool Unchanged() => File.ReadAllBytes(Marker).AsSpan().SequenceEqual(Original);
    }

    public static int Main()
    {
        var stopwatch = Stopwatch.StartNew();
        string? error = null;
        Directory.CreateDirectory(Root);
        try
        {
            var missing = new Fixture(false);
            missing.Inspect().Prepare().Apply();
            Check(!Directory.Exists(missing.Data) && !Directory.Exists(missing.Backups), "Missing Data is accepted with no directory or marker writes");
            Directory.CreateDirectory(missing.Data);
            missing.Inspect().Prepare().Apply();
            Check(!Directory.EnumerateFileSystemEntries(missing.Data).Any() && !Directory.Exists(missing.Backups), "Empty Data is accepted without taking ownership or writing backups");

            var cancel = new Fixture();
            var snapshot = cancel.Inspect();
            Check(snapshot.RequiresReassociation && snapshot.OldInstallDirectory == cancel.Old
                && snapshot.NewInstallDirectory == cancel.New && snapshot.MarkerSha256?.Length == 64, "Retained identity exposes old and new locations and exact confirmation hash");
            Check(cancel.Unchanged() && !Directory.Exists(cancel.Backups) && !Directory.Exists(cancel.New), "Inspection/cancel performs no writes");
            Check(Rejected(() => snapshot.Prepare()) && Rejected(() => snapshot.Prepare(new string('0', 64))), "Reassociation rejects absent or incorrect explicit confirmation");
            Check(cancel.Unchanged() && !Directory.Exists(cancel.Backups), "Rejected confirmation leaves all Data unchanged");

            var same = new Fixture();
            var sameSnapshot = same.Inspect(same.Old);
            sameSnapshot.Prepare().Apply();
            Check(!sameSnapshot.RequiresReassociation && same.Unchanged() && !Directory.Exists(same.Backups), "Normal reinstall to same location needs no confirmation and leaves marker byte identical");

            var success = new Fixture();
            var markerAcl = new FileInfo(success.Marker).GetAccessControl().GetSecurityDescriptorSddlForm(AccessControlSections.Access | AccessControlSections.Owner | AccessControlSections.Group);
            var confirmed = success.Inspect();
            var transaction = confirmed.Prepare(confirmed.MarkerSha256);
            Check(success.Unchanged() && !Directory.Exists(success.Backups), "Prepare is read only even after explicit confirmation");
            transaction.ValidateUnchanged(); transaction.Apply();
            Check(transaction.IsApplied && transaction.BackupPath is not null && File.Exists(transaction.BackupPath)
                && File.ReadAllBytes(transaction.BackupPath).AsSpan().SequenceEqual(success.Original), "Changed installation location creates a durable byte exact visible recovery backup");
            using (var before = JsonDocument.Parse(success.Original))
            using (var after = JsonDocument.Parse(File.ReadAllBytes(success.Marker)))
            {
                Check(after.RootElement.GetProperty("installLocation").GetString() == success.New, "Confirmed retained Data now belongs to new installation location");
                Check(after.RootElement.GetProperty("updatedAt").GetString() != before.RootElement.GetProperty("updatedAt").GetString(), "Reassociation updates identity timestamp");
                foreach (var property in before.RootElement.EnumerateObject().Where(p => p.Name is not "installLocation" and not "updatedAt"))
                    Check(JsonElement.DeepEquals(property.Value, after.RootElement.GetProperty(property.Name)), "Other identity value preserved: " + property.Name);
            }
            Check(File.ReadAllText(Path.Combine(success.Data, "原始资料", "保留.txt")) == "OWN TEMP BUSINESS SENTINEL"
                && !Directory.Exists(success.New) && !Directory.Exists(success.Old), "Business sentinel and program locations are never moved or modified");
            Check(Directory.EnumerateFiles(success.Data).Select(Path.GetFileName).SequenceEqual(new[] { InstallDataAssociation.MarkerName }), "Successful File.Replace leaves no temporary or displaced marker files");
            Check(new FileInfo(success.Marker).GetAccessControl().GetSecurityDescriptorSddlForm(AccessControlSections.Access | AccessControlSections.Owner | AccessControlSections.Group) == markerAcl,
                "Atomic reassociation retains original marker ACL and owner/group");
            transaction.Rollback();
            Check(!transaction.IsApplied && success.Unchanged() && File.Exists(transaction.BackupPath), "Installation failure restores exact original marker and retains durable backup");
            Check(Directory.EnumerateFiles(success.Data).Select(Path.GetFileName).SequenceEqual(new[] { InstallDataAssociation.MarkerName }), "Successful rollback leaves no temporary or displaced marker files");
            Check(new FileInfo(success.Marker).GetAccessControl().GetSecurityDescriptorSddlForm(AccessControlSections.Access | AccessControlSections.Owner | AccessControlSections.Group) == markerAcl,
                "Atomic rollback retains original marker ACL and owner/group");
            transaction.Rollback();
            Check(success.Unchanged(), "Rollback can safely be called twice");

            var crossDrive = new Fixture();
            var driveTarget = @"D:\RetailLink-Association-" + Guid.NewGuid().ToString("N") + @"\零售通";
            var crossSnapshot = crossDrive.Inspect(driveTarget);
            var crossTransaction = crossSnapshot.Prepare(crossSnapshot.MarkerSha256); crossTransaction.Apply();
            using (var current = JsonDocument.Parse(File.ReadAllBytes(crossDrive.Marker)))
                Check(Path.GetPathRoot(crossDrive.Old) == @"C:\" && current.RootElement.GetProperty("installLocation").GetString() == driveTarget
                    && !Directory.Exists(driveTarget), "Actual C to D drive association works without moving Data or creating installation directory");
            crossTransaction.Rollback(); Check(crossDrive.Unchanged(), "Actual C to D association rolls back byte exactly");

            var external = new Fixture(); var externalSnapshot = external.Inspect();
            var externalTransaction = externalSnapshot.Prepare(externalSnapshot.MarkerSha256); externalTransaction.Apply();
            var externalBytes = Encoding.UTF8.GetBytes("external modification must not be overwritten");
            File.WriteAllBytes(external.Marker, externalBytes);
            Check(Rejected(externalTransaction.Rollback) && File.ReadAllBytes(external.Marker).AsSpan().SequenceEqual(externalBytes)
                && File.Exists(externalTransaction.BackupPath), "Rollback never overwrites an externally changed marker");

            var changed = new Fixture(); var beforeChange = changed.Inspect();
            File.AppendAllText(changed.Marker, " ");
            Check(Rejected(() => beforeChange.Prepare(beforeChange.MarkerSha256)), "Confirmation token expires when marker bytes change before Prepare");
            var changedApply = new Fixture(); var beforeApply = changedApply.Inspect();
            var prepared = beforeApply.Prepare(beforeApply.MarkerSha256); File.AppendAllText(changedApply.Marker, " ");
            var changedBytes = File.ReadAllBytes(changedApply.Marker);
            Check(Rejected(prepared.ValidateUnchanged) && Rejected(prepared.Apply)
                && File.ReadAllBytes(changedApply.Marker).AsSpan().SequenceEqual(changedBytes)
                && !Directory.Exists(changedApply.Backups), "Marker change after confirmation aborts installation before backup or marker write");
            var emptyChanged = new Fixture(false); var emptyPrepared = emptyChanged.Inspect().Prepare();
            Directory.CreateDirectory(emptyChanged.Data); File.WriteAllText(Path.Combine(emptyChanged.Data, "unknown.txt"), "keep");
            Check(Rejected(emptyPrepared.Apply) && !File.Exists(emptyChanged.Marker), "New unknown content in previously empty Data is not adopted");

            var unknown = new Fixture(false); Directory.CreateDirectory(unknown.Data);
            File.WriteAllText(Path.Combine(unknown.Data, "keep.txt"), "unknown");
            Check(Rejected(() => unknown.Inspect()) && File.ReadAllText(Path.Combine(unknown.Data, "keep.txt")) == "unknown", "Unknown nonempty Data is rejected without changing its files");
            foreach (var field in new Fixture().Identity().Keys)
            {
                var invalid = new Fixture(); var value = invalid.Identity(); value.Remove(field); invalid.Save(value);
                if (field == "extension") continue;
                Check(Rejected(() => invalid.Inspect()), "Missing required marker field is rejected: " + field);
            }
            foreach (var (field, value) in new (string, object?)[]
            {
                ("name", "Other"), ("platform", "mac"), ("platform", "WINDOWS"), ("version", "0.2.25"),
                ("version", "0.2.28"), ("dataLocation", Path.Combine(Root, "wrong data")),
                ("installLocation", "relative\\app"), ("installLocation", @"\\localhost\C$\app"),
                ("installLocation", @"\\?\C:\app"), ("installLocation", @"C:\app:stream"),
                ("installLocation", @"C:\Temp\CON"), ("installLocation", @"C:\Temp\bad."),
                ("installLocation", @"%TEMP%\app"), ("installLocation", Path.GetPathRoot(Root)),
                ("updatedAt", "invalid-date"), ("updatedAt", 123),
            })
            {
                var invalid = new Fixture(); var identity = invalid.Identity(); identity[field] = value; invalid.Save(identity);
                var bytes = File.ReadAllBytes(invalid.Marker);
                Check(Rejected(() => invalid.Inspect()) && File.ReadAllBytes(invalid.Marker).AsSpan().SequenceEqual(bytes), "Invalid marker rejected and retained: " + field + "=" + value);
            }
            foreach (var raw in new[] { "not json", "{}", "[]", "{\"name\":\"零售通\",\"name\":\"零售通\"}" })
            {
                var invalid = new Fixture(); File.WriteAllText(invalid.Marker, raw);
                Check(Rejected(() => invalid.Inspect()) && File.ReadAllText(invalid.Marker) == raw, "Damaged/duplicate JSON rejected without repair: " + raw);
            }
            var nestedDuplicate = new Fixture();
            File.WriteAllText(nestedDuplicate.Marker, Encoding.UTF8.GetString(nestedDuplicate.Original).Replace("\"enabled\": true", "\"enabled\": true, \"enabled\": false"));
            Check(Rejected(() => nestedDuplicate.Inspect()), "Duplicate JSON keys inside preserved extension fields are rejected");
            var oversized = new Fixture(); File.WriteAllBytes(oversized.Marker, new byte[16385]);
            Check(Rejected(() => oversized.Inspect()) && new FileInfo(oversized.Marker).Length == 16385, "Marker size limit is enforced before parsing");
            var overlap = new Fixture();
            Check(Rejected(() => InstallDataAssociation.Inspect(overlap.New, Version, overlap.Data, Path.Combine(overlap.Data, "backup")))
                && Rejected(() => InstallDataAssociation.Inspect(overlap.New, Version, overlap.Data, Path.Combine(overlap.New, "backup")))
                && Rejected(() => InstallDataAssociation.Inspect(overlap.New, Version, overlap.Data, Path.Combine(overlap.Old, "backup"))), "Recovery backup may not overlap Data, new install or prior install");

            var backupFailure = new Fixture(); var backupSnapshot = backupFailure.Inspect();
            var backupTransaction = backupSnapshot.Prepare(backupSnapshot.MarkerSha256);
            Directory.CreateDirectory(Path.GetDirectoryName(backupFailure.Backups)!); File.WriteAllText(backupFailure.Backups, "blocked backup destination");
            Check(Rejected(backupTransaction.Apply) && backupFailure.Unchanged(), "Unusable recovery destination prevents installation from modifying original marker");
            var replaceFailure = new Fixture(); var replaceSnapshot = replaceFailure.Inspect();
            var replaceTransaction = replaceSnapshot.Prepare(replaceSnapshot.MarkerSha256);
            using (var held = new FileStream(replaceFailure.Marker, FileMode.Open, FileAccess.Read, FileShare.Read))
                Check(Rejected(replaceTransaction.Apply) && replaceFailure.Unchanged()
                    && replaceTransaction.BackupPath is not null && File.Exists(replaceTransaction.BackupPath), "Atomic replacement failure keeps original Data identity and durable recovery backup");

            var linked = new Fixture(); var junction = Path.Combine(linked.Home, "linked parent");
            Directory.CreateDirectory(Path.Combine(linked.Home, "external"));
            using (var process = new Process())
            {
                process.StartInfo = new ProcessStartInfo(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "cmd.exe"))
                {
                    UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
                    Arguments = $"/d /c mklink /J \"{junction}\" \"{Path.Combine(linked.Home, "external")}\"",
                };
                process.Start(); _ = process.Handle;
                var output = process.StandardOutput.ReadToEndAsync(); var stderr = process.StandardError.ReadToEndAsync();
                if (!process.WaitForExit(10000)) { process.Kill(); throw new TimeoutException("Junction fixture timeout"); }
                Task.WaitAll(output, stderr);
                Check(process.ExitCode == 0, "Own temporary junction fixture created");
            }
            try
            {
                Check(Rejected(() => linked.Inspect(Path.Combine(junction, "零售通"))), "New installation through linked ancestor is rejected");
                var identity = linked.Identity(); identity["installLocation"] = Path.Combine(junction, "零售通"); linked.Save(identity);
                Check(Rejected(() => linked.Inspect()), "Recorded prior installation through linked ancestor is rejected");
                Check(Rejected(() => InstallDataAssociation.Inspect(linked.New, Version, linked.Data, Path.Combine(junction, "recovery"))), "Backup through linked ancestor is rejected");
            }
            finally { Directory.Delete(junction); }
        }
        catch (Exception failure) { error = failure.ToString(); }
        finally { if (Directory.Exists(Root)) Directory.Delete(Root, true); }
        Console.WriteLine(JsonSerializer.Serialize(new
        {
            scope = "own Temp files only; no real application Data, HKCU, GUI or installation",
            passed = Checks.Count(x => (bool)x.GetType().GetProperty("passed")!.GetValue(x)!), failed = error is null ? 0 : 1,
            elapsedMs = stopwatch.Elapsed.TotalMilliseconds, checks = Checks, error, ownedFixtureRemoved = !Directory.Exists(Root),
        }));
        return error is null ? 0 : 1;
    }
}
