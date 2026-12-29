using System.Collections.ObjectModel;
using System.ComponentModel;
using System.IO;
using System.Runtime.CompilerServices;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace MSA;

public class Bindable : INotifyPropertyChanged
{
    public event PropertyChangedEventHandler? PropertyChanged;
    public void Changed(string name = "") => PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(name));
    protected bool SetValue<T>(ref T storage, T value, [CallerMemberName] string name = "")
    {
        if (EqualityComparer<T>.Default.Equals(storage, value)) return false;
        storage = value;
        Changed(name);
        return true;
    }
}

public record Device(string Serial, string Name)
{
    public string Display => Name + "   ·   " + Serial;
}
public record Entry(string Time, string Text, string Color)
{
    internal const string Error = "#BF493B", Warning = "#AD701D", Success = "#228465", Info = "#667993";
    // Older history only stores the display color, not a separate severity.
    internal int Priority => Color switch { Error => 3, Warning => 2, Success => 1, _ => 0 };
    // null keeps the original line (including old records), "" is for details only.
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Highlight { get; init; }
    [JsonIgnore] public string DisplayText => StepResult.DisplayStatus(Text);
}
public sealed record StageInfo(string Category, string Name, string Material, int? Cost, string Entry)
{
    public string CostText => Cost?.ToString() ?? "待确认";
    public string Availability => Entry == "前往" ? "入口可见" : Entry;
    public string Indicator => Entry == "前往" ? "#1B7964" : "#A36C24";
}
public sealed record Catalogue(string At, string Serial, string Energy, StageInfo[] Items);
public sealed record Observation(string At, string Label, string Progress, string Amount, string Speed,
    string Event, int? Seconds, string Source, string Reason, string Serial)
{
    public string Info => string.Join(" · ", new[] { Label, Progress, Amount, Speed }.Where(v => !string.IsNullOrWhiteSpace(v)));
    public string Elapsed => Seconds.HasValue ? TimeSpan.FromSeconds(Seconds.Value).ToString(@"hh\:mm\:ss") : "—";
}
public record StepResult(string Key, string Label, string State, string Detail, string Status = "", DateTime? At=null)
{
    // Keep the original receipt intact when showing runs from older versions.
    public static string DisplayStatus(string text) => (text ?? "").Replace("仍需处理", "失败").Replace("需处理", "失败");
    [JsonIgnore] public string DisplayState => Status == "manual" ? "需确认" : Skipped ? "已跳过" : DisplayStatus(State);
    [JsonIgnore] public string DisplayDetail => DisplayStatus(FormatDetail(Key, Detail));
    public static string FormatDetail(string key, string detail)
    {
        if (key!="battle" || string.IsNullOrEmpty(detail)) return detail;
        return System.Text.RegularExpressions.Regex.Replace(detail,
            @"^第 \d+/\d+ 局 · |(?<=^已完成 )(\d+)/\d+(?= 局)", "$1");
    }

    // Older releases wrote "done" for a check that found an unclaimed reward.
    [JsonIgnore] public bool Available => Status=="available" ||
        Status=="done" && Key is "mail" or "sign" or "estate" &&
        (Detail?.Contains("仅检查")==true && (Detail.Contains("未领取") || Detail.Contains("可领取")));
    // A blank skip is the runner's placeholder for a step it never reached.
    [JsonIgnore] public bool Skipped => Status is "quota" or "limited" ||
        Status=="skip" && !string.IsNullOrWhiteSpace(Detail);
    [JsonIgnore] public bool Unstarted => Status=="skip" && !Skipped || Status=="" && State=="未执行";
    [JsonIgnore] public bool Pending => Status == "" ?
        DisplayState is "失败" or "已停止" or "未执行" :
        Status is "manual" or "failed" or "stopped" || Unstarted;
}
public record AutomationTiming
{
    public static int[] PageChoices { get; } = [8, 12, 15, 20, 30];
    public static int[] PollChoices { get; } = [350, 500, 650, 1000, 1500];
    public static int[] TapChoices { get; } = [500, 700, 1000, 1500];

    [JsonPropertyName("page_seconds")] public int PageSeconds { get; set; } = 12;
    [JsonPropertyName("poll_ms")] public int PollMs { get; set; } = 650;
    [JsonPropertyName("post_tap_ms")] public int PostTapMs { get; set; } = 700;

