using System.Reflection;

namespace RetailLink.Setup;

internal sealed class InstallForm : Form
{
    private static readonly Color Ink = Color.FromArgb(28, 47, 54);
    private static readonly Color Muted = Color.FromArgb(92, 110, 117);
    private static readonly Color Accent = Color.FromArgb(10, 112, 101);
    private static readonly Color Brand = Color.FromArgb(9, 76, 72);
    private static readonly Color Canvas = Color.FromArgb(241, 246, 245);
    private const int CompactClientHeight = 440;
    private const int ExpandedClientHeight = 560;
    private const int MinimumClientHeight = 420;
    private readonly Options _options;
    private readonly bool _previewOnly;
    private readonly List<Font> _ownedFonts = [];
    private readonly Panel _pageHost = new() { Dock = DockStyle.Fill, Padding = new Padding(24, 20, 24, 0), BackColor = Canvas };
    private readonly FlowLayoutPanel _footer = new()
    {
        Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
        FlowDirection = FlowDirection.RightToLeft, WrapContents = false,
        Padding = new Padding(24, 16, 24, 20), Margin = Padding.Empty, BackColor = Canvas,
    };
    private TextBox _path = null!;
    private CheckBox _desktop = null!;
    private CheckBox _startMenu = null!;
    private CheckBox _launch = null!;
    private Label _validation = null!;
    private string _selectedPath;
    private bool _selectedDesktop;
    private bool _selectedStartMenu;
    private bool _selectedLaunch;
    private string _validationMessage = "";
    private Bitmap? _brandImage;
    private bool _customExpanded;
    private bool _installing;
    private bool _finished;
    private bool _failed;
    private string? _preservedData;
    private bool _sizingReady;
    private int _preferredClientHeight = CompactClientHeight;

    public InstallForm(Options options) : this(options, previewOnly: false) { }

    private InstallForm(Options options, bool previewOnly)
    {
        _options = options;
        _previewOnly = previewOnly;
        Text = previewOnly ? "零售通 · 安装界面预览" : "零售通 · 安装";
        AutoScaleDimensions = new SizeF(96F, 96F);
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = OwnFont(10F);
        ForeColor = Ink;
        BackColor = Canvas;
        ClientSize = new Size(760, CompactClientHeight);
        MinimumSize = SizeFromClientSize(new Size(720, MinimumClientHeight));
        StartPosition = FormStartPosition.CenterScreen;
        MaximizeBox = false;
        // The setup and the read-only preview both carry the existing A02 .ico.
        // Do not draw or substitute a second application mark.
        Icon = Icon.ExtractAssociatedIcon(Environment.ProcessPath!);
        BuildShell();
        _selectedPath = options.InstallDirectory;
        _selectedDesktop = options.CreateDesktopShortcut;
        _selectedStartMenu = options.CreateStartMenuShortcut;
        _selectedLaunch = options.LaunchAfterInstall;
        FormClosing += (_, e) =>
        {
            if (_installing) { e.Cancel = true; return; }
            if (!_previewOnly && !_finished) Environment.ExitCode = _failed ? 1 : 2;
        };
        ShowOptions();
    }

    private Font OwnFont(float size, bool bold = false)
    {
        var font = new Font("Microsoft YaHei UI", size, bold ? FontStyle.Bold : FontStyle.Regular);
        _ownedFonts.Add(font);
        return font;
    }

