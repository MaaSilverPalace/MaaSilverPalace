using System.Buffers.Binary;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text.Json;
using MSA;

internal static class UpdateDownloadChecks
{
    private sealed class Stub(Func<int, HttpResponseMessage> reply) : HttpMessageHandler
    {
        public readonly List<string> Requests = [];
        public bool Conditional;

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            if (request.Method != HttpMethod.Get || request.Headers.Authorization != null || !request.Headers.UserAgent.Any())
                throw new InvalidOperationException("Unexpected update download request.");
            Requests.Add(request.RequestUri!.AbsoluteUri);
            Conditional |= request.Headers.IfNoneMatch.Any() || request.Headers.IfModifiedSince != null;
            return Task.FromResult(reply(Requests.Count));
        }
    }

    private sealed class Feedback(Action<string> report) : IProgress<string>
    {
        public void Report(string value) => report(value);
    }

    private static byte[] Package(string prefix = "", string? extra = null, int attributes = 0, bool engine = true)
    {
        using var stream = new MemoryStream();
        using (var zip = new ZipArchive(stream, ZipArchiveMode.Create, leaveOpen: true))
        {
            // Use our test project's own versioned PE as a local fixture. Nothing is executed.
            zip.CreateEntryFromFile(typeof(UpdateDownloadChecks).Assembly.Location, prefix + "MaaSilverPalace.exe");
            if (engine)
            {
                using var worker = zip.CreateEntry(prefix + "engine/MaaSilverPalace.Engine.exe").Open();
                worker.WriteByte(42);
            }
            if (extra != null)
            {
                var entry = zip.CreateEntry(extra);
                entry.ExternalAttributes = attributes;
                using var content = entry.Open();
                content.WriteByte(7);
            }
        }
        return stream.ToArray();
    }

    private static UpdateRelease Release(byte[] bytes, string tag) => new(tag,
        PackageName: UpdateChecker.ExpectedPackageName(tag), PackageBytes: bytes.Length,
        PackageSha256: Convert.ToHexStringLower(SHA256.HashData(bytes)));

    private static HttpResponseMessage Redirect(string location) => new(HttpStatusCode.Found)
    {
        Headers = { Location = new Uri(location) }
    };

    private static HttpResponseMessage Content(byte[] zip, bool chunked = false)
    {
        var body = new ByteArrayContent(zip);
        if (chunked) body.Headers.ContentLength = null;
        return new(HttpStatusCode.OK) { Content = body };
    }

    private static HttpResponseMessage Metadata(UpdateRelease release) => new(HttpStatusCode.OK)
    {
        Headers = { ETag = new("\"cached\"") },
        Content = new StringContent(JsonSerializer.Serialize(new
        {
            tag_name = release.Tag, draft = false, prerelease = false,
            assets = new[] { new { name = release.PackageName, size = release.PackageBytes,
                digest = "sha256:" + release.PackageSha256, state = "uploaded" } }
        }))
    };

    private static async Task CheckInstallAsync(UpdateRelease release)
    {
        // Program sets MSA_DATA to a fresh layout test directory. Preserve the other UI checks' state.
        if (Environment.GetEnvironmentVariable("MSA_DATA") != Worker.UserFolder)
            throw new InvalidOperationException("Update checks require an isolated layout data directory.");
        var path = Path.Combine(Worker.UserFolder, "update-check.json");
        var saved = File.Exists(path) ? File.ReadAllBytes(path) : null;
        try
        {
            if (saved != null) File.Delete(path);
            var check = new UpdateChecker();
            bool autoInstall = false;
            check.PropertyChanged += (_, _) => autoInstall |= check.IsInstalling;
            var initial = new Stub(_ => Metadata(release));
            using var first = new HttpClient(initial);
            await check.CheckAsync(first, automatic: true);
            if (!check.CanInstall || autoInstall || !initial.Requests.SequenceEqual([GitHubUpdateSource.Endpoint]))
                throw new InvalidOperationException("Automatic check should only load release metadata.");

            int prepared = 0;
            Task Prepare(UpdateRelease current, IProgress<string> progress, CancellationToken token)
            {
                prepared++;
                if (current != release) throw new InvalidOperationException("Prepared the wrong release.");
                return Task.CompletedTask;
            }

            // Even on restart, a valid cached release and ETag do not authorize installation.
            const string next = "v123.4.5";
            foreach (var reply in new Func<int, HttpResponseMessage>[]
            {
                _ => Metadata(release with { Tag = next, PackageName = UpdateChecker.ExpectedPackageName(next) }),
                _ => Metadata(release with { PackageSha256 = new string('0', 64) }),
                _ => Metadata(release with { PackageBytes = release.PackageBytes + 1 }),
                _ => Metadata(release with { PackageSha256 = null }),
                _ => new(HttpStatusCode.NotModified), _ => throw new HttpRequestException("offline")
            })
            {
                var stale = new UpdateChecker();
                var stub = new Stub(reply);
                using var http = new HttpClient(stub);
                if (!stale.CanInstall || await stale.InstallAsync(Prepare, http) || prepared != 0 ||
                    stale.IsInstalling || !stale.CanCheck || stub.Conditional ||
                    !stub.Requests.SequenceEqual([GitHubUpdateSource.Endpoint]))
                    throw new InvalidOperationException("Missing unconditional recheck or stale package authorized.");
            }

            var fresh = new Stub(_ => Metadata(release));
            using var client = new HttpClient(fresh);
            var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var pending = check.InstallAsync((current, progress, token) =>
            {
                prepared++;
                entered.SetResult();
                return Task.Delay(Timeout.Infinite, token);
            }, client);
            await entered.Task.WaitAsync(TimeSpan.FromSeconds(5));
            if (!check.IsInstalling || check.CanCheck || check.CanVerify || !check.CanActOnRelease ||
                await check.InstallAsync(Prepare, client) || prepared != 1 || fresh.Requests.Count != 1)
                throw new InvalidOperationException("Duplicate install escaped the active request guard.");
            check.CancelInstall();
            if (await pending.WaitAsync(TimeSpan.FromSeconds(5)) || check.IsInstalling ||
                !check.CanInstall || !check.CanActOnRelease || !check.CanCheck || !check.CanVerify)
                throw new InvalidOperationException("Cancelled install did not restore update actions.");
            if (!await check.InstallAsync(Prepare, client) || prepared != 2 || fresh.Conditional ||
                !fresh.Requests.SequenceEqual([GitHubUpdateSource.Endpoint, GitHubUpdateSource.Endpoint]))
                throw new InvalidOperationException("Retry should prepare exactly once after a new official check.");
        }
        finally
        {
            if (saved == null) File.Delete(path);
            else File.WriteAllBytes(path, saved);
        }
    }

    public static async Task Run()
    {
        var version = FileVersionInfo.GetVersionInfo(typeof(UpdateDownloadChecks).Assembly.Location);
        var tag = $"v{version.FileMajorPart}.{version.FileMinorPart}.{version.FileBuildPart}";
        var full = Package(extra: "docs/说明.md");
        var release = Release(full, tag);
        if (!UpdateDownload.Supports(release))
            throw new InvalidOperationException($"Expected a newer versioned local PE fixture ({tag}).");
        await Task.Run(() => CheckInstallAsync(release)).ConfigureAwait(false);
        foreach (var bad in new[]
        {
            release with { Source = "mirror" }, release with { UpdateType = "incremental" },
            release with { PackageName = "other.zip" }, release with { PackageBytes = null },
            release with { PackageBytes = 0 }, release with { PackageBytes = 2_147_483_649 },
            release with { PackageSha256 = null }, release with { PackageSha256 = "bad digest" },
            Release(full, $"v{UpdateChecker.Current}"), Release(full, "v0.0.0"), Release(full, "v3.0.0-beta")
        })
            if (UpdateDownload.Supports(bad)) throw new InvalidOperationException("Untrusted release metadata accepted.");

        var temp = Directory.CreateTempSubdirectory("MSA-update-checks-");
        var staging = Path.Combine(temp.FullName, "staging");
        try
        {
            async Task Reject(UpdateRelease candidate, Func<int, HttpResponseMessage> reply, int calls = 1,
                CancellationToken token = default, IProgress<string>? progress = null)
            {
                var stub = new Stub(reply);
                using var http = new HttpClient(stub);
                try
                {
                    await UpdateDownload.PrepareAsync(candidate, staging, progress, token, http).ConfigureAwait(false);
                    throw new InvalidOperationException("Invalid or cancelled download was staged.");
                }
                catch (OperationCanceledException) when (token.IsCancellationRequested) { }
                catch (Exception ex) when (!token.IsCancellationRequested && ex is InvalidDataException or HttpRequestException) { }
                if (stub.Requests.Count != calls || temp.EnumerateFileSystemInfos().Any())
                    throw new InvalidOperationException("Unsafe request sent or partial update left behind.");
            }

            await Reject(release with { PackageSha256 = null }, _ => Content(full), 0).ConfigureAwait(false);
            foreach (var location in new[] { "http://github.com/path", "https://github.com.example.org/data",
                "https://release-assets.githubusercontent.com:444/test", "https://name@github.com/data" })
                await Reject(release, _ => Redirect(location)).ConfigureAwait(false);
            await Reject(release, _ => Redirect("https://github.com/loop"), 6).ConfigureAwait(false);
            await Reject(release, _ => new(HttpStatusCode.PartialContent)).ConfigureAwait(false);
            await Reject(release with { PackageSha256 = new string('0', 64) }, _ => Content(full)).ConfigureAwait(false);
            await Reject(release with { PackageBytes = full.Length + 1 }, _ => Content(full)).ConfigureAwait(false);
            foreach (int delta in new[] { -1, 1 })
                await Reject(release with { PackageBytes = full.Length + delta }, _ => Content(full, chunked: true))
                    .ConfigureAwait(false);
            await Reject(Release(full, $"v{version.FileMajorPart + 1}.0.0"), _ => Content(full)).ConfigureAwait(false);

            // Raise the last central-directory entry's declared size just below 4 GiB.
            // The aggregate must be rejected before extraction, without allocating a large fixture.
            var oversized = (byte[])full.Clone();
            int lastEntry = oversized.AsSpan().LastIndexOf("PK\u0001\u0002"u8);
            BinaryPrimitives.WriteUInt32LittleEndian(oversized.AsSpan(lastEntry + 24), uint.MaxValue - 1);
            var expansion = new List<string>();
            await Reject(Release(oversized, tag), _ => Content(oversized), progress: new Feedback(expansion.Add))
                .ConfigureAwait(false);
            if (expansion.Any(message => message.Contains("解压")))
                throw new InvalidOperationException("Oversized archive reached extraction.");
            foreach (var bad in new[]
            {
                Package(engine: false), Package(extra: "changes.json"), Package(extra: "USER/settings.json"),
                Package("MaaSilverPalace/", "MaaSilverPalace/user/settings.json"),
                Package("MaaSilverPalace/", "outside.dll"), Package(extra: "user. /settings.json"),
                Package(extra: "MaaSilverPalace.EXE"), Package(extra: "../outside.dll"),
                Package(extra: @"dir\..\outside.dll"), Package(extra: "CON.txt"), Package(extra: "file:stream"),
                Package(extra: "link", attributes: unchecked((int)0xa1ff0000)),
                Package(extra: "link", attributes: (int)FileAttributes.ReparsePoint), new byte[] { 1, 2 }
            })
                await Reject(Release(bad, tag), _ => Content(bad)).ConfigureAwait(false);

            using var cancel = new CancellationTokenSource();
            var stop = new Feedback(message => { if (message.Contains("100%")) cancel.Cancel(); });
            await Reject(release, _ => Content(full), token: cancel.Token, progress: stop).ConfigureAwait(false);
            await Reject(release, _ => Content(full), 0, cancel.Token).ConfigureAwait(false);
            using var unpack = new CancellationTokenSource();
            var stopUnpacking = new Feedback(message => { if (message.Contains("解压")) unpack.Cancel(); });
            await Reject(release, _ => Content(full), token: unpack.Token, progress: stopUnpacking).ConfigureAwait(false);

            foreach (string prefix in new[] { "", "MaaSilverPalace/" })
            {
                var zip = prefix.Length == 0 ? full : Package(prefix, prefix + "docs/说明.md");
                var messages = new List<string>();
                const string cdn = "https://release-assets.githubusercontent.com/asset";
                var stub = new Stub(n => n == 1 ? Redirect(cdn) : Content(zip));
                using var http = new HttpClient(stub);
                await UpdateDownload.PrepareAsync(Release(zip, tag), staging, new Feedback(messages.Add), default, http)
                    .ConfigureAwait(false);
                var expected = $"https://github.com/{GitHubUpdateSource.Repo}/releases/download/{tag}/{release.PackageName}";
                if (!stub.Requests.SequenceEqual([expected, cdn]) || !messages.Any(s => s.Contains("100%")) ||
                    temp.EnumerateFileSystemInfos().Count() != 1 || !File.Exists(Path.Combine(staging, "MaaSilverPalace.exe")) ||
                    !File.Exists(Path.Combine(staging, "engine", "MaaSilverPalace.Engine.exe")) ||
                    !File.Exists(Path.Combine(staging, "docs", "说明.md")))
                    throw new InvalidOperationException("Verified full package was not staged correctly.");
                try
                {
                    await UpdateDownload.PrepareAsync(release, staging, null, default, http).ConfigureAwait(false);
                    throw new InvalidOperationException("Reused an existing staging directory.");
                }
                catch (IOException) { }
                if (stub.Requests.Count != 2 || !File.Exists(Path.Combine(staging, "docs", "说明.md")))
                    throw new InvalidOperationException("Existing directory touched when staging another package.");
                Directory.Delete(staging, recursive: true);
            }
        }
        finally { temp.Delete(recursive: true); }
    }
}
