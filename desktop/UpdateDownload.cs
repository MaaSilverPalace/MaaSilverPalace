using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;

namespace MSA;

public static class UpdateDownload
{
    private static readonly HttpClient Client = new(new HttpClientHandler
    {
        AllowAutoRedirect = false,
        UseCookies = false
    });

    public static bool Supports(UpdateRelease release) =>
        release is { Source: GitHubUpdateSource.SourceName, UpdateType: "full",
            PackageBytes: > 0 and <= UpdatePackageInspector.MaxArchiveBytes } &&
        UpdateChecker.ParseTag(release.Tag) > UpdateChecker.Current &&
        release.PackageName == UpdateChecker.ExpectedPackageName(release.Tag) &&
        UpdatePackageInspector.NormalizeSha256(release.PackageSha256) != null;

    public static async Task PrepareAsync(UpdateRelease release, string stagingDirectory, IProgress<string>? progress,
        CancellationToken cancellation, HttpClient? client = null)
    {
        cancellation.ThrowIfCancellationRequested();
        if (!Supports(release))
            throw new InvalidDataException("仅支持包含大小和 SHA-256 的 GitHub 新版完整发布包。");
        var staging = Path.TrimEndingDirectorySeparator(Path.GetFullPath(stagingDirectory));
        var parent = Path.GetDirectoryName(staging);
        UpdateFiles.CheckParents(staging);
        if (parent == null || Path.Exists(staging))
            throw new IOException("更新暂存目录已存在或路径无效。");

        // Keep one exclusive handle from download through extraction. The archive is never installed.
        Directory.CreateDirectory(parent);
        var temp = Path.Combine(parent, Path.GetRandomFileName());
        await using var file = new FileStream(temp, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None,
            65536, FileOptions.Asynchronous | FileOptions.DeleteOnClose);
        var sha = await DownloadAsync(client ?? Client, release, file, progress, cancellation).ConfigureAwait(false);
        progress?.Report("正在校验更新包…");
        cancellation.ThrowIfCancellationRequested();
        var expected = UpdatePackageInspector.NormalizeSha256(release.PackageSha256);
        if (sha != expected)
            throw new InvalidDataException("更新包 SHA-256 与正式版不一致，已停止更新。");
        file.Position = 0;
        using var archive = new ZipArchive(file, ZipArchiveMode.Read, leaveOpen: true);
        var report = UpdatePackageInspector.InspectArchive(archive, file.Length, sha, release.Tag, release.PackageBytes,
            expected, cancellation, out var prefix, fullOnly: true);
        if (report is not { Passed: true, Kind: "full", ExactHashMatch: true })
            throw new InvalidDataException(report.Summary);

        // Publish the directory atomically. Never remove an existing destination, even on a race.
        var work = temp + ".unpack";
        if (Path.Exists(work)) throw new IOException("更新解压目录已存在。");
        Directory.CreateDirectory(work);
        try
        {
            progress?.Report("正在解压更新包…");
            await ExtractAsync(archive, prefix, work, cancellation).ConfigureAwait(false);
            var version = FileVersionInfo.GetVersionInfo(Path.Combine(work, "MaaSilverPalace.exe"));
            if (version.FilePrivatePart != 0 ||
                $"v{version.FileMajorPart}.{version.FileMinorPart}.{version.FileBuildPart}" != release.Tag)
                throw new InvalidDataException("更新包中的程序版本与发布版本不一致。");
            cancellation.ThrowIfCancellationRequested();
            Directory.Move(work, staging);
        }
        catch
        {
            Directory.Delete(work, recursive: true);
            throw;
        }
    }

    private static bool IsTrusted(Uri uri) =>
        uri.IsAbsoluteUri && uri.Scheme == Uri.UriSchemeHttps && uri.IsDefaultPort &&
        uri.UserInfo.Length == 0 && uri.Fragment.Length == 0 &&
        uri.IdnHost is "github.com" or "release-assets.githubusercontent.com" or
            "objects.githubusercontent.com" or "github-releases.githubusercontent.com";

