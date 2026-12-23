using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace MSA;

// Only release metadata is read. Never use URLs or commands from the response.
public sealed class UpdateChecker : Bindable
{
    private const string Repo = "MaaSilverPalace/MaaSilverPalace";
    private const string Endpoint = "https://api.github.com/repos/" + Repo + "/releases/latest";
    private const string CacheFile = "update-check.json";
    private static readonly HttpClient GitHub = new(new HttpClientHandler
    {
        AllowAutoRedirect = false, UseCookies = false
    }) { Timeout = TimeSpan.FromSeconds(10), MaxResponseContentBufferSize = 1024 * 1024 };

    private sealed record Release(
        [property: JsonPropertyName("tag_name")] string? Tag,
        [property: JsonPropertyName("draft")] bool? Draft,
        [property: JsonPropertyName("prerelease")] bool? Prerelease);
    private sealed record Cache(DateTimeOffset Attempt, string? Tag = null, string? ETag = null,
                                DateTimeOffset? Success = null);

    private Cache cache = ReadCache();
    private CancellationTokenSource? pending;
    private string? error;
    public static Version Current { get; } = new(typeof(UpdateChecker).Assembly.GetName().Version!.ToString(3));
    public string VersionLabel => $"MaaSilverPalace  v{Current}";
    public bool CanCheck => pending == null;
    public bool Available => ParseTag(cache.Tag) > Current;
    public string? ReleaseUrl => Available ? $"https://github.com/{Repo}/releases/tag/{cache.Tag}" : null;
    public string Status
    {
        get
        {
            var result = !CanCheck ? "正在检查 GitHub…" : error ??
                (cache.Success == cache.Attempt ? $"上次检查 {cache.Attempt.LocalDateTime:MM/dd HH:mm}" :
                 cache.Attempt == default ? "尚未检查" : "上次检查失败，请重试");
            if (Available) return $"发现新版 {cache.Tag}  ·  {result}";
            return CanCheck && error == null && cache.Success == cache.Attempt
                ? $"已是最新版  ·  {result}" : result;
        }
    }

    private static Version? ParseTag(string? tag) =>
        tag is { Length: >= 6 and <= 34 } && Version.TryParse(tag.AsSpan(1), out var version) &&
        version.Build >= 0 && version.Revision < 0 && tag == $"v{version}" ? version : null;

    private static Cache ReadCache()
    {
        try
        {
            if (LocalStore.Load<Cache>(CacheFile) is {} saved && saved.Attempt != default && saved.Attempt <= DateTimeOffset.UtcNow &&
                (saved.Success == null && saved.Tag == null ||
                 saved.Success <= saved.Attempt && ParseTag(saved.Tag) != null))
                return saved;
        }
        catch (Exception ex) when (LocalStore.StorageError(ex)) { }
        return new(default);
    }

    public void Cancel() => pending?.Cancel();

    public async Task CheckAsync(HttpClient? client = null)
    {
        if (!CanCheck) return;
        var now = DateTimeOffset.UtcNow;
        using var cancellation = new CancellationTokenSource();
        pending = cancellation;
        error = null;
        Changed();
        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Get, Endpoint);
            request.Headers.UserAgent.ParseAdd($"MaaSilverPalace/{Current}");
            request.Headers.Accept.ParseAdd("application/vnd.github+json");
            if (cache.Success != null && EntityTagHeaderValue.TryParse(cache.ETag, out var etag))
                request.Headers.IfNoneMatch.Add(etag);

            using var response = await (client ?? GitHub).SendAsync(request, cancellation.Token);
            if (response.StatusCode == HttpStatusCode.NotModified && request.Headers.IfNoneMatch.Count > 0)
                cache = cache with { Attempt = now, Success = now };
            else if (response.StatusCode == HttpStatusCode.OK)
            {
                var bytes = await response.Content.ReadAsByteArrayAsync(cancellation.Token);
                var release = JsonSerializer.Deserialize<Release>(bytes);
                if (release is not { Draft: false, Prerelease: false } || ParseTag(release.Tag) == null)
                    error = "未能确认正式版版本号";
                else cache = new(now, release.Tag, response.Headers.ETag?.ToString(), now);
            }
            else error = response.StatusCode switch
            {
                HttpStatusCode.NotFound => "未找到公开正式版",
                HttpStatusCode.Forbidden or HttpStatusCode.TooManyRequests => "GitHub 限制访问，请稍后重试",
                _ => $"检查失败，GitHub 返回 {(int)response.StatusCode}"
            };
        }
        catch (OperationCanceledException) { if (!cancellation.IsCancellationRequested) error = "检查超时，请稍后重试"; }
        catch (HttpRequestException) { error = "无法连接 GitHub，请检查网络"; }
        catch (JsonException) { error = "无法读取 GitHub 版本信息"; }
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
