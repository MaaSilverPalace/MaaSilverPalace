using System.Globalization;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

namespace MSA;

public sealed record UpdateQuery(
    Version CurrentVersion,
    string Channel = "stable",
    string? ETag = null,
    string? Credential = null);

public sealed record UpdateRelease(
    string Tag,
    string Source = GitHubUpdateSource.SourceName,
    DateTimeOffset? PublishedAt = null,
    string Notes = "",
    string? PackageName = null,
    long? PackageBytes = null,
    string? PackageSha256 = null,
    string UpdateType = "full");

public enum UpdateOutcomeKind { Success, NotModified, Failed }

public sealed record UpdateSourceResult(
    UpdateOutcomeKind Kind,
    UpdateRelease? Release = null,
    string? ETag = null,
    string? Error = null,
    DateTimeOffset? RetryAfter = null,
    bool CanFallback = true)
{
    public static UpdateSourceResult Ok(UpdateRelease release, string? etag = null) =>
        new(UpdateOutcomeKind.Success, Release: release, ETag: etag);
    public static UpdateSourceResult Unchanged() =>
        new(UpdateOutcomeKind.NotModified);
    public static UpdateSourceResult Fail(string error, DateTimeOffset? retryAfter = null, bool canFallback = true) =>
        new(UpdateOutcomeKind.Failed, Error: error, RetryAfter: retryAfter, CanFallback: canFallback);
}

public interface IUpdateSource
{
    string Name { get; }
    Task<UpdateSourceResult> FetchAsync(UpdateQuery query, HttpClient? client, CancellationToken cancellation);
}

// Only release metadata is read. Never use URLs or commands from the response.
public sealed class GitHubUpdateSource : IUpdateSource
{
    public const string SourceName = "GitHub";
    public const string Repo = "MaaSilverPalace/MaaSilverPalace";
    public const string Endpoint = "https://api.github.com/repos/" + Repo + "/releases/latest";

    public static GitHubUpdateSource Instance { get; } = new();
    private static readonly HttpClient Client = new(new HttpClientHandler
    {
        AllowAutoRedirect = false, UseCookies = false
    }) { Timeout = TimeSpan.FromSeconds(10), MaxResponseContentBufferSize = 1024 * 1024 };

    private sealed record ReleaseAsset(
        [property: JsonPropertyName("name")] string? Name,
        [property: JsonPropertyName("size")] long? Size,
        [property: JsonPropertyName("digest")] string? Digest,
        [property: JsonPropertyName("state")] string? State);

    private sealed record ReleaseDto(
        [property: JsonPropertyName("tag_name")] string? Tag,
        [property: JsonPropertyName("draft")] bool? Draft,
        [property: JsonPropertyName("prerelease")] bool? Prerelease,
        [property: JsonPropertyName("published_at")] DateTimeOffset? PublishedAt,
        [property: JsonPropertyName("body")] string? Body,
        [property: JsonPropertyName("assets")] ReleaseAsset[]? Assets);

    public string Name => SourceName;

    public async Task<UpdateSourceResult> FetchAsync(UpdateQuery query, HttpClient? client, CancellationToken cancellation)
    {
        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Get, Endpoint);
            request.Headers.UserAgent.ParseAdd($"MaaSilverPalace/{query.CurrentVersion}");
            request.Headers.Accept.ParseAdd("application/vnd.github+json");
            if (EntityTagHeaderValue.TryParse(query.ETag, out var etag))
                request.Headers.IfNoneMatch.Add(etag);

            using var response = await (client ?? Client).SendAsync(request, cancellation);
            if (response.StatusCode == HttpStatusCode.NotModified && request.Headers.IfNoneMatch.Count > 0)
                return UpdateSourceResult.Unchanged();

            if (response.StatusCode == HttpStatusCode.OK)
            {
                var bytes = await response.Content.ReadAsByteArrayAsync(cancellation);
                var dto = JsonSerializer.Deserialize<ReleaseDto>(bytes);
                if (dto is not { Draft: false, Prerelease: false } || UpdateChecker.ParseTag(dto.Tag) == null)
                    return UpdateSourceResult.Fail("未能确认正式版版本号");

                var tag = dto.Tag!;
                var expectedAsset = UpdateChecker.ExpectedPackageName(tag);
                var asset = dto.Assets?.FirstOrDefault(a =>
                    string.Equals(a.Name, expectedAsset, StringComparison.Ordinal) &&
                    (a.State == null || string.Equals(a.State, "uploaded", StringComparison.OrdinalIgnoreCase)));

                var release = new UpdateRelease(
                    Tag: tag,
                    Source: SourceName,
                    PublishedAt: dto.PublishedAt <= DateTimeOffset.UtcNow.AddDays(1) ? dto.PublishedAt : null,
                    Notes: UpdateChecker.FormatNotes(dto.Body),
                    PackageName: asset != null ? expectedAsset : null,
                    PackageBytes: asset?.Size is > 0 ? asset.Size : null,
                    PackageSha256: UpdatePackageInspector.NormalizeSha256(asset?.Digest),
                    UpdateType: "full");
                return UpdateSourceResult.Ok(release, response.Headers.ETag?.ToString());
            }

