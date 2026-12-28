using System.Buffers.Binary;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;

namespace MSA;

/// <summary>Environment summary included in the archive and the feedback form.</summary>
public sealed record DiagnosticEnvironment(
    string AppVersion, string Os, string DotNet, string Platform, string PlatformLabel,
    string Resolution, string RecognitionStatus, string LastErrorSummary)
{
    public static DiagnosticEnvironment Capture(Workspace vm, string? lastError = null)
    {
        string version = typeof(Workspace).Assembly.GetName().Version?.ToString(3) ?? "unknown";
        string error = !string.IsNullOrWhiteSpace(lastError) ? lastError : vm.LastErrorSummary;
        return new(version, RuntimeInformation.OSDescription, RuntimeInformation.FrameworkDescription,
            vm.IsPc ? "pc" : "android", vm.PlatformLabel, vm.Resolution, vm.RecognitionStatus, error);
    }
}

/// <summary>
/// Only these primitive settings leave the application. Never serialize a settings
/// or task-options object here: adding a credential field there must not export it.
/// </summary>
public sealed class DiagnosticPreferences
{
    private static readonly HashSet<string> TaskIds = new(StringComparer.Ordinal)
    {
        "enter", "mail", "sign", "estate", "battle", "roam", "warrant", "gift", "coffee", "resources", "exit", "practice", "activity"
    };
    private static readonly HashSet<string> EventIds = new(StringComparer.Ordinal) { "fortnight", "opening" };
    private static readonly HashSet<string> WarrantTabs = new(StringComparer.Ordinal) { "day", "week", "season" };
    private static readonly HashSet<string> PracticeModes = PracticeSettings.Modes.Select(m=>m.Id).ToHashSet(StringComparer.Ordinal);
    private static readonly HashSet<string> Rewards = new(StringComparer.Ordinal) { "auto", "single", "double" };
    private static readonly HashSet<string> DailyStages = new(Workspace.PcSingleStages, StringComparer.Ordinal);

    public bool AutoLaunch { get; init; }
    public int TimeoutSeconds { get; init; }
    public string[] TaskOrder { get; init; } = [];
    public string[] SelectedQueue { get; init; } = [];
    public AutomationTiming Timing { get; init; } = new();
    public bool FastCapture { get; init; } = true;
    public bool Animations { get; init; } = true;
    public bool ShowDebugTools { get; init; }
    public bool CloseAfterRun { get; init; }
    public bool AutoCheckUpdates { get; init; } = true;
    public bool RestartAfterUpdate { get; init; } = true;
    public bool SidebarCollapsed { get; init; }
    public bool ClaimMail { get; init; } = true;
    public bool ClaimSign { get; init; } = true;
    public bool ClaimEstate { get; init; } = true;
    public bool ClaimWarrant { get; init; }
    public bool ClaimLevels { get; init; }
    public string[] Events { get; init; } = [];
    public string[] WarrantTabsEnabled { get; init; } = [];
    public int Presses { get; init; } = 8;
    public int HoldMs { get; init; } = 65;
    public int IntervalMs { get; init; } = 500;
    public string PracticeMode { get; init; } = PracticeSettings.DefaultMode;
    public int PracticeSeconds { get; init; } = PracticeSettings.DefaultSeconds;
    public string Reward { get; init; } = "auto";
    public int Reserve { get; init; }
    public int BurstMs { get; init; } = 650;
    public int Rounds { get; init; } = 1;
    public int Tier { get; init; }
    public int Cap { get; init; }
    public bool Refill { get; init; }
    public int RefillLimit { get; init; } = 1;
    public string DailyStage { get; init; } = "";
    public int DailyTier { get; init; }
    public string DailyMode { get; init; } = "";
    public int CoffeeReserve { get; init; }
    public int PlatformIndex { get; init; }
    public int StartupTrigger { get; init; }
    public int StartupTimeout { get; init; }
    public bool PcOnOpen { get; init; }
    public string EmulatorExecutable { get; init; } = "";
    public string LauncherExecutable { get; init; } = "";

