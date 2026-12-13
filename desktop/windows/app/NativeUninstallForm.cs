using System.Text;

namespace RetailLink.Windows;

internal sealed class NativeUninstallForm : Form
{
    private static readonly Color Brand = Color.FromArgb(9, 76, 72);
    private static readonly Color Accent = Color.FromArgb(10, 112, 101);
    private static readonly Color Ink = Color.FromArgb(28, 47, 54);
    private static readonly Color Muted = Color.FromArgb(92, 110, 117);
    private static readonly Color Canvas = Color.FromArgb(241, 246, 245);
    private static readonly Color Pale = Color.FromArgb(228, 243, 237);
    private static readonly Color Danger = Color.FromArgb(158, 64, 48);
    private const int CompactHeight = 460;
    private const int ExpandedHeight = 560;
    private readonly string _version;
    private readonly UninstallPreview _preview;
    private readonly Func<bool, IProgress<UninstallProgress>?, Func<bool>?, UninstallResult>? _execute;
    private readonly Func<bool>? _normalClose;
    private readonly bool _previewOnly;
    private readonly List<Font> _fonts = [];
    private readonly Panel _pageHost = new() { Dock = DockStyle.Fill, Padding = new Padding(22, 16, 22, 0), BackColor = Canvas };
    private readonly FlowLayoutPanel _footer = new()
    {
        Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
        FlowDirection = FlowDirection.RightToLeft, WrapContents = false,
        Padding = new Padding(22, 14, 22, 18), Margin = Padding.Empty, BackColor = Canvas,
    };
    private Bitmap? _brandImage;
    private CheckBox? _complete;
    private Button? _remove;
    private TextBox? _scopeBox;
    private Label? _progressStage;
    private Label? _progressDetail;
    private ProgressBar? _progressBar;
    private Action<bool>? _expandResultDetails;
    private bool _completeRequested;
    private bool _scopeExpanded;
    private bool _busy;
    private bool _executionStarted;
    private bool _sizingReady;
    private int _preferredHeight = CompactHeight;

    internal int ExitCode { get; private set; }
    internal bool WasCancelled { get; private set; }
    internal UninstallResult? Result { get; private set; }
    internal string? ErrorDetails { get; private set; }

    internal NativeUninstallForm(string version, UninstallPreview preview,
        Func<bool, IProgress<UninstallProgress>?, Func<bool>?, UninstallResult> execute,
        Func<bool> normalCloseCallback)
        : this(version, preview, execute, normalCloseCallback, previewOnly: false)
    {
        ArgumentNullException.ThrowIfNull(execute);
        ArgumentNullException.ThrowIfNull(normalCloseCallback);
    }

