using System.Text.Json;

namespace RetailLink.Windows;

/// <summary>
/// 启动前的 Data 身份守卫：只接管不存在、为空或已关联到当前安装目录的 Data 目录。
/// 任何未知的非空 Data 都只报告冲突位置，不扫描、不迁移、不修改。
/// </summary>
internal static class DataIdentity
{
    private const string FileName = "desktop-install.json";
    private const string IdentityName = "零售通";
    private const string IdentityPlatform = "windows";

    internal static string? ValidatedDirectory { get; private set; }

    internal static void EnsureOwned(string dataDirectory, string version)
    {
        ValidatedDirectory = null;
        var data = PathSafety.RejectLinks(dataDirectory);
        PathSafety.RejectLinks(AppContext.BaseDirectory);

        if (!Directory.Exists(data))
        {
            CreateIdentity(data, version);
            ValidatedDirectory = data;
            return;
        }

        bool empty;
        try
        {
            empty = !Directory.EnumerateFileSystemEntries(data).Any();
        }
        catch (Exception error)
        {
            throw Conflict(data, $"无法检查目录内容：{error.Message}");
        }

        if (empty)
        {
            CreateIdentity(data, version);
            ValidatedDirectory = data;
            return;
        }

        var identityPath = PathSafety.RejectLinks(Path.Combine(data, FileName));
        if (!File.Exists(identityPath))
        {
            throw Conflict(data, $"目录中没有安装关联文件 {FileName}。");
        }

        JsonDocument document;
        try
        {
            if (new FileInfo(identityPath).Length > 16384)
                throw new InvalidOperationException("安装关联文件过大。");
            document = JsonDocument.Parse(File.ReadAllText(identityPath, System.Text.Encoding.UTF8));
        }
        catch (Exception error)
        {
            throw Conflict(data, $"安装关联文件无效：{error.Message}");
        }

        using (document)
        {
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object
                || root.EnumerateObject().Select(item => item.Name).Distinct(StringComparer.Ordinal).Count() != root.EnumerateObject().Count()
                || !root.TryGetProperty("name", out var name)
                || name.ValueKind != JsonValueKind.String
                || name.GetString() != IdentityName
                || !root.TryGetProperty("platform", out var platform)
                || platform.ValueKind != JsonValueKind.String
                || !string.Equals(platform.GetString(), IdentityPlatform, StringComparison.OrdinalIgnoreCase))
            {
                throw Conflict(data, "安装关联文件不属于零售通 Windows 版。");
            }

            if (!root.TryGetProperty("version", out var savedVersion)
                || savedVersion.ValueKind != JsonValueKind.String || savedVersion.GetString() != version)
                throw Conflict(data, "安装关联文件版本与当前应用不一致。");

            if (!root.TryGetProperty("installLocation", out var location)
                || location.ValueKind != JsonValueKind.String
                || string.IsNullOrWhiteSpace(location.GetString()))
            {
                throw Conflict(data, "安装关联文件缺少安装位置记录。");
            }

            if (!root.TryGetProperty("dataLocation", out var dataLocation)
                || dataLocation.ValueKind != JsonValueKind.String
                || !string.Equals(Normalize(dataLocation.GetString()!), data, StringComparison.OrdinalIgnoreCase))
                throw Conflict(data, "安装关联文件中的数据路径与当前目录不一致。");

            var recorded = Normalize(location.GetString()!);
            var current = Normalize(AppContext.BaseDirectory);
            if (!string.Equals(recorded, current, StringComparison.OrdinalIgnoreCase))
            {
                throw Conflict(data, $"该目录关联的安装位置是：{recorded}\n当前运行位置是：{current}");
            }
        }

        // Inspect metadata only after ownership is established, before any component can write.
        PathSafety.RejectLinkedTree(data);
        ValidatedDirectory = data;
    }

    private static void CreateIdentity(string data, string version)
    {
        Directory.CreateDirectory(data);
        WriteIdentity(Path.Combine(data, FileName), data, version);
    }

    private static void WriteIdentity(string path, string data, string version)
    {
        var value = new
        {
            name = IdentityName,
            platform = IdentityPlatform,
            version,
            installLocation = Normalize(AppContext.BaseDirectory),
            dataLocation = data,
            updatedAt = DateTimeOffset.Now.ToString("O"),
        };
        var json = JsonSerializer.Serialize(value, new JsonSerializerOptions { WriteIndented = true });
        var temporary = path + $".{Guid.NewGuid():N}.tmp";
        try
        {
            using (var stream = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            using (var writer = new StreamWriter(stream, new System.Text.UTF8Encoding(false)))
                writer.Write(json);
            PathSafety.RejectLinks(path);
            File.Move(temporary, path, overwrite: false);
        }
        finally
        {
            if (File.Exists(temporary)) File.Delete(temporary);
        }
    }

    private static string Normalize(string path) =>
        PathSafety.Normalize(path);

    private static InvalidOperationException Conflict(string data, string reason) =>
        new($"本地数据目录已存在，但不属于当前安装，零售通不会启动。\n\n" +
            $"冲突位置：{data}\n{reason}\n\n" +
            "为避免误改或误删其他程序的数据，零售通不会扫描、迁移或修改该目录。\n" +
            "请重新运行安装包：若这些资料属于当前版本，可在安装时确认保留资料并关联到新位置。\n未知或其他版本的资料请先备份并确认归属，不要直接删除。");
}
