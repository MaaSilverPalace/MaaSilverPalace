using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Channels;
using System.Windows;
using System.Windows.Threading;

namespace MSA;

/// <summary>Sanitizes text before it is stored or exported. Structured exports also use field allowlists.</summary>
public static class DiagnosticPrivacy
{
    private static readonly TimeSpan PatternTimeout = TimeSpan.FromMilliseconds(100);
    private static readonly Regex SensitiveValue = new(
        "([\"']?(?:cdk|access[_-]?token|refresh[_-]?token|id[_-]?token|token|api[_-]?key|apikey|client[_-]?secret|secret|password|passwd|pwd|authorization|cookie|private[_-]?key)[\"']?\\s*[:=]\\s*)([\"']?)([^\"'\\r\\n,;&}]+)\\2",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, PatternTimeout);
    private static readonly Regex Bearer = new(
        @"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, PatternTimeout);
    private static readonly Regex KnownToken = new(
        @"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b",
        RegexOptions.CultureInvariant, PatternTimeout);
    private static readonly Regex WindowsProfile = new(
        @"(?i)(?<![A-Za-z0-9])[A-Za-z]:[\\/]{1,2}Users[\\/]{1,2}[^\\/\s""'<>|:*?]+",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, PatternTimeout);
    private static readonly Regex UnixProfile = new(
        @"(?i)(?<![A-Za-z0-9])/(?:home|Users)/[^/\s""']+",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, PatternTimeout);

    private readonly record struct Paths(string Root, string Profile, string? Home, string Temp, string WorkingDirectory);
    private sealed record PathRules(Paths Paths, (Regex Pattern, string Label)[] Rules);
    private static volatile PathRules? cachedPaths;

    private static (Regex Pattern, string Label)[] GetPathRules(string root)
    {
        // A log line used to rebuild all path variants and evict the static
        // regex cache. Keep one immutable set, never the text being redacted.
        var paths = new Paths(root, Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
            Environment.GetEnvironmentVariable("HOME"), Path.GetTempPath(), Environment.CurrentDirectory);
        if (cachedPaths is { } cached && cached.Paths == paths) return cached.Rules;

        var replacements = new Dictionary<string, string>(StringComparer.Ordinal);
        AddReplacements(replacements, paths.Root, "<DATA>");
        AddReplacements(replacements, paths.Profile, "<USER>");
        AddReplacements(replacements, paths.Home, "<USER>");
        AddReplacements(replacements, Worker.Root, "<APP>");
        AddReplacements(replacements, AppContext.BaseDirectory, "<APP>");
        AddReplacements(replacements, paths.Temp, "<TEMP>");
        var rules = replacements.OrderByDescending(pair => pair.Key.Length)
            .Select(pair => (new Regex(Regex.Escape(pair.Key),
                RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, PatternTimeout), pair.Value)).ToArray();
        cachedPaths = new(paths, rules);
        return rules;
    }

    public static string Redact(string? text, string? root = null)
    {
        if (string.IsNullOrEmpty(text)) return text ?? "";
        string value = text;
        try
        {
            foreach (var (pattern, label) in GetPathRules(root ?? Worker.UserFolder))
                value = pattern.Replace(value, label);
            string machine = Environment.MachineName;
            if (machine.Length >= 4)
                value = Regex.Replace(value, Regex.Escape(machine), "<MACHINE>", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, PatternTimeout);
            value = WindowsProfile.Replace(value, "<USER>");
            value = UnixProfile.Replace(value, "<USER>");
            value = Bearer.Replace(value, "$1 <REDACTED>");
            value = KnownToken.Replace(value, "<REDACTED>");
            value = SensitiveValue.Replace(value, match => match.Groups[1].Value + match.Groups[2].Value + "<REDACTED>" + match.Groups[2].Value);
        }
        catch (RegexMatchTimeoutException)
        {
            // A hostile or pathological long line must not take down logging. Do not
            // fall back to returning a line that may still contain the matched secret.
            return "<REDACTION_TIMEOUT>";
        }
        return value;
    }

    private static void AddReplacements(Dictionary<string, string> map, string? raw, string label)
    {
        if (string.IsNullOrWhiteSpace(raw)) return;
        var paths = new HashSet<string>(StringComparer.Ordinal) { raw, raw.TrimEnd('\\', '/') };
        try { paths.Add(Path.GetFullPath(raw).TrimEnd('\\', '/')); } catch { }
        foreach (var path in paths)
        {
            if (path.Trim('\\', '/').Length < 3) continue;
            map.TryAdd(path, label);
            foreach (var variant in new[] { path.Replace('\\', '/'), path.Replace("\\", "\\\\"), path.Replace("\\", "\\/") })
                if (variant.Length >= 3) map.TryAdd(variant, label);
            try
            {
                string uri = new Uri(path).AbsoluteUri;
                map.TryAdd(uri, label);
                map.TryAdd(uri.Replace("%3A", ":"), label);
            }
            catch (UriFormatException) { }
        }
    }

    /// <summary>UTF-8 byte cap, without cutting through a multibyte character.</summary>
    public static string ClampUtf8(string? text, int maxBytes, bool keepTail = false)
    {
        string value = text ?? "";
        if (maxBytes <= 0) return "";
        byte[] raw = Encoding.UTF8.GetBytes(value);
        if (raw.Length <= maxBytes) return value;
        if (!keepTail) return Encoding.UTF8.GetString(raw, 0, SafePrefixLength(raw, maxBytes));
        int start = raw.Length - maxBytes;
        while (start < raw.Length && (raw[start] & 0xC0) == 0x80) start++;
        return Encoding.UTF8.GetString(raw, start, raw.Length - start);
    }

    internal static int SafePrefixLength(byte[] raw, int length)
    {
        int end = Math.Min(length, raw.Length);
        while (end > 0 && end < raw.Length && (raw[end] & 0xC0) == 0x80) end--;
        return end;
    }

    public static string Summary(string? text, int maxBytes = 512) =>
        ClampUtf8(Redact(text), maxBytes).Replace('\r', ' ').Replace('\n', ' ').Trim();
}

/// <summary>Hard-capped, cross-process serialized append to a diagnostic log.</summary>
public static class DiagnosticLogFile
{
    public const int MaxFileBytes = 1024 * 1024;
    public const int DefaultLockTimeoutMs = 50;
    public const int MaxQueuedRecords = 2048;
    public const int MaxRecordBytes = 256 * 1024;

