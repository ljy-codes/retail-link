using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;
using RetailLink.Windows;

internal static class AppSecurityChecks
{
    private static int _passed;
    private static readonly string Root = Path.Combine(Path.GetTempPath(), "RetailLink-app-security-" + Guid.NewGuid().ToString("N"));

    private static void Check(string name, bool passed)
    {
        if (!passed) throw new InvalidOperationException("FAILED: " + name);
        _passed++;
        Console.WriteLine("PASS " + name);
    }

    private static void Reject(string name, Action action)
    {
        try { action(); }
        catch (InvalidOperationException) { Check(name, true); return; }
        throw new InvalidOperationException("FAILED: accepted " + name);
    }

    public static int Main()
    {
        Directory.CreateDirectory(Root);
        Environment.SetEnvironmentVariable("RETAIL_LINK_TEST_ROOT", Root);
        try
        {
            OriginChecks();
            ReadyChecks();
            BridgeChecks();
            DataChecks();
            PathChecks();
            Console.WriteLine(JsonSerializer.Serialize(new { passed = _passed, failed = 0, skipped = 0 }));
            return 0;
        }
        catch (Exception error) { Console.Error.WriteLine(error); return 1; }
        finally
        {
            Environment.SetEnvironmentVariable("RETAIL_LINK_TEST_ROOT", null);
            if (Directory.Exists(Root)) Directory.Delete(Root, true);
        }
    }

    private static void OriginChecks()
    {
        Check("exact origin", PathSafety.TrustedOrigin("http://127.0.0.1:59123/path", 59123));
        foreach (var value in new[] { "http://127.1:59123/", "http://localhost:59123/", "http://127.0.0.1:59124/", "https://127.0.0.1:59123/", "http://user@127.0.0.1:59123/", "http://127.0.0.1:059123/", "http://127.0.0.1:591230/", "file:///test", "blob:http://127.0.0.1:59123/id" })
            Check("origin rejected " + value, !PathSafety.TrustedOrigin(value, 59123));
        Check("origin disabled while backend absent", !PathSafety.TrustedOrigin("http://127.0.0.1:59123/", null));
    }

    private static void ReadyChecks()
    {
        var ready = Path.Combine(Root, "ready.json");
        File.WriteAllText(ready, "{\"url\":\"http://127.0.0.1:59123\",\"pid\":42,\"version\":\"0.2.26\"}");
        Check("ready valid", BackendManager.TryReadReady(ready, 42, "0.2.26", out _, out _));
        foreach (var value in new[] {
            "{\"url\":\"http://127.0.0.1:59123/\",\"pid\":43,\"version\":\"0.2.26\"}",
            "{\"url\":\"http://127.0.0.1:59123/\",\"pid\":\"42\",\"version\":\"0.2.26\"}",
            "{\"url\":\"http://127.0.0.1:59123/\",\"pid\":42,\"version\":\"other\"}",
            "{\"url\":\"http://127.1:59123/\",\"pid\":42,\"version\":\"0.2.26\"}",
            "{\"url\":\"http://127.0.0.1:59123/a/..\",\"pid\":42,\"version\":\"0.2.26\"}",
            "{\"url\":\"http://127.0.0.1:59123/?x=1\",\"pid\":42,\"version\":\"0.2.26\"}",
            "{\"url\":\"http://127.0.0.1:59123/\",\"pid\":42,\"pid\":42,\"version\":\"0.2.26\"}",
            "{\"pid\":42}", "[]", "{", new string(' ', 16385) })
        {
            File.WriteAllText(ready, value);
            Check("ready negative " + (_passed + 1), !BackendManager.TryReadReady(ready, 42, "0.2.26", out _, out _));
        }
    }

    private static void BridgeChecks()
    {
        foreach (var value in new[] { "{\"action\":\"frontendReady\"}", "{\"action\":\"chooseFile\",\"id\":1}", "{\"action\":\"chooseDirectory\",\"id\":\"request\"}", "{\"action\":\"saveFile\",\"id\":\"request\",\"filename\":\"测试.xlsx\"}" })
        {
            using var document = JsonDocument.Parse(value);
            Check("valid bridge request " + _passed, NativeBridge.ValidRequest(document.RootElement));
        }
        foreach (var value in new[] { "[]", "{\"action\":\"shell\",\"id\":1}", "{\"action\":\"chooseFile\"}", "{\"action\":\"chooseFile\",\"id\":{}}", "{\"action\":\"chooseFile\",\"id\":1.5}", "{\"action\":\"chooseFile\",\"id\":9223372036854775808}", "{\"action\":\"chooseFile\",\"id\":\"\"}", "{\"action\":\"chooseFile\",\"id\":1,\"initialPath\":{}}", "{\"action\":\"saveFile\",\"id\":1,\"filename\":false}", "{\"action\":\"showInFolder\",\"id\":1}", "{\"action\":\"chooseFile\",\"id\":1,\"initialPath\":\"relative\"}", "{\"action\":\"chooseFile\",\"id\":1,\"id\":2}" })
        {
            using var document = JsonDocument.Parse(value);
            Check("invalid bridge request " + _passed, !NativeBridge.ValidRequest(document.RootElement));
        }
    }