    public AutomationTiming Validated() => new()
    {
        PageSeconds = PageChoices.Contains(PageSeconds) ? PageSeconds : 12,
        PollMs = PollChoices.Contains(PollMs) ? PollMs : 650,
        PostTapMs = TapChoices.Contains(PostTapMs) ? PostTapMs : 700
    };
}
public record Settings(bool AutoLaunch, int TimeoutIndex, string[] Selected,
                       bool SidebarCollapsed = false, AutomationTiming? Timing = null, TaskOptions? Options = null,
    PracticeSettings? Practice = null, bool? FastCapture = null, bool Animations = true, int Version = 0,
    bool RestartAfterUpdate = true, DailyProfile? Daily = null, bool ShowDebugTools = false,
    string[]? TaskOrder = null, bool CloseAfterRun = false, bool AutoCheckUpdates = true, int StabilizerMode = 0, int StabilizerCount = 0);
public record Record(string Date, string Device, string Outcome, string Duration,
                     StepResult[] Steps, Entry[] Logs, string Serial = "",
                     TaskOptions? Options = null, string Source = "", DailyReceipt? Daily = null,
                     string Instance = "", string[]? ActionIds = null)
{
    [JsonIgnore] public bool HasResources => !string.IsNullOrWhiteSpace(Serial) && ActionIds is {Length:>0};
    [JsonIgnore] public string Heading => string.IsNullOrWhiteSpace(Source) ? Date : $"{Date}  ·  {Source}";
    [JsonIgnore] public string RunTime => DateTime.TryParse(Date, out var at) ? at.ToString("yyyy-MM-dd  HH:mm:ss") : Date;
    [JsonIgnore] public string RunName
    {
        get
        {
            if (!string.IsNullOrWhiteSpace(Source)) return Source;
            var jobs = Steps.Where(s => s.Key is not ("enter" or "exit")).ToArray();
            return jobs.Length switch
            {
                0 when Steps.Length != 0 => Steps[0].Label,
                1 => jobs[0].Label,
                _ => "运行队列"
            };
        }
    }
    private static string SummarizeOutcome(string outcome,IEnumerable<StepResult> steps)
    {
        if(outcome!="已完成") return StepResult.DisplayStatus(outcome);
        var tasks=steps.Where(s=>s.Key is not ("enter" or "exit")).ToArray();
        if(!tasks.Any(s=>s.Skipped)) return outcome;
        return tasks.All(s=>s.Skipped) ? "已跳过" : "队列结束";
    }
    public static string RunOutcome(string result,IEnumerable<TaskRow> rows) => SummarizeOutcome(
        result switch { "done" => "已完成", "partial" => "部分完成", "skip" => "已跳过",
            "manual" => "需确认", "stopped" => "已停止", _ => "失败" },rows.Select(t=>t.Snapshot()));
    [JsonIgnore] public string DisplayOutcome => SummarizeOutcome(Outcome,Steps);
    [JsonIgnore] public string StepSummary
    {
        get
        {
            var tasks=Steps.Where(s=>s.Key is not ("enter" or "exit")).ToArray();
            var skipped=tasks.Where(s=>s.Skipped).ToArray();
            var done=tasks.Count(s=>!s.Pending && !s.Skipped && !s.Available);
            var waiting=tasks.Count(s=>s.Available);
            var issue=Steps.FirstOrDefault(s=>s.Pending && !s.Unstarted);
            var details=new List<string>();
            if(issue!=null) details.Add($"{issue.Label} · {issue.DisplayState} · {issue.DisplayDetail}");
            if(skipped.Length>0) details.Add($"完成 {done} 项，跳过 {skipped.Length} 项");
            if(waiting>0) details.Add($"{waiting} 项待领");
            foreach(var step in skipped)
                details.Add($"{step.Label} · {(string.IsNullOrWhiteSpace(step.Detail) ? step.DisplayState : step.DisplayDetail)}");
            if(Daily!=null) details.Add(Daily.Summary);
            return string.Join(" · ",details);
        }
    }
    [JsonIgnore] public string Color => DisplayOutcome switch
    {
        "已完成" => "#247661", "已停止" => "#5C6C83", "需确认" or "已跳过" or "队列结束" => "#9D5823", _ => "#B34747"
    };
}

