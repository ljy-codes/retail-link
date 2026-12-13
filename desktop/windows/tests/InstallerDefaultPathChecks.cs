using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace RetailLink.Setup;

// Program.cs needs this type for compilation; this check never creates a form,
// calls Program.Main/Install/RegisterUninstall, or accesses a real HKCU key.
internal sealed class InstallForm : Form
{
    public InstallForm(Options options) { }
}

internal static class InstallerDefaultPathChecks
{
    private static readonly List<object> Checks = new();
    private static void Check(bool passed, string name)
    {
        Checks.Add(new { name, passed });
        if (!passed) throw new InvalidOperationException(name);
    }

    public static int Main()
    {
        var root = Path.Combine(Path.GetTempPath(), "RetailLink-DefaultPath-" + Guid.NewGuid().ToString("N"));
        var data = Path.Combine(root, "isolated Data");
        var marker = Path.Combine(data, "desktop-install.json");
        var target = Path.Combine(root, "原安装位置 中文 空格", "零售通");
        var fallback = Path.Combine(root, "default", "零售通");
        var junction = Path.Combine(root, "owned-junction");
        var version = "0.2.26";
        var clock = Stopwatch.StartNew();
        Directory.CreateDirectory(root);
        string? failure = null;
        try
        {
            string Choose(string directory) => Program.ExistingInstallDirectory("", directory, version, fallback);
            Dictionary<string, object?> Identity() => new()
            {
                ["name"] = "零售通", ["platform"] = "windows", ["version"] = version,
                ["installLocation"] = target, ["dataLocation"] = data,
            };
            void Save(Dictionary<string, object?> identity) => File.WriteAllText(marker, JsonSerializer.Serialize(identity), new UTF8Encoding(false));
            void RejectIdentity(Dictionary<string, object?> identity, string name)
            {
                Save(identity);
                var before = File.ReadAllBytes(marker);
                Check(Choose(data) == fallback, name);
                Check(File.ReadAllBytes(marker).AsSpan().SequenceEqual(before), name + "; marker unchanged");
            }

            Check(Choose(data) == fallback && !Directory.Exists(data), "Missing Data falls back without creating directories");
            Directory.CreateDirectory(data);
            var business = Path.Combine(data, "unknown-business.txt");
            File.WriteAllText(business, "read-only fixture sentinel");
            var businessHash = SHA256.HashData(File.ReadAllBytes(business));
            Check(Choose(data) == fallback && !File.Exists(marker), "Nonempty unowned Data is not adopted or marked");

            Save(Identity());
            var originalMarker = File.ReadAllBytes(marker);
            Check(Choose(data) == target, "Current complete identity restores prior Chinese/spaces installation path");
            Check(!Directory.Exists(Path.GetDirectoryName(target)), "Default selection performs no write or directory probe");
            Check(File.ReadAllBytes(marker).AsSpan().SequenceEqual(originalMarker), "Valid identity remains byte-for-byte unchanged");
            Check(Program.ExistingInstallDirectory(target + "-registered", data, version, fallback) == target + "-registered", "Existing registration retains precedence");
            Check(Program.ExistingInstallDirectory("", data, "", fallback) == fallback, "Missing installer version never accepts identity");

            foreach (var field in Identity().Keys)
            {
                var incomplete = Identity(); incomplete.Remove(field);
                RejectIdentity(incomplete, "Missing required identity field rejected: " + field);
            }
            foreach (var entry in new (string Field, object? Value)[]
            {
                ("name", "Other"), ("platform", "mac"), ("version", "0.2.25"),
                ("version", "0.2.28"), ("dataLocation", data + "-other"),
                ("installLocation", "relative\\app"), ("installLocation", "%TEMP%\\零售通"),
                ("installLocation", @"\\localhost\C$\app"), ("installLocation", @"\\?\C:\app"),
                ("installLocation", @"C:\Temp\app:stream"), ("installLocation", 123),
                ("installLocation", Path.GetPathRoot(root)),
                ("installLocation", Environment.GetFolderPath(Environment.SpecialFolder.UserProfile)),
                ("installLocation", data), ("installLocation", Path.Combine(data, "nested")),
                ("installLocation", root), ("dataLocation", "relative\\data"),
            })
            {
                var invalid = Identity(); invalid[entry.Field] = entry.Value;
                RejectIdentity(invalid, "Invalid identity rejected: " + entry.Field + "=" + entry.Value);
            }

            File.WriteAllText(marker, "not-json");
            Check(Choose(data) == fallback && File.ReadAllText(marker) == "not-json", "Damaged marker is left untouched");
            File.WriteAllBytes(marker, new byte[65537]);
            Check(Choose(data) == fallback && new FileInfo(marker).Length == 65537, "Oversized identity is rejected without rewriting");

            Save(Identity());
            Directory.CreateDirectory(target);
            Check(Choose(data) == target, "An existing empty prior target remains eligible");
            var unknown = Path.Combine(target, "keep.txt"); File.WriteAllText(unknown, "keep");
            Check(Choose(data) == fallback && File.ReadAllText(unknown) == "keep", "Nonempty prior target is not overwritten or adopted");
            File.Delete(unknown); Directory.Delete(target);
            File.WriteAllText(target, "target-is-file");
            Check(Choose(data) == fallback && File.ReadAllText(target) == "target-is-file", "Prior target that became a file is rejected");
            File.Delete(target);

            var external = Path.Combine(root, "owned-external"); Directory.CreateDirectory(external);
            using (var process = new Process())
            {
                process.StartInfo = new ProcessStartInfo(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "cmd.exe"))
                {
                    UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
                    Arguments = $"/d /c mklink /J \"{junction}\" \"{external}\"",
                };
                process.Start(); _ = process.Handle;
                var stdout = process.StandardOutput.ReadToEndAsync(); var stderr = process.StandardError.ReadToEndAsync();
                if (!process.WaitForExit(10000)) { process.Kill(); throw new TimeoutException("Owned junction preparation deadline"); }
                Task.WaitAll(stdout, stderr);
                Check(process.ExitCode == 0, "Real owned junction fixture created without GUI");
            }
            var linked = Identity(); linked["installLocation"] = Path.Combine(junction, "never-created");
            RejectIdentity(linked, "Linked prior installation ancestor rejected");
            Check(!Directory.Exists(Path.Combine(external, "never-created")), "Link target is not written");
            Directory.Delete(junction);

            Check(Program.UninstallCommand(target) == $"\"{Path.Combine(target, "零售通.exe")}\" --uninstall", "Registered command quotes native executable and uses --uninstall");
            Check(!Program.UninstallCommand(target).Contains("powershell", StringComparison.OrdinalIgnoreCase), "Registered command has no PowerShell entry");
            Check(SHA256.HashData(File.ReadAllBytes(business)).AsSpan().SequenceEqual(businessHash), "Unknown business fixture remains unchanged");
        }
        catch (Exception error) { failure = error.ToString(); }
        finally
        {
            if (Directory.Exists(junction)) Directory.Delete(junction);
            if (Directory.Exists(root)) Directory.Delete(root, true);
        }
        Console.WriteLine(JsonSerializer.Serialize(new
        {
            scope = "pure default-path and command checks; explicit temporary paths; no GUI, registry writes or installation",
            processId = Environment.ProcessId, sessionId = Process.GetCurrentProcess().SessionId,
            elapsedMs = clock.Elapsed.TotalMilliseconds, passed = Checks.Count(x => (bool)x.GetType().GetProperty("passed")!.GetValue(x)!),
            failed = failure is null ? 0 : 1, checks = Checks, error = failure, ownedFixtureRemoved = !Directory.Exists(root),
        }));
        return failure is null ? 0 : 1;
    }
}
