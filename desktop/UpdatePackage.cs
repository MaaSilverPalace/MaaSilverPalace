using System.IO;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

namespace MSA;

public sealed record UpdatePackageReport(
    bool Passed,
    string Kind,
    long Bytes,
    string Sha256,
    string Summary,
    bool ExactHashMatch = false);

public static partial class UpdatePackageInspector
{
    private const long MaxArchiveBytes = 2L * 1024 * 1024 * 1024;
    private const long MaxExpandedBytes = 4L * 1024 * 1024 * 1024;
    private const int MaxEntries = 25_000;
    private const int MaxManifestBytes = 1024 * 1024;

    private sealed record IncrementalChanges(
        [property: JsonPropertyName("added")] string[]? Added,
        [property: JsonPropertyName("modified")] string[]? Modified,
        [property: JsonPropertyName("deleted")] string[]? Deleted,
        [property: JsonPropertyName("added_dir")] string[]? AddedDir,
        [property: JsonPropertyName("deleted_dir")] string[]? DeletedDir);

    [GeneratedRegex("^[0-9a-f]{64}$", RegexOptions.CultureInvariant)]
    private static partial Regex HexSha256();

    public static string? NormalizeSha256(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return null;
        var text = raw.Trim();
        if (text.StartsWith("sha256:", StringComparison.OrdinalIgnoreCase))
            text = text[7..].Trim();
        text = text.ToLowerInvariant();
        return HexSha256().IsMatch(text) ? text : null;
    }

    public static string FormatBytes(long bytes) => bytes switch
    {
        < 1024 => $"{Math.Max(bytes, 0)} B",
        < 1024 * 1024 => $"{bytes / 1024d:0.0} KB",
        < 1024L * 1024 * 1024 => $"{bytes / (1024d * 1024d):0.0} MB",
        _ => $"{bytes / (1024d * 1024d * 1024d):0.00} GB"
    };

    public static string? NormalizeSafeRelativePath(string? raw, bool allowDirectory = false)
    {
        if (string.IsNullOrWhiteSpace(raw)) return null;
        if (raw.Any(c => char.IsControl(c) || c == ':')) return null;
        var normalized = raw.Replace('\\', '/');
        if (normalized.StartsWith('/') || normalized.StartsWith("//", StringComparison.Ordinal)) return null;
        bool isDir = normalized.EndsWith('/');
        if (isDir && !allowDirectory) return null;
        var trimmed = normalized.TrimEnd('/');
        if (trimmed.Length == 0) return null;
        var parts = trimmed.Split('/');
        foreach (var part in parts)
        {
            if (part.Length == 0 || part is "." or "..") return null;
        }
        return string.Join('/', parts);
    }

    private static bool TouchesUserData(string relativePath) =>
        relativePath.Equals("user", StringComparison.OrdinalIgnoreCase) ||
        relativePath.StartsWith("user/", StringComparison.OrdinalIgnoreCase);

    public static async Task<UpdatePackageReport> VerifyAsync(
        string filePath,
        string? expectedTag = null,
        long? expectedBytes = null,
        string? expectedSha256 = null,
        CancellationToken cancellation = default)
    {
        if (string.IsNullOrWhiteSpace(filePath) || !File.Exists(filePath))
            return new(false, "missing", 0, "", "未找到所选的更新包文件。");

        FileInfo info;
        try { info = new FileInfo(filePath); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return new(false, "unreadable", 0, "", "无法读取更新包文件，请检查文件权限或占用状态。");
        }

        if (info.Length <= 0)
            return new(false, "empty", 0, "", "更新包为空文件，请重新下载。");
        if (info.Length > MaxArchiveBytes)
            return new(false, "oversize", info.Length, "", "更新包体积超出安全上限（2 GB），已停止校验。");

        string sha256;
        long bytes = 0;
        try
        {
            await using var stream = new FileStream(
                filePath, FileMode.Open, FileAccess.Read, FileShare.Read, 65536, FileOptions.Asynchronous | FileOptions.SequentialScan);
            using var hasher = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
            var buffer = new byte[65536];
            int read;
            while ((read = await stream.ReadAsync(buffer, cancellation)) > 0)
            {
                hasher.AppendData(buffer, 0, read);
                bytes += read;
            }
            sha256 = Convert.ToHexStringLower(hasher.GetHashAndReset());
            stream.Position = 0;
            return InspectArchive(stream, bytes, sha256, expectedTag, expectedBytes, NormalizeSha256(expectedSha256), cancellation);
        }
        catch (OperationCanceledException) { throw; }
        catch (InvalidDataException)
        {
            return new(false, "corrupt", bytes, "", "压缩包已损坏或尚未下载完成，请重新下载。");
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return new(false, "unreadable", bytes, "", "读取压缩包时失败，请确认下载已完成。");
        }
    }

