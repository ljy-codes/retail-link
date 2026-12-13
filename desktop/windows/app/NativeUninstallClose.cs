using System.Diagnostics;

namespace RetailLink.Windows;

internal static class NativeUninstallClose
{
    internal static bool RequestNormalClose(string installDirectory)
    {
        var expected = Path.GetFullPath(Path.Combine(installDirectory, "零售通.exe"));
        foreach (var process in Process.GetProcessesByName("零售通"))
        {
            using (process)
            {
                if (process.Id == Environment.ProcessId) continue;
                try
                {
                    if (process.HasExited) continue;
                    var path = process.MainModule?.FileName;
                    if (string.IsNullOrWhiteSpace(path)) throw new IOException("无法读取应用进程路径。");
                    if (!string.Equals(Path.GetFullPath(path), expected, StringComparison.OrdinalIgnoreCase)) continue;
                    var started = process.StartTime.ToUniversalTime().Ticks;
                    process.Refresh();
                    if (process.HasExited) continue;
                    if (process.StartTime.ToUniversalTime().Ticks != started
                        || !string.Equals(Path.GetFullPath(process.MainModule!.FileName), expected, StringComparison.OrdinalIgnoreCase))
                        throw new IOException("应用进程身份已改变。");
                    var clock = Stopwatch.StartNew();
                    process.CloseMainWindow();
                    while (!process.HasExited && clock.ElapsedMilliseconds < 8000)
                        process.WaitForExit((int)Math.Max(1, Math.Min(100, 8000 - clock.ElapsedMilliseconds)));
                    if (!process.HasExited)
                        throw new IOException("零售通尚未退出，请保存工作并正常关闭后重试；卸载程序没有强制结束进程。");
                }
                catch (InvalidOperationException) when (process.HasExited) { }
            }
        }
        return true;
    }
}