    public static string FormatRecord(string level, string text, DateTimeOffset? timestamp = null)
    {
        string stamp = (timestamp ?? DateTimeOffset.Now).ToString("yyyy-MM-dd'T'HH:mm:ss.fffzzz", CultureInfo.InvariantCulture);
        return $"{stamp} [{level}] {text}\n";
    }

    public static bool Append(
        string root, string filename, string text, int maxBytes = MaxFileBytes, int timeoutMs = DefaultLockTimeoutMs)
    {
        try
        {
            if (maxBytes < 256 || filename.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0) return false;
            root = Path.GetFullPath(root);
            string logs = Path.Combine(root, "logs");
            string locks = Path.Combine(root, ".locks");
            Directory.CreateDirectory(logs);
            Directory.CreateDirectory(locks);
            byte[] original = Encoding.UTF8.GetBytes(text);
            byte[] data = original.Length <= maxBytes ? original : FitRecord(original, maxBytes);
            using var gate = Acquire(Path.Combine(locks, filename + ".lock"), timeoutMs);
            if (gate == null) return false;
            string target = Path.Combine(logs, filename);
            string old = target + ".1";
            FileInfo current = new(target);
            long size = current.Exists ? current.Length : 0;
            if (size > 0 && size + data.Length > maxBytes)
            {
                try
                {
                    File.Move(target, old, overwrite: true);
                    size = 0;
                    try { TrimOversizedHistory(old, maxBytes); }
                    catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
                    {
                        try { File.Delete(old); } catch (Exception) { }
                    }
                }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
                {
                    // Keeping the quota is more important than appending while a reader
                    // temporarily prevents rotation. A later record tries rotation again.
                    if (size + data.Length > maxBytes) return false;
                }
            }
            using var stream = new FileStream(target, FileMode.Append, FileAccess.Write, FileShare.Read, 4096, FileOptions.None);
            stream.Write(data);
            stream.Flush();
            return true;
        }
        catch (Exception)
        {
            // File logging is best effort and must never break a control operation.
            return false;
        }
    }

    private static void TrimOversizedHistory(string path, int limit)
    {
        using var stream = new FileStream(path, FileMode.Open, FileAccess.ReadWrite, FileShare.Read, 4096, FileOptions.None);
        if (stream.Length <= limit) return;
        stream.Seek(stream.Length - limit, SeekOrigin.Begin);
        byte[] tail = new byte[limit];
        stream.ReadExactly(tail);
        int start = 0;
        while (start < tail.Length && (tail[start] & 0xC0) == 0x80) start++;
        int newline = Array.IndexOf(tail, (byte)'\n', start);
        if (newline >= 0 && newline + 1 < tail.Length) start = newline + 1;
        stream.Seek(0, SeekOrigin.Begin);
        stream.Write(tail, start, tail.Length - start);
        stream.SetLength(tail.Length - start);
        stream.Flush();
    }

    private static FileStream? Acquire(string path, int timeoutMs)
    {
        var watch = System.Diagnostics.Stopwatch.StartNew();
        while (true)
        {
            try { return new FileStream(path, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None, 1, FileOptions.None); }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                if (watch.ElapsedMilliseconds >= Math.Max(0, timeoutMs)) return null;
                Thread.Sleep(4);
            }
            catch (Exception) { return null; }
        }
    }