            if (response.StatusCode is HttpStatusCode.Forbidden or HttpStatusCode.TooManyRequests)
            {
                var retryAt = ParseRetryAfter(response.Headers);
                var hint = retryAt is { } at
                    ? $"GitHub 限制访问，建议 {at.LocalDateTime:HH:mm} 后重试"
                    : "GitHub 限制访问，请稍后重试";
                return UpdateSourceResult.Fail(hint, retryAt);
            }

            return response.StatusCode switch
            {
                HttpStatusCode.NotFound => UpdateSourceResult.Fail("未找到公开正式版"),
                _ => UpdateSourceResult.Fail($"检查失败，GitHub 返回 {(int)response.StatusCode}")
            };
        }
        catch (OperationCanceledException) when (!cancellation.IsCancellationRequested)
        {
            return UpdateSourceResult.Fail("检查超时，请稍后重试");
        }
        catch (HttpRequestException)
        {
            return UpdateSourceResult.Fail("无法连接 GitHub，请检查网络");
        }
        catch (JsonException)
        {
            return UpdateSourceResult.Fail("无法读取 GitHub 版本信息");
        }
    }

    private static DateTimeOffset? ParseRetryAfter(HttpResponseHeaders headers)
    {
        var now = DateTimeOffset.UtcNow;
        DateTimeOffset? candidate = null;
        if (headers.RetryAfter?.Delta is { } delta)
            candidate = now + delta;
        else if (headers.RetryAfter?.Date is { } date)
            candidate = date;
        else if (headers.TryGetValues("X-RateLimit-Reset", out var values) &&
                 long.TryParse(values.FirstOrDefault(), NumberStyles.Integer, CultureInfo.InvariantCulture, out var unix) &&
                 unix > 0)
            candidate = DateTimeOffset.FromUnixTimeSeconds(unix);

        if (candidate is not { } target || target <= now) return null;
        var max = now.AddHours(2);
        return target > max ? max : target;
    }
}

public sealed partial class UpdateChecker : Bindable
{
    private const string CacheFile = "update-check.json";
    private const int MaxNotesLength = 1200;
    private const string DefaultHelperText = "原目录更新会保留设置、计划和记录，安装完成后自动重启助手。";

    private sealed record Cache(
        DateTimeOffset Attempt,
        string? Tag = null,
        string? ETag = null,
        DateTimeOffset? Success = null,
        string? Source = null,
        DateTimeOffset? PublishedAt = null,
        string? Notes = null,
        string? PackageName = null,
        long? PackageBytes = null,
        string? PackageSha256 = null,
        string? UpdateType = null,
        string? IgnoredTag = null,
        DateTimeOffset? RetryAfter = null);

    private readonly IUpdateSource[] sources;
    private Cache cache = ReadCache();
    private CancellationTokenSource? pending;
    private CancellationTokenSource? verifying;
    private string? error;
    private string? helperMessage;
    private string helperTone = "muted";
    private string? verifiedSha256;

    public UpdateChecker(params IUpdateSource[] sources)
    {
        this.sources = sources is { Length: > 0 } ? sources : [GitHubUpdateSource.Instance];
    }