    private static UpdatePackageReport InspectArchive(
        Stream stream,
        long bytes,
        string sha256,
        string? expectedTag,
        long? expectedBytes,
        string? expectedSha256,
        CancellationToken cancellation)
    {
        using var archive = new ZipArchive(stream, ZipArchiveMode.Read, leaveOpen: true);
        if (archive.Entries.Count == 0)
            return new(false, "empty", bytes, sha256, "压缩包内没有任何文件。");
        if (archive.Entries.Count > MaxEntries)
            return new(false, "oversize", bytes, sha256, "压缩包内文件数量异常，已拒绝校验。");

        long totalExpanded = 0;
        var files = new Dictionary<string, ZipArchiveEntry>(StringComparer.OrdinalIgnoreCase);
        foreach (var entry in archive.Entries)
        {
            cancellation.ThrowIfCancellationRequested();
            var safe = NormalizeSafeRelativePath(entry.FullName, allowDirectory: true);
            if (safe == null)
                return new(false, "unsafe", bytes, sha256, "压缩包包含越界或非法路径，请勿解压使用。");

            if (entry.FullName.EndsWith('/') || entry.FullName.EndsWith('\\'))
                continue;

            if (entry.Length < 0 || totalExpanded > MaxExpandedBytes - entry.Length)
                return new(false, "oversize", bytes, sha256, "压缩包解压体积超出安全上限，已拒绝校验。");
            totalExpanded += entry.Length;

            if (!files.TryAdd(safe, entry))
                return new(false, "duplicate", bytes, sha256, "压缩包内存在冲突的重复文件路径。");
        }

        if (files.Count == 0)
            return new(false, "empty", bytes, sha256, "压缩包内没有有效文件。");

        // 1. Check MirrorChyan-compatible incremental package (changes.json at archive root).
        if (files.TryGetValue("changes.json", out var manifestEntry))
            return InspectIncremental(manifestEntry, files, bytes, sha256, expectedTag, expectedBytes, expectedSha256);

        // 2. Check full release package (either root-relative or under single top-level folder MaaSilverPalace/).
        string prefix = "";
        if (!files.ContainsKey("MaaSilverPalace.exe") && files.ContainsKey("MaaSilverPalace/MaaSilverPalace.exe"))
            prefix = "MaaSilverPalace/";

        foreach (var path in files.Keys)
        {
            var rel = prefix.Length > 0 && path.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)
                ? path[prefix.Length..] : path;
            if (TouchesUserData(rel))
                return new(false, "user-data", bytes, sha256, "压缩包内包含 user 个人数据目录，已拒绝以防覆盖本机配置。");
        }