    private static byte[] FitRecord(byte[] raw, int maximum)
    {
        byte[] marker = Encoding.UTF8.GetBytes($"\n… [已截断，原始记录 {raw.Length} 字节] …\n");
        if (marker.Length + 64 >= maximum) return Encoding.UTF8.GetBytes(Encoding.UTF8.GetString(raw, 0, DiagnosticPrivacy.SafePrefixLength(raw, maximum)));
        int budget = maximum - marker.Length;
        int headLength = DiagnosticPrivacy.SafePrefixLength(raw, Math.Min(raw.Length, budget / 3));
        int tailStart = raw.Length - (budget - headLength);
        while (tailStart < raw.Length && (raw[tailStart] & 0xC0) == 0x80) tailStart++;
        byte[] head = raw[..headLength];
        byte[] tail = raw[tailStart..];
        if (head.Length + marker.Length + tail.Length > maximum)
            tail = tail[..Math.Max(0, maximum - head.Length - marker.Length)];
        return [.. head, .. marker, .. tail];
    }
}

/// <summary>Desktop diagnostics queue and the three managed crash hooks.</summary>
public static class DiagnosticLog
{
    private static readonly Channel<string> Pending = Channel.CreateBounded<string>(new BoundedChannelOptions(DiagnosticLogFile.MaxQueuedRecords)
    {
        FullMode = BoundedChannelFullMode.DropOldest,
        SingleReader = false,
        SingleWriter = false,
        AllowSynchronousContinuations = false
    });
    private static int started;
    private static int attached;

    public static void Attach(Application app)
    {
        if (Interlocked.Exchange(ref attached, 1) != 0) return;
        app.DispatcherUnhandledException += (_, e) => Emergency("桌面界面未处理异常", e.Exception);
        AppDomain.CurrentDomain.UnhandledException += (_, e) => Emergency(
            e.IsTerminating ? "桌面进程未处理异常 · 即将退出" : "桌面进程未处理异常",
            e.ExceptionObject as Exception,
            e.ExceptionObject is Exception ? null : e.ExceptionObject?.ToString());
        TaskScheduler.UnobservedTaskException += (_, e) =>
        {
            Emergency("后台任务未观察异常", e.Exception);
            e.SetObserved();
        };
    }

    public static void Write(string text, string type = "info")
    {
        try
        {
            string level = type switch { "error" => "ERROR", "warning" => "WARN", _ => "INFO" };
            Enqueue(level, text);
        }
        catch (Exception) { }
    }

    public static void Warn(string text) => Write(text, "warning");
    public static void Error(string text) => Write(text, "error");

    private static void Enqueue(string level, string? text)
    {
        try
        {
            string safe = DiagnosticPrivacy.Redact(text ?? "", Worker.UserFolder);
            string record = DiagnosticPrivacy.ClampUtf8(DiagnosticLogFile.FormatRecord(level, safe), DiagnosticLogFile.MaxRecordBytes);
            if (!record.EndsWith('\n')) record += "\n";
            EnsureWorker();
            Pending.Writer.TryWrite(record);
        }
        catch (Exception) { }
    }

    private static void EnsureWorker()
    {
        if (Interlocked.Exchange(ref started, 1) != 0) return;
        _ = Task.Run(async () =>
        {
            try
            {
                while (await Pending.Reader.WaitToReadAsync().ConfigureAwait(false))
                    while (Pending.Reader.TryRead(out var record))
                        DiagnosticLogFile.Append(Worker.UserFolder, "desktop.log", record);
            }
            catch (Exception) { }
        });
    }

    private static void Emergency(string source, Exception? error, string? detail = null)
    {
        try
        {
            // Pull queued records directly rather than waiting for the background
            // consumer on a UI thread that is about to terminate.
            for (int i = 0; i < 64 && Pending.Reader.TryRead(out var queued); i++)
                DiagnosticLogFile.Append(Worker.UserFolder, "desktop.log", queued, timeoutMs: 20);
            string body = detail ?? error?.ToString() ?? "未知异常";
            string safe = DiagnosticPrivacy.Redact($"{source}\n{body}", Worker.UserFolder);
            string record = DiagnosticPrivacy.ClampUtf8(DiagnosticLogFile.FormatRecord("ERROR", safe), DiagnosticLogFile.MaxRecordBytes);
            if (!record.EndsWith('\n')) record += "\n";
            DiagnosticLogFile.Append(Worker.UserFolder, "desktop.log", record);
        }
        catch (Exception) { }
    }

    /// <summary>Best-effort drain for a normal window exit. No task input waits on this.</summary>
    public static void FlushPending(int limit = 128)
    {
        try
        {
            for (int i = 0; i < limit && Pending.Reader.TryRead(out var record); i++)
                DiagnosticLogFile.Append(Worker.UserFolder, "desktop.log", record, timeoutMs: 20);
        }
        catch (Exception) { }
    }
}