    public static DiagnosticPreferences Capture(Workspace vm)
    {
        TaskOptions options = vm.Options;
        return new()
        {
            AutoLaunch = vm.AutoLaunch, TimeoutSeconds = vm.TimeoutSeconds,
            TaskOrder = vm.TaskOrder, SelectedQueue = vm.SelectedQueue,
            Timing = new() { PageSeconds = vm.Timing.PageSeconds, PollMs = vm.Timing.PollMs, PostTapMs = vm.Timing.PostTapMs },
            FastCapture = vm.FastCapture, Animations = vm.Animations, ShowDebugTools = vm.ShowDebugTools,
            CloseAfterRun = vm.CloseAfterRun, AutoCheckUpdates = vm.AutoCheckUpdates,
            RestartAfterUpdate = vm.RestartAfterUpdate, SidebarCollapsed = vm.SidebarCollapsed,
            ClaimMail = options.ClaimMail, ClaimSign = options.ClaimSign, ClaimEstate = options.ClaimEstate,
            ClaimWarrant = options.ClaimWarrant, ClaimLevels = options.ClaimLevels,
            Events = options.Events ?? [], WarrantTabsEnabled = options.WarrantTabs ?? [],
            Presses = vm.Practice.Presses, HoldMs = vm.Practice.HoldMs, IntervalMs = vm.Practice.IntervalMs,
            PracticeMode = vm.Practice.Mode, PracticeSeconds = vm.Practice.Seconds, Reward = vm.Practice.Reward,
            Reserve = vm.Practice.Reserve, BurstMs = vm.Practice.BurstMs, Rounds = vm.Practice.Rounds,
            Tier = vm.Practice.Tier, Cap = vm.Practice.Cap, Refill = vm.Practice.Refill, RefillLimit = vm.Practice.RefillLimit,
            DailyStage = vm.DailyStage ?? "", DailyTier = vm.DailyTier, DailyMode = vm.DailyMode ?? "",
            CoffeeReserve = vm.CoffeeReserve,
            PlatformIndex = vm.Startup.Platform, StartupTrigger = vm.Startup.Trigger, StartupTimeout = vm.Startup.Timeout,
            PcOnOpen = vm.Startup.PcOnOpen, EmulatorExecutable = SafeFileName(vm.Startup.ConsolePath),
            LauncherExecutable = SafeFileName(vm.Startup.Launcher)
        };
    }

    internal static DiagnosticPreferences FromSettings(Settings settings, StartupSettings startup)
    {
        AutomationTiming timing = settings.Timing ?? new();
        PracticeSettings practice = settings.Practice ?? new(Rounds: PracticeSettings.MaxRounds);
        TaskOptions options = settings.Options ?? new TaskOptions(true, true, ["fortnight", "opening"]);
        return new()
        {
            AutoLaunch = settings.AutoLaunch, TimeoutSeconds = (Math.Clamp(settings.TimeoutIndex, 0, 3) + 1) * 30,
            TaskOrder = settings.TaskOrder ?? [], SelectedQueue = settings.Selected ?? [],
            Timing = new() { PageSeconds = timing.PageSeconds, PollMs = timing.PollMs, PostTapMs = timing.PostTapMs },
            FastCapture = settings.FastCapture ?? true, Animations = settings.Animations, ShowDebugTools = settings.ShowDebugTools,
            CloseAfterRun = settings.CloseAfterRun, AutoCheckUpdates = settings.AutoCheckUpdates,
            RestartAfterUpdate = settings.RestartAfterUpdate, SidebarCollapsed = settings.SidebarCollapsed,
            ClaimMail = options.ClaimMail, ClaimSign = options.ClaimSign, ClaimEstate = options.ClaimEstate,
            ClaimWarrant = options.ClaimWarrant, ClaimLevels = options.ClaimLevels,
            Events = options.Events ?? [], WarrantTabsEnabled = options.WarrantTabs ?? [],
            Presses = practice.Presses, HoldMs = practice.HoldMs, IntervalMs = practice.IntervalMs,
            PracticeMode = practice.Mode, PracticeSeconds = practice.Seconds, Reward = practice.Reward,
            Reserve = practice.Reserve, BurstMs = practice.BurstMs, Rounds = practice.Rounds,
            Tier = practice.Tier, Cap = practice.Cap, Refill = practice.Refill, RefillLimit = practice.RefillLimit,
            DailyStage = settings.Daily?.Stage ?? "", DailyTier = settings.Daily?.Tier ?? 0, DailyMode = settings.Daily?.Mode ?? "",
            PlatformIndex = startup.Platform, StartupTrigger = startup.Trigger, StartupTimeout = startup.Timeout,
            PcOnOpen = startup.PcOnOpen, EmulatorExecutable = SafeFileName(startup.ConsolePath),
            LauncherExecutable = SafeFileName(startup.Launcher)
        };
    }

