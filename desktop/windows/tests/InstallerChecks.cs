using System.Reflection;
using System.Text.Json;

namespace RetailLink.Setup;

internal static class InstallerChecks
{
    private static int count;
    private static void Check(bool condition, string name) { if (!condition) throw new Exception(name); Console.WriteLine($"PASS {++count}: {name}"); }
    private static void Reject(Action action, string name) { try { action(); } catch (Exception) { Check(true, name); return; } throw new Exception("Unexpected acceptance: " + name); }
    private sealed class FaultProgress(string target, bool unknown = false) : IProgress<string>
    {
        public void Report(string message)
        {
            if (!message.Contains("创建快捷方式")) return;
            if (unknown) File.WriteAllText(Path.Combine(target, "用户资料.txt"), "keep");
            throw new IOException("模拟安装发布后失败");
        }
    }
    [STAThread]
    public static int Main(string[] args)
    {
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
        ApplicationConfiguration.Initialize();
        var root = Path.Combine(Path.GetTempPath(), "RetailLink-Strict-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        try
        {
            Options TestOptions(string target) => new() { InstallDirectory = target, NoRegistry = true, CreateDesktopShortcut = false, CreateStartMenuShortcut = false, LaunchAfterInstall = false };
            var target = Path.Combine(root, "中文 空格", "零售通");
            Check(InstallForm.TargetForSelectedParent(@"D:\Program File") == @"D:\Program File\零售通", "Selected nonempty parent appends product folder");
            Check(InstallForm.TargetForSelectedParent(@"D:\Program File\零售通") == @"D:\Program File\零售通", "Selected product folder is not doubled");
            Check(Program.ValidateInstallDirectory(target, 0, false) == target, "Chinese/spaces target accepted");
            Check(!Directory.Exists(Path.GetDirectoryName(target)), "Preflight creates no directories");
            foreach (var path in new[] { "C:\\", "relative\\app", @"\\localhost\C$\app", @"\\?\C:\app", @"C:\Temp\app:stream", @"C:\Temp\CON", Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "零售通", "app") })
                Reject(() => Program.ValidateInstallDirectory(path, 0, false), "Reject protected/invalid target: " + path);
            var nonempty = Path.Combine(root, "Program File"); Directory.CreateDirectory(nonempty); File.WriteAllText(Path.Combine(nonempty, "keep.txt"), "keep");
            Reject(() => Program.ValidateInstallDirectory(nonempty, 0, false), "Nonempty parent rejected without touching contents");
            Check(File.ReadAllText(Path.Combine(nonempty, "keep.txt")) == "keep", "Nonempty contents preserved");
            var external = Path.Combine(root, "external"); Directory.CreateDirectory(external);
            var junction = Path.Combine(root, "junction");
            using (var command = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("cmd.exe") { Arguments = $"/c mklink /J \"{junction}\" \"{external}\"", UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true })) { command!.WaitForExit(); Check(command.ExitCode == 0, "Junction fixture created"); }
            Reject(() => Program.ValidateInstallDirectory(Path.Combine(junction, "nested", "app"), 0), "Ancestor junction rejected before writing");
            Check(!Directory.Exists(Path.Combine(external, "nested")), "Junction target unchanged"); Directory.Delete(junction);
            Program.Install(TestOptions(target));
            var manifestPath = Path.Combine(target, "install-manifest.json");
            using (var manifest = JsonDocument.Parse(File.ReadAllText(manifestPath)))
                Check(manifest.RootElement.GetProperty("installLocation").GetString() == target && manifest.RootElement.GetProperty("files").GetArrayLength() >= 8, "No-registry install still writes complete manifest with final path");
            Directory.Delete(target, true);
            Reject(() => Program.Install(TestOptions(target), new FaultProgress(target)), "Post-publication failure reported");
            Check(!Directory.Exists(target), "Post-publication failure rolls back owned files");
            Reject(() => Program.Install(TestOptions(target), new FaultProgress(target, true)), "Rollback reports retained unknown file");
            Check(File.ReadAllText(Path.Combine(target, "用户资料.txt")) == "keep" && Directory.EnumerateFiles(target).Count() == 2 && File.Exists(Path.Combine(target, "install-manifest.json")), "Rollback preserves unknown file and removes owned files");
            Directory.Delete(target, true);
            Console.WriteLine("UI constructing");
            using var form = new InstallForm(TestOptions(target));
            Console.WriteLine("UI constructed"); form.Show(); Console.WriteLine("UI shown"); Application.DoEvents(); Console.WriteLine("UI pumped");
            TextBox CurrentPath() => (TextBox)typeof(InstallForm).GetField("_path", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(form)!;
            Check(!CurrentPath().Visible, "Custom installation options start collapsed");
            Descendants(form).OfType<Button>().Single(button => button.AccessibleName == "自定义选项").PerformClick();
            Application.DoEvents();
            var pathField = CurrentPath();
            Check(pathField.Visible, "Custom options disclosure reveals installation path");
            var evidence = args.Length > 0 ? args[0] : root;
            Directory.CreateDirectory(evidence);
            var layoutClock = System.Diagnostics.Stopwatch.StartNew();
            var layoutSamples = new List<object>();
            do
            {
                Application.DoEvents();
                layoutSamples.Add(new { elapsedMs = layoutClock.ElapsedMilliseconds, width = pathField.Width, height = pathField.Height, visible = pathField.Visible });
                if (pathField.Width >= 300) break;
                Thread.Sleep(20);
            } while (layoutClock.ElapsedMilliseconds < 1000);
            var ancestors = new List<object>();
            for (Control? current = pathField; current is not null; current = current.Parent)
                ancestors.Add(new { type = current.GetType().Name, name = current.Name, bounds = current.Bounds.ToString(), client = current.ClientSize.ToString(), visible = current.Visible, autoSize = current.AutoSize });
            var layoutEvidence = new { deviceDpi = form.DeviceDpi, formBounds = form.Bounds.ToString(), pathWidth = pathField.Width, samples = layoutSamples, ancestors };
            File.WriteAllText(Path.Combine(evidence, "installer-ui-path-layout.json"), JsonSerializer.Serialize(layoutEvidence, new JsonSerializerOptions { WriteIndented = true }));
            Console.WriteLine("PATH_LAYOUT " + JsonSerializer.Serialize(layoutEvidence));
            using (var image = new Bitmap(form.Width, form.Height))
            {
                form.DrawToBitmap(image, new Rectangle(Point.Empty, image.Size));
                image.Save(Path.Combine(evidence, "installer-custom-options.png"), System.Drawing.Imaging.ImageFormat.Png);
            }
            Check(pathField.Width >= 300, "Path input retains usable width");
            pathField.Text = nonempty;
            var validate = typeof(InstallForm).GetMethod("ValidateChoice", BindingFlags.Instance | BindingFlags.NonPublic)!;
            Check(!(bool)validate.Invoke(form, null)!, "Invalid target stays on options page");
            var message = (Label)typeof(InstallForm).GetField("_validation", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(form)!;
            Check(message.Visible && message.Text.Contains("已有文件"), "Field-level error visible");
            foreach (var control in Descendants(form).OfType<Label>().Where(c => c.Visible && c.AutoSize))
                Check(control.Height >= control.GetPreferredSize(new Size(control.Width, 0)).Height, "Label fits: " + control.Text.Split('\n')[0]);
            typeof(InstallForm).GetMethod("ShowOptions", BindingFlags.Instance | BindingFlags.NonPublic)!.Invoke(form, null);
            pathField = CurrentPath(); // Each rendered page owns fresh controls.
            Check(pathField.Text == nonempty, "Returning to options preserves chosen target");
            pathField.Text = target;
            var installTask = (Task)typeof(InstallForm).GetMethod("BeginInstall", BindingFlags.Instance | BindingFlags.NonPublic)!.Invoke(form, null)!;
            while (!installTask.IsCompleted) { Application.DoEvents(); Thread.Sleep(20); }
            installTask.GetAwaiter().GetResult(); Application.DoEvents();
            Check(Descendants(form).OfType<Label>().Any(label => label.Text == "安装完成"), "Success page reached with synthetic payload");

            form.Close();
            Console.WriteLine($"RESULT {count} passed"); return 0;
        }
        catch (Exception error) { Console.Error.WriteLine(error); return 1; }
        finally { if (Directory.Exists(root)) Directory.Delete(root, true); }
    }
    private static IEnumerable<Control> Descendants(Control root) { foreach (Control child in root.Controls) { yield return child; foreach (var nested in Descendants(child)) yield return nested; } }
}