    public static Version Current { get; } = new(typeof(UpdateChecker).Assembly.GetName().Version!.ToString(3));
    public string VersionLabel => $"MaaSilverPalace  v{Current}";
    public bool CanCheck => pending == null && !IsInstalling;
    public string CheckButtonText => pending == null ? "检查更新" : "检查中…";
    public bool Available => ParseTag(cache.Tag) > Current;
    public string? LatestTag => Available ? cache.Tag : null;
    public bool IsIgnored => Available && cache.Tag != null && string.Equals(cache.IgnoredTag, cache.Tag, StringComparison.Ordinal);
    public bool ShowNotice => Available && !IsIgnored;
    public string NoticeText => Available ? $"发现新版 {cache.Tag}" : "发现新版";
    public string IgnoreButtonText => IsIgnored ? "恢复顶栏提醒" : "暂不提醒此版";
    public string? ReleaseUrl => Available ? $"https://github.com/{GitHubUpdateSource.Repo}/releases/tag/{cache.Tag}" : null;
    public bool HasPackage => Available && cache.PackageName != null && cache.PackageName == ExpectedPackageName(cache.Tag!) &&
        string.Equals(cache.Source ?? GitHubUpdateSource.SourceName, GitHubUpdateSource.SourceName, StringComparison.Ordinal);
    public string? PackageUrl => HasPackage
        ? $"https://github.com/{GitHubUpdateSource.Repo}/releases/download/{cache.Tag}/{cache.PackageName}"
        : null;
    public bool HasSha256 => Available && !string.IsNullOrEmpty(cache.PackageSha256);
    public string? PackageSha256 => HasSha256 ? cache.PackageSha256 : null;
    public bool HasNotes => Available && !string.IsNullOrWhiteSpace(cache.Notes);
    public string NotesDisplay => !Available ? "" : HasNotes
        ? cache.Notes!
        : "本次发布未附带详细更新说明，可前往发布页查看完整变更。";

    public string BadgeText
    {
        get
        {
            if (IsInstalling) return "更新中";
            if (!CanCheck) return "正在检查";
            if (Available) return $"新版 {cache.Tag}";
            if (error != null) return "检查失败";
            return cache.Success == cache.Attempt && cache.Attempt != default ? "已是最新" : "";
        }
    }
    public bool HasBadge => BadgeText.Length > 0;
    public string BadgeFill => !CanCheck ? "#EAF0FA" : Available ? "#FFF3E6" : error != null ? "#FFF1EF" : "#E6F5F0";
    public string BadgeBorder => !CanCheck ? "#C9D8F0" : Available ? "#F0C69C" : error != null ? "#F2CBC5" : "#BCE3D6";
    public string BadgeInk => !CanCheck ? "#2F529E" : Available ? "#A44E1A" : error != null ? "#B34B3D" : "#177460";

    public string ReleaseSummary
    {
        get
        {
            if (!Available) return "";
            var parts = new List<string>(5) { $"正式版 {cache.Tag}" };
            if (!string.IsNullOrWhiteSpace(cache.Source))
                parts.Add($"来源 {cache.Source}");
            if (cache.PublishedAt is { } pub)
                parts.Add($"{pub.LocalDateTime:yyyy-MM-dd} 发布");
            if (cache.PackageBytes is > 0)
            {
                var kindLabel = cache.UpdateType == "incremental" ? "增量包" : "完整包";
                parts.Add($"{kindLabel} {UpdatePackageInspector.FormatBytes(cache.PackageBytes.Value)}");
            }
            if (HasSha256)
                parts.Add($"SHA-256 {cache.PackageSha256![..12]}…");
            return string.Join("  ·  ", parts);
        }
    }

    public string Status
    {
        get
        {
            if (IsInstalling) return installStatus;
            var sourceLabel = sources[0].Name;
            var result = !CanCheck ? $"正在检查 {sourceLabel}…" : error ??
                (cache.Success == cache.Attempt ? $"上次检查 {cache.Attempt.LocalDateTime:MM/dd HH:mm}" :
                 cache.Attempt == default ? "尚未检查" : "上次检查失败，请重试");
            if (Available)
            {
                var sizePart = cache.PackageBytes is > 0
                    ? $"  ·  约 {UpdatePackageInspector.FormatBytes(cache.PackageBytes.Value)}"
                    : "";
                return $"发现新版 {cache.Tag}{sizePart}  ·  {result}";
            }
            return CanCheck && error == null && cache.Success == cache.Attempt
                ? $"已是最新版  ·  {result}" : result;
        }
    }

    public bool CanVerify => verifying == null && !IsInstalling;
    public string VerifyButtonText => verifying == null ? "校验本地包" : "校验中…";
    public bool HasVerifiedSha => !string.IsNullOrEmpty(verifiedSha256);
    public string? VerifiedSha256 => verifiedSha256;
    public string HelperText => helperMessage ?? DefaultHelperText;
    public string HelperColor => helperTone switch
    {
        "ok" => "#177460",
        "error" => "#B34B3D",
        "info" => "#2F529E",
        _ => "#596687"
    };

    public static string ExpectedPackageName(string tag) => $"MaaSilverPalace-{tag}-win-x64.zip";