    internal object Projection()
    {
        return new
        {
            auto_launch = AutoLaunch, timeout_seconds = TimeoutSeconds,
            task_order = Known(TaskOrder, TaskIds), selected_queue = Known(SelectedQueue, TaskIds),
            timing = new { page_seconds = Timing.PageSeconds, poll_ms = Timing.PollMs, post_tap_ms = Timing.PostTapMs },
            fast_capture = FastCapture, animations = Animations, show_debug_tools = ShowDebugTools,
            close_after_run = CloseAfterRun, auto_check_updates = AutoCheckUpdates,
            restart_after_update = RestartAfterUpdate, sidebar_collapsed = SidebarCollapsed,
            task_options = new
            {
                claim_mail = ClaimMail, claim_sign = ClaimSign, claim_estate = ClaimEstate,
                claim_warrant = ClaimWarrant, claim_levels = ClaimLevels,
                events = Known(Events, EventIds), warrant_tabs = Known(WarrantTabsEnabled, WarrantTabs)
            },
            practice = new
            {
                presses = Presses, hold_ms = HoldMs, interval_ms = IntervalMs,
                mode = KnownChoice(PracticeMode, PracticeModes), seconds = PracticeSeconds,
                reward = KnownChoice(Reward, Rewards), reserve = Reserve, burst_ms = BurstMs,
                rounds = Rounds, tier = Tier, cap = Cap, refill = Refill, refill_limit = RefillLimit
            },
            daily = new { stage = KnownChoice(DailyStage, DailyStages), tier = DailyTier, mode = KnownChoice(DailyMode, PracticeModes) },
            coffee_reserve = CoffeeReserve,
            startup = new
            {
                platform_index = PlatformIndex, trigger = StartupTrigger, timeout_seconds = StartupTimeout,
                pc_on_open = PcOnOpen, emulator_executable = DiagnosticPrivacy.ClampUtf8(DiagnosticPrivacy.Redact(SafeFileName(EmulatorExecutable)), 128),
                launcher_executable = DiagnosticPrivacy.ClampUtf8(DiagnosticPrivacy.Redact(SafeFileName(LauncherExecutable)), 128)
            }
        };
    }

    private static string[] Known(IEnumerable<string>? source, HashSet<string> allowed) =>
        (source ?? []).Where(item => allowed.Contains(item)).Distinct().ToArray();

    private static string KnownChoice(string? value, HashSet<string> allowed) => value != null && allowed.Contains(value) ? value : "unknown";

    private static string SafeFileName(string? path)
    {
        try { return string.IsNullOrWhiteSpace(path) ? "" : Path.GetFileName(path.Trim()); }
        catch (Exception ex) when (ex is ArgumentException or PathTooLongException or NotSupportedException) { return ""; }
    }
}

