using System.Globalization;

namespace RetailLink.Windows;

internal static class PathSafety
{
    internal static string Normalize(string value)
    {
        if (string.IsNullOrWhiteSpace(value) || !Path.IsPathFullyQualified(value)
            || value.StartsWith(@"\\") || value.IndexOf(':', 2) >= 0
            || value.Any(character => char.IsControl(character) || "<>\"|?*".Contains(character))
            || value.Split('\\', '/').Any(part => part.EndsWith(' ') || part.EndsWith('.')))
            throw new InvalidOperationException("请选择完整、普通的本地路径。");
        foreach (var part in value[3..].Split('\\', '/'))
        {
            var stem = part.Split('.')[0].TrimEnd(' ').ToUpperInvariant();
            if (stem is "CON" or "PRN" or "AUX" or "NUL" or "CLOCK$"
                || (stem.Length == 4 && (stem.StartsWith("COM") || stem.StartsWith("LPT"))
                    && "123456789¹²³".Contains(stem[3])))
                throw new InvalidOperationException("路径包含 Windows 保留的设备名称。");
        }
        return Path.TrimEndingDirectorySeparator(Path.GetFullPath(value));
    }

    internal static string RejectLinks(string value)
    {
        var full = Normalize(value);
        for (string? current = full; !string.IsNullOrEmpty(current); current = Path.GetDirectoryName(current))
        {
            try
            {
                if ((File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidOperationException($"路径包含链接或重解析点：{current}");
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }
        return full;
    }

    internal static void RejectLinkedTree(string directory)
    {
        RejectLinks(directory);
        if (!Directory.Exists(directory)) return;
        foreach (var entry in Directory.EnumerateFileSystemEntries(directory))
        {
            var attributes = File.GetAttributes(entry);
            if ((attributes & FileAttributes.ReparsePoint) != 0)
                throw new InvalidOperationException($"目录包含链接或重解析点：{entry}");
            if ((attributes & FileAttributes.Directory) != 0) RejectLinkedTree(entry);
        }
    }

    internal static bool IsWithin(string path, string root) =>
        string.Equals(path, Path.TrimEndingDirectorySeparator(root), StringComparison.OrdinalIgnoreCase)
        || path.StartsWith(Path.TrimEndingDirectorySeparator(root) + Path.DirectorySeparatorChar,
            StringComparison.OrdinalIgnoreCase);

    internal static string ValidateSaveTarget(string path)
    {
        var full = RejectLinks(path);
        var locations = RuntimeLocations.Create();
        if (IsWithin(full, Normalize(AppContext.BaseDirectory)) || IsWithin(full, Normalize(locations.Data)))
            throw new InvalidOperationException("不能保存到应用程序目录或受保护的本地数据目录。");
        if (File.Exists(full) || Directory.Exists(full))
            throw new InvalidOperationException("目标文件已存在。原文件保持不变，请选择新文件名。");
        var parent = Path.GetDirectoryName(full);
        if (parent is null || !Directory.Exists(parent))
            throw new InvalidOperationException("保存目录不存在。");
        return full;
    }

    internal static bool TrustedOrigin(string? value, int? port)
    {
        if (port is null || value is null) return false;
        // Match the raw authority as well as Uri: Uri normalizes aliases such as 127.1.
        var authority = "http://127.0.0.1:" + port.Value.ToString(CultureInfo.InvariantCulture);
        return (value == authority || value.StartsWith(authority + "/", StringComparison.Ordinal))
            && Uri.TryCreate(value, UriKind.Absolute, out var uri)
            && uri.Scheme == "http" && uri.Host == "127.0.0.1" && uri.Port == port
            && string.IsNullOrEmpty(uri.UserInfo);
    }
}
