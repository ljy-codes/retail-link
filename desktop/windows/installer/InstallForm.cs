using System.Diagnostics;
using System.Reflection;

namespace RetailLink.Setup;

internal sealed class InstallForm : Form
{
    private static readonly Color Ink = Color.FromArgb(31, 43, 55);
    private static readonly Color Muted = Color.FromArgb(87, 103, 117);
    private static readonly Color Accent = Color.FromArgb(23, 107, 101);
    private readonly Options _options;
    private readonly Panel _host = new() { Dock = DockStyle.Fill };
    private readonly TextBox _path = new() { Dock = DockStyle.Fill, AccessibleName = "安装位置" };
    private readonly CheckBox _desktop = new() { Text = "创建桌面快捷方式", AutoSize = true };
    private readonly CheckBox _startMenu = new() { Text = "添加到开始菜单", AutoSize = true };
    private readonly CheckBox _launch = new() { Text = "完成后启动零售通", AutoSize = true };
    private readonly Label _validation = new() { AutoSize = true, ForeColor = Color.FromArgb(160, 57, 37), AccessibleName = "安装位置提示", Margin = new Padding(0, 0, 0, 16) };
    private bool _installing;
    private bool _finished;
    private bool _sizingReady;

    public InstallForm(Options options)
    {
        _options = options;
        Text = "零售通 · 安装";
        AutoScaleDimensions = new SizeF(96F, 96F);
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = new Font("Microsoft YaHei UI", 10F);
        ForeColor = Ink;
        BackColor = Color.FromArgb(244, 246, 248);
        ClientSize = new Size(760, 610);
        MinimumSize = new Size(600, 440);
        StartPosition = FormStartPosition.CenterScreen;
        MaximizeBox = false;
        Icon = Icon.ExtractAssociatedIcon(Environment.ProcessPath!);
        Controls.Add(_host);
        _path.Text = options.InstallDirectory;
        _desktop.Checked = options.CreateDesktopShortcut;
        _startMenu.Checked = options.CreateStartMenuShortcut;
        _launch.Checked = options.LaunchAfterInstall;
        _path.TextChanged += (_, _) => _validation.Text = "";
        FormClosing += (_, e) =>
        {
            if (_installing) { e.Cancel = true; return; }
            if (!_finished) Environment.ExitCode = 2;
        };
        ShowOptions();
    }

    protected override void OnLoad(EventArgs e)
    {
        base.OnLoad(e);
        _sizingReady = true;
        FitWorkingArea(true);
    }

    protected override void OnDpiChanged(DpiChangedEventArgs e)
    {
        base.OnDpiChanged(e);
        if (_sizingReady) FitWorkingArea(false);
    }

    private void FitWorkingArea(bool initial)
    {
        var area = Screen.FromControl(this).WorkingArea;
        var scale = DeviceDpi / 96F;
        MinimumSize = new Size(Math.Min(area.Width, (int)Math.Round(600 * scale)), Math.Min(area.Height, (int)Math.Round(440 * scale)));
        if (initial) ClientSize = new Size((int)Math.Round(760 * scale), (int)Math.Round(610 * scale));
        Size = new Size(Math.Min(Width, area.Width - 16), Math.Min(Height, area.Height - 16));
        Location = initial ? new Point(area.Left + (area.Width - Width) / 2, area.Top + (area.Height - Height) / 2)
            : new Point(Math.Clamp(Left, area.Left, area.Right - Width), Math.Clamp(Top, area.Top, area.Bottom - Height));
    }