    public static Version? ParseTag(string? tag) =>
        tag is { Length: >= 6 and <= 34 } && Version.TryParse(tag.AsSpan(1), out var version) &&
        version.Build >= 0 && version.Revision < 0 && tag == $"v{version}" ? version : null;

    [GeneratedRegex(@"<!--[\s\S]*?-->|<(script|style)\b[^>]*>[\s\S]*?</\1>|!\[[^\]]*\]\([^)]*\)|<[^>]+>", RegexOptions.IgnoreCase)]
    private static partial Regex StripMarkupPattern();

    [GeneratedRegex(@"\[([^\]]+)\]\([^)]*\)")]
    private static partial Regex MarkdownLinkPattern();

    [GeneratedRegex(@"^\s*#{1,6}\s+", RegexOptions.Multiline)]
    private static partial Regex MarkdownHeadingPattern();

    [GeneratedRegex(@"^\s*[-*+]\s+", RegexOptions.Multiline)]
    private static partial Regex MarkdownBulletPattern();

    [GeneratedRegex(@"\*\*([^*]+)\*\*|`([^`]+)`")]
    private static partial Regex InlineCodeOrBoldPattern();

    [GeneratedRegex(@"\n{3,}")]
    private static partial Regex BlankLineRunPattern();

    public static string FormatNotes(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return "";
        var text = raw.Replace("\r\n", "\n").Replace('\r', '\n');
        text = StripMarkupPattern().Replace(text, "");
        text = MarkdownLinkPattern().Replace(text, "$1");
        text = MarkdownHeadingPattern().Replace(text, "");
        text = MarkdownBulletPattern().Replace(text, "• ");
        text = InlineCodeOrBoldPattern().Replace(text, m => m.Groups[1].Success ? m.Groups[1].Value : m.Groups[2].Value);
        var lines = text.Split('\n').Select(static l => l.TrimEnd());
        text = BlankLineRunPattern().Replace(string.Join('\n', lines), "\n\n").Trim();
        return text.Length <= MaxNotesLength ? text : text[..(MaxNotesLength - 1)].TrimEnd() + "…";
    }

    private static Cache ReadCache()
    {
        try
        {
            if (LocalStore.Load<Cache>(CacheFile) is { } saved &&
                saved.Attempt != default && saved.Attempt <= DateTimeOffset.UtcNow &&
                (saved.Success == null && saved.Tag == null ||
                 saved.Success <= saved.Attempt && ParseTag(saved.Tag) != null))
            {
                var validPackage = saved.Tag != null && saved.PackageName == ExpectedPackageName(saved.Tag)
                    ? saved.PackageName : null;
                var validSha = UpdatePackageInspector.NormalizeSha256(saved.PackageSha256);
                var validBytes = saved.PackageBytes is > 0 and <= 2L * 1024 * 1024 * 1024 ? saved.PackageBytes : null;
                var validIgnored = ParseTag(saved.IgnoredTag) != null ? saved.IgnoredTag : null;
                var validPublished = saved.PublishedAt <= DateTimeOffset.UtcNow.AddDays(1) ? saved.PublishedAt : null;
                var validRetry = saved.RetryAfter > DateTimeOffset.UtcNow &&
                                 saved.RetryAfter <= DateTimeOffset.UtcNow.AddHours(2) ? saved.RetryAfter : null;
                return saved with
                {
                    Notes = FormatNotes(saved.Notes),
                    PackageName = validPackage,
                    PackageBytes = validBytes,
                    PackageSha256 = validSha,
                    UpdateType = saved.UpdateType is "incremental" ? "incremental" : "full",
                    IgnoredTag = validIgnored,
                    PublishedAt = validPublished,
                    RetryAfter = validRetry
                };
            }
        }
        catch (Exception ex) when (LocalStore.StorageError(ex)) { }
        return new(default);
    }

    public void Cancel()
    {
        pending?.Cancel();
        verifying?.Cancel();
        CancelInstall();
    }

