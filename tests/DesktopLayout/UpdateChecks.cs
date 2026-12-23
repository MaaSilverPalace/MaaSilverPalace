using System.IO;
using System.Net;
using System.Net.Http;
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

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            if (request.RequestUri?.AbsoluteUri != "https://api.github.com/repos/MaaSilverPalace/MaaSilverPalace/releases/latest" ||
                request.Method != HttpMethod.Get || request.Headers.UserAgent.Count == 0 || request.Headers.Authorization != null)
                throw new InvalidOperationException("Invalid public update request.");
            Calls++;
            Conditional = request.Headers.IfNoneMatch.Any(e=>e.Tag=="\"test\"");
            if (Failure != null) throw Failure;
            var response = new HttpResponseMessage(Status) { Content = new StringContent(Body) };
            response.Headers.ETag = new("\"test\"");
            return Task.FromResult(response);
        }
    }

    private static string Release(string tag, bool draft=false, bool prerelease=false) =>
        JsonSerializer.Serialize(new { tag_name=tag, draft, prerelease, html_url="https://example.invalid/" });

    public static void Offline(UpdateChecker updates)
    {
        var stub = new Stub();
        using var http = new HttpClient(stub);
        void Check() => updates.CheckAsync(http).GetAwaiter().GetResult();
        var current = UpdateChecker.Current;
        var newer = $"v{current.Major}.{current.Minor}.{current.Build+10}";
        foreach (var body in new[]{Release(newer,true),Release(newer,false,true),Release(newer+"-rc1"),
                                   Release("v1.2.3/other"),"{}","not-json"})
        {
            stub.Body=body;
            Check();
            if (updates.Available || updates.Status.Contains("已是最新版"))
                throw new InvalidOperationException("Unverified release was accepted.");
        }
        foreach (var tag in new[]{"v0.0.0",$"v{current}"})
        {
            stub.Body=Release(tag);
            Check();
            if (updates.Available || !updates.Status.Contains("已是最新版"))
                throw new InvalidOperationException("Same or older release should not prompt.");
        }
        foreach (var status in new[]{HttpStatusCode.NotFound,HttpStatusCode.TooManyRequests,HttpStatusCode.Forbidden})
        {
            stub.Status=status;
            Check();
            if (updates.Status.Contains("已是最新版")) throw new InvalidOperationException("HTTP failure hidden.");
        }
        stub.Failure=new HttpRequestException();
        Check();
        if (!updates.Status.Contains("网络")) throw new InvalidOperationException("Missing offline feedback.");
        stub.Failure=new TaskCanceledException();
        Check();
        if (!updates.Status.Contains("超时")) throw new InvalidOperationException("Missing timeout feedback.");
        stub.Failure=null;
        stub.Status=HttpStatusCode.OK;
        stub.Body=Release(newer);
        Check();
        if (!updates.Available || updates.ReleaseUrl != $"https://github.com/MaaSilverPalace/MaaSilverPalace/releases/tag/{newer}")
            throw new InvalidOperationException("Wrong release URL or version comparison.");
        var calls=stub.Calls;
        var restored=new UpdateChecker();
        stub.Status=HttpStatusCode.NotModified;
        restored.CheckAsync(http).GetAwaiter().GetResult();
        if (stub.Calls!=calls+1 || !stub.Conditional || !restored.Available || !restored.Status.Contains("上次检查"))
            throw new InvalidOperationException("An immediate restart must recheck the cached release.");
        restored.CheckAsync(http).GetAwaiter().GetResult();
        if (stub.Calls!=calls+2 || !stub.Conditional || !restored.Available)
            throw new InvalidOperationException("Manual conditional request failed.");
        var path=Path.Combine(Worker.UserFolder,"update-check.json");
        File.WriteAllText(path,"{");
        var corrupt=new UpdateChecker();
        corrupt.CheckAsync(http).GetAwaiter().GetResult();
        if (corrupt.Available || stub.Conditional || stub.Calls!=calls+3)
            throw new InvalidOperationException("Corrupt cache was trusted.");
    }

    public static void Reset(UpdateChecker updates)
    {
        using var http=new HttpClient(new Stub {Body=Release($"v{UpdateChecker.Current}")});
        updates.CheckAsync(http).GetAwaiter().GetResult();
    }

    public static async Task Live()
    {
        var updates = new UpdateChecker();
        await updates.CheckAsync();
        Console.WriteLine($"{updates.VersionLabel} · {updates.Status}");
        if (!updates.Status.Contains("上次检查")) throw new InvalidOperationException("No GitHub release response.");
    }
}