    private NativeUninstallForm(string version, UninstallPreview preview,
        Func<bool, IProgress<UninstallProgress>?, Func<bool>?, UninstallResult>? execute,
        Func<bool>? normalCloseCallback, bool previewOnly)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(version);
        ArgumentNullException.ThrowIfNull(preview);
        ArgumentNullException.ThrowIfNull(preview.ProgramFiles);
        ArgumentNullException.ThrowIfNull(preview.CompleteTargets);
        ArgumentNullException.ThrowIfNull(preview.AlwaysRetained);
        _version = version;
        // Copy only supplied values. Construction never opens a registry key,
        // reads a user folder, closes the App or invokes the uninstall engine.
        _preview = preview with
        {
            ProgramFiles = preview.ProgramFiles.ToArray(),
            CompleteTargets = preview.CompleteTargets.ToArray(),
            AlwaysRetained = preview.AlwaysRetained.ToArray(),
        };
        _execute = execute;
        _normalClose = normalCloseCallback;
        _previewOnly = previewOnly;
        Name = "NativeUninstallForm";
        Text = previewOnly ? "零售通 · 卸载界面预览" : "零售通 · 卸载";
        AutoScaleDimensions = new SizeF(96F, 96F);
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = OwnFont(10);
        BackColor = Canvas;
        ForeColor = Ink;
        ClientSize = new Size(760, CompactHeight);
        MinimumSize = SizeFromClientSize(new Size(720, 420));
        StartPosition = FormStartPosition.CenterScreen;
        MaximizeBox = false;
        Icon = Icon.ExtractAssociatedIcon(Environment.ProcessPath!);
        BuildShell();
        FormClosing += (_, e) =>
        {
            if (_busy) { e.Cancel = true; return; }
            if (!_executionStarted && Result is null) { WasCancelled = true; ExitCode = 0; }
        };
        ShowScope();
    }

    private Font OwnFont(float size, bool bold = false)
    {
        var font = new Font("Microsoft YaHei UI", size, bold ? FontStyle.Bold : FontStyle.Regular);
        _fonts.Add(font);
        return font;
    }

    private Label Copy(string text, Color color, float size = 10, bool bold = false, Padding? margin = null) => new()
    {
        Text = text, AutoSize = true, ForeColor = color, Font = OwnFont(size, bold), UseMnemonic = false,
        Margin = margin ?? new Padding(0, 0, 0, 8),
    };

    private void BuildShell()
    {
        var root = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3, Margin = Padding.Empty };
        root.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        var brand = new TableLayoutPanel
        {
            Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            ColumnCount = 3, RowCount = 1, Padding = new Padding(26, 16, 26, 16),
            MinimumSize = new Size(0, 112), Margin = Padding.Empty, BackColor = Brand,
        };
        brand.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        brand.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        brand.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        _brandImage = Icon?.ToBitmap();
        brand.Controls.Add(new PictureBox
        {
            Name = "brand-mark", Image = _brandImage, SizeMode = PictureBoxSizeMode.Zoom,
            Size = new Size(56, 56), Margin = new Padding(0, 8, 18, 0),
            BackColor = Brand, AccessibleName = "零售通应用标识", TabStop = false,
        }, 0, 0);
        var text = new FlowLayoutPanel
        {
            Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            FlowDirection = FlowDirection.TopDown, WrapContents = false, Margin = Padding.Empty, BackColor = Brand,
        };
        text.Controls.Add(Copy("零售通", Color.White, 22, true, new Padding(0, 0, 0, 3)));
        text.Controls.Add(Copy("本地经营工作空间", Color.FromArgb(215, 239, 234), 10, false, new Padding(0, 0, 0, 3)));
        text.Controls.Add(Copy("看板 · 库存 · 利润", Color.FromArgb(165, 218, 207), 9, false, Padding.Empty));
        brand.Controls.Add(text, 1, 0);
        var version = Copy($"Windows\nv{_version}", Color.FromArgb(186, 224, 215), 9, false, new Padding(12, 5, 0, 0));
        version.TextAlign = ContentAlignment.TopRight;
        brand.Controls.Add(version, 2, 0);
        root.Controls.Add(brand, 0, 0);
        root.Controls.Add(_pageHost, 0, 1);
        root.Controls.Add(_footer, 0, 2);
        Controls.Add(root);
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
        var minimum = SizeFromClientSize(new Size(Logical(720), Logical(420)));
        MinimumSize = new Size(Math.Min(width, minimum.Width), Math.Min(height, minimum.Height));
        if (initial) ClientSize = new Size(Logical(760), Logical(_preferredHeight));
        Size = new Size(Math.Min(Width, width), Math.Min(Height, height));
        Location = initial ? new Point(area.Left + (area.Width - Width) / 2, area.Top + (area.Height - Height) / 2)
            : new Point(Math.Clamp(Left, area.Left, area.Right - Width), Math.Clamp(Top, area.Top, area.Bottom - Height));
    }

    private void PreferHeight(bool expanded)
    {
        _preferredHeight = expanded ? ExpandedHeight : CompactHeight;
        if (!_sizingReady || !IsHandleCreated) return;
        ClientSize = new Size(ClientSize.Width, Logical(_preferredHeight));
        FitWorkingArea(initial: false);
    }

    private TableLayoutPanel Page(string title)
    {
        AcceptButton = null;
        CancelButton = null;
        _progressStage = null;
        _progressDetail = null;
        _progressBar = null;
        _expandResultDetails = null;
        foreach (Control control in _pageHost.Controls.Cast<Control>().ToArray()) control.Dispose();
        foreach (Control control in _footer.Controls.Cast<Control>().ToArray()) control.Dispose();
        var page = new TableLayoutPanel
        {
            Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 2, Padding = new Padding(20, 14, 20, 14),
            Margin = Padding.Empty, BackColor = Color.White,
        };
        page.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        page.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        page.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        page.Controls.Add(Copy(title, Ink, 18, true, new Padding(0, 0, 0, 6)), 0, 0);
        return page;
    }

    private void Mount(TableLayoutPanel page)
    {
        if (IsHandleCreated && DeviceDpi != 96) page.Scale(new SizeF(DeviceDpi / 96F, DeviceDpi / 96F));
        _pageHost.Controls.Add(page);
        void Fit()
        {
            int width = page.ClientSize.Width - page.Padding.Horizontal;
            if (width > 0) foreach (var label in page.Controls.OfType<Label>()) label.MaximumSize = new Size(width, 0);
        }
        page.SizeChanged += (_, _) => Fit();
        Fit();
    }

    private Button Button(string text, bool primary, EventHandler action)
    {
        var button = new Button
        {
            Text = text, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            MinimumSize = new Size(primary ? 144 : 96, 42), Padding = new Padding(18, 7, 18, 7),
            FlatStyle = FlatStyle.Flat, BackColor = primary ? Accent : Color.White,
            ForeColor = primary ? Color.White : Ink, Margin = new Padding(10, 0, 0, 0),
            UseMnemonic = false, Cursor = Cursors.Hand,
        };
        button.FlatAppearance.BorderColor = primary ? Accent : Color.FromArgb(205, 220, 216);
        button.Click += action;
        return button;
    }

    private LinkLabel Disclosure(string text)
    {
        return new LinkLabel
        {
            Text = text, AutoSize = true, MinimumSize = new Size(0, 30),
            Padding = new Padding(0, 4, 8, 4), Margin = Padding.Empty, UseMnemonic = false,
            LinkColor = Accent, ActiveLinkColor = Accent, VisitedLinkColor = Accent,
            TextAlign = ContentAlignment.MiddleLeft, Cursor = Cursors.Hand,
        };
    }

    private void Footer(Button button, bool accept = false, bool cancel = false)
    {
        if (IsHandleCreated && DeviceDpi != 96) button.Scale(new SizeF(DeviceDpi / 96F, DeviceDpi / 96F));
        _footer.Controls.Add(button);
        if (accept) AcceptButton = button;
        if (cancel) CancelButton = button;
    }

    private TableLayoutPanel Notice(string heading, string detail)
    {
        var card = new TableLayoutPanel
        {
            Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            ColumnCount = 1, RowCount = 3, Padding = new Padding(12, 8, 12, 8),
            Margin = new Padding(0, 0, 0, 8), BackColor = Pale,
        };
        card.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        card.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
        card.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        card.RowStyles.Add(new RowStyle(SizeType.Percent, 50));
        var copy = new FlowLayoutPanel
        {
            Dock = DockStyle.Fill, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            FlowDirection = FlowDirection.TopDown, WrapContents = false, Margin = Padding.Empty, BackColor = Pale,
        };
        copy.Controls.Add(Copy(heading, Accent, 11, true, new Padding(0, 0, 0, 3)));
        copy.Controls.Add(Copy(detail, Muted, 9, false, Padding.Empty));
        card.Controls.Add(copy, 0, 1);
        card.SizeChanged += (_, _) =>
        {
            int width = card.ClientSize.Width - card.Padding.Horizontal;
            if (width > 0) foreach (var label in copy.Controls.OfType<Label>()) label.MaximumSize = new Size(width, 0);
        };
        return card;
    }

    private void ShowScope()
    {
        var page = Page("卸载零售通");
        var body = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 5, Margin = Padding.Empty };
        body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        body.RowStyles.Add(new RowStyle(SizeType.Absolute, 0));
        body.Controls.Add(Notice("默认保留本机资料", "历史、日常记录和设置继续保留。"), 0, 0);
        var completeChoice = new CheckBox
        {
            Name = "complete-cleanup", Text = "同时清理本机应用数据", AccessibleName = "同时清理本机应用数据",
            Checked = _completeRequested, AutoSize = true, UseMnemonic = false, Margin = new Padding(0, 0, 0, 6),
        };
        _complete = completeChoice;
        body.Controls.Add(completeChoice, 0, 1);
        var retained = Copy("原始表格、生成文件、备份和未知内容始终保留。", Accent, 9, false, new Padding(0, 0, 0, 8));
        body.Controls.Add(retained, 0, 2);
        var scopeBox = new TextBox
        {
            Name = "uninstall-scope-text", Dock = DockStyle.Fill, ReadOnly = true, Multiline = true,
            WordWrap = false, ScrollBars = ScrollBars.Both, BackColor = Canvas,
            AccessibleName = "实际卸载范围和身份条件", Margin = new Padding(0, 7, 0, 0),
        };
        _scopeBox = scopeBox;
        var toggle = Disclosure("查看卸载范围");
        toggle.Name = "uninstall-scope-details";
        void ApplyScope()
        {
            scopeBox.Text = ScopeText(_completeRequested);
            scopeBox.Visible = _scopeExpanded;
            toggle.Text = _scopeExpanded ? "收起卸载范围" : "查看卸载范围";
            body.RowStyles[0].SizeType = _scopeExpanded ? SizeType.AutoSize : SizeType.Percent;
            body.RowStyles[0].Height = _scopeExpanded ? 0 : 100;
            body.RowStyles[4].SizeType = _scopeExpanded ? SizeType.Percent : SizeType.Absolute;
            body.RowStyles[4].Height = _scopeExpanded ? 100 : 0;
            if (_remove is not null)
            {
                _remove.Text = _completeRequested ? "清理并卸载" : "卸载";
                _remove.BackColor = _completeRequested ? Danger : Accent;
                _remove.FlatAppearance.BorderColor = _remove.BackColor;
            }
            body.PerformLayout();
            PreferHeight(_scopeExpanded);
        }
        toggle.LinkClicked += (_, _) => { _scopeExpanded = !_scopeExpanded; ApplyScope(); };
        completeChoice.CheckedChanged += (_, _) =>
        {
            _completeRequested = completeChoice.Checked;
            _scopeExpanded = _completeRequested;
            ApplyScope();
        };
        body.Controls.Add(toggle, 0, 3);
        body.Controls.Add(scopeBox, 0, 4);
        page.Controls.Add(body, 0, 1);
        _remove = Button(_completeRequested ? "清理并卸载" : "卸载", true, async (_, _) => await BeginUninstall());
        ApplyScope();
        Mount(page);
        Footer(_remove, accept: true);
        Footer(Button("取消", false, (_, _) => { WasCancelled = true; ExitCode = 0; DialogResult = DialogResult.Cancel; Close(); }), cancel: true);
        body.SizeChanged += (_, _) => retained.MaximumSize = new Size(Math.Max(1, body.ClientSize.Width), 0);
    }

    private string ScopeText(bool complete)
    {
        var text = new StringBuilder();
        text.AppendLine("应用位置：" + _preview.InstallDirectory);
        text.AppendLine("本机数据位置：" + _preview.DataDirectory);
        text.AppendLine();
        if (complete)
        {
            text.AppendLine("同时清理的本机应用数据（精确清单）：");
            foreach (string path in _preview.CompleteTargets) text.AppendLine("• " + path);
            text.AppendLine();
            text.AppendLine("身份条件：" + _preview.IdentityRule);
        }
        else text.AppendLine("本机应用数据全部保留。");
        text.AppendLine();
        text.AppendLine("本版应用文件：");
        foreach (string path in _preview.ProgramFiles) text.AppendLine("• " + path);
        text.AppendLine();
        text.AppendLine("始终保留：");
        foreach (string path in _preview.AlwaysRetained) text.AppendLine("• " + path);
        if (!string.IsNullOrWhiteSpace(_preview.RecoveryDirectory))
        {
            text.AppendLine();
            text.AppendLine("恢复位置：" + _preview.RecoveryDirectory);
        }
        return text.ToString();
    }

    private DialogResult ConfirmComplete() => MessageBox.Show(this,
        "将同时清理已列出的零售通本机应用数据。\n\n数据位置：" + _preview.DataDirectory
        + "\n\n原始表格、生成文件、备份和未知内容仍保留。\n\n确认继续？",
        "清理本机数据并卸载", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2);

    private async Task BeginUninstall()
    {
        if (_busy || _executionStarted) return;
        bool complete = _completeRequested;
        if (complete && ConfirmComplete() != DialogResult.Yes) return;
        // Preview may show the actual native confirmation, but can never start
        // a worker, invoke a close callback, or call any engine operation.
        if (_previewOnly || _execute is null || _normalClose is null) return;
        var execute = _execute;
        var normalClose = _normalClose;
        _busy = true;
        _executionStarted = true;
        try
        {
            ShowProgress();
            var progress = new Progress<UninstallProgress>(UpdateProgress);
            var completion = new TaskCompletionSource<UninstallResult>(TaskCreationOptions.RunContinuationsAsynchronously);
            var worker = new Thread(() =>
            {
                try
                {
                    bool CloseNormally()
                    {
                        ((IProgress<UninstallProgress>)progress).Report(new UninstallProgress(
                            "正在关闭零售通", "等待正常退出，不会强制结束进程。", 0, 0));
                        return normalClose();
                    }
                    completion.SetResult(execute(complete, progress, CloseNormally));
                }
                catch (Exception error) { completion.SetException(error); }
            }) { IsBackground = true, Name = "RetailLink native uninstall STA" };
            worker.SetApartmentState(ApartmentState.STA);
            worker.Start();
            Result = await completion.Task;
            if (Result is null) throw new InvalidOperationException("未收到卸载结果，请保留当前应用文件并重试。");
            ExitCode = Result.Succeeded ? 0 : 1;
            ShowResult(Result);
        }
        catch (Exception error)
        {
            ErrorDetails = error.ToString();
            Result = new UninstallResult([], [], [error.Message], null);
            ExitCode = 1;
            ShowResult(Result);
        }
        finally { _busy = false; }
    }

    private void ShowProgress()
    {
        var page = Page("正在卸载");
        var body = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 4, Margin = Padding.Empty };
        body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        body.Controls.Add(Notice("原始表格和备份会保留", "正在处理应用文件，请稍候。"), 0, 0);
        _progressStage = Copy("正在关闭零售通", Ink, 11, true);
        _progressStage.Name = "native-uninstall-stage";
        _progressDetail = Copy("等待正常退出，不会强制结束进程。", Muted, 9);
        _progressBar = new ProgressBar { Dock = DockStyle.Fill, Style = ProgressBarStyle.Marquee, MarqueeAnimationSpeed = 25, Height = 10, Margin = new Padding(0, 5, 0, 0) };
        body.Controls.Add(_progressStage, 0, 1);
        body.Controls.Add(_progressDetail, 0, 2);
        body.Controls.Add(_progressBar, 0, 3);
        page.Controls.Add(body, 0, 1);
        Mount(page);
        PreferHeight(expanded: false);
        var pending = Button("正在卸载…", true, (_, _) => { });
        pending.Enabled = false;
        Footer(pending);
    }

    private void UpdateProgress(UninstallProgress progress)
    {
        if (progress is null || !_busy || _progressStage is null || _progressStage.IsDisposed || _progressBar is null || _progressDetail is null) return;
        _progressStage.Text = string.IsNullOrWhiteSpace(progress.Stage) ? "正在卸载" : progress.Stage;
        string detail = progress.Detail ?? "";
        _progressDetail.Text = detail.Length > 120 ? detail[..120] + "…" : detail;
        if (progress.Total > 0)
        {
            _progressBar.Style = ProgressBarStyle.Continuous;
            _progressBar.Maximum = progress.Total;
            _progressBar.Value = Math.Clamp(progress.Completed, 0, progress.Total);
        }
        else _progressBar.Style = ProgressBarStyle.Marquee;
    }

    private string ResultText(UninstallResult result)
    {
        var text = new StringBuilder();
        text.AppendLine($"已移除 {result.Deleted.Count} 项 · 已保留 {result.Retained.Count} 项 · 失败 {result.Failed.Count} 项");
        foreach (var group in new[] { ("需要处理", result.Failed), ("已保留", result.Retained), ("已移除", result.Deleted) })
        {
            text.AppendLine(); text.AppendLine(group.Item1 + "：");
            foreach (string line in group.Item2) text.AppendLine("• " + line);
        }
        if (!string.IsNullOrWhiteSpace(result.LogPath)) { text.AppendLine(); text.AppendLine("卸载记录：" + result.LogPath); }
        if (!string.IsNullOrWhiteSpace(ErrorDetails)) { text.AppendLine(); text.AppendLine(ErrorDetails); }
        return text.ToString();
    }

    private void ShowResult(UninstallResult result)
    {
        Result = result;
        ExitCode = result.Succeeded ? 0 : 1;
        var page = Page(result.Succeeded ? "卸载完成" : "有内容需要处理");
        var body = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 3, Margin = Padding.Empty };
        body.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        body.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        body.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        body.RowStyles.Add(new RowStyle(SizeType.Absolute, 0));
        string reason = result.Succeeded ? "原始表格、生成文件和备份仍在。" : result.Failed.FirstOrDefault() ?? "请查看卸载记录。";
        if (reason.Length > 100) reason = reason[..100] + "…";
        body.Controls.Add(Notice(result.Succeeded ? "已完成所选卸载操作" : "已保留重试所需的信息", reason), 0, 0);
        var details = new TextBox
        {
            Name = "native-uninstall-result-details", Dock = DockStyle.Fill, Multiline = true, ReadOnly = true,
            WordWrap = false, ScrollBars = ScrollBars.Both, BackColor = Canvas,
            Text = ResultText(result), AccessibleName = "卸载记录与错误详情", Visible = false, Margin = new Padding(0, 7, 0, 0),
        };
        bool expanded = false;
        var toggle = Disclosure("查看卸载记录");
        Action<bool> expandDetails = value =>
        {
            expanded = value; details.Visible = expanded;
            toggle.Text = expanded ? "收起卸载记录" : "查看卸载记录";
            body.RowStyles[0].SizeType = expanded ? SizeType.AutoSize : SizeType.Percent;
            body.RowStyles[0].Height = expanded ? 0 : 100;
            body.RowStyles[2].SizeType = expanded ? SizeType.Percent : SizeType.Absolute;
            body.RowStyles[2].Height = expanded ? 100 : 0;
            body.PerformLayout(); PreferHeight(expanded);
        };
        _expandResultDetails = expandDetails;
        toggle.LinkClicked += (_, _) => expandDetails(!expanded);
        body.Controls.Add(toggle, 0, 1);
        body.Controls.Add(details, 0, 2);
        page.Controls.Add(body, 0, 1);
        Mount(page);
        PreferHeight(expanded: false);
        Footer(Button("完成", true, (_, _) => Close()), accept: true, cancel: true);
    }

    // Pure values only. The preview project links Models + this Form, never
    // the engine, environment, registration adapter or production Program.
    internal static NativeUninstallForm CreatePreview(string state)
    {
        const string root = @"C:\Windows\Temp\RetailLink-NativeUninstall-UiPreview-Only";
        var preview = new UninstallPreview(root + @"\App", root + @"\Data",
            [root + @"\App\零售通.exe", root + @"\App\install-manifest.json"],
            [root + @"\Data\history", root + @"\Data\daily.sqlite3", root + @"\Data\preferences.json"],
            [root + @"\原始资料", root + @"\生成文件", root + @"\备份", "未知内容"],
            root + @"\恢复记录", "仅在安装路径、版本及本机数据身份匹配后清理上述清单；不扩大范围。");
        var form = new NativeUninstallForm("0.2.26", preview, null, null, previewOnly: true);
        var success = new UninstallResult(["合成预览：本版应用"], ["合成预览：原始表格与备份"], [], root + @"\恢复记录\卸载.json");
        var failed = new UninstallResult([], ["合成预览：原始表格与备份"], ["合成预览：有文件被占用，请关闭后重试。"], root + @"\恢复记录\卸载.json");
        switch (state)
        {
            case "options":
            case "scope": break;
            case "scope-details": form._scopeExpanded = true; form.ShowScope(); break;
            case "complete": form._completeRequested = true; form._scopeExpanded = true; form.ShowScope(); break;
            case "progress": form.ShowProgress(); break;
            case "success":
            case "result": form.ShowResult(success); break;
            case "result-details": form.ShowResult(success); form._expandResultDetails!(true); break;
            case "error": form.ShowResult(failed); break;
            case "error-details": form.ShowResult(failed); form._expandResultDetails!(true); break;
            default: form.Dispose(); throw new ArgumentException("未知卸载界面预览状态。", nameof(state));
        }
        return form;
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) _brandImage?.Dispose();
        base.Dispose(disposing);
        if (disposing) { foreach (var font in _fonts) font.Dispose(); _fonts.Clear(); }
    }
}