/// <summary>Builds a sanitized in-memory ZIP from bounded snapshots. It never writes raw OCR or images.</summary>
public static class DiagnosticBundle
{
    public const int MaxSourceBytes = 1024 * 1024;
    public const int MaxUncompressedBytes = 12 * 1024 * 1024;
    private const int MaxJsonlReadBytes = 4 * 1024 * 1024;
    private const int MaxHistoryReadBytes = 16 * 1024 * 1024;
    private static readonly JsonSerializerOptions OutputOptions = new()
    {
        WriteIndented = true, Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
    };
    private static readonly JsonSerializerOptions LineOptions = new()
    {
        WriteIndented = false, Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
    };
    private static readonly string[] TemplateKeys =
    [
        "home_anchor", "close", "bag", "menu", "mail", "events", "warrant_log", "warrant_book", "warrant_close",
        "mail_context", "sign", "sign_take", "start", "battle_exit", "battle_attack", "battle_prize", "practice_title"
    ];
    private static readonly Dictionary<string, (int Width, int Height)> AndroidBuiltin = new()
    {
        ["bag"] = (36, 22), ["battle_attack"] = (82, 80), ["battle_exit"] = (34, 34), ["battle_prize"] = (35, 26),
        ["close"] = (45, 46), ["events"] = (65, 60), ["home_anchor"] = (35, 41), ["mail"] = (43, 32),
        ["mail_context"] = (98, 37), ["menu"] = (43, 27), ["practice_title"] = (188, 24), ["warrant_book"] = (37, 37),
        ["warrant_close"] = (42, 42), ["warrant_log"] = (44, 38)
    };
    private static readonly Dictionary<string, (int Width, int Height)> PcBuiltin = new()
    {
        ["battle_prize"] = (28, 22), ["close"] = (37, 37), ["home_anchor"] = (84, 20),
        ["mail"] = (34, 25), ["mail_context"] = (91, 37)
    };

    public static string SuggestedFileName(DateTimeOffset now) => $"MaaSilverPalace-诊断包-{now:yyyyMMdd-HHmmss}.zip";

    public static byte[] Build(
        string root,
        DiagnosticEnvironment? environment = null,
        IReadOnlyList<Record>? records = null,
        DiagnosticPreferences? preferences = null,
        Record? selected = null,
        DateTimeOffset? now = null)
    {
        root = Path.GetFullPath(root);
        DateTimeOffset stamp = now ?? DateTimeOffset.Now;
        environment ??= new DiagnosticEnvironment(
            typeof(Workspace).Assembly.GetName().Version?.ToString(3) ?? "unknown",
            RuntimeInformation.OSDescription, RuntimeInformation.FrameworkDescription, "unknown", "未知", "未检测", "未检测", "");
        if (preferences == null)
        {
            Settings? settings = ReadJson<Settings>(root, "settings.json", MaxHistoryReadBytes, Workspace.JsonOptions, out _);
            StartupSettings startup = ReadJson<StartupSettings>(root, "startup.json", MaxSourceBytes, Workspace.JsonOptions, out _) ?? new();
            preferences = DiagnosticPreferences.FromSettings(settings ?? new Settings(false, 2, []), startup);
        }

        var sources = new List<(string Name, byte[] Data)>();
        byte[] summary = Serialize(new
        {
            generated_at = stamp.ToString("yyyy-MM-dd'T'HH:mm:sszzz"),
            app_version = Clean(environment.AppVersion, root, 80),
            os = Clean(environment.Os, root, 256), dotnet = Clean(environment.DotNet, root, 160),
            platform = Clean(environment.Platform, root, 40), platform_label = Clean(environment.PlatformLabel, root, 80),
            resolution = Clean(environment.Resolution, root, 80), directml_status = Clean(environment.RecognitionStatus, root, 240),
            last_error_summary = Clean(environment.LastErrorSummary, root, 1024),
            templates = TemplateStatus(root)
        }, pretty: true);
        sources.Add(("summary.json", LimitJson(summary)));
        foreach (string kind in new[] { "desktop", "engine" })
        foreach (string suffix in new[] { ".log", ".log.1" })
            if (ReadLog(root, kind + suffix, root) is { Length: > 0 } log)
                sources.Add(($"logs/{kind}{suffix}", log));
        sources.Add(("recent-history.json", ProjectHistory(root, records, selected)));
        sources.Add(("recent-actions.jsonl", ProjectJsonLines(root, "actions.jsonl", 100, ProjectAction)));
        sources.Add(("recent-observations.jsonl", ProjectJsonLines(root, "observations.jsonl", 200, ProjectObservation)));
        sources.Add(("settings-sanitized.json", LimitJson(Serialize(preferences.Projection(), pretty: true))));

        using var memory = new MemoryStream();
        using (var archive = new ZipArchive(memory, ZipArchiveMode.Create, leaveOpen: true, Encoding.UTF8))
        {
            int total = 0;
            foreach (var source in sources)
            {
                if (source.Data.Length == 0 || source.Data.Length > MaxSourceBytes || total + source.Data.Length > MaxUncompressedBytes) continue;
                var entry = archive.CreateEntry(source.Name, CompressionLevel.Optimal);
                entry.LastWriteTime = stamp;
                using var output = entry.Open();
                output.Write(source.Data);
                total += source.Data.Length;
            }
        }
        return memory.ToArray();
    }

