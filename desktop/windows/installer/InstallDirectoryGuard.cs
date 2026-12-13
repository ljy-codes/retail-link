namespace RetailLink.Setup;

internal static class InstallDirectoryGuard
{
    internal static void ValidatePathChain(string path)
    {
        for (var current = Path.GetFullPath(path); !string.IsNullOrEmpty(current); current = Path.GetDirectoryName(current))
        {
            try
            {
                if ((File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidOperationException($"路径包含链接或重解析目录，请选择普通文件夹：{current}");
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }
    }

    internal static void ValidateProtectedTarget(string path)
    {
        static bool Inside(string child, string parent) => !string.IsNullOrEmpty(parent) &&
            (string.Equals(Path.TrimEndingDirectorySeparator(child), Path.TrimEndingDirectorySeparator(parent), StringComparison.OrdinalIgnoreCase)
             || child.StartsWith(Path.TrimEndingDirectorySeparator(parent) + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase));
        foreach (var folder in new[] { Environment.SpecialFolder.UserProfile, Environment.SpecialFolder.MyDocuments,
                     Environment.SpecialFolder.DesktopDirectory, Environment.SpecialFolder.ApplicationData,
                     Environment.SpecialFolder.LocalApplicationData, Environment.SpecialFolder.ProgramFiles,
                     Environment.SpecialFolder.ProgramFilesX86, Environment.SpecialFolder.CommonApplicationData })
        {
            var special = Environment.GetFolderPath(folder);
            if (Inside(special, path)) throw new InvalidOperationException("安装位置不能是用户目录、系统公共目录或其上级，请选择专用子文件夹。");
        }
        var data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "零售通");
        var documents = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "零售通");
        var windows = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
        if (Inside(path, data) || Inside(data, path) || Inside(path, documents) || Inside(documents, path) || Inside(path, windows))
            throw new InvalidOperationException("安装位置不能与应用数据、业务文件或 Windows 系统目录重叠。");
        foreach (var segment in path[Path.GetPathRoot(path)!.Length..].Split(Path.DirectorySeparatorChar))
        {
            var stem = segment.Split('.')[0];
            if (segment.EndsWith(' ') || segment.EndsWith('.') || segment.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0
                || System.Text.RegularExpressions.Regex.IsMatch(stem, @"^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])$", System.Text.RegularExpressions.RegexOptions.IgnoreCase))
                throw new InvalidOperationException("目录名称包含 Windows 不支持的字符或保留名称。");
        }
    }

    internal static void ValidateExistingDirectory(string directory)
    {
        if (Directory.Exists(directory) && Directory.EnumerateFileSystemEntries(directory).Any())
            throw new InvalidOperationException($"此文件夹已有文件：{directory}\n请选择其下新的“零售通”文件夹，或另选一个空文件夹。已有文件会保留。");
    }

    internal static void VerifySiblingDirectoryRename(string parent)
    {
        ValidatePathChain(parent);
        var probe = Path.Combine(parent, $".零售通-目录检查-{Guid.NewGuid():N}");
        var renamed = probe + "-renamed";
        try { Directory.CreateDirectory(probe); Directory.Move(probe, renamed); }
        catch (Exception error) { throw new InvalidOperationException($"无法写入所选位置：{parent}。请选择当前用户可写的文件夹。", error); }
        finally
        {
            if (Directory.Exists(probe)) Directory.Delete(probe);
            if (Directory.Exists(renamed)) Directory.Delete(renamed);
        }
    }
}
