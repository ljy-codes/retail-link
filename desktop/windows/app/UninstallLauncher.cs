using System.Diagnostics;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.Json;

namespace RetailLink.Windows;

internal static class UninstallLauncher
{
    private const long MaximumFileBytes = 314572800;
    private const string Kind = "RetailLink.NativeUninstall.Worker.v1";
    private const string WorkerName = "RetailLink.Uninstall.exe";
    internal sealed record WorkerMarker(string Protocol, string Token, string OwnerSid,
        string InstallDirectory, long ExecutableBytes, string ExecutableSha256, DateTimeOffset CreatedUtc, bool Completed = false);
    internal sealed record WorkerContext(string InstallDirectory, string StagingDirectory, string Token);

    internal static bool TryLaunch(string installDirectory, IWin32Window? owner = null)
    {
        try
        {
            var install = PathSafety.RejectLinks(installDirectory);
            var executable = PathSafety.RejectLinks(Path.Combine(install, "零售通.exe"));
            var length = new FileInfo(executable).Length;
            if (length <= 0 || length > MaximumFileBytes) throw new IOException("卸载程序文件大小异常。");
            var hash = Hash(executable);
            var root = PathSafety.RejectLinks(Path.Combine(Path.GetTempPath(), "RetailLink-NativeUninstall"));
            Directory.CreateDirectory(root);
            CleanupCompletedWorkers(root);
            var token = Guid.NewGuid().ToString("N");
            var stage = PathSafety.RejectLinks(Path.Combine(root, token));
            if (Directory.Exists(stage) || File.Exists(stage)) throw new IOException("卸载临时位置冲突。");
            Directory.CreateDirectory(stage);
            var worker = Path.Combine(stage, WorkerName);
            File.Copy(executable, worker, false);
            if (new FileInfo(worker).Length != length || Hash(worker) != hash) throw new IOException("卸载程序复制校验失败。");
            var marker = new WorkerMarker(Kind, token, Sid(), install, length, hash, DateTimeOffset.UtcNow);
            File.WriteAllText(Path.Combine(stage, "worker.json"), JsonSerializer.Serialize(marker), new UTF8Encoding(false));
            using var child = Process.Start(BuildStartInfo(worker, install, token));
            if (child is null) throw new IOException("卸载程序未能启动。");
            // The entry must exit so it cannot lock the executable being removed.
            return true;
        }
        catch (Exception error)
        {
            MessageBox.Show(owner, $"无法打开卸载程序。\n\n{error.Message}\n\n请保留安装目录和资料，并提供此信息以便处理。",
                "卸载零售通", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return false;
        }
    }

    internal static ProcessStartInfo BuildStartInfo(string worker, string install, string token)
    {
        if (!Guid.TryParseExact(token, "N", out _)) throw new ArgumentException("卸载会话无效。");
        var start = new ProcessStartInfo(PathSafety.RejectLinks(worker))
        {
            UseShellExecute = false, CreateNoWindow = true,
            WorkingDirectory = PathSafety.RejectLinks(Environment.GetFolderPath(Environment.SpecialFolder.System)),
        };
        start.ArgumentList.Add("--uninstall-worker");
        start.ArgumentList.Add(PathSafety.RejectLinks(install));
        start.ArgumentList.Add(token);
        return start;
    }

    internal static WorkerContext ValidateWorker(string[] args)
    {
        if (args.Length != 3 || args[0] != "--uninstall-worker" || !Guid.TryParseExact(args[2], "N", out _))
            throw new IOException("卸载会话参数无效。");
        var executable = PathSafety.RejectLinks(Environment.ProcessPath ?? throw new IOException("无法识别卸载程序。"));
        var stage = PathSafety.RejectLinks(Path.GetDirectoryName(executable)!);
        var root = PathSafety.RejectLinks(Path.Combine(Path.GetTempPath(), "RetailLink-NativeUninstall"));
        if (!Same(Path.GetDirectoryName(stage)!, root) || Path.GetFileName(stage) != args[2]
            || !string.Equals(Path.GetFileName(executable), WorkerName, StringComparison.OrdinalIgnoreCase))
            throw new IOException("卸载程序不在本次专用临时位置。");
        var file = PathSafety.RejectLinks(Path.Combine(stage, "worker.json"));
        if (!File.Exists(file) || new FileInfo(file).Length > 16384) throw new IOException("卸载会话标记缺失或无效。");
        var marker = JsonSerializer.Deserialize<WorkerMarker>(File.ReadAllBytes(file)) ?? throw new IOException("卸载会话标记无效。");
        var install = PathSafety.RejectLinks(args[1]);
        var length = new FileInfo(executable).Length;
        if (marker.Protocol != Kind || marker.Token != args[2] || marker.OwnerSid != Sid() || marker.Completed
            || !Same(marker.InstallDirectory, install) || marker.ExecutableBytes != length
            || length <= 0 || length > MaximumFileBytes || marker.ExecutableSha256 != Hash(executable)
            || marker.CreatedUtc > DateTimeOffset.UtcNow.AddMinutes(1) || marker.CreatedUtc < DateTimeOffset.UtcNow.AddHours(-1))
            throw new IOException("卸载会话身份或程序摘要校验失败。");
        return new WorkerContext(install, stage, args[2]);
    }

    internal static void MarkWorkerCompleted(WorkerContext context)
    {
        try
        {
            var file = PathSafety.RejectLinks(Path.Combine(context.StagingDirectory, "worker.json"));
            if (new FileInfo(file).Length > 16384) return;
            var marker = JsonSerializer.Deserialize<WorkerMarker>(File.ReadAllBytes(file));
            if (marker is not null && marker.Token == context.Token && marker.OwnerSid == Sid())
                File.WriteAllText(file, JsonSerializer.Serialize(marker with { Completed = true }), new UTF8Encoding(false));
        }
        catch { /* Windows Temp cleanup or a later invocation can reclaim this owned cache. */ }
    }

    private static void CleanupCompletedWorkers(string root)
    {
        foreach (var stage in Directory.EnumerateDirectories(root))
        {
            try
            {
                if (!Guid.TryParseExact(Path.GetFileName(stage), "N", out _)) continue;
                PathSafety.RejectLinks(stage);
                var file = PathSafety.RejectLinks(Path.Combine(stage, "worker.json"));
                if (!File.Exists(file) || new FileInfo(file).Length > 16384) continue;
                var marker = JsonSerializer.Deserialize<WorkerMarker>(File.ReadAllBytes(file));
                var worker = PathSafety.RejectLinks(Path.Combine(stage, WorkerName));
                if (marker is null || marker.Protocol != Kind || marker.OwnerSid != Sid() || !marker.Completed
                    || marker.Token != Path.GetFileName(stage) || marker.CreatedUtc > DateTimeOffset.UtcNow.AddMinutes(-10)
                    || !File.Exists(worker) || new FileInfo(worker).Length > MaximumFileBytes || Hash(worker) != marker.ExecutableSha256) continue;
                // Never recurse through unknown content or an active worker.
                if (Directory.EnumerateFileSystemEntries(stage).Any(p => Path.GetFileName(p) is not (WorkerName or "worker.json"))) continue;
                File.Delete(worker); File.Delete(file); Directory.Delete(stage, false);
            }
            catch { /* Locked or unrecognized caches remain in the ordinary per-user Temp area. */ }
        }
    }

    private static string Sid() => WindowsIdentity.GetCurrent().User?.Value ?? throw new IOException("无法识别当前用户。");
    private static bool Same(string a, string b) => string.Equals(Path.GetFullPath(a).TrimEnd('\\'), Path.GetFullPath(b).TrimEnd('\\'), StringComparison.OrdinalIgnoreCase);
    private static string Hash(string path)
    {
        var file = new FileInfo(path);
        if (!file.Exists || file.Length > MaximumFileBytes) throw new IOException("程序文件缺失或超过允许大小。");
        using var stream = File.OpenRead(path);
        return Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
    }
}