    /// <summary>Atomic final replace with no plaintext diagnostics temp file.</summary>
    public static void SaveAtomically(string destination, byte[] zip)
    {
        string full = Path.GetFullPath(destination);
        string? folder = Path.GetDirectoryName(full);
        if (string.IsNullOrEmpty(folder)) throw new IOException("诊断包输出目录无效。");
        string temporary = Path.Combine(folder, $".{Path.GetFileName(full)}.{Guid.NewGuid():N}.tmp");
        try
        {
            using (var stream = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                stream.Write(zip);
                stream.Flush(flushToDisk: true);
            }
            File.Move(temporary, full, overwrite: true);
        }
        finally
        {
            try { if (File.Exists(temporary)) File.Delete(temporary); } catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
        }
    }

    public static string FormatRunLog(Record record, string? root = null)
    {
        string header = Clean($"{record.Heading} · {record.Outcome} · {record.Duration}", root, 512);
        Entry[] logs = record.Logs ?? [];
        if (logs.Length == 0) return header + Environment.NewLine + "本次运行没有日志。";
        var text = new StringBuilder(header).AppendLine().AppendLine();
        foreach (var entry in logs)
            text.Append(Clean(entry.Time, root, 80)).Append("  ").AppendLine(Clean(entry.Text, root, 16 * 1024));
        return text.ToString();
    }

    public static string FeedbackUrl(DiagnosticEnvironment env, string? root = null)
    {
        string version = Clean(env.AppVersion, root, 80);
        string platform = Clean(env.PlatformLabel, root, 80);
        string error = Clean(env.LastErrorSummary, root, 300).Replace("\r", " ").Replace("\n", " ").Trim();
        if (error.Length == 0) error = "无";
        string body = string.Join('\n',
            "### 问题描述", "<!-- 请描述复现步骤、期望结果和实际结果，并勿附带账号或凭据。 -->", "",
            "### 环境", $"- 助手版本：{version}", $"- 平台：{platform}", $"- 分辨率：{Clean(env.Resolution, root, 80)}",
            $"- DirectML / 识别状态：{Clean(env.RecognitionStatus, root, 240)}", $"- 最近错误摘要：{error}", "",
            "### 诊断包", "请将刚生成的 `MaaSilverPalace-诊断包-*.zip` 拖入此输入框。",
            "导出包已按白名单过滤并脱敏，提交前请再次检查。");
        if (body.Length > 4500) body = body[..4500];
        string title = $"[问题反馈] {version} · {platform}";
        return $"https://github.com/{GitHubUpdateSource.Repo}/issues/new?title={Uri.EscapeDataString(title)}&body={Uri.EscapeDataString(body)}";
    }

