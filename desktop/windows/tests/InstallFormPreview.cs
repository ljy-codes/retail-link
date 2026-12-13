namespace RetailLink.Setup.Tests;

// Standalone read-only UI executable, never the production setup entry point.
internal static class InstallFormPreview
{
    [STAThread]
    private static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        string state = args.Length == 0 ? "options" : args[0];
        using var form = InstallForm.CreatePreview(state);
        Application.Run(form);
    }
}
