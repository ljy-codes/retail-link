namespace RetailLink.Windows.Tests;

// TEST ONLY. Opens the real UI with pure values and no engine dependency.
internal static class NativeUninstallFormPreview
{
    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            var options = Parse(args);
            ApplicationConfiguration.Initialize();
            using var form = NativeUninstallForm.CreatePreview(options.State);
            using var closeTimer = new System.Windows.Forms.Timer();
            using var reportTimer = new System.Windows.Forms.Timer { Interval = 350 };
            int exitCode = 0;
            if (options.CloseAfterMilliseconds is { } delay)
            {
                closeTimer.Interval = delay;
                closeTimer.Tick += (_, _) => { closeTimer.Stop(); form.Close(); };
            }
            if (options.LayoutJson is { } reportPath)
            {
                reportTimer.Tick += (_, _) =>
                {
                    reportTimer.Stop();
                    try { WriteLayout(form, options.State, reportPath); }
                    catch (Exception error) { Console.Error.WriteLine(error); exitCode = 1; form.Close(); }
                };
            }
            form.Shown += (_, _) =>
            {
                if (options.CloseAfterMilliseconds is not null) closeTimer.Start();
                if (options.LayoutJson is not null) reportTimer.Start();
            };
            Application.Run(form);
            return exitCode;
        }
        catch (Exception error) { Console.Error.WriteLine(error); return 2; }
    }

    private sealed record Options(string State, int? CloseAfterMilliseconds, string? LayoutJson);

    private static Options Parse(string[] args)
    {
        string state = "options";
        bool hasState = false;
        int? delay = null;
        string? report = null;
        for (int index = 0; index < args.Length; index++)
        {
            switch (args[index])
            {
                case "--close-after-ms":
                    if (++index >= args.Length || !int.TryParse(args[index], out int milliseconds)
                        || milliseconds is < 1000 or > 30000 || delay is not null)
                        throw new ArgumentException("--close-after-ms 必须是 1000..30000 的毫秒数，且只能指定一次。");
                    delay = milliseconds;
                    break;
                case "--layout-json":
                    if (++index >= args.Length || report is not null || !Path.IsPathFullyQualified(args[index]))
                        throw new ArgumentException("--layout-json 必须是绝对输出路径，且只能指定一次。");
                    report = Path.GetFullPath(args[index]);
                    break;
                default:
                    if (hasState || args[index].StartsWith("--", StringComparison.Ordinal))
                        throw new ArgumentException("未知卸载界面预览参数。");
                    state = args[index];
                    hasState = true;
                    break;
            }
        }
        return new Options(state, delay, report);
    }

    // Reads only the controls in this synthetic Form. Optional output is an
    // explicit test artifact; no registry, App/Data folders or engine are used.
    private static void WriteLayout(Form form, string state, string path)
    {
        if (File.Exists(path) && new FileInfo(path).Length > 314572800)
            throw new IOException("布局输出目标超过单文件大小限制，未覆盖。");
        static object Rectangle(Rectangle value) => new { value.X, value.Y, value.Width, value.Height };
        static object Describe(Control control) => new
        {
            ManagedType = control.GetType().FullName,
            control.Name, control.Text, control.AccessibleName, control.Visible, control.Enabled, control.TabIndex,
            control.DeviceDpi,
            Bounds = Rectangle(control.Bounds),
            ClientBounds = Rectangle(control.ClientRectangle),
            ScreenBounds = Rectangle(control.RectangleToScreen(control.ClientRectangle)),
            Children = control.Controls.Cast<Control>().Select(Describe).ToArray(),
        };
        var report = new
        {
            PreviewOnly = true, State = state,
            CapturedUtc = DateTimeOffset.UtcNow,
            Note = "Synthetic native UI controls only; not installation or uninstallation acceptance.",
            Form = Describe(form),
        };
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, System.Text.Json.JsonSerializer.Serialize(report,
            new System.Text.Json.JsonSerializerOptions { WriteIndented = true }), new System.Text.UTF8Encoding(false));
    }
}