    private static byte[] ProjectHistory(string root, IReadOnlyList<Record>? records, Record? selected)
    {
        List<Record> recent;
        if (records != null) recent = records.Where(item => item != null).Take(10).ToList();
        else
        {
            Record[]? saved = ReadJson<Record[]>(root, "history.json", MaxHistoryReadBytes, Workspace.JsonOptions, out _);
            recent = (saved ?? []).Where(item => item != null).Take(10).ToList();
        }
        var output = recent.Select(item => HistoryRecord(item, root, selected)).ToList();
        bool included = output.Any(item => (bool)item["selected"]!);
        if (selected != null && !included) output.Add(HistoryRecord(selected, root, selected));
        byte[] serialized = Serialize(output, pretty: true);
        while (serialized.Length > MaxSourceBytes)
        {
            int drop = output.FindLastIndex(item => !(bool)item["selected"]!);
            if (drop < 0) break;
            output.RemoveAt(drop);
            serialized = Serialize(output, pretty: true);
        }
        return LimitJson(serialized);
    }

    private static Dictionary<string, object?> HistoryRecord(Record record, string root, Record? selected)
    {
        bool isSelected = selected != null && (ReferenceEquals(record, selected) || SameRecord(record, selected));
        var steps = new List<Dictionary<string, object?>>();
        foreach (StepResult step in record.Steps ?? [])
        {
            if (step == null) continue;
            steps.Add(new()
            {
                ["key"] = Clean(step.Key, root, 64), ["label"] = Clean(step.Label, root, 256),
                ["state"] = Clean(step.State, root, 128), ["detail"] = Clean(step.Detail, root, 2048),
                ["status"] = Clean(step.Status, root, 64), ["at"] = step.At?.ToString("o")
            });
        }
        var logs = new List<Dictionary<string, object?>>();
        foreach (Entry entry in (record.Logs ?? []).TakeLast(160))
        {
            if (entry == null) continue;
            logs.Add(new() { ["time"] = Clean(entry.Time, root, 80), ["text"] = Clean(entry.Text, root, 1024) });
        }
        var result = new Dictionary<string, object?>
        {
            ["date"] = Clean(record.Date, root, 80), ["outcome"] = Clean(record.Outcome, root, 128),
            ["duration"] = Clean(record.Duration, root, 80), ["source"] = Clean(record.Source, root, 128),
            ["selected"] = isSelected, ["steps"] = steps, ["logs"] = logs
        };
        byte[] size = Serialize(result, pretty: false);
        while (size.Length > 220 * 1024 && logs.Count > 0)
        {
            logs.RemoveAt(0);
            size = Serialize(result, pretty: false);
        }
        while (size.Length > 220 * 1024 && steps.Count > 0)
        {
            steps.RemoveAt(steps.Count - 1);
            size = Serialize(result, pretty: false);
        }
        return result;
    }

    private static bool SameRecord(Record left, Record right) =>
        left.Date == right.Date && left.Outcome == right.Outcome && left.Duration == right.Duration &&
        left.Source == right.Source && (left.Logs?.Length ?? 0) == (right.Logs?.Length ?? 0);

    private static byte[] ProjectJsonLines(string root, string filename, int take,
        Func<JsonElement, string, Dictionary<string, object?>?> project)
    {
        string path = Path.Combine(root, filename);
        try
        {
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            long start = Math.Max(0, stream.Length - MaxJsonlReadBytes);
            bool partialHead = start > 0;
            stream.Seek(start, SeekOrigin.Begin);
            byte[] raw = new byte[stream.Length - start];
            stream.ReadExactly(raw);
            if (partialHead)
            {
                int newline = Array.IndexOf(raw, (byte)'\n');
                if (newline < 0) return [];
                raw = raw[(newline + 1)..];
            }
            string text = Encoding.UTF8.GetString(raw);
            var rows = new Queue<Dictionary<string, object?>>();
            foreach (string rawLine in text.Split('\n'))
            {
                string line = rawLine.Trim();
                if (line.Length == 0) continue;
                try
                {
                    using var json = JsonDocument.Parse(line);
                    if (json.RootElement.ValueKind != JsonValueKind.Object) continue;
                    var projected = project(json.RootElement, root);
                    if (projected == null) continue;
                    rows.Enqueue(projected);
                    while (rows.Count > take) rows.Dequeue();
                }
                catch (JsonException) { /* torn tail or corrupt historical record: omit */ }
            }
            var lines = rows.Select(row => Serialize(row, pretty: false)).Reverse().ToList();
            var kept = new List<byte[]>();
            int total = 0;
            foreach (byte[] line in lines)
            {
                if (line.Length + 1 > MaxSourceBytes || total + line.Length + 1 > MaxSourceBytes) break;
                kept.Add(line);
                total += line.Length + 1;
            }
            kept.Reverse();
            if (kept.Count == 0) return [];
            using var memory = new MemoryStream(total + 1);
            foreach (byte[] line in kept) { memory.Write(line); memory.WriteByte((byte)'\n'); }
            return memory.ToArray();
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or DecoderFallbackException or ArgumentException) { return []; }
    }