public sealed class TaskRow(string id, string label, string description) : Bindable
{
    public string Id { get; } = id;
    public string Label { get; } = label;
    public string Description { get; private set; } = description;
    public bool IsActivity => Id is "gift" or "coffee";
    internal StepResult Snapshot() => new(Id,Label,State,Detail,Status,FinishedAt);
    public bool CanReorder => Id is not ("enter" or "resources" or "exit" or "practice");
    internal bool PcExitSettings
    {
        get;
        set
        {
            if (field==value) return;
            field=value;
            Changed(nameof(HasSettings));
            Changed(nameof(RowHint));
        }
    }
    public bool HasSettings => Id is "enter" or "battle" or "warrant" or "gift" or "coffee" || PcExitSettings;
    public bool HasControls => Id!="exit";
    public string QueueLabel => Id=="enter" ? "启动游戏" : Label;
    public string QueueHint => CanReorder ? Caption+"\n按住拖动排序，或聚焦勾选框后按 Alt + ↑ / ↓" :
        Id=="resources" ? "可单独运行。队列中固定在关闭游戏前检查精力和空闲行程，不使用补充道具。" :
        Id=="exit" ? "仅在队列成功结束后关闭游戏。失败或停止时保留现场。" :
        "勾选后自动打开游戏，取消后需先手动打开。运行前都会检查游戏画面。";
    public string SettingsHint => Id=="battle" ? "前往体力计划设置战斗" : $"设置「{QueueLabel}」";
    public void Describe(string value)
    {
        if (Description==value) return;
        Description=value;
        Changed(nameof(Description));
        Changed(nameof(TodayDescription));
        Changed(nameof(Caption));
        Changed(nameof(QueueHint));
    }
    public const string WarrantSymbol = "\uE9A3"; // Starred list in Segoe Fluent Icons and MDL2
    public string Symbol => Id switch
    {
        "enter" => "\uE8AD", "mail" => "\uE715", "sign" => "\uE823", "warrant" => WarrantSymbol, "estate"=>"\uEC06", "battle" => "\uE7FC",
        "gift"=>"\uEB51", "coffee"=>"\uEC32", _ => "\uE7BE"
    };
    private string today="", todayDetail="";
    public void SetToday(string value,string detail)
    {
        if (value==today && detail==todayDetail) return;
        today=value;
        todayDetail=detail;
        Changed();
    }
    public string TodayDescription => !Enabled ? Description : Status=="running" ? Caption :
        todayDetail.Length>0 ? todayDetail : Description;
    public string RowHint => (HasSettings ? SettingsHint+" · " : "")+Description+(todayDetail.Length>0 ? "\n今日 · "+todayDetail : "");
    public string PlanState => !Enabled ? "未启用" : Status=="running" ? "进行中" : today.Length>0 ? today : Selected ? "待执行" : "未启用";
    public string PlanColor => PlanState switch
    {
        "失败"=>"#B34B3D","精力不足" or "待领取" or "已跳过" or "需确认"=>"#9D5823","已停止" or "未启用"=>"#718093","待执行" or "进行中"=>"#275780",_=>"#177460"
    };
    public string PlanFill => PlanState switch
    {
        "失败"=>"#FFF1EF","精力不足" or "待领取" or "已跳过" or "需确认"=>"#FFF2DD","已停止" or "未启用"=>"#F2F4F6","待执行" or "进行中"=>"#E9F1F9",_=>"#E6F5F0"
    };
    public string RunHint => Enabled ? $"单独运行「{QueueLabel}」" : SettingsHint;
    public Action<TaskRow>? SelectionChanged;
    private bool selected = id is "enter" or "mail" or "sign";
    // Keep the queue preference when a task is temporarily switched off.
    internal bool SavedSelection => selected;
    public bool Enabled
    {
        get;
        internal set { if (field != value) { field = value; Changed(); } }
    } = true;
    public bool Selected
    {
        get => Enabled && selected;
        set
        {
            if (!Enabled || selected == value) return;
            selected = value;
            SelectionChanged?.Invoke(this);
            Changed(nameof(Selected));
            Changed(nameof(State));
            Changed(nameof(PlanState));
            Changed(nameof(PlanColor));
            Changed(nameof(PlanFill));
        }
    }
    public string Status { get; private set; } = "";
    public DateTime? FinishedAt { get; private set; }
    public string Detail { get; private set; } = "";
    public string Caption => !Enabled || string.IsNullOrWhiteSpace(Detail) ? Description : StepResult.FormatDetail(Id, Detail);
    public string State => Status switch
    {
        "clicked"=>"已点击",
        "available"=>"待领取", "claimed"=>"已领取", "reconciled"=>"已核实", "satisfied"=>"已达标", "done" when Id=="warrant"=>"已检查",
        "empty" when Id=="estate"=>"冷却中",
        "empty" when Id=="warrant"=>"暂无可领",
        "running" => "进行中", "done" => "已完成", "empty" => "无需领取", "limited"=>"精力不足",
        "failed" => "失败", "manual" => "需确认", "stopped" => "已停止",
        "skip" when string.IsNullOrWhiteSpace(Detail) => "未执行",
        "skip" or "quota" => "已跳过", _ => Selected ? "待执行" : "未选择"
    };
    public string Color => Status switch
    {
        "done" or "empty" or "claimed" or "clicked" or "reconciled" or "satisfied" => "#147659", "available" => "#AA691B", "failed" => "#B34B3D",
        "running" => "#365D9A", "manual" or "skip" or "quota" or "limited" => "#AA691B", _ => "#647286"
    };
    public void FinishIfPending(string result,string reason)
    {
        // A worker can end before the running row receives its terminal event.
        if(Status=="running") Set(result is "manual" or "stopped" ? result : "failed",reason);
        else if(Status=="") Set("skip");
    }
    public void Set(string state, string detail = "")
    {
        FinishedAt = state is "" or "running" ? null : DateTime.Now;
        Status = state;
        Detail = detail;
        Changed();
    }
}

