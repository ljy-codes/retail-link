// TEST ONLY: explicit input in ShortPathBoundaryChecks.csproj, never linked into the application.
namespace RetailLink.Windows;
internal sealed record RuntimeLocations(string Data)
{
    public static RuntimeLocations Create()
    {
        var testRoot = Environment.GetEnvironmentVariable("RETAIL_LINK_TEST_ROOT");
        if (string.IsNullOrWhiteSpace(testRoot)) throw new InvalidOperationException("TEST_ROOT required; no real-user fallback");
        return new RuntimeLocations(Path.Combine(Path.GetFullPath(testRoot), "AppData", "Local", "零售通"));
    }
}