    private static Dictionary<string, object?>? ProjectAction(JsonElement row, string root)
    {
        var result = new Dictionary<string, object?>
        {
            ["at"] = ElementText(row, "at", root, 64),
            ["kind"] = ElementToken(row, "kind"),
            ["state"] = ElementToken(row, "state")
        };
        var before = NumberFields(row, "before");
        var after = NumberFields(row, "after");
        if (before.Count > 0) result["before"] = before;
        if (after.Count > 0) result["after"] = after;
        return result;
    }

    private static Dictionary<string, object?>? ProjectObservation(JsonElement row, string root)
    {
        if (row.ValueKind != JsonValueKind.Object) return null;
        var result = new Dictionary<string, object?>
        {
            ["at"] = ElementText(row, "at", root, 64), ["event"] = ElementToken(row, "event"),
            ["source"] = ElementText(row, "source", root, 80), ["key"] = ElementToken(row, "key"),
            ["mode"] = ElementToken(row, "mode"), ["label"] = ElementText(row, "label", root, 256),
            ["progress"] = ElementText(row, "progress", root, 128), ["amount"] = ElementText(row, "amount", root, 128),
            ["speed"] = ElementText(row, "speed", root, 128), ["seconds"] = ElementLong(row, "seconds"),
            ["reason"] = ElementText(row, "reason", root, 512)
        };
        return result;
    }

    private static string ElementText(JsonElement row, string name, string root, int maxBytes) =>
        Clean(row.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : "", root, maxBytes);

    private static string ElementToken(JsonElement row, string name, int maxBytes = 64)
    {
        string value = row.TryGetProperty(name, out var item) && item.ValueKind == JsonValueKind.String ? item.GetString() ?? "" : "";
        return value.Length <= maxBytes && value.All(ch => char.IsAsciiLetterOrDigit(ch) || ch is '_' or '-') ? value : "other";
    }

    private static long? ElementLong(JsonElement row, string name) =>
        row.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.Number && value.TryGetInt64(out long number) ? number : null;

    private static Dictionary<string, object> NumberFields(JsonElement row, string property)
    {
        var result = new Dictionary<string, object>(StringComparer.Ordinal);
        if (row.TryGetProperty(property, out var value)) CollectNumbers(value, "", result, 0);
        return result;
    }

    private static void CollectNumbers(JsonElement value, string prefix, Dictionary<string, object> output, int depth)
    {
        if (depth > 4 || output.Count >= 64) return;
        if (value.ValueKind == JsonValueKind.Number)
        {
            if (prefix.Length > 0 && value.TryGetInt64(out long integer)) output[prefix] = integer;
            else if (prefix.Length > 0 && value.TryGetDouble(out double number) && double.IsFinite(number)) output[prefix] = number;
            return;
        }
        if (value.ValueKind != JsonValueKind.Object) return;
        foreach (var field in value.EnumerateObject().Take(64))
        {
            string name = field.Name.All(ch => char.IsAsciiLetterOrDigit(ch) || ch == '_') && field.Name.Length <= 48 ? field.Name : "field";
            string path = prefix.Length == 0 ? name : prefix + "." + name;
            CollectNumbers(field.Value, path, output, depth + 1);
        }
    }

