using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using MSA;

internal static class UpdateChecks
{
    private sealed class Stub : HttpMessageHandler
    {
        public int Calls;
        public HttpStatusCode Status = HttpStatusCode.OK;
        public string Body = "";
        public bool Conditional;
        public Exception? Failure;
        public TimeSpan? RetryDelta;

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            if (request.RequestUri?.AbsoluteUri != "https://api.github.com/repos/MaaSilverPalace/MaaSilverPalace/releases/latest" ||
                request.Method != HttpMethod.Get || request.Headers.UserAgent.Count == 0 || request.Headers.Authorization != null)
                throw new InvalidOperationException("Invalid public update request.");
            Calls++;
            Conditional = request.Headers.IfNoneMatch.Any(e => e.Tag == "\"test\"");
            if (Failure != null) throw Failure;
            var response = new HttpResponseMessage(Status) { Content = new StringContent(Body) };
            response.Headers.ETag = new("\"test\"");
            if (RetryDelta is { } delta)
                response.Headers.RetryAfter = new(delta);
            return Task.FromResult(response);
        }
    }

    private sealed class MockSource(string name, Func<UpdateQuery, UpdateSourceResult> handler) : IUpdateSource
    {
        public int Calls;
        public string Name => name;
        public Task<UpdateSourceResult> FetchAsync(UpdateQuery query, HttpClient? client, CancellationToken cancellation)
        {
            Calls++;
            return Task.FromResult(handler(query));
        }
    }

    private static string Release(
        string tag,
        bool draft = false,
        bool prerelease = false,
        string? body = null,
        DateTimeOffset? publishedAt = null,
        object[]? assets = null) =>
        JsonSerializer.Serialize(new
        {
            tag_name = tag,
            draft,
            prerelease,
            published_at = publishedAt,
            body,
            assets,
            html_url = "https://example.invalid/"
        });

    private static string WriteZip(string directory, string fileName, params (string Path, string Content)[] entries)
    {
        var path = Path.Combine(directory, fileName);
        using (var fs = File.Create(path))
        using (var zip = new ZipArchive(fs, ZipArchiveMode.Create))
        {
            foreach (var (entryPath, content) in entries)
            {
                var entry = zip.CreateEntry(entryPath);
                using var writer = new StreamWriter(entry.Open(), new UTF8Encoding(false));
                writer.Write(content);
            }
        }
        return path;
    }

    public static void Offline(UpdateChecker updates)
    {
        var stub = new Stub();
        using var http = new HttpClient(stub);
        void Check(bool auto = false) => updates.CheckAsync(http, automatic: auto).GetAwaiter().GetResult();
        var current = UpdateChecker.Current;
        var newer = $"v{current.Major}.{current.Minor}.{current.Build + 10}";
        var evenNewer = $"v{current.Major}.{current.Minor}.{current.Build + 11}";

        foreach (var body in new[] { Release(newer, true), Release(newer, false, true), Release(newer + "-rc1"),
                                     Release("v1.2.3/other"), "{}", "not-json" })
        {
            stub.Body = body;
            Check();
            if (updates.Available || updates.Status.Contains("已是最新版"))
                throw new InvalidOperationException("Unverified release was accepted.");
        }

        foreach (var tag in new[] { "v0.0.0", $"v{current}" })
        {
            stub.Body = Release(tag);
            Check();
            if (updates.Available || !updates.Status.Contains("已是最新版") || updates.BadgeText != "已是最新")
                throw new InvalidOperationException("Same or older release should not prompt.");
        }

        foreach (var status in new[] { HttpStatusCode.NotFound, HttpStatusCode.TooManyRequests, HttpStatusCode.Forbidden })
        {
            stub.Status = status;
            Check();
            if (updates.Status.Contains("已是最新版") || updates.BadgeText != "检查失败")
                throw new InvalidOperationException("HTTP failure hidden.");
        }

        // Rate-limit Retry-After cooldown skips automatic startup check, while manual check still proceeds.
        stub.Status = HttpStatusCode.TooManyRequests;
        stub.RetryDelta = TimeSpan.FromMinutes(15);
        Check();
        int beforeCooldownCall = stub.Calls;
        Check(auto: true);
        if (stub.Calls != beforeCooldownCall || !updates.Status.Contains("自动检查"))
            throw new InvalidOperationException("Automatic check did not respect Retry-After cooldown.");
        stub.RetryDelta = null;

        stub.Failure = new HttpRequestException();
        Check();
        if (!updates.Status.Contains("网络")) throw new InvalidOperationException("Missing offline feedback.");
        stub.Failure = new TaskCanceledException();
        Check();
        if (!updates.Status.Contains("超时")) throw new InvalidOperationException("Missing timeout feedback.");
        stub.Failure = null;
        stub.Status = HttpStatusCode.OK;

        // Build a valid full package zip to compute a real SHA-256 and test metadata + verification end-to-end.
        var tempDir = Path.Combine(Worker.UserFolder, "pkg-tests");
        Directory.CreateDirectory(tempDir);
        var validFullZip = WriteZip(tempDir, $"MaaSilverPalace-{evenNewer}-win-x64.zip",
            ("MaaSilverPalace/MaaSilverPalace.exe", "binary-desktop"),
            ("MaaSilverPalace/engine/MaaSilverPalace.Engine.exe", "binary-engine"),
            ("MaaSilverPalace/README.md", "docs"));
        var realBytes = new FileInfo(validFullZip).Length;
        var realSha = Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(validFullZip)));

        // First check with older newer tag, verify ignore-per-version behavior and automatic un-ignore on evenNewer.
        stub.Body = Release(newer);
        Check();
        if (!updates.Available || !updates.ShowNotice ||
            updates.ReleaseUrl != $"https://github.com/MaaSilverPalace/MaaSilverPalace/releases/tag/{newer}")
            throw new InvalidOperationException("Wrong release URL or version comparison.");

        updates.ToggleIgnoreCurrent();
        if (!updates.Available || !updates.IsIgnored || updates.ShowNotice)
            throw new InvalidOperationException("Ignoring version should mute titlebar notice while keeping settings card.");
        if (!new UpdateChecker().IsIgnored)
            throw new InvalidOperationException("Ignored version preference did not persist.");

        // Upgrading remote tag to evenNewer with rich release notes and SHA-256 asset metadata must re-enable notice.
        var published = new DateTimeOffset(2026, 12, 23, 12, 0, 0, TimeSpan.FromHours(8));
        stub.Body = Release(
            evenNewer,
            body: "### 核心改进\r\n- 新增 **咖啡工坊** 峰值营业复核与[使用说明](https://example.invalid/doc)\r\n- 修复 `PC 端` 窗口焦点切换 <script>alert(1)</script>\r\n<!-- internal -->",
            publishedAt: published,
            assets:
            [
                new { name = "Source-code.zip", size = 1024L, digest = "sha256:" + new string('a', 64), state = "uploaded" },
                new { name = $"MaaSilverPalace-{evenNewer}-win-x64.zip", size = realBytes, digest = "sha256:" + realSha, state = "uploaded" }
            ]);
        Check();
        if (!updates.Available || updates.IsIgnored || !updates.ShowNotice || !updates.HasPackage || !updates.HasSha256 ||
            updates.PackageSha256 != realSha ||
            updates.PackageUrl != $"https://github.com/MaaSilverPalace/MaaSilverPalace/releases/download/{evenNewer}/MaaSilverPalace-{evenNewer}-win-x64.zip" ||
            updates.NotesDisplay.Contains("<script>") || updates.NotesDisplay.Contains("alert(1)") ||
            updates.NotesDisplay.Contains("example.invalid") ||
            !updates.NotesDisplay.Contains("• 新增 咖啡工坊 峰值营业复核与使用说明"))
            throw new InvalidOperationException("Rich release metadata or note sanitization failed.");

        var calls = stub.Calls;
        var restored = new UpdateChecker();
        stub.Status = HttpStatusCode.NotModified;
        restored.CheckAsync(http).GetAwaiter().GetResult();
        if (stub.Calls != calls + 1 || !stub.Conditional || !restored.Available ||
            !restored.HasPackage || restored.PackageSha256 != realSha || !restored.HasNotes ||
            !restored.Status.Contains("上次检查"))
            throw new InvalidOperationException("An immediate restart must recheck and preserve rich cached metadata.");
        restored.CheckAsync(http).GetAwaiter().GetResult();
        if (stub.Calls != calls + 2 || !stub.Conditional || !restored.Available)
            throw new InvalidOperationException("Manual conditional request failed.");

        // Package verification checks: matching full zip, mismatched full zip, incremental zip, source zip, unsafe zip, user-data zip, corrupt zip.
        var okReport = updates.VerifyPackageAsync(validFullZip).GetAwaiter().GetResult();
        if (okReport is not { Passed: true, Kind: "full", ExactHashMatch: true } || updates.VerifiedSha256 != realSha)
            throw new InvalidOperationException("Valid matching full package failed verification.");

        var mismatchedZip = WriteZip(tempDir, "mismatch.zip",
            ("MaaSilverPalace/MaaSilverPalace.exe", "tampered-desktop"),
            ("MaaSilverPalace/engine/MaaSilverPalace.Engine.exe", "binary-engine"));
        var mismatchReport = updates.VerifyPackageAsync(mismatchedZip).GetAwaiter().GetResult();
        if (mismatchReport is not { Passed: false, Kind: "full" } || !updates.HelperText.Contains("不一致"))
            throw new InvalidOperationException("Tampered SHA-256 package was not rejected.");

        var sourceZip = WriteZip(tempDir, "source.zip",
            ("MaaSilverPalace-main/desktop/MaaSilverPalace.csproj", "<Project/>"),
            ("MaaSilverPalace-main/msa/__main__.py", "print()"));
        var sourceReport = UpdatePackageInspector.VerifyAsync(sourceZip).GetAwaiter().GetResult();
        if (sourceReport.Passed || !sourceReport.Summary.Contains("源码压缩包"))
            throw new InvalidOperationException("Source code zip was not recognized and rejected.");

        var userCollisionZip = WriteZip(tempDir, "userdata.zip",
            ("MaaSilverPalace/MaaSilverPalace.exe", "binary-desktop"),
            ("MaaSilverPalace/engine/MaaSilverPalace.Engine.exe", "binary-engine"),
            ("MaaSilverPalace/user/settings.json", "{}"));
        var userReport = UpdatePackageInspector.VerifyAsync(userCollisionZip).GetAwaiter().GetResult();
        if (userReport.Passed || userReport.Kind != "user-data")
            throw new InvalidOperationException("Package bundling user/ directory was not blocked.");

        var traversalZip = WriteZip(tempDir, "slip.zip",
            ("../outside.dll", "bad"));
        var traversalReport = UpdatePackageInspector.VerifyAsync(traversalZip).GetAwaiter().GetResult();
        if (traversalReport.Passed || traversalReport.Kind != "unsafe")
            throw new InvalidOperationException("Zip Slip traversal entry was not blocked.");

        var validIncrementalZip = WriteZip(tempDir, "incremental.zip",
            ("changes.json", "{\"added\":[\"docs/new.md\"],\"modified\":[\"MaaSilverPalace.exe\"],\"deleted\":[\"old.txt\"]}"),
            ("docs/new.md", "# note"),
            ("MaaSilverPalace.exe", "updated-desktop"));
        var incReport = UpdatePackageInspector.VerifyAsync(validIncrementalZip).GetAwaiter().GetResult();
        if (incReport is not { Passed: true, Kind: "incremental" })
            throw new InvalidOperationException("Valid MirrorChyan incremental package failed inspection.");

        var unsafeIncrementalZip = WriteZip(tempDir, "inc-user.zip",
            ("changes.json", "{\"deleted\":[\"user/settings.json\"]}"));
        if (UpdatePackageInspector.VerifyAsync(unsafeIncrementalZip).GetAwaiter().GetResult().Passed)
            throw new InvalidOperationException("Incremental package deleting user/ file was not blocked.");

        var corruptPath = Path.Combine(tempDir, "corrupt.zip");
        File.WriteAllBytes(corruptPath, [0x50, 0x4B, 0x03, 0x04, 0x00, 0xFF]);
        if (UpdatePackageInspector.VerifyAsync(corruptPath).GetAwaiter().GetResult().Passed)
            throw new InvalidOperationException("Corrupt zip bytes passed verification.");

        // Multi-source fallback tests (MirrorChyan primary -> GitHub fallback, and non-fallback credential error).
        var fallbackPrimary = new MockSource("Mirror酱", _ => UpdateSourceResult.Fail("资源暂未同步", canFallback: true));
        stub.Status = HttpStatusCode.OK;
        var multiFallback = new UpdateChecker(fallbackPrimary, GitHubUpdateSource.Instance);
        multiFallback.CheckAsync(http).GetAwaiter().GetResult();
        if (fallbackPrimary.Calls != 1 || !multiFallback.Available || !multiFallback.ReleaseSummary.Contains("来源 GitHub"))
            throw new InvalidOperationException("Primary source failure did not fall back to GitHub.");

        var authErrorPrimary = new MockSource("Mirror酱", _ => UpdateSourceResult.Fail("Mirror酱 CDK 已过期", canFallback: false));
        var noFallback = new UpdateChecker(authErrorPrimary, GitHubUpdateSource.Instance);
        int gitHubCallsBefore = stub.Calls;
        noFallback.CheckAsync(http).GetAwaiter().GetResult();
        if (stub.Calls != gitHubCallsBefore)
            throw new InvalidOperationException("Non-fallback credential failure still queried fallback source.");

        var mirrorPrimary = new MockSource("Mirror酱", _ => UpdateSourceResult.Ok(new UpdateRelease(
            Tag: evenNewer,
            Source: "Mirror酱",
            Notes: "支持高速增量分发",
            PackageBytes: 18_450_000,
            PackageSha256: realSha,
            UpdateType: "incremental")));
        var mirrorChecker = new UpdateChecker(mirrorPrimary, GitHubUpdateSource.Instance);
        mirrorChecker.CheckAsync(http).GetAwaiter().GetResult();
        if (!mirrorChecker.Available || mirrorChecker.HasPackage ||
            !mirrorChecker.ReleaseSummary.Contains("来源 Mirror酱") ||
            !mirrorChecker.ReleaseSummary.Contains("增量包"))
            throw new InvalidOperationException("MirrorChyan release model did not map cleanly.");

        // Corrupt cache file recovery, then leave `updates` in a clean realistic update-available state for screenshot verification.
        var cachePath = Path.Combine(Worker.UserFolder, "update-check.json");
        File.WriteAllText(cachePath, "{");
        var corrupt = new UpdateChecker();
        stub.Status = HttpStatusCode.NotModified;
        corrupt.CheckAsync(http).GetAwaiter().GetResult();
        if (corrupt.Available || stub.Conditional)
            throw new InvalidOperationException("Corrupt cache was trusted.");

        stub.Status = HttpStatusCode.OK;
        updates.SetHelper(null);
        Check();
    }

    public static void Reset(UpdateChecker updates)
    {
        using var http = new HttpClient(new Stub { Body = Release($"v{UpdateChecker.Current}") });
        updates.CheckAsync(http).GetAwaiter().GetResult();
        updates.SetHelper(null);
    }

    public static async Task Live()
    {
        var updates = new UpdateChecker();
        await updates.CheckAsync();
        Console.WriteLine($"{updates.VersionLabel} · {updates.Status}");
        if (!updates.Status.Contains("上次检查")) throw new InvalidOperationException("No GitHub release response.");
    }
}
