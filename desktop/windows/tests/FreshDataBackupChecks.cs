using System.Globalization;
using System.Text;
using System.Text.Json;

namespace RetailLink.Setup;

internal static class FreshDataBackupChecks
{
    private static readonly List<object> Checks = [];
    private static void Check(bool ok, string name)
    { Checks.Add(new {name, passed = ok}); if (!ok) throw new Exception(name); }
    private static bool Rejected(Action action)
    { try { action(); return false; } catch (Exception) { return true; } }

    public static int Main()
    {
        var root = Path.Combine(Path.GetTempPath(), "RetailLink-FreshBackup-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        string? failure = null;
        var previousCulture = CultureInfo.CurrentCulture;
        try
        {
            string Data(string name)
            { var p = Path.Combine(root, name); Directory.CreateDirectory(p); return p; }
            void Identity(string data, string version = "0.2.30", string? location = null, string time = "2026-12-13T15:06:07.1234567+08:00")
            {
                File.WriteAllText(Path.Combine(data, InstallDataAssociation.MarkerName), JsonSerializer.Serialize(new {
                    name = "零售通", platform = "windows", version, installLocation = Path.Combine(root, "old install"),
                    dataLocation = location ?? data, updatedAt = time,
                }), new UTF8Encoding(false));
            }
            InstallDataAssociationSnapshot Inspect(string data) => InstallDataAssociation.Inspect(
                Path.Combine(root, "new install"), "0.2.32", data, Path.Combine(root, "marker backups"));

            var old = Data("old version"); Identity(old);
            try { Inspect(old); throw new Exception("Expected version conflict"); }
            catch (InstallDataConflictException error)
            { Check(error.Reason.Contains("0.2.30") && error.Reason.Contains("0.2.32"), "Conflict names actual old and new versions"); }
            var moved = Data("copied data"); Identity(moved, "0.2.32", Path.Combine(root, "other computer"));
            try { Inspect(moved); throw new Exception("Expected location conflict"); }
            catch (InstallDataConflictException error)
            { Check(error.Reason.Contains("位置"), "Copied marker reports data-location problem"); }
            var badTime = Data("bad timestamp"); Identity(badTime, "0.2.32", time: "bad timestamp");
            try { Inspect(badTime); throw new Exception("Expected time conflict"); }
            catch (InstallDataConflictException error)
            { Check(error.Reason.Contains("更新时间"), "Invalid timestamp reports its own cause"); }
            var valid = Data("valid"); Identity(valid, "0.2.32");
            foreach (var culture in new[] {"zh-CN", "en-US", "ar-SA", "th-TH"})
            {
                CultureInfo.CurrentCulture = CultureInfo.GetCultureInfo(culture);
                Check(Inspect(valid).Version == "0.2.32", "Roundtrip timestamp works under " + culture);
            }

            var data = Data("preserve intact 中文"); Identity(data);
            var marker = File.ReadAllBytes(Path.Combine(data, InstallDataAssociation.MarkerName));
            Directory.CreateDirectory(Path.Combine(data, "原始资料"));
            Directory.CreateDirectory(Path.Combine(data, "empty unknown"));
            File.WriteAllBytes(Path.Combine(data, "原始资料", "原件.xlsx"), [0, 1, 2, 255]);
            File.WriteAllText(Path.Combine(data, "price.sqlite3"), "synthetic data");
            var plan = FreshDataBackupPlan.Inspect(data);
            Check(Directory.Exists(data) && !Directory.Exists(plan.BackupDirectory), "Planning recovery has no writes");
            Check(Rejected(() => plan.Preserve(false)) && Directory.Exists(data), "Without confirmation nothing moves");
            plan.Preserve(true);
            Check(!Directory.Exists(data) && Directory.Exists(plan.BackupDirectory), "Confirmed plan moves whole folder to sibling");
            Check(File.ReadAllBytes(Path.Combine(plan.BackupDirectory, InstallDataAssociation.MarkerName)).AsSpan().SequenceEqual(marker), "Original invalid marker is preserved byte for byte");
            Check(File.ReadAllBytes(Path.Combine(plan.BackupDirectory, "原始资料", "原件.xlsx")).AsSpan().SequenceEqual(new byte[] {0,1,2,255}), "Original business file bytes preserved");
            Check(Directory.Exists(Path.Combine(plan.BackupDirectory, "empty unknown")), "Unknown empty directory preserved");
            Check(!File.Exists(Path.Combine(data, InstallDataAssociation.MarkerName)), "Recovery does not invent a current-version identity");
            Check(Rejected(() => plan.Preserve(true)), "Cannot reuse a completed recovery plan");

            var modified = Data("modified marker"); Identity(modified); var changedPlan = FreshDataBackupPlan.Inspect(modified);
            Identity(modified, "0.2.28");
            Check(Rejected(() => changedPlan.Preserve(true)) && Directory.Exists(modified) && !Directory.Exists(changedPlan.BackupDirectory), "Changed marker during confirmation stops recovery");
            var occupied = Data("occupied backup"); Identity(occupied); var occupiedPlan = FreshDataBackupPlan.Inspect(occupied);
            Directory.CreateDirectory(occupiedPlan.BackupDirectory); File.WriteAllText(Path.Combine(occupiedPlan.BackupDirectory, "keep.txt"), "keep");
            Check(Rejected(() => occupiedPlan.Preserve(true)) && File.ReadAllText(Path.Combine(occupiedPlan.BackupDirectory, "keep.txt")) == "keep", "Existing backup is never overwritten");
            var missingMarker = Data("unknown data"); File.WriteAllText(Path.Combine(missingMarker, "keep.txt"), "unknown");
            Check(Rejected(() => Inspect(missingMarker)), "Unknown data is still refused for direct adoption");
            var unknownPlan = FreshDataBackupPlan.Inspect(missingMarker); unknownPlan.Preserve(true);
            Check(File.ReadAllText(Path.Combine(unknownPlan.BackupDirectory, "keep.txt")) == "unknown", "Unknown contents can be retained without being imported");
            var corrupt = Data("damaged marker"); File.WriteAllText(Path.Combine(corrupt, InstallDataAssociation.MarkerName), "{invalid}");
            var corruptPlan = FreshDataBackupPlan.Inspect(corrupt); corruptPlan.Preserve(true);
            Check(File.ReadAllText(Path.Combine(corruptPlan.BackupDirectory, InstallDataAssociation.MarkerName)) == "{invalid}", "Damaged marker is preserved rather than repaired");
            var program = Data("old program"); File.WriteAllText(Path.Combine(program, "零售通.exe"), "old program bytes");
            var forceData = Data("force old data"); Identity(forceData, "0.2.26");
            var force = new ForceReinstallPlan(program, program, new[] {program, forceData});
            force.PreserveAfterApplicationClosed();
            Check(!Directory.Exists(program) && !Directory.Exists(forceData) && force.Backups.All(p => Directory.Exists(p.BackupDirectory)), "Force plan preserves both program and invalid old data");
            force.Rollback();
            Check(File.ReadAllText(Path.Combine(program, "零售通.exe")) == "old program bytes" && Directory.Exists(forceData), "Install failure rollback restores both original paths");
            var partialProgram = Data("partial old program"); File.WriteAllText(Path.Combine(partialProgram, "keep"), "program");
            var partialData = Data("partial old data"); File.WriteAllText(Path.Combine(partialData, "keep"), "data");
            var partial = new ForceReinstallPlan(partialProgram, partialProgram, new[] {partialProgram, partialData});
            Directory.CreateDirectory(partial.Backups[1].BackupDirectory);
            Check(Rejected(partial.PreserveAfterApplicationClosed), "Existing second backup stops multi-folder operation");
            partial.Rollback();
            Check(Directory.Exists(partialProgram) && Directory.Exists(partialData), "Partial backup failure restores first folder without deleting second");
            var collisionProgram = Data("new-content collision"); File.WriteAllText(Path.Combine(collisionProgram, "keep"), "old");
            var collision = new ForceReinstallPlan(collisionProgram, collisionProgram, new[] {collisionProgram});
            collision.PreserveAfterApplicationClosed(); Directory.CreateDirectory(collisionProgram);
            File.WriteAllText(Path.Combine(collisionProgram, "new file"), "new");
            Check(Rejected(collision.Rollback) && File.ReadAllText(Path.Combine(collision.Backups[0].BackupDirectory, "keep")) == "old" &&
                File.ReadAllText(Path.Combine(collisionProgram, "new file")) == "new", "Rollback refuses to overwrite new content and preserves both versions");
            var nested = Path.Combine(program, "nested"); Directory.CreateDirectory(nested);
            Check(Rejected(() => new ForceReinstallPlan(program, program, new[] {program, nested})), "Overlapping program/data folders are rejected");
            var locked = Data("locked"); Identity(locked); var lockedPlan = FreshDataBackupPlan.Inspect(locked);
            using (var stream = new FileStream(Path.Combine(locked, InstallDataAssociation.MarkerName), FileMode.Open, FileAccess.Read, FileShare.None))
                Check(Rejected(() => lockedPlan.Preserve(true)) && Directory.Exists(locked), "Locked marker fails without moving anything");
        }
        catch (Exception error) { failure = error.ToString(); }
        finally
        { CultureInfo.CurrentCulture = previousCulture; Directory.Delete(root, true); }
        Console.WriteLine(JsonSerializer.Serialize(new {status = failure is null ? "passed" : "failed", checks = Checks,
            error = failure, scope = "synthetic Temp directories only; no user data or registration", fixtureRemoved = !Directory.Exists(root)}));
        return failure is null ? 0 : 1;
    }
}