    private static Dictionary<string, object?>[] TemplateStatus(string root)
    {
        var rows = new Dictionary<string, object?>[TemplateKeys.Length * 2];
        int index = 0;
        foreach ((string platform, string folder, Dictionary<string, (int Width, int Height)> builtin) in new[]
                 {
                     ("android", "templates", AndroidBuiltin), ("pc", "templates-pc", PcBuiltin)
                 })
        {
            foreach (string icon in TemplateKeys)
            {
                string? source = null;
                int? width = null, height = null;
                if (TryPngSize(Path.Combine(root, folder, icon + ".png"), out int w, out int h) &&
                    File.Exists(Path.Combine(root, folder, icon + ".json")))
                {
                    source = "user"; width = w; height = h;
                }
                else if (builtin.TryGetValue(icon, out var size))
                {
                    source = "builtin"; width = size.Width; height = size.Height;
                }
                rows[index++] = new()
                {
                    ["platform"] = platform, ["icon"] = icon, ["source"] = source ?? "missing",
                    ["width"] = width, ["height"] = height
                };
            }
        }
        return rows;
    }

    private static bool TryPngSize(string path, out int width, out int height)
    {
        width = height = 0;
        try
        {
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            Span<byte> header = stackalloc byte[24];
            if (stream.Read(header) != header.Length || !header[..8].SequenceEqual(new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 })) return false;
            uint w = BinaryPrimitives.ReadUInt32BigEndian(header[16..20]), h = BinaryPrimitives.ReadUInt32BigEndian(header[20..24]);
            if (w == 0 || h == 0 || w > 16384 || h > 16384) return false;
            width = (int)w; height = (int)h; return true;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException) { return false; }
    }

    private static byte[]? ReadLog(string root, string filename, string redactRoot)
    {
        string path = Path.Combine(root, "logs", filename);
        try
        {
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            long start = Math.Max(0, stream.Length - MaxSourceBytes);
            stream.Seek(start, SeekOrigin.Begin);
            byte[] raw = new byte[stream.Length - start];
            stream.ReadExactly(raw);
            if (start > 0)
            {
                int newline = Array.IndexOf(raw, (byte)'\n');
                if (newline < 0) return null;
                raw = raw[(newline + 1)..];
            }
            int end = Array.LastIndexOf(raw, (byte)'\n');
            if (end < 0) return null;
            raw = raw[..(end + 1)];
            int first = 0;
            while (first < raw.Length && (raw[first] & 0xC0) == 0x80) first++;
            string text = Encoding.UTF8.GetString(raw, first, raw.Length - first);
            byte[] data = Encoding.UTF8.GetBytes(DiagnosticPrivacy.Redact(text, redactRoot));
            if (data.Length <= MaxSourceBytes) return data;
            int skip = data.Length - MaxSourceBytes;
            while (skip < data.Length && (data[skip] & 0xC0) == 0x80) skip++;
            int nextLine = Array.IndexOf(data, (byte)'\n', skip);
            if (nextLine >= 0 && nextLine + 1 < data.Length) skip = nextLine + 1;
            return data[skip..];
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException or NotSupportedException) { return null; }
    }

    private static T? ReadJson<T>(string root, string filename, int maxBytes, JsonSerializerOptions options, out bool omitted) where T : class
    {
        omitted = false;
        try
        {
            string path = Path.Combine(root, filename);
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            if (stream.Length > maxBytes) { omitted = true; return null; }
            byte[] data = new byte[stream.Length];
            stream.ReadExactly(data);
            return JsonSerializer.Deserialize<T>(data, options);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException or NotSupportedException or ArgumentException or DecoderFallbackException)
        {
            omitted = true;
            return null;
        }
    }

    private static byte[] Serialize(object value, bool pretty) =>
        JsonSerializer.SerializeToUtf8Bytes(value, pretty ? OutputOptions : LineOptions);

    private static byte[] LimitJson(byte[] data) => data.Length <= MaxSourceBytes ? data : Encoding.UTF8.GetBytes("{\"truncated\":true}\n");

    private static string Clean(string? value, string? root, int maxBytes) =>
        DiagnosticPrivacy.ClampUtf8(DiagnosticPrivacy.Redact(value ?? "", root), maxBytes);
}