    public void ToggleIgnoreCurrent()
    {
        if (!Available || cache.Tag == null) return;
        var next = IsIgnored ? null : cache.Tag;
        cache = cache with { IgnoredTag = next };
        try { LocalStore.Save(CacheFile, cache); }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            SetHelper("无法保存提醒设置。", "error");
            return;
        }
        Changed();
    }

    public void SetHelper(string? message, string tone = "info")
    {
        helperMessage = string.IsNullOrWhiteSpace(message) ? null : message;
        helperTone = helperMessage == null ? "muted" : tone;
        if (helperMessage == null) verifiedSha256 = null;
        Changed(nameof(HelperText));
        Changed(nameof(HelperColor));
        Changed(nameof(HasVerifiedSha));
        Changed(nameof(VerifiedSha256));
    }

    public async Task<UpdatePackageReport?> VerifyPackageAsync(string filePath)
    {
        if (!CanVerify) return null;
        using var cancellation = new CancellationTokenSource();
        verifying = cancellation;
        verifiedSha256 = null;
        helperMessage = "正在读取压缩包并计算 SHA-256…";
        helperTone = "info";
        Changed();
        try
        {
            var expectedSha = HasSha256 ? cache.PackageSha256 : null;
            var expectedBytes = HasSha256 ? cache.PackageBytes : null;
            var report = await UpdatePackageInspector.VerifyAsync(
                filePath, LatestTag, expectedBytes, expectedSha, cancellation.Token);
            verifiedSha256 = report.Sha256.Length == 64 ? report.Sha256 : null;
            helperMessage = report.Summary;
            helperTone = report.Passed ? "ok" : "error";
            return report;
        }
        catch (OperationCanceledException)
        {
            helperMessage = null;
            helperTone = "muted";
            return null;
        }
        finally
        {
            verifying = null;
            Changed();
        }
    }

    public async Task CheckAsync(HttpClient? client = null, bool automatic = false)
    {
        if (!CanCheck) return;
        var now = DateTimeOffset.UtcNow;
        if (automatic && cache.RetryAfter is { } retryUntil && retryUntil > now)
        {
            error = $"访问受限，将在 {retryUntil.LocalDateTime:HH:mm} 后恢复自动检查";
            Changed();
            return;
        }

        using var cancellation = new CancellationTokenSource();
        pending = cancellation;
        error = null;
        Changed();
        try
        {
            UpdateSourceResult? lastFailure = null;
            for (int i = 0; i < sources.Length; i++)
            {
                var source = sources[i];
                var conditionalTag = cache.Success != null &&
                    string.Equals(cache.Source ?? GitHubUpdateSource.SourceName, source.Name, StringComparison.Ordinal)
                    ? cache.ETag : null;
                var query = new UpdateQuery(Current, ETag: conditionalTag);
                var outcome = await source.FetchAsync(query, client, cancellation.Token);

                if (outcome.Kind == UpdateOutcomeKind.NotModified)
                {
                    cache = cache with { Attempt = now, Success = now, RetryAfter = null };
                    lastFailure = null;
                    break;
                }

                if (outcome.Kind == UpdateOutcomeKind.Success && outcome.Release is { } release)
                {
                    if (ParseTag(release.Tag) == null)
                    {
                        lastFailure = UpdateSourceResult.Fail("未能确认正式版版本号");
                    }
                    else
                    {
                        var keepIgnored = string.Equals(cache.IgnoredTag, release.Tag, StringComparison.Ordinal)
                            ? cache.IgnoredTag : null;
                        cache = new(
                            Attempt: now,
                            Tag: release.Tag,
                            ETag: outcome.ETag,
                            Success: now,
                            Source: release.Source,
                            PublishedAt: release.PublishedAt,
                            Notes: FormatNotes(release.Notes),
                            PackageName: release.PackageName == ExpectedPackageName(release.Tag) ? release.PackageName : null,
                            PackageBytes: release.PackageBytes is > 0 ? release.PackageBytes : null,
                            PackageSha256: UpdatePackageInspector.NormalizeSha256(release.PackageSha256),
                            UpdateType: release.UpdateType is "incremental" ? "incremental" : "full",
                            IgnoredTag: keepIgnored,
                            RetryAfter: null);
                        lastFailure = null;
                        break;
                    }
                }
                else
                {
                    lastFailure = outcome;
                }

                if (lastFailure is { CanFallback: false } || i == sources.Length - 1)
                    break;
            }

            if (lastFailure != null)
            {
                error = lastFailure.Error ?? "检查更新失败";
                cache = cache with { RetryAfter = lastFailure.RetryAfter };
            }
        }
        catch (OperationCanceledException)
        {
            if (!cancellation.IsCancellationRequested) error = "检查超时，请稍后重试";
        }
        finally
        {
            pending = null;
            if (!cancellation.IsCancellationRequested)
            {
                cache = cache with { Attempt = now };
                try { LocalStore.Save(CacheFile, cache); }
                catch (Exception ex) when (LocalStore.StorageError(ex)) { error = "无法保存检查记录"; }
            }
            Changed();
        }
    }
}