    private TableLayoutPanel Page(int step, string title, string subtitle, out FlowLayoutPanel body, out FlowLayoutPanel footer)
    {
        AcceptButton = null;
        CancelButton = null;
        var page = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3, Padding = new Padding(30, 22, 30, 18) };
        page.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        page.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        page.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        page.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        var heading = new FlowLayoutPanel { AutoSize = true, Dock = DockStyle.Top, FlowDirection = FlowDirection.TopDown, WrapContents = false, Margin = new Padding(0, 0, 0, 20) };
        heading.Controls.Add(Label("零售通  /  Windows", Muted, 10, false));
        heading.Controls.Add(Label(title, Ink, 20, true));
        heading.Controls.Add(Label(subtitle, Muted));
        var steps = new FlowLayoutPanel { AutoSize = true, WrapContents = false, Margin = new Padding(0, 15, 0, 0) };
        foreach (var entry in new[] { (1, "选择位置"), (2, "安装"), (3, "完成") })
        {
            var label = Label($"{entry.Item1:00}  {entry.Item2}", entry.Item1 == step ? Accent : Muted, 10, entry.Item1 == step);
            label.Margin = new Padding(0, 0, 32, 0);
            steps.Controls.Add(label);
        }
        heading.Controls.Add(steps);
        var scroll = new Panel { Dock = DockStyle.Fill, AutoScroll = true, BackColor = Color.White, Padding = new Padding(22), Margin = new Padding(0) };
        body = new FlowLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Location = new Point(22, 22), FlowDirection = FlowDirection.TopDown, WrapContents = false, Margin = new Padding(0) };
        var cardBody = body;
        scroll.Controls.Add(cardBody);
        footer = new FlowLayoutPanel { AutoSize = true, Dock = DockStyle.Fill, FlowDirection = FlowDirection.RightToLeft, WrapContents = false, Padding = new Padding(0, 18, 0, 0), Margin = new Padding(0) };
        page.Controls.Add(heading, 0, 0);
        page.Controls.Add(scroll, 0, 1);
        page.Controls.Add(footer, 0, 2);
        bool fitting = false;
        void Fit()
        {
            if (fitting) return;
            fitting = true;
            try
            {
            int width = Math.Max(240, scroll.ClientSize.Width - scroll.Padding.Horizontal - SystemInformation.VerticalScrollBarWidth);
            cardBody.MaximumSize = new Size(width, 0);
            cardBody.Width = width;
            foreach (Control child in cardBody.Controls)
            {
                child.MaximumSize = new Size(width, 0);
                if (child is TableLayoutPanel || child is TextBox || child is ProgressBar) child.Width = width;
                if (child is TableLayoutPanel row)
                    row.Height = row.Controls.Cast<Control>().Max(control => control.PreferredSize.Height + control.Margin.Vertical) + 4;
            }
            foreach (Control child in heading.Controls) child.MaximumSize = new Size(Math.Max(280, page.ClientSize.Width - page.Padding.Horizontal), 0);
            }
            finally { fitting = false; }
        }
        scroll.Resize += (_, _) => Fit();
        cardBody.SizeChanged += (_, _) => scroll.AutoScrollMinSize = new Size(0, cardBody.Height + 44);
        cardBody.ControlAdded += (_, _) => Fit();
        if (IsHandleCreated && DeviceDpi != 96) page.Scale(new SizeF(DeviceDpi / 96F, DeviceDpi / 96F));
        _host.Controls.Clear();
        _host.Controls.Add(page);
        Fit();
        return page;
    }

    private static Label Label(string text, Color color, float size = 10, bool bold = false) => new()
    {
        Text = text, AutoSize = true, ForeColor = color,
        Font = new Font("Microsoft YaHei UI", size, bold ? FontStyle.Bold : FontStyle.Regular),
        Margin = new Padding(0, 0, 0, 10), UseMnemonic = false,
    };

    private static Button Button(string text, bool primary, EventHandler action)
    {
        var button = new Button { Text = text, AutoSize = true, MinimumSize = new Size(108, 38), Padding = new Padding(14, 5, 14, 5), FlatStyle = FlatStyle.Flat,
            BackColor = primary ? Accent : Color.White, ForeColor = primary ? Color.White : Ink, Margin = new Padding(10, 0, 0, 0), Cursor = Cursors.Hand };
        button.FlatAppearance.BorderColor = primary ? Accent : Color.FromArgb(205, 214, 221);
        button.Click += action;
        return button;
    }

    private void ShowOptions()
    {
        // Reuse the input controls so returning from a failure preserves all choices.
        foreach (var control in new Control[] { _path, _validation, _desktop, _startMenu, _launch }) control.Parent?.Controls.Remove(control);
        Page(1, "安装零售通", $"本地经营工作空间 · v{Assembly.GetExecutingAssembly().GetName().Version?.ToString(3)}", out var body, out var footer);
        body.Controls.Add(Label("安装位置", Ink, 11, true));
        var row = new TableLayoutPanel { AutoSize = false, ColumnCount = 2, Margin = new Padding(0, 0, 0, 8) };
        row.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        row.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        _path.Margin = new Padding(0, 6, 10, 0);
        row.Controls.Add(_path, 0, 0);
        row.Controls.Add(Button("选择文件夹…", false, (_, _) => Browse()), 1, 0);
        body.Controls.Add(row);
        body.Controls.Add(Label("选择父文件夹后，会在其中新建“零售通”文件夹。也可直接输入一个空文件夹的完整路径。", Muted));
        body.Controls.Add(_validation);
        body.Controls.Add(Label("快捷方式与启动", Ink, 11, true));
        foreach (var option in new[] { _startMenu, _desktop, _launch })
        {
            option.Margin = new Padding(0, 0, 0, 12);
            body.Controls.Add(option);
        }
        body.Controls.Add(Label("业务文件在本机处理。安装不会改动你的工作簿；应用数据与安装文件分开保存。", Muted));
        var install = Button("开始安装", true, async (_, _) => await BeginInstall());
        var cancel = Button("取消", false, (_, _) => Close());
        footer.Controls.Add(install); footer.Controls.Add(cancel);
        AcceptButton = install; CancelButton = cancel;
    }

    private void Browse()
    {
        using var dialog = new FolderBrowserDialog { Description = "选择父文件夹，将在其中新建“零售通”", UseDescriptionForTitle = true, ShowNewFolderButton = true };
        if (dialog.ShowDialog(this) != DialogResult.OK) return;
        _path.Text = TargetForSelectedParent(dialog.SelectedPath);
        ValidateChoice();
    }

    internal static string TargetForSelectedParent(string parent) =>
        Path.GetFileName(Path.TrimEndingDirectorySeparator(parent)) == "零售通"
            ? parent : Path.Combine(parent, "零售通");

    private bool ValidateChoice()
    {
        try
        {
            Program.ValidateInstallDirectory(_path.Text, 0, probe: false);
            var existing = Program.RegisteredInstallDirectory();
            if (!string.IsNullOrWhiteSpace(existing) && Directory.Exists(existing))
                throw new InvalidOperationException($"已安装在 {existing}。请先从 Windows 设置卸载，再安装。你的业务文件会保留。");
            _validation.Text = "";
            return true;
        }
        catch (Exception error)
        {
            _validation.Text = error.Message;
            _path.Focus();
            return false;
        }
    }

    private async Task BeginInstall()
    {
        if (_installing || !ValidateChoice()) return;
        var selected = new Options { InstallDirectory = _path.Text.Trim(), LaunchAfterInstall = _launch.Checked,
            CreateDesktopShortcut = _desktop.Checked, CreateStartMenuShortcut = _startMenu.Checked, NoRegistry = _options.NoRegistry };
        _installing = true;
        Page(2, "正在安装", "正在准备零售通，请保持窗口打开。", out var body, out _);
        var status = Label("正在检查安装位置…", Ink, 11, true);
        body.Controls.Add(status);
        body.Controls.Add(new ProgressBar { Style = ProgressBarStyle.Marquee, MarqueeAnimationSpeed = 25, Height = 12, Margin = new Padding(0, 12, 0, 18) });
        body.Controls.Add(Label(selected.InstallDirectory, Muted));
        var progress = new Progress<string>(message => status.Text = message);
        try
        {
            var result = await Task.Run(() => Program.Install(selected, progress));
            _finished = true; Environment.ExitCode = 0;
            Page(3, "安装完成", $"零售通 v{result.Version} 已准备就绪。", out body, out var footer);
            body.Controls.Add(Label("从第一份经营表开始", Ink, 13, true));
            body.Controls.Add(Label("1. 打开零售通，选择或拖入经营 Excel。\n\n2. 核对工作表、字段和业务日期。\n\n3. 预览看盘，按需导出结果。", Ink));
            body.Controls.Add(Label("安装位置", Muted));
            body.Controls.Add(new TextBox { Text = result.InstallDirectory, ReadOnly = true, BorderStyle = BorderStyle.None, BackColor = Color.White, AccessibleName = "实际安装位置" });
            var finish = Button(_launch.Checked ? "启动零售通" : "完成", true, (_, _) =>
            {
                try { if (_launch.Checked) Program.LaunchApplication(result.InstallDirectory); Close(); }
                catch (Exception error) { MessageBox.Show(this, error.Message, "启动提示", MessageBoxButtons.OK, MessageBoxIcon.Warning); }
            });
            footer.Controls.Add(finish);
            footer.Controls.Add(Button("打开安装目录", false, (_, _) => Process.Start(new ProcessStartInfo("explorer.exe", $"\"{result.InstallDirectory}\"") { UseShellExecute = true })));
            AcceptButton = finish;
        }
        catch (Exception error)
        {
            Environment.ExitCode = 1;
            Program.WriteInstallerLog(error);
            Page(2, "安装需要处理", "请查看原因，修正后可以重新安装。", out body, out var footer);
            body.Controls.Add(Label(error.Message, Ink));
            body.Controls.Add(Label("诊断日志", Muted));
            body.Controls.Add(new TextBox { Text = Program.InstallerLogPath(), ReadOnly = true, BorderStyle = BorderStyle.None, BackColor = Color.White });
            var retry = Button("返回修改", true, (_, _) => ShowOptions());
            footer.Controls.Add(retry); footer.Controls.Add(Button("关闭", false, (_, _) => Close()));
            AcceptButton = retry;
        }
        finally { _installing = false; }
    }
}