    private void BuildShell()
    {
        var shell = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3, Margin = Padding.Empty };
        shell.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        shell.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        shell.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        shell.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        var brand = new TableLayoutPanel
        {
            Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            ColumnCount = 3, RowCount = 1, BackColor = Brand, Padding = new Padding(28, 24, 28, 24),
            MinimumSize = new Size(0, 148), Margin = Padding.Empty,
        };
        brand.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        brand.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        brand.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        _brandImage = Icon?.ToBitmap();
        var mark = new PictureBox
        {
            Image = _brandImage, Size = new Size(68, 68), SizeMode = PictureBoxSizeMode.Zoom,
            Margin = new Padding(0, 10, 22, 0), AccessibleName = "零售通应用标识", TabStop = false, BackColor = Brand,
        };
        var copy = new FlowLayoutPanel
        {
            Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            FlowDirection = FlowDirection.TopDown, WrapContents = false, Margin = Padding.Empty, BackColor = Brand,
        };
        copy.Controls.Add(TextLabel("零售通", Color.White, 26, true, new Padding(0, 0, 0, 4)));
        copy.Controls.Add(TextLabel("本地经营工作空间", Color.FromArgb(215, 239, 234), 12, false, new Padding(0, 0, 0, 7)));
        copy.Controls.Add(TextLabel("看板 · 库存 · 利润", Color.FromArgb(165, 218, 207), 10, false, Padding.Empty));
        var edition = TextLabel($"Windows\nv{Assembly.GetExecutingAssembly().GetName().Version?.ToString(3)}",
            Color.FromArgb(186, 224, 215), 9, false, new Padding(12, 8, 0, 0));
        edition.TextAlign = ContentAlignment.TopRight;
        brand.Controls.Add(mark, 0, 0);
        brand.Controls.Add(copy, 1, 0);
        brand.Controls.Add(edition, 2, 0);
        shell.Controls.Add(brand, 0, 0);
        shell.Controls.Add(_pageHost, 0, 1);
        shell.Controls.Add(_footer, 0, 2);
        Controls.Add(shell);
    }

    protected override void OnLoad(EventArgs e)
    {
        base.OnLoad(e);
        _sizingReady = true;
        FitWorkingArea(initial: true);
    }

    protected override void OnDpiChanged(DpiChangedEventArgs e)
    {
        base.OnDpiChanged(e);
        if (_sizingReady) FitWorkingArea(initial: false);
    }

    private int Logical(int value) => (int)Math.Round(value * DeviceDpi / 96F);

    private void FitWorkingArea(bool initial)
    {
        var area = Screen.FromControl(this).WorkingArea;
        int width = Math.Max(1, area.Width - Logical(16)), height = Math.Max(1, area.Height - Logical(16));
        var minimum = SizeFromClientSize(new Size(Logical(720), Logical(MinimumClientHeight)));
        MinimumSize = new Size(Math.Min(width, minimum.Width), Math.Min(height, minimum.Height));
        if (initial) ClientSize = new Size(Logical(760), Logical(_preferredClientHeight));
        Size = new Size(Math.Min(Width, width), Math.Min(Height, height));
        Location = initial ? new Point(area.Left + (area.Width - Width) / 2, area.Top + (area.Height - Height) / 2)
            : new Point(Math.Clamp(Left, area.Left, area.Right - Width), Math.Clamp(Top, area.Top, area.Bottom - Height));
    }

    private void PreferClientHeight(int height)
    {
        _preferredClientHeight = height;
        if (!_sizingReady || !IsHandleCreated) return;
        ClientSize = new Size(ClientSize.Width, Logical(height));
        FitWorkingArea(initial: false);
    }

    private Label TextLabel(string text, Color color, float size = 10, bool bold = false, Padding? margin = null) => new()
    {
        Text = text, AutoSize = true, ForeColor = color, Font = OwnFont(size, bold),
        Margin = margin ?? new Padding(0, 0, 0, 12), UseMnemonic = false,
    };

    private Button ActionButton(string text, bool primary, EventHandler action)
    {
        var button = new Button
        {
            Text = text, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            MinimumSize = new Size(primary ? 144 : 96, 42), Padding = new Padding(18, 7, 18, 7),
            FlatStyle = FlatStyle.Flat, BackColor = primary ? Accent : Color.White,
            ForeColor = primary ? Color.White : Ink, Margin = new Padding(10, 0, 0, 0),
            Cursor = Cursors.Hand, UseMnemonic = false,
        };
        button.FlatAppearance.BorderColor = primary ? Accent : Color.FromArgb(205, 220, 216);
        button.Click += action;
        return button;
    }

    private Button Disclosure(string text, EventHandler action)
    {
        var button = ActionButton(text, false, action);
        button.MinimumSize = new Size(0, 36);
        button.Padding = new Padding(0, 5, 8, 5);
        button.Margin = Padding.Empty;
        button.ForeColor = Accent;
        button.FlatAppearance.BorderSize = 0;
        button.TextAlign = ContentAlignment.MiddleLeft;
        return button;
    }

    private TableLayoutPanel Page(string title, string description, out Panel detail)
    {
        AcceptButton = null;
        CancelButton = null;
        // Remember values, then create fresh controls for each page. Reusing
        // already-scaled controls would apply DPI scaling twice on a retry.
        if (_path is not null && !_path.IsDisposed && _path.Parent is not null)
        {
            _selectedPath = _path.Text;
            _selectedDesktop = _desktop.Checked;
            _selectedStartMenu = _startMenu.Checked;
            _selectedLaunch = _launch.Checked;
        }
        foreach (Control control in _pageHost.Controls.Cast<Control>().ToArray()) control.Dispose();
        foreach (Control control in _footer.Controls.Cast<Control>().ToArray()) control.Dispose();
        var page = new TableLayoutPanel
        {
            Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3, BackColor = Color.White,
            Padding = new Padding(22, 18, 22, 16), Margin = Padding.Empty,
        };
        page.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        page.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        page.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        page.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        page.Controls.Add(TextLabel(title, Ink, 18, true, new Padding(0, 0, 0, 7)), 0, 0);
        var subtitle = TextLabel(description, Muted, 10, false, new Padding(0, 0, 0, 14));
        subtitle.Visible = !string.IsNullOrWhiteSpace(description);
        page.Controls.Add(subtitle, 0, 1);
        detail = new Panel { Dock = DockStyle.Fill, Margin = Padding.Empty, BackColor = Color.White };
        page.Controls.Add(detail, 0, 2);
        return page;
    }

    private void MountPage(TableLayoutPanel page)
    {
        // Initial controls are scaled once by the Form. Later pages are built
        // in 96-DPI logical units and scaled once before attaching to the Form.
        if (IsHandleCreated && DeviceDpi != 96) page.Scale(new SizeF(DeviceDpi / 96F, DeviceDpi / 96F));
        _pageHost.Controls.Add(page);
        void FitText()
        {
            int width = page.ClientSize.Width - page.Padding.Horizontal;
            if (width <= 0) return;
            foreach (var label in page.Controls.OfType<Label>()) label.MaximumSize = new Size(width, 0);
        }
        page.SizeChanged += (_, _) => FitText();
        FitText();
    }

    private void FooterButton(Button button, bool accept = false, bool cancel = false)
    {
        if (IsHandleCreated && DeviceDpi != 96) button.Scale(new SizeF(DeviceDpi / 96F, DeviceDpi / 96F));
        _footer.Controls.Add(button);
        if (accept) AcceptButton = button;
        if (cancel) CancelButton = button;
    }

    private void ShowOptions()
    {
        _failed = false;
        var page = Page(_options.VerifyOnly ? "验证安装包" : "准备安装", _options.VerifyOnly
            ? "只检查安装包，不会安装或启动应用。" : "", out var detail);
        var layout = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3, Margin = Padding.Empty };
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        var introduction = new TableLayoutPanel
        {
            Name = "install-introduction-card", Dock = DockStyle.Fill, AutoSize = true,
            AutoSizeMode = AutoSizeMode.GrowAndShrink, ColumnCount = 1, RowCount = 3,
            BackColor = Color.FromArgb(228, 243, 237), Padding = new Padding(16, 12, 16, 12),
            Margin = new Padding(0, 0, 0, 8), AccessibleName = "零售通介绍",
        };
        introduction.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        introduction.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
        introduction.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        introduction.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
        var introCopy = new FlowLayoutPanel
        {
            Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            FlowDirection = FlowDirection.TopDown, WrapContents = false, Margin = Padding.Empty,
            BackColor = introduction.BackColor,
        };
        introCopy.Controls.Add(TextLabel("导入经营表，看清库存与利润", Accent, 11, true, new Padding(0, 0, 0, 7)));
        introCopy.Controls.Add(TextLabel("本机处理，原始表格保持只读", Muted, 9, false, Padding.Empty));
        introduction.Controls.Add(introCopy, 0, 1);
        introduction.SizeChanged += (_, _) =>
        {
            int width = introduction.ClientSize.Width - introduction.Padding.Horizontal;
            if (width > 0) foreach (var label in introCopy.Controls.OfType<Label>()) label.MaximumSize = new Size(width, 0);
        };
        var advanced = new Panel { Dock = DockStyle.Fill, AutoScroll = true, Padding = new Padding(0, 10, 0, 0), Margin = Padding.Empty };
        var fields = new FlowLayoutPanel
        {
            AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, FlowDirection = FlowDirection.TopDown,
            WrapContents = false, Margin = Padding.Empty, Location = new Point(0, 10),
        };
        _path = new TextBox { Dock = DockStyle.Fill, AccessibleName = "安装位置", Text = _selectedPath };
        _desktop = new CheckBox { Text = "创建桌面快捷方式", AutoSize = true, Checked = _selectedDesktop };
        _startMenu = new CheckBox { Text = "添加到开始菜单", AutoSize = true, Checked = _selectedStartMenu };
        _launch = new CheckBox { Text = "完成后启动零售通", AutoSize = true, Checked = _selectedLaunch, Enabled = !_options.VerifyOnly };
        _validation = TextLabel(_validationMessage, Color.FromArgb(160, 57, 37));
        _validation.AccessibleName = "安装位置提示";
        _validation.Visible = !string.IsNullOrWhiteSpace(_validationMessage);
        _path.TextChanged += (_, _) => { _validationMessage = ""; _validation.Text = ""; _validation.Visible = false; };
        fields.Controls.Add(_validation);
        fields.Controls.Add(TextLabel("安装位置", Ink, 10, true, new Padding(0, 0, 0, 7)));
        var pathRow = new TableLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, ColumnCount = 2, RowCount = 1, Margin = new Padding(0, 0, 0, 12) };
        pathRow.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        pathRow.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        pathRow.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        _path.Margin = new Padding(0, 4, 10, 0);
        pathRow.Controls.Add(_path, 0, 0);
        pathRow.Controls.Add(ActionButton("浏览…", false, (_, _) => Browse()), 1, 0);
        fields.Controls.Add(pathRow);
        foreach (var option in new[] { _desktop, _startMenu, _launch })
        {
            option.Margin = new Padding(0, 0, 0, 12);
            fields.Controls.Add(option);
        }
        advanced.Controls.Add(fields);
        var toggle = Disclosure("", (_, _) => { });
        toggle.Click += (_, _) => { _customExpanded = !_customExpanded; ApplyExpanded(); };
        toggle.AccessibleName = "自定义选项";
        void ApplyExpanded()
        {
            toggle.Text = _customExpanded ? "收起自定义选项" : "自定义选项  +";
            toggle.AccessibleDescription = _customExpanded ? "已展开安装位置和快捷方式设置" : "展开安装位置和快捷方式设置";
            advanced.Visible = _customExpanded;
            layout.RowStyles[0].SizeType = _customExpanded ? SizeType.AutoSize : SizeType.Percent;
            layout.RowStyles[0].Height = _customExpanded ? 0 : 100;
            layout.RowStyles[2].SizeType = _customExpanded ? SizeType.Percent : SizeType.Absolute;
            layout.RowStyles[2].Height = _customExpanded ? 100 : 0;
            layout.PerformLayout();
            PreferClientHeight(_customExpanded ? ExpandedClientHeight : CompactClientHeight);
        }
        layout.Controls.Add(introduction, 0, 0);
        layout.Controls.Add(toggle, 0, 1);
        layout.Controls.Add(advanced, 0, 2);
        detail.Controls.Add(layout);
        bool fitting = false;
        void FitFields()
        {
            if (fitting || advanced.ClientSize.Width <= advanced.Padding.Horizontal) return;
            fitting = true;
            try
            {
                int width = advanced.ClientSize.Width - advanced.Padding.Horizontal;
                fields.MaximumSize = new Size(width, 0);
                fields.Width = width;
                foreach (Control child in fields.Controls)
                {
                    child.MaximumSize = new Size(width, 0);
                    if (child is TableLayoutPanel)
                    {
                        // AutoSize would otherwise shrink the path row back to
                        // the TextBox's 100px preferred width after expansion.
                        child.MinimumSize = new Size(width, 0);
                        child.Width = width;
                    }
                }
                advanced.AutoScrollMinSize = new Size(0, fields.Height + advanced.Padding.Vertical);
            }
            finally { fitting = false; }
        }
        advanced.SizeChanged += (_, _) => FitFields();
        fields.SizeChanged += (_, _) => FitFields();
        ApplyExpanded();
        MountPage(page);
        FitFields();
        FooterButton(ActionButton(_options.VerifyOnly ? "开始验证" : "立即安装", true, async (_, _) => await BeginInstall()), accept: true);
        FooterButton(ActionButton("取消", false, (_, _) => Close()), cancel: true);
        if (!_options.VerifyOnly)
        {
            var force = ActionButton("强制重装…", false, async (_, _) => await BeginForceReinstall());
            force.Name = "force-reinstall"; force.Enabled = !_previewOnly;
            FooterButton(force);
        }
    }

    private async Task BeginForceReinstall()
    {
        if (_previewOnly || _installing || _finished) return;
        try
        {
            var plan = Program.PlanForceReinstall(_path.Text);
            var locations = plan.Backups.Count == 0 ? "没有需要保留的旧文件夹。" :
                string.Join("\n\n", plan.Backups.Select(p => p.DataDirectory + "\n→ " + p.BackupDirectory));
            var answer = MessageBox.Show(this,
                "将关闭零售通并重新安装。未保存的编辑会丢失，请先保存工作并关闭专用浏览器。\n\n" +
                "以下原文件夹会完整保留，不会删除或转换：\n" + locations + "\n\n" +
                "新版从空工作空间开始，需要重新录入资料并扫码登录。安装失败会尝试恢复原状。\n\n是否强制重装？",
                "强制重装零售通", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2);
            if (answer != DialogResult.Yes) return;
            _preservedData = string.Join("\n", plan.Backups.Select(p => p.BackupDirectory));
            await RunInstall(plan);
        }
        catch (Exception error)
        { MessageBox.Show(this, error.Message, "强制重装未开始", MessageBoxButtons.OK, MessageBoxIcon.Warning); }
    }

    private void Browse()
    {
        if (_previewOnly) return;
        using var dialog = new FolderBrowserDialog { Description = "选择安装位置的父文件夹", UseDescriptionForTitle = true, ShowNewFolderButton = true };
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
            // Verify-only uses Program's temporary verification location and
            // must not be converted into a real installation by this view.
            if (!_options.VerifyOnly)
            {
                Program.ValidateInstallDirectory(_path.Text, 0, probe: false);
                var existing = Program.RegisteredInstallDirectory();
                if (!string.IsNullOrWhiteSpace(existing) && Directory.Exists(existing))
                    throw new InvalidOperationException($"已安装在 {existing}。请先卸载，再安装。你的业务文件会保留。");
                // Unknown or differently versioned Data must fail here rather
                // than after an apparently successful installation.
                Program.InspectDataForInstall(_path.Text);
            }
            _validationMessage = "";
            _validation.Text = "";
            _validation.Visible = false;
            return true;
        }
        catch (Exception error)
        {
            _validationMessage = error.Message;
            _customExpanded = true;
            ShowOptions();
            _path.Focus();
            return false;
        }
    }

    private void ShowProgress(bool verifyOnly)
    {
        var page = Page(verifyOnly ? "正在验证" : "正在安装", "请稍候，完成后即可继续。", out var detail);
        var layout = new TableLayoutPanel { Dock = DockStyle.Top, AutoSize = true, ColumnCount = 1, RowCount = 2, Margin = Padding.Empty };
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        var status = TextLabel(verifyOnly ? "正在检查安装包…" : "正在准备应用文件…", Ink, 11, true);
        status.Name = "install-progress-status";
        layout.Controls.Add(status, 0, 0);
        layout.Controls.Add(new ProgressBar { Dock = DockStyle.Fill, Style = ProgressBarStyle.Marquee, MarqueeAnimationSpeed = 25, Height = 10, Margin = new Padding(0, 10, 0, 0) }, 0, 1);
        detail.Controls.Add(layout);
        MountPage(page);
        PreferClientHeight(CompactClientHeight);
        FooterButton(new Button { Text = verifyOnly ? "验证中…" : "安装中…", Enabled = false, AutoSize = true, MinimumSize = new Size(144, 42), Margin = new Padding(10, 0, 0, 0) });
    }

    private async Task BeginInstall()
    {
        if (_previewOnly || _installing || _finished || !ValidateChoice()) return;
        string? reassociationHash = null;
        try
        {
            if (!_options.VerifyOnly)
            {
                var data = Program.InspectDataForInstall(_path.Text);
                if (data.RequiresConfirmation)
                {
                    var answer = MessageBox.Show(this,
                        "发现本机保留的零售通资料。\n\n" +
                        $"原安装位置：{data.OldLocation}\n本次安装位置：{data.NewLocation}\n\n" +
                        "是否保留这些资料并关联到本次安装？\n" +
                        "业务文件保持原位置，只更新本版安装关联。\n" +
                        $"原关联标记会先备份到：{data.BackupDirectory}",
                        "保留资料并更换安装位置", MessageBoxButtons.YesNo, MessageBoxIcon.Question,
                        MessageBoxDefaultButton.Button2);
                    if (answer != DialogResult.Yes) return;
                    reassociationHash = data.MarkerSha256;
                }
            }
        }
        catch (Exception error)
        {
            _validationMessage = error.Message;
            _customExpanded = true;
            ShowOptions();
            return;
        }
        await RunInstall(null, reassociationHash);
    }

    private async Task RunInstall(ForceReinstallPlan? force, string? reassociationHash = null)
    {
        var selected = new Options
        {
            InstallDirectory = _path.Text.Trim(), LaunchAfterInstall = _launch.Checked,
            CreateDesktopShortcut = _desktop.Checked, CreateStartMenuShortcut = _startMenu.Checked,
            NoRegistry = _options.NoRegistry, VerifyOnly = _options.VerifyOnly,
            DataReassociationHash = reassociationHash,
        };
        _installing = true;
        _failed = false;
        try
        {
            ShowProgress(selected.VerifyOnly);
            var progress = new Progress<string>(message =>
            {
                var status = _pageHost.Controls.Find("install-progress-status", searchAllChildren: true).OfType<Label>().SingleOrDefault();
                if (status is not null) status.Text = selected.VerifyOnly ? "正在检查安装包…"
                    : message.Contains("快捷方式", StringComparison.Ordinal) ? "正在完成安装…" : "正在准备应用文件…";
            });
            var result = await Task.Run(() => force is null ? Program.Install(selected, progress) : Program.ForceReinstall(selected, force, progress));
            _finished = true;
            Environment.ExitCode = 0;
            ShowComplete(result, selected);
        }
        catch (Exception error)
        {
            Environment.ExitCode = 1;
            string details = error.ToString();
            try { Program.WriteInstallerLog(error); details += $"\n\n诊断日志：{Program.InstallerLogPath()}"; }
            catch (Exception logError) { details += $"\n\n日志未能写入：{logError.Message}"; }
            ShowFailure(Program.FriendlyError(error), details, retry: () => BeginInstall());
        }
        finally { _installing = false; }
    }

    private void ShowComplete(InstallResult result, Options selected)
    {
        var page = Page(selected.VerifyOnly ? "验证完成" : "安装完成", selected.VerifyOnly
            ? "安装包已检查通过，尚未安装应用。" : $"零售通 v{result.Version} 已准备就绪。", out var detail);
        detail.Controls.Add(TextLabel(selected.VerifyOnly ? "可以关闭此窗口。" : "现在就开始查看经营情况。", Accent, 12, true));
        if (_preservedData is not null)
            detail.Controls.Add(TextLabel("旧资料已完整保留：\n" + _preservedData, Muted, 10));
        MountPage(page);
        PreferClientHeight(CompactClientHeight);
        void Open()
        {
            if (_previewOnly || selected.VerifyOnly) return;
            try { Program.LaunchApplication(result.InstallDirectory); Close(); }
            catch (Exception error) { MessageBox.Show(this, error.Message, "打开零售通", MessageBoxButtons.OK, MessageBoxIcon.Warning); }
        }
        if (selected.VerifyOnly)
        {
            FooterButton(ActionButton("完成", true, (_, _) => Close()), accept: true, cancel: true);
            return;
        }
        if (selected.LaunchAfterInstall)
        {
            FooterButton(ActionButton("打开零售通", true, (_, _) => Open()), accept: true);
            FooterButton(ActionButton("完成", false, (_, _) => Close()), cancel: true);
        }
        else
        {
            FooterButton(ActionButton("完成", true, (_, _) => Close()), accept: true, cancel: true);
            FooterButton(ActionButton("打开零售通", false, (_, _) => Open()));
        }
    }

    private void ShowFailure(string reason, string details, Action? retry = null)
    {
        _failed = true;
        string summary = reason.Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries).FirstOrDefault() ?? "请换一个安装位置后重试。";
        if (summary.Length > 100) summary = summary[..100] + "…";
        var page = Page("安装未完成", summary, out var detail);
        var layout = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 2, Margin = Padding.Empty };
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        var diagnostic = new TextBox
        {
            Dock = DockStyle.Fill, ReadOnly = true, Multiline = true, ScrollBars = ScrollBars.Both,
            WordWrap = false, Text = details, AccessibleName = "安装错误详情", BackColor = Canvas, Visible = false,
            Margin = new Padding(0, 10, 0, 0),
        };
        bool expanded = false;
        var toggle = Disclosure("查看详情  +", (_, _) => { expanded = !expanded; diagnostic.Visible = expanded; PreferClientHeight(expanded ? ExpandedClientHeight : CompactClientHeight); });
        toggle.Click += (_, _) => toggle.Text = expanded ? "收起详情" : "查看详情  +";
        layout.Controls.Add(toggle, 0, 0);
        layout.Controls.Add(diagnostic, 0, 1);
        detail.Controls.Add(layout);
        MountPage(page);
        PreferClientHeight(CompactClientHeight);
        FooterButton(ActionButton("关闭", false, (_, _) => Close()), cancel: true);
        FooterButton(ActionButton("返回修改", false, (_, _) => { _customExpanded = true; ShowOptions(); }));
        if (retry is not null)
            FooterButton(ActionButton("重试安装", true, (_, _) => retry()), accept: true);
    }

    // Used only by the separate tests executable. These pages never invoke
    // Program.Install, launch the application, register or alter any directory.
    internal static InstallForm CreatePreview(string state)
    {
        bool verify = state == "verify-complete";
        var options = new Options { InstallDirectory = Program.DefaultInstallDirectory(), VerifyOnly = verify };
        var form = new InstallForm(options, previewOnly: true);
        switch (state)
        {
            case "options": break;
            case "custom": form._customExpanded = true; form.ShowOptions(); break;
            case "data-conflict":
                form._customExpanded = true;
                form._validationMessage = "本地资料版本为 0.2.30，本安装包版本为 0.2.32。\n可选择强制重装；原程序和旧资料会完整保留。";
                form.ShowOptions(); break;
            case "progress": form.ShowProgress(verifyOnly: false); break;
            case "complete":
            case "verify-complete": form.ShowComplete(new InstallResult(options.InstallDirectory, Assembly.GetExecutingAssembly().GetName().Version?.ToString(3) ?? ""), options); break;
            case "error": form.ShowFailure("安装位置无法使用。请换一个文件夹后重试。", "只读界面预览：未执行安装。\r\n此处显示可选的错误详情。"); break;
            default: form.Dispose(); throw new ArgumentException("未知安装界面预览状态。", nameof(state));
        }
        return form;
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            _brandImage?.Dispose();
        }
        base.Dispose(disposing);
        if (disposing) { foreach (var font in _ownedFonts) font.Dispose(); _ownedFonts.Clear(); }
    }
}