        bool hasDesktop = files.ContainsKey(prefix + "MaaSilverPalace.exe");
        bool hasEngine = files.ContainsKey(prefix + "engine/MaaSilverPalace.Engine.exe");
        if (!hasDesktop || !hasEngine)
        {
            bool looksLikeSource = files.Keys.Any(k =>
                k.EndsWith("/MaaSilverPalace.csproj", StringComparison.OrdinalIgnoreCase) ||
                k.Equals("desktop/MaaSilverPalace.csproj", StringComparison.OrdinalIgnoreCase));
            var reason = looksLikeSource
                ? "这是源码压缩包（Source code），请下载带 win-x64.zip 后缀的发布包。"
                : "压缩包缺少 MaaSilverPalace.exe 或 engine 执行器，不是完整的发布包。";
            return new(false, "invalid-layout", bytes, sha256, reason);
        }

        return FinalizeHashComparison("full", "Windows x64 完整包", bytes, sha256, expectedTag, expectedBytes, expectedSha256);
    }

    private static UpdatePackageReport InspectIncremental(
        ZipArchiveEntry manifestEntry,
        Dictionary<string, ZipArchiveEntry> files,
        long bytes,
        string sha256,
        string? expectedTag,
        long? expectedBytes,
        string? expectedSha256)
    {
        if (manifestEntry.Length <= 0 || manifestEntry.Length > MaxManifestBytes)
            return new(false, "invalid-incremental", bytes, sha256, "增量包 changes.json 大小异常。");

        IncrementalChanges? changes;
        try
        {
            using var reader = manifestEntry.Open();
            changes = JsonSerializer.Deserialize<IncrementalChanges>(reader);
        }
        catch (JsonException)
        {
            return new(false, "invalid-incremental", bytes, sha256, "增量包 changes.json 格式无效。");
        }

        if (changes == null)
            return new(false, "invalid-incremental", bytes, sha256, "增量包缺少有效的变更清单。");

        foreach (var path in files.Keys)
        {
            if (TouchesUserData(path))
                return new(false, "user-data", bytes, sha256, "增量包包含 user 数据目录文件，已拒绝以防覆盖本机配置。");
        }

        int changeCount = 0;
        foreach (var group in new[] { changes.Added, changes.Modified, changes.Deleted, changes.AddedDir, changes.DeletedDir })
        {
            if (group == null) continue;
            foreach (var item in group)
            {
                var safe = NormalizeSafeRelativePath(item, allowDirectory: false);
                if (safe == null || TouchesUserData(safe))
                    return new(false, "unsafe", bytes, sha256, "增量包清单包含越界或受保护的 user 路径。");
                changeCount++;
            }
        }

        if (changeCount == 0)
            return new(false, "invalid-incremental", bytes, sha256, "增量包变更清单为空。");

        foreach (var required in (changes.Added ?? []).Concat(changes.Modified ?? []))
        {
            var safe = NormalizeSafeRelativePath(required)!;
            if (!files.ContainsKey(safe))
                return new(false, "incomplete-incremental", bytes, sha256, $"增量包缺少清单声明的文件：{safe}");
        }

        return FinalizeHashComparison("incremental", "增量更新包", bytes, sha256, expectedTag, expectedBytes, expectedSha256);
    }

    private static UpdatePackageReport FinalizeHashComparison(
        string kind,
        string label,
        long bytes,
        string sha256,
        string? expectedTag,
        long? expectedBytes,
        string? expectedSha256)
    {
        var sizeText = FormatBytes(bytes);
        if (expectedSha256 != null)
        {
            if (!string.Equals(sha256, expectedSha256, StringComparison.OrdinalIgnoreCase) ||
                (expectedBytes is > 0 && expectedBytes.Value != bytes))
            {
                return new(false, kind, bytes, sha256,
                    $"SHA-256 与最新正式版 {expectedTag} 不一致（当前文件 {sha256[..12]}…），请核对版本或重新下载。");
            }
            return new(true, kind, bytes, sha256,
                $"校验通过 · {label}（{sizeText}）与 {expectedTag} 官方 SHA-256 完全一致", ExactHashMatch: true);
        }

        return new(true, kind, bytes, sha256,
            $"结构完整 · {label}（{sizeText}）· SHA-256 {sha256[..12]}…");
    }
}