    private static void DataChecks()
    {
        var unknown = Path.Combine(Root, "unknown");
        Directory.CreateDirectory(unknown);
        var sentinel = Path.Combine(unknown, "sentinel.bin");
        File.WriteAllBytes(sentinel, [0, 3, 9, 255]);
        Reject("unknown Data", () => DataIdentity.EnsureOwned(unknown, "0.2.26"));
        Check("unknown Data untouched", File.ReadAllBytes(sentinel).SequenceEqual(new byte[] { 0, 3, 9, 255 }) && Directory.EnumerateFileSystemEntries(unknown).Count() == 1);
        var data = RuntimeLocations.Create().Data;
        DataIdentity.EnsureOwned(data, "0.2.26");
        var identity = Path.Combine(data, "desktop-install.json");
        var original = File.ReadAllBytes(identity);
        Check("identity created", DataIdentity.ValidatedDirectory == data);
        DataIdentity.EnsureOwned(data, "0.2.26");
        Check("valid identity not rewritten", original.SequenceEqual(File.ReadAllBytes(identity)));
        Reject("wrong identity version", () => DataIdentity.EnsureOwned(data, "0.2.28"));
        Check("wrong version not modified", original.SequenceEqual(File.ReadAllBytes(identity)));
        var originalJson = File.ReadAllText(identity);
        var wrongLocation = JsonNode.Parse(originalJson)!.AsObject();
        wrongLocation["installLocation"] = @"C:\unrelated";
        File.WriteAllText(identity, wrongLocation.ToJsonString());
        Check("wrong-location fixture changes exact JSON property", JsonNode.Parse(File.ReadAllText(identity))!["installLocation"]!.GetValue<string>() == @"C:\unrelated");
        Reject("wrong identity location", () => DataIdentity.EnsureOwned(data, "0.2.26"));
        File.WriteAllBytes(identity, original);
        File.WriteAllText(identity, originalJson.TrimEnd().TrimEnd('}') + ",\"version\":\"0.2.26\"}");
        Reject("duplicate Data identity fields", () => DataIdentity.EnsureOwned(data, "0.2.26"));
        File.WriteAllBytes(identity, original);
        var copied = Path.Combine(Root, "copied-data");
        Directory.CreateDirectory(copied);
        File.WriteAllBytes(Path.Combine(copied, "desktop-install.json"), original);
        Reject("copied identity Data location", () => DataIdentity.EnsureOwned(copied, "0.2.26"));
        var victim = Path.Combine(Root, "victim");
        Directory.CreateDirectory(victim);
        File.WriteAllText(Path.Combine(victim, "sentinel.txt"), "unchanged");
        var junction = Path.Combine(data, "logs");
        MakeJunction(junction, victim);
        Reject("owned Data contains junction", () => DataIdentity.EnsureOwned(data, "0.2.26"));
        Check("junction target unchanged", File.ReadAllText(Path.Combine(victim, "sentinel.txt")) == "unchanged" && Directory.GetFileSystemEntries(victim).Length == 1);
        Directory.Delete(junction);
    }

    private static void PathChecks()
    {
        foreach (var path in new[] { "relative\\file.xlsx", @"\\server\share\file.xlsx", @"C:\file.xlsx:stream", @"C:\folder.\file.xlsx", @"C:\folder \file.xlsx", @"C:\con.xlsx", @"C:\COM1\export.xlsx" })
            Reject("unsafe path " + path, () => PathSafety.RejectLinks(path));
        Reject("save into application", () => PathSafety.ValidateSaveTarget(Path.Combine(AppContext.BaseDirectory, "export.xlsx")));
        Reject("save into Data", () => PathSafety.ValidateSaveTarget(Path.Combine(RuntimeLocations.Create().Data, "export.xlsx")));
        var existing = Path.Combine(Root, "existing.xlsx");
        File.WriteAllText(existing, "keep");
        Reject("save overwrite", () => PathSafety.ValidateSaveTarget(existing));
        Check("existing save unchanged", File.ReadAllText(existing) == "keep");
        Check("ordinary new save allowed", PathSafety.ValidateSaveTarget(Path.Combine(Root, "new.xlsx")) == Path.Combine(Root, "new.xlsx"));
        var target = Path.Combine(Root, "normal");
        Directory.CreateDirectory(target);
        var junction = Path.Combine(Root, "linked");
        MakeJunction(junction, target);
        Reject("ancestor junction", () => PathSafety.ValidateSaveTarget(Path.Combine(junction, "sub", "export.xlsx")));
        Directory.Delete(junction);
    }

    private static void MakeJunction(string path, string target)
    {
        using var process = Process.Start(new ProcessStartInfo("cmd.exe")
        {
            Arguments = $"/c mklink /J \"{path}\" \"{target}\"",
            UseShellExecute = false,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        })!;
        process.WaitForExit();
        if (process.ExitCode != 0) throw new Exception("junction fixture failed: " + process.StandardError.ReadToEnd());
    }
}
