namespace RetailLink.Windows;

/// <summary>A native download view that shows only the user's final filename and real transfer counts.</summary>
internal sealed class DownloadProgressForm : Form
{
    private readonly Label _status = new() { AutoSize = true, Name = "DownloadStatus" };
    private readonly Label _amount = new() { AutoSize = true, Name = "DownloadAmount" };
    private readonly Label _detail = new() { AutoSize = true, Name = "DownloadDetail", MaximumSize = new Size(440, 0) };
    private readonly ProgressBar _progress = new() { Name = "DownloadProgress", Dock = DockStyle.Fill, Height = 12 };
    private readonly Button _action = new() { Name = "DownloadAction", Text = "取消下载", AutoSize = true, Padding = new Padding(14, 5, 14, 5) };
    private bool _terminal;
    private bool _ownerClosing;
    private bool _cancelRequested;
    internal event Action? CancelRequested;

    internal DownloadProgressForm(string destination)
    {
        SuspendLayout();
        AutoScaleDimensions = new SizeF(96F, 96F);
        AutoScaleMode = AutoScaleMode.Dpi;
        Text = "下载 · 零售通";
        AccessibleName = "下载进度";
        StartPosition = FormStartPosition.CenterParent;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;
        ShowInTaskbar = false;
        Font = new Font("Microsoft YaHei UI", 9F);
        BackColor = Color.FromArgb(244, 246, 248);
        ClientSize = new Size(520, 330);
        var layout = new TableLayoutPanel
        {
            Dock = DockStyle.Fill, ColumnCount = 1, RowCount = 7,
            Padding = new Padding(22), AutoScroll = true,
        };
        layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        for (var row = 0; row < 7; row++) layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        _status.Text = "正在下载";
        _status.Font = new Font(Font.FontFamily, 14, FontStyle.Bold);
        var filename = new Label
        {
            Text = Path.GetFileName(destination), AutoSize = true, UseMnemonic = false, MaximumSize = new Size(440, 0),
            Margin = new Padding(0, 6, 0, 8), AccessibleName = Path.GetFileName(destination),
        };
        var location = new TextBox
        {
            Text = destination, Multiline = true, ReadOnly = true, Height = 50,
            Dock = DockStyle.Fill, BorderStyle = BorderStyle.None, BackColor = BackColor,
            TabStop = false, AccessibleName = "保存位置",
        };
        _progress.Margin = new Padding(0, 10, 0, 8);
        _amount.Margin = new Padding(0, 0, 0, 8);
        _detail.Margin = new Padding(0, 0, 0, 10);
        _action.Anchor = AnchorStyles.Right;
        _action.Click += (_, _) => { if (_terminal) Close(); else RequestCancel(); };
        layout.Controls.Add(_status, 0, 0);
        layout.Controls.Add(filename, 0, 1);
        layout.Controls.Add(location, 0, 2);
        layout.Controls.Add(_progress, 0, 3);
        layout.Controls.Add(_amount, 0, 4);
        layout.Controls.Add(_detail, 0, 5);
        layout.Controls.Add(_action, 0, 6);
        Controls.Add(layout);
        ResumeLayout(performLayout: true);
        AcceptButton = _action;
        FormClosing += (_, args) =>
        {
            if (!_terminal && !_ownerClosing) { args.Cancel = true; RequestCancel(); }
        };
    }

    internal void Report(long received, ulong? total)
    {
        if (IsDisposed || _terminal) return;
        var expected = total.GetValueOrDefault();
        var known = expected > 0;
        _progress.Style = known ? ProgressBarStyle.Continuous : ProgressBarStyle.Marquee;
        var percent = known ? (int)Math.Clamp(100d * Math.Max(0, received) / expected, 0, 100) : 0;
        if (known) _progress.Value = percent;
        _amount.Text = known
            ? $"已接收 {Bytes(received)} / {Bytes(expected)} · {percent}%"
            : $"已接收 {Bytes(received)} · 文件总大小尚未提供";
    }

    internal void Finish(string status, string detail, bool completed = false)
    {
        if (IsDisposed) return;
        _terminal = true;
        _status.Text = status;
        _detail.Text = detail;
        _progress.Style = ProgressBarStyle.Continuous;
        if (completed) _progress.Value = 100;
        _action.Text = "关闭";
        _action.Enabled = true;
    }

    internal void CloseWithOwner()
    {
        _ownerClosing = true;
        Close();
    }

    private void RequestCancel()
    {
        if (_cancelRequested) return;
        _cancelRequested = true;
        _action.Enabled = false;
        _status.Text = "正在取消下载";
        CancelRequested?.Invoke();
    }

    private static string Bytes(double value) => value >= 1024 * 1024
        ? $"{value / 1024d / 1024:0.00} MB"
        : value >= 1024 ? $"{value / 1024d:0.0} KB" : $"{Math.Max(0, value)} 字节";
}
