using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

namespace RetailLink.Windows;

internal static class Program
{
    private const string MutexName = @"Local\RetailLink.Desktop.SingleInstance";

    [STAThread]
    private static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        if (args.Any(value => string.Equals(value, "--uninstall-worker", StringComparison.OrdinalIgnoreCase)))
        {
            UninstallLauncher.WorkerContext? context = null;
            try
            {
                context = UninstallLauncher.ValidateWorker(args);
                using var lifecycleMutex = new Mutex(true, @"Local\RetailLink.Setup", out var ownsLifecycle);
                if (!ownsLifecycle) throw new InvalidOperationException("另一个安装或卸载窗口正在运行，请先完成或关闭它。");
                var session = NativeUninstallEngine.Open(context.InstallDirectory);
                using var form = new NativeUninstallForm(session.Version, session.Preview, session.Execute,
                    () => NativeUninstallClose.RequestNormalClose(context.InstallDirectory));
                Application.Run(form);
                Environment.ExitCode = form.ExitCode;
            }
            catch (Exception error)
            {
                Environment.ExitCode = 1;
                MessageBox.Show($"无法打开卸载程序。\n\n{error.Message}\n\n安装文件和资料不会被自动清理。",
                    "卸载零售通", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            finally { if (context is not null) UninstallLauncher.MarkWorkerCompleted(context); }
            return;
        }
        // The uninstall entry must bypass the application mutex and every
        // MainForm/Data/backend initialization, even if the App is already open.
        if (args.Any(value => string.Equals(value, "--uninstall", StringComparison.OrdinalIgnoreCase)))
        {
            if (args.Length != 1)
            {
                MessageBox.Show("卸载入口参数无效。请从 Windows 设置的“应用”列表打开卸载入口。",
                    "卸载零售通", MessageBoxButtons.OK, MessageBoxIcon.Error);
                Environment.ExitCode = 1;
                return;
            }
            Environment.ExitCode = UninstallLauncher.TryLaunch(AppContext.BaseDirectory) ? 0 : 1;
            return;
        }

        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
        Application.ThreadException += (_, eventArgs) => ReportFatal(eventArgs.Exception);
        AppDomain.CurrentDomain.UnhandledException += (_, eventArgs) =>
            ReportFatal(eventArgs.ExceptionObject as Exception);

        using var mutex = new Mutex(true, MutexName, out var created);
        if (!created)
        {
            ActivateExistingWindow();
            return;
        }

        try
        {
            Application.Run(new MainForm());
        }
        finally
        {
            mutex.ReleaseMutex();
        }
    }

    private static void ActivateExistingWindow()
    {
        var current = Environment.ProcessId;
        var existing = Process.GetProcessesByName("零售通")
            .FirstOrDefault(process => process.Id != current);
        if (existing is not null && existing.MainWindowHandle != IntPtr.Zero)
        {
            ShowWindow(existing.MainWindowHandle, ShowWindowRestore);
            SetForegroundWindow(existing.MainWindowHandle);
        }
    }

    private static void ReportFatal(Exception? error)
    {
        var message = error?.Message ?? "发生未知错误。";
        try
        {
            var data = DataIdentity.ValidatedDirectory;
            // 不创建或占用未知的 Data 目录：仅在已验证的目录写入，否则退回临时目录。
            var directory = data is not null ? PathSafety.RejectLinks(Path.Combine(data, "logs")) : Path.GetTempPath();
            Directory.CreateDirectory(directory);
            var name = data is not null ? "client-errors.log" : "零售通-客户端错误.log";
            File.AppendAllText(
                PathSafety.RejectLinks(Path.Combine(directory, name)),
                $"[{DateTimeOffset.Now:O}] {error}{Environment.NewLine}",
                new UTF8Encoding(false));
        }
        catch
        {
            // The dialog remains available even when the log directory is read-only.
        }

        MessageBox.Show(
            $"零售通遇到错误，无法继续运行。\n\n{message}",
            "零售通",
            MessageBoxButtons.OK,
            MessageBoxIcon.Error);
    }

    private const int ShowWindowRestore = 9;

    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr window, int command);

    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr window);
}