public sealed partial class Workspace : Bindable
{
    public UpdateChecker Updates { get; } = new();
    public bool AutoCheckUpdates { get; set; } = true;
    private static readonly string HistoryFile = Path.Combine(Worker.UserFolder, "history.json");
    private const string SettingsFile = "settings.json";
    // Serialize all snapshots for the same settings file, including saves on close.
    private static readonly object SettingsGate = new();
    private static Task<bool> settingsWriter = Task.FromResult(true);
    private Settings? pendingSettings, storedSettings;
    private string? savedQueue;
    private Task<bool> pendingWrite = Task.FromResult(true);
    private static void WaitForSettings()
    {
        Task<bool> pending;
        lock (SettingsGate) pending = settingsWriter;
        pending.GetAwaiter().GetResult();
    }
    // Ignore presentation preferences and compare array contents, not references.
    private static string? QueueKey(Settings? s) => s==null ? null : JsonSerializer.Serialize(new {
        s.AutoLaunch, s.Selected, s.Options, s.Practice, s.TaskOrder, s.CloseAfterRun,
        s.RestartAfterUpdate, s.StabilizerMode, s.StabilizerCount, s.TimeoutIndex, s.Timing
    });
    private bool QueueCurrent()
    {
        var disk=QueueKey(LocalStore.Load<Settings>(SettingsFile));
        // A failed local save must not enable a new spending permission. A
        // legacy profile may differ from its normalized in-memory defaults.
        return savedQueue==QueueKey(SettingsSnapshot()) && (disk==savedQueue || disk==QueueKey(storedSettings));
    }
    internal const int LiveLogLimit = 200;
    public ObservableCollection<Entry> Logs { get; } = [];
    public LogView LiveView { get; } = new();
    public LogView HistoryView { get; } = new();
    public string RecognitionStatus { get; private set; } = "未检测";
    public string LastErrorSummary { get; private set; } = "";
    private List<Entry>? RunLog { get; set; }
    private readonly HashSet<string> runPreviews = [];
    private readonly HashSet<string> runActions = [];
    public void BeginRecord()
    {
        LiveView.StartRun();
        RunLog=[];
        runPreviews.Clear();
        runActions.Clear();
    }
    public ObservableCollection<Record> Records { get; } = [];
    private Catalogue? catalogue;
    private string category = "全部分类";
    private static readonly StageInfo[] ReferenceStages = ReadStages();
    internal static readonly string[] PcSingleStages = ReferenceStages
        .Where(stage => stage.Cost==30).Select(stage => stage.Name).ToArray();
    private static StageInfo[] ReadStages()
    {
        using var stream = typeof(Workspace).Assembly.GetManifestResourceStream("MSA.dungeons.json")!;
        using var data = JsonDocument.Parse(stream);
        return data.RootElement.EnumerateObject().SelectMany(group =>
            group.Value.GetProperty("stages").EnumerateObject().Select(stage =>
                new StageInfo(group.Value.GetProperty("label").GetString()!, stage.Name, stage.Value.GetString()!,
                    group.Value.GetProperty("energy").GetInt32(), "参考"))).ToArray();
    }
    private StageInfo[] DirectoryItems => PlanScan?.Items ?? ReferenceStages;
    // Keep the same ItemsSource on unrelated property notifications. The
    // active directory changes when a new scan or another device is selected.
    private (StageInfo[] Source, string[] Values)? categories;
    public string[] Categories
    {
        get
        {
            var source = DirectoryItems;
            if (categories is { } cached && cached.Source == source) return cached.Values;
            string[] values = ["全部分类", .. source.Select(i => i.Category).Distinct()];
            categories = (source, values);
            return values;
        }
    }
    private string search = "";
    public string Search
    {
        get => search;
        set
        {
            if (value == search) return;
            search = value;
            Changed(nameof(Search));
            Changed(nameof(Stages));
            Changed(nameof(ScanHint));
        }
    }
    public string Category
    {
        get => category;
        set
        {
            if (string.IsNullOrEmpty(value) || value == category) return;
            category = value;
            Changed(nameof(Category));
            Changed(nameof(Stages));
            Changed(nameof(ScanHint));
        }
    }
    private (StageInfo[] Source, string Category, string Term, StageInfo[] Items)? filteredStages;
    public IEnumerable<StageInfo> Stages
    {
        get
        {
            var source = DirectoryItems;
            var term = search.Trim();
            if (filteredStages is { } cached && cached.Source == source &&
                cached.Category == category && cached.Term == term) return cached.Items;
            var items = source.Where(i => (category == "全部分类" || i.Category == category) &&
                (i.Name.Contains(term, StringComparison.OrdinalIgnoreCase) ||
                 i.Material.Contains(term, StringComparison.OrdinalIgnoreCase))).ToArray();
            filteredStages = (source, category, term, items);
            return items;
        }
    }
    public string Energy => PlanScan is {} scan && !string.IsNullOrWhiteSpace(scan.Energy) ? scan.Energy : "未读到";
    public string ScanInfo => $"本地目录 · {DirectoryItems.Length} 个副本" +
        (DirectoryItems == ReferenceStages ? "" : $"    ·    {catalogue!.At.Replace('T', ' ')}");
    public string ScanHint => Stages.Any() ? "" : "当前分类没有匹配的副本或材料";
    public void SetCatalogue(Catalogue? result)
    {
        if (result?.Items == null || string.IsNullOrWhiteSpace(result.At)) return;
        catalogue = result;
        PlanFeedback = "";
        category = "全部分类";
        Changed();
    }
    public static readonly JsonSerializerOptions JsonOptions = new() { PropertyNameCaseInsensitive = true };
    public AutomationTiming Timing { get; private set; } = new();
    public bool SidebarCollapsed { get; set; }
    public bool Animations { get; set; } = true;
    public bool ShowDebugTools { get; set; }
    public bool FastCapture { get; set; } = true;
    public string ScreenState
    {
        get;
        set { if (SetValue(ref field, value)) Changed(nameof(OverviewDetail)); }
    } = "正在检测设备";
    public string LiveDetail
    {
        get;
        set
        {
            if (!SetValue(ref field, value)) return;
            Changed(nameof(LiveHint));
        }
    } = "";
    public double? LiveProgress { get; set => SetValue(ref field, value); }
    public string LiveTime { get; set => SetValue(ref field, value); } = "";
    public string LiveColor { get; set { if (SetValue(ref field, value)) Changed(nameof(OverviewIndicator)); } } = "#728297";
    public TaskRow[] Tasks { get; } =
    [
        new("enter", "进入游戏", "等待加载并确认游戏画面"),
        new("mail", "邮件奖励", "领取免费邮件附件"),
        new("sign", "活动签到", "领取十四日推演和开幕签到奖励"),
        new("estate", "地产收益", "收取证券和古董币"),
        new("battle", "自动战斗", "实战锻炼"),
        new("roam", "城中漫游", "领取任务奖励和活跃度宝箱"),
        new("warrant", "侦探行令", "领取纪事和等级奖励"),
        new("gift", "赠礼", "按角色喜好或礼物品质选礼，同一角色每天最多 3 件"),
        new("coffee", "咖啡工坊", "连续峰值营业，保留指定行程")
    ];
    public TaskRow EnterTask => Tasks[0];
    public string DeviceName { get; set; } = "未连接设备";
    public string DeviceAddress { get; set; } = "—";
    public string GameVersion { get; set; } = "—";
    public string Android { get; set; } = "—";
    public string Resolution { get; set; } = "—";
    public string Foreground
    {
        get;
        set { if (SetValue(ref field, value)) Changed(nameof(LiveHint)); }
    } = "—";
    public bool Online { get; set; }
    public string Indicator => Online ? "#279270" : "#A1A9B6";
    public string SelectedText => $"{OrderedTasks.Count(t => t.Selected)} / {OrderedTasks.Length}";
    public int TimeoutSeconds => (TimeoutIndex + 1) * 30;
    public bool AllSelected => QueueJobs.All(t => !t.Enabled || t.Selected);
    public string SelectText => AllSelected ? "取消全选" : "全选";
    public bool Busy { get; set; }
    public bool Idle => !Busy;
    public string Elapsed { get; set => SetValue(ref field, value); } = "00:00";
    public string Phase { get; set => SetValue(ref field, value); } = "就绪";
    public string MainButton => Busy ? "停止运行" : IsPc && !PcReady ? "连接设置" :
        Online ? "运行队列" : CanPrepare ? "启动并运行" : "连接设备";
    public string QueueButton => Busy || (!Online && !CanPrepare) ? MainButton :
        (Online ? "运行队列" : "启动并运行队列") + $" · {QueueCount} 项";
    public string PlaySymbol => Busy ? "\uE71A" : Online || CanPrepare || HasLauncher ? "\uE768" : "\uE839";
    public string RunHint => Busy ? StopLabel : !HasQueue && (Online || AutoBoot) ?
        (CloseAfterRun ? "关闭游戏需要搭配至少一项任务" : "请先勾选任务") : IsPc ? (PcReady ? "运行 PC 队列，F10 停止输入" : "打开连接设置") :
        Online ? "运行已勾选的任务" : CanPrepare ? $"启动 {PlayerChoice!.Name} 并运行已勾选的任务" : "打开连接设置";
    public bool CanStart => Busy || (!Online && !AutoBoot) ||
        ((!Online || GameVersion != "未安装") && HasQueue);
    // Show a device's own last run only. An emulator name alone is not unique.
    public Record? RecentRun => HistorySerial is { Length:>0 } serial
        ? Records.FirstOrDefault(r => string.Equals(r.Serial, serial, StringComparison.Ordinal))
        : null;
    public string RecentHint => HistorySerial!="" ? "此设备还没有任务记录" : "连接设备后可查看最近一次运行结果";