    private static async Task<string> DownloadAsync(HttpClient client, UpdateRelease release, Stream output,
        IProgress<string>? progress, CancellationToken cancellation)
    {
        var url = new Uri($"https://github.com/{GitHubUpdateSource.Repo}/releases/download/{release.Tag}/{release.PackageName}");
        var expected = release.PackageBytes!.Value;
        progress?.Report($"正在下载 {release.Tag} · 0%");
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        var idle = TimeSpan.FromMinutes(1);
        try
        {
            for (int redirects = 0; redirects <= 5; redirects++)
            {
                timeout.CancelAfter(idle);
                using var request = new HttpRequestMessage(HttpMethod.Get, url);
                request.Headers.UserAgent.ParseAdd($"MaaSilverPalace/{UpdateChecker.Current}");
                using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token)
                    .ConfigureAwait(false);
                if (response.RequestMessage?.RequestUri is { } actual && actual != url)
                    throw new InvalidDataException("下载更新包时发生了未验证的自动重定向。");
                if (response.StatusCode is HttpStatusCode.MovedPermanently or HttpStatusCode.Found or
                    HttpStatusCode.SeeOther or HttpStatusCode.TemporaryRedirect or HttpStatusCode.PermanentRedirect)
                {
                    if (response.Headers.Location is not { } location ||
                        !Uri.TryCreate(url, location, out var next) || !IsTrusted(next))
                        throw new InvalidDataException("更新包下载地址发生不安全的重定向，已停止下载。");
                    url = next;
                    continue;
                }
                if (response.StatusCode != HttpStatusCode.OK)
                    throw new HttpRequestException($"无法下载更新包（HTTP {(int)response.StatusCode}）。");
                if (response.Content.Headers.ContentLength is long size && size != expected)
                    throw new InvalidDataException("更新包大小与正式版不一致。");

                await using var body = await response.Content.ReadAsStreamAsync(timeout.Token).ConfigureAwait(false);
                using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
                long lastPercent = 0;
                await CopyAsync(body, output, expected, new byte[65536], timeout.Token, (buffer, count, total) =>
                {
                    timeout.CancelAfter(idle);
                    hash.AppendData(buffer, 0, count);
                    long percent = total * 100 / expected;
                    if (percent == lastPercent) return;
                    lastPercent = percent;
                    progress?.Report($"正在下载 {release.Tag} · {percent}% · {UpdatePackageInspector.FormatBytes(total)} / {UpdatePackageInspector.FormatBytes(expected)}");
                }).ConfigureAwait(false);
                return Convert.ToHexStringLower(hash.GetHashAndReset());
            }
            throw new InvalidDataException("更新包下载地址重定向次数过多。");
        }
        catch (OperationCanceledException) when (!cancellation.IsCancellationRequested)
        {
            throw new HttpRequestException("下载更新包超时，请稍后重试。");
        }
    }

    private static async Task ExtractAsync(ZipArchive archive, string prefix, string folder, CancellationToken cancellation)
    {
        var buffer = new byte[65536];
        foreach (var entry in archive.Entries)
        {
            cancellation.ThrowIfCancellationRequested();
            if (entry.FullName.EndsWith('/') || entry.FullName.EndsWith('\\')) continue;
            // The inspector already checked every filename, the common prefix and the sum of declared sizes.
            var path = Path.GetFullPath(entry.FullName[prefix.Length..], folder);
            if (!path.StartsWith(folder + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("更新包包含越界路径。");
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            using var input = entry.Open();
            await using var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None,
                buffer.Length, FileOptions.Asynchronous);
            await CopyAsync(input, output, entry.Length, buffer, cancellation).ConfigureAwait(false);
        }
    }

    private static async Task CopyAsync(Stream input, Stream output, long expected, byte[] buffer,
        CancellationToken cancellation, Action<byte[], int, long>? report = null)
    {
        long total = 0;
        int read;
        while ((read = await input.ReadAsync(buffer, cancellation).ConfigureAwait(false)) > 0)
        {
            total += read;
            if (total > expected) throw new InvalidDataException("更新包数据超出声明的大小。");
            await output.WriteAsync(buffer.AsMemory(0, read), cancellation).ConfigureAwait(false);
            report?.Invoke(buffer, read, total);
        }
        if (total != expected) throw new InvalidDataException("更新包数据不完整，请重新下载。");
    }
}
