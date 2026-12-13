using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Win32;

namespace RetailLink.Windows;

// Only an exact local main document can request the dark/light native palette.
internal sealed class NativeAppearance
{
    private readonly Form owner;
    private readonly WebView2 web;
    private readonly Func<int?> port;

    internal NativeAppearance(Form owner, WebView2 web, Func<int?> port)
    {
        this.owner = owner; this.web = web; this.port = port;
    }

    internal void ApplyInitial()
    {
        var dark = false;
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize");
            dark = key?.GetValue("AppsUseLightTheme") is int value && value == 0;
        }
        catch { }
        Apply(dark);
    }

    internal async Task AttachAsync(CoreWebView2 core)
    {
        core.WebMessageReceived += (_, args) =>
        {
            if (!PathSafety.TrustedOrigin(args.Source, port()) || !PathSafety.TrustedOrigin(web.Source?.AbsoluteUri, port())) return;
            try
            {
                if (args.WebMessageAsJson.Length > 256) return;
                using var document = JsonDocument.Parse(args.WebMessageAsJson);
                var root = document.RootElement;
                if (root.ValueKind != JsonValueKind.Object || root.EnumerateObject().Count() != 2 ||
                    !root.TryGetProperty("action", out var action) || action.GetString() != "nativeAppearance" ||
                    !root.TryGetProperty("dark", out var dark) || dark.ValueKind is not (JsonValueKind.True or JsonValueKind.False)) return;
                Apply(dark.GetBoolean());
            }
            catch { /* Untrusted/malformed messages cannot change native state. */ }
        };
        await core.AddScriptToExecuteOnDocumentCreatedAsync("""
            (() => {
              if (window.top !== window) return;
              let previous;
              const update = () => {
                const dark = document.documentElement.dataset.theme === 'dark';
                if (dark === previous) return;
                previous = dark;
                window.chrome.webview.postMessage({action:'nativeAppearance',dark});
              };
              document.addEventListener('DOMContentLoaded', update, {once:true});
              window.addEventListener('operator-appearance-change', update);
              new MutationObserver(update).observe(document.documentElement, {attributes:true,attributeFilter:['data-theme']});
            })();
            """);
    }

    private void Apply(bool dark)
    {
        if (owner.IsDisposed) return;
        var background = dark ? Color.FromArgb(15, 24, 35) : Color.FromArgb(246, 249, 249);
        var foreground = dark ? Color.FromArgb(229, 238, 242) : Color.FromArgb(31, 48, 53);
        owner.BackColor = background; owner.ForeColor = foreground;
        web.DefaultBackgroundColor = background;
        if (owner.MainMenuStrip is { } menu)
        {
            menu.BackColor = background; menu.ForeColor = foreground;
            menu.Padding = new Padding(6, 2, 0, 2);
            menu.Renderer = new ToolStripProfessionalRenderer(new Palette(background, dark));
            PaintItems(menu.Items, background, foreground);
        }
        if (!owner.IsHandleCreated) return;
        var enabled = dark ? 1 : 0;
        SetWindowAttribute(owner.Handle, 20, ref enabled, sizeof(int));
        var caption = ColorRef(background); var text = ColorRef(foreground);
        SetWindowAttribute(owner.Handle, 35, ref caption, sizeof(int));
        SetWindowAttribute(owner.Handle, 36, ref text, sizeof(int));
        owner.Invalidate(true);
    }

    private static void PaintItems(ToolStripItemCollection items, Color back, Color fore)
    {
        foreach (ToolStripItem item in items)
        {
            item.BackColor = back; item.ForeColor = fore;
            if (item is ToolStripDropDownItem dropdown)
            {
                dropdown.DropDown.BackColor = back; dropdown.DropDown.ForeColor = fore;
                PaintItems(dropdown.DropDownItems, back, fore);
            }
        }
    }

    private sealed class Palette(Color back, bool dark) : ProfessionalColorTable
    {
        private Color Hover => dark ? Color.FromArgb(41, 62, 71) : Color.FromArgb(223, 236, 233);
        public override Color MenuStripGradientBegin => back;
        public override Color MenuStripGradientEnd => back;
        public override Color ToolStripDropDownBackground => back;
        public override Color ImageMarginGradientBegin => back;
        public override Color ImageMarginGradientMiddle => back;
        public override Color ImageMarginGradientEnd => back;
        public override Color MenuItemSelected => Hover;
        public override Color MenuItemSelectedGradientBegin => Hover;
        public override Color MenuItemSelectedGradientEnd => Hover;
        public override Color MenuItemPressedGradientBegin => Hover;
        public override Color MenuItemPressedGradientEnd => Hover;
        public override Color MenuItemBorder => Hover;
    }

    private static int ColorRef(Color color) => color.R | (color.G << 8) | (color.B << 16);
    [DllImport("dwmapi.dll", EntryPoint = "DwmSetWindowAttribute")]
    private static extern int SetWindowAttribute(IntPtr window, int attribute, ref int value, int size);
}
