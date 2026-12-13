using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace RetailLink.UninstallStopFixture;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length != 6 || args[0] != "--mode" || args[2] != "--state-dir" || args[4] != "--token"
            || !new[] { "normal", "hidden", "refuse" }.Contains(args[1]) || !Guid.TryParse(args[5], out _)) return 2;
        var state = Path.GetFullPath(args[3]);
        var root = Directory.GetParent(state)?.Parent?.FullName;
        if (root is null || Path.GetFileName(state) != "state"
            || !Path.GetFileName(root).StartsWith("RetailLink-UninstallStop-", StringComparison.Ordinal)
            || !string.Equals(Path.GetDirectoryName(root)?.TrimEnd('\\'), Path.GetTempPath().TrimEnd('\\'), StringComparison.OrdinalIgnoreCase)) return 3;
        for (var current = state; !string.IsNullOrEmpty(current); current = Path.GetDirectoryName(current))
            if ((File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0) return 4;
        var ownerFile = Path.Combine(root, "fixture-owner.json");
        if (!File.Exists(ownerFile) || new FileInfo(ownerFile).Length > 8192) return 5;
        using var owner = JsonDocument.Parse(File.ReadAllBytes(ownerFile));
        if (owner.RootElement.GetProperty("kind").GetString() != "uninstall-stop-fixture-v1"
            || owner.RootElement.GetProperty("token").GetString() != args[5]
            || !string.Equals(owner.RootElement.GetProperty("root").GetString(), root, StringComparison.OrdinalIgnoreCase)) return 6;
        ApplicationConfiguration.Initialize();
        using var form = new FixtureForm(args[1], state, args[5]);
        Application.Run(form);
        return 0;
    }
}

internal sealed class FixtureForm : Form
{
    private readonly string _mode, _state, _token;
    private readonly System.Windows.Forms.Timer _exitTimer = new() { Interval = 2000 };
    private bool _automaticExit;

    public FixtureForm(string mode, string state, string token)
    {
        _mode = mode; _state = state; _token = token;
        Text = "TEST ONLY - uninstall stop fixture - " + mode;
        ClientSize = new Size(420, 110); StartPosition = FormStartPosition.Manual; Location = new Point(40, 40);
        Controls.Add(new Label { Dock = DockStyle.Fill, Text = "Synthetic process only.\nNo product Data, registry or backend.\nMode: " + mode, Padding = new Padding(12) });
        _exitTimer.Tick += (_, _) => { _exitTimer.Stop(); _automaticExit = true; Event("automatic-exit"); Close(); };
    }

    protected override void OnShown(EventArgs e)
    {
        base.OnShown(e);
        if (_mode == "hidden") { Hide(); _exitTimer.Start(); }
        Event("ready");
        var value = new
        {
            kind = "uninstall-stop-fixture-v1", token = _token, mode = _mode,
            pid = Environment.ProcessId, executable = Environment.ProcessPath,
            startedUtcTicks = Process.GetCurrentProcess().StartTime.ToUniversalTime().Ticks,
            readyUtc = DateTimeOffset.UtcNow, hidden = !Visible,
            productDataAccess = false, productRegistryOperations = false,
        };
        var temporary = Path.Combine(_state, "ready." + Guid.NewGuid().ToString("N") + ".tmp");
        File.WriteAllText(temporary, JsonSerializer.Serialize(value), new UTF8Encoding(false));
        File.Move(temporary, Path.Combine(_state, "ready.json"));
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        Event("closing", new { reason = e.CloseReason.ToString(), refused = _mode == "refuse", automatic = _automaticExit });
        if (_mode == "refuse") e.Cancel = true;
        base.OnFormClosing(e);
    }

    protected override void OnFormClosed(FormClosedEventArgs e) { Event("closed"); base.OnFormClosed(e); }

    private void Event(string name, object? detail = null) => File.AppendAllText(Path.Combine(_state, "events.jsonl"),
        JsonSerializer.Serialize(new { name, utc = DateTimeOffset.UtcNow, pid = Environment.ProcessId, token = _token, detail }) + "\n", new UTF8Encoding(false));

    protected override void Dispose(bool disposing) { if (disposing) _exitTimer.Dispose(); base.Dispose(disposing); }
}