    private static Record[]? ReadHistory()
    {
        try
        {
            if (!File.Exists(HistoryFile)) return [];
            using var stream = File.Open(HistoryFile, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
            return JsonSerializer.Deserialize<Record[]>(stream) ?? [];
        }
        catch (Exception ex) when (LocalStore.StorageError(ex)) { return null; }
    }

    private void LoadHistory(Record[]? records)
    {
        if (records == null) Log("无法读取本地历史记录。", "warning");
        else foreach (var record in records) Records.Add(record);
    }

    public Workspace() : this(deferHistory:false) { }

    internal Workspace(bool deferHistory)
    {
        LiveView.Follow(Logs);
        Records.CollectionChanged += (_, _) => todayIndex = null;
        ApplyTaskOrder([]);
        foreach (var task in QueueRows) task.SelectionChanged = UpdateSelection;
        try
        {
            string file = Path.Combine(Worker.UserFolder, "dungeons.json");
            if (File.Exists(file)) SetCatalogue(JsonSerializer.Deserialize<Catalogue>(File.ReadAllText(file), JsonOptions));
        }
        catch (Exception ex) when (ex is IOException or JsonException or UnauthorizedAccessException)
        {
            Log("无法读取本地副本资料。", "warning");
        }
        if (!deferHistory) LoadHistory(ReadHistory());
        try
        {
            // A second workspace must see the last click even if the user reopened immediately.
            WaitForSettings();
            storedSettings = LocalStore.Load<Settings>(SettingsFile);
            if (storedSettings is { Selected: not null } s)
            {
                FastCapture = s.FastCapture ?? true;
                if (s.Practice is { } p)
                {
                    Presses = p.Presses;
                    HoldMs = p.HoldMs;
                    IntervalMs = p.IntervalMs;
                    BattleMode = p.Mode;
                    BattleSeconds = p.Seconds;
                    BattleReward=s.Version==0 && p.Reward=="double" ? "auto" : p.Reward;
                    BattleTier=p.Tier;
                    BattleCapIndex=p.Cap/10;
                    BattleReserve=p.Reserve;
                    BurstMs=p.BurstMs;
                }
                if (s.Options != null) LoadOptions(s.Options);
                if (s.Daily is {Valid:true}) daily=s.Daily;
                Timing = s.Timing?.Validated() ?? new();
                SidebarCollapsed = s.SidebarCollapsed;
                Animations = s.Animations;
                ShowDebugTools = s.ShowDebugTools;
                AutoLaunch = s.AutoLaunch;
                CloseAfterRun = s.CloseAfterRun;
                if (s.TaskOrder!=null) ApplyTaskOrder(s.TaskOrder);
                RestartAfterUpdate = s.RestartAfterUpdate;
                AutoCheckUpdates = s.AutoCheckUpdates;
                StabilizerCount = s.StabilizerCount;
                // The display default of one bottle is not permission to spend it.
                if (s.StabilizerMode != 1 || StabilizerCounts.Contains(s.StabilizerCount))
                    StabilizerMode = s.StabilizerMode;
                else Log("稳定剂上限缺失或无效，已关闭自动补充。", "warning");
                TimeoutIndex = Math.Clamp(s.TimeoutIndex, 0, 3);
                foreach (var t in QueueJobs)
                    t.Selected = s.Selected.Contains(t.Id) &&
                        (t.Id!="battle" || s.Practice is { Valid:true });
            }
        }
        catch (Exception ex) when (ex is IOException or JsonException or UnauthorizedAccessException)
        {
            Log("无法读取设置，已使用默认设置。", "warning");
        }
        InitializeOptions();
        LoadPlans();
        LoadGrowth();
        LoadWarrants();
        LoadActivitySettings();
        if (!deferHistory) RefreshActivities();
        LoadStartup();
        UpdateStartupTasks();
        savedQueue=QueueKey(SettingsSnapshot());
        LoadTimer(DateTime.Now);
        UpdateTodayRows();
    }
    private Settings SettingsSnapshot() => new(AutoLaunch, TimeoutIndex,
        QueueRows.Where(t=>t.SavedSelection).Select(t=>t.Id).ToArray(), SidebarCollapsed, Timing with {}, Options, Practice,
        FastCapture, Animations, 1, RestartAfterUpdate, daily, ShowDebugTools, TaskOrder, CloseAfterRun, AutoCheckUpdates, StabilizerMode, StabilizerCount);

    internal Task<bool> QueueSettingsWrite()
    {
        // Snapshot UI state here. The background writer never reads UI properties.
        var snapshot = SettingsSnapshot();
        lock (SettingsGate)
        {
            // Edits that arrive before the writer starts share its actual
            // result. A superseded snapshot must not report success early.
            bool scheduled = pendingSettings != null;
            pendingSettings = snapshot;
            if (scheduled) return pendingWrite;
            return pendingWrite = settingsWriter = settingsWriter.ContinueWith(_ =>
            {
                Settings next;
                lock (SettingsGate)
                {
                    next = pendingSettings!;
                    pendingSettings = null;
                }
                try
                {
                    // In particular, closing a stale window must not undo a newer queue.
                    using var locked = ScheduleLock(writingSettings:true);
                    if (JsonSerializer.Serialize(storedSettings)!=JsonSerializer.Serialize(LocalStore.Load<Settings>(SettingsFile)))
                        return false;
                    LocalStore.Save(SettingsFile, next);
                    storedSettings = next;
                    savedQueue = QueueKey(next);
                    return true;
                }
                catch (Exception ex) when (LocalStore.StorageError(ex)) { return false; }
            }, TaskScheduler.Default);
        }
    }

    public bool SaveSettings()
    {
        if (QueueSettingsWrite().GetAwaiter().GetResult()) return true;
        Log("无法保存设置。", "warning");
        return false;
    }

    private bool selectingAll;

    public void ToggleAllTasks()
    {
        bool select = !AllSelected;
        selectingAll = true;
        try { foreach (var task in QueueJobs) task.Selected = select; }
        finally { selectingAll = false; }
        SelectionUpdated();
    }

    private void UpdateSelection(TaskRow task)
    {
        if (!optionsReady) return;
        if (!task.Selected && (task.Status!="" || task.Detail!="")) task.Set("");
        if (selectingAll) return;
        if (task==EnterTask)
        {
            UpdateStartupTasks();
            Changed(nameof(AutoLaunch));
        }
        if (task==ExitTask) Changed(nameof(CloseAfterRun));
        SelectionUpdated();
    }

    private static readonly string[] SelectionProperties = [
        nameof(QueueCount), nameof(QueueCountText), nameof(SelectedQueue), nameof(HasQueue), nameof(QueueTasks),
        nameof(SelectedText), nameof(AllSelected), nameof(SelectText), nameof(CanPrepare), nameof(CanStart),
        nameof(MainButton), nameof(QueueButton), nameof(PlaySymbol), nameof(RunHint), nameof(RunPreview),
        nameof(OverviewPlan), nameof(SelectedPercent), nameof(TodayCount), nameof(TodayAvailable), nameof(TodayPercent),
        nameof(TodayHint), nameof(DailyTasks), nameof(DailyQueue), nameof(DailyBattleQueue), nameof(DailyRunHint),
        nameof(FreeHint), nameof(TimerQueueSteps), nameof(TimerQueuePreview), nameof(TimerScope), nameof(TimerDetails),
        nameof(ShowTimerBattle), nameof(TimerBattleHint)
    ];

    private async void SelectionUpdated()
    {
        var saved = QueueSettingsWrite();
        foreach (var property in SelectionProperties) Changed(property);
        if (!await saved) Log("任务选择保存失败","warning");
    }

    public void Log(string text, string type = "info", string? highlight = null)
    {
        DiagnosticLog.Write(text, type);
        if (type == "error") LastErrorSummary = text;
        if (text.StartsWith("图像识别 · DirectML", StringComparison.Ordinal)) RecognitionStatus = "DirectML 快速模式";
        else if (text.StartsWith("快速模式不可用", StringComparison.Ordinal)) RecognitionStatus = text;
        var c = type switch
        {
            "warning" => Entry.Warning, "error" => Entry.Error, "ok" => Entry.Success, _ => Entry.Info
        };
        var entry = new Entry(DateTime.Now.ToString("HH:mm:ss"), text, c) { Highlight = highlight };
        Logs.Add(entry);
        RunLog?.Add(entry);
        if (Logs.Count > LiveLogLimit) Logs.RemoveAt(0);
    }

    internal Task<bool> HistoryWrite { get; private set; } = Task.FromResult(true);

    public Task<bool> SaveRecordAsync(string result, string[] ids, TaskOptions options, string source, DailyReceipt? daily=null)
    {
        // Direct offline replays can publish events without a worker. A live
        // run already has an asynchronous refresh pending in Perform.
        if(ActivityChangesPending && PendingActivities.IsCompleted) RefreshActivities();
        var logs=RunLog?.ToArray() ?? [];
        var actions=runActions.Count>0 ? runActions.ToArray() : null;
        RunLog=null;
        runPreviews.Clear();
        runActions.Clear();
        var steps = RowsFor(ids).Select(t=>t.Snapshot()).ToArray();
        // A queue skipped before boot still belongs to the bound timer device.
        var serial=Online ? DeviceAddress : IsPlayer && PlayerChoice?.Key==Startup.Instance ? Startup.LastSerial : "";
        var instance = IsPlayer && PlayerChoice?.Key==Startup.Instance && Startup.LastSerial==serial && serial.Length>0
            ? Startup.Instance : "";
        Records.Insert(0, new(DateTime.Now.ToString("yyyy-MM-dd  HH:mm:ss"), DeviceName, result, Elapsed, steps, logs,
            serial, options, source, daily, instance, actions));
        if (Records.Count > 40) Records.RemoveAt(Records.Count - 1);
        UpdateTodayRows();
        Changed(nameof(RecentRun));
        // Snapshot on the dispatcher and serialize writes, including local skips
        // that do not have a running worker to prevent overlapping requests.
        var snapshot = Records.ToArray();
        return HistoryWrite = HistoryWrite.ContinueWith(_ => WriteHistory(snapshot), TaskScheduler.Default);
    }

    private static bool WriteHistory(Record[] records)
    {
        try
        {
            Directory.CreateDirectory(Worker.UserFolder);
            var temporary = HistoryFile + "." + Environment.ProcessId + ".tmp";
            using (var stream = File.Create(temporary)) JsonSerializer.Serialize(stream, records);
            File.Move(temporary, HistoryFile, true);
            return true;
        }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            return false;
        }
    }
}
