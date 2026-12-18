using System.Collections.ObjectModel;
using System.ComponentModel;
using System.IO;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace MSA;

public class Bindable : INotifyPropertyChanged
{
    public event PropertyChangedEventHandler? PropertyChanged;
    public void Changed(string name = "") => PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(name));
}

public record Device(string Serial, string Name)
{
    public string Display => Name + "   ·   " + Serial;
}
public record Entry(string Time, string Text, string Color);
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
    public string Date => At.Replace('T',' ');
    public string EventColor => Event switch
    {
        "进入" => "#197B68", "结束" => "#61758E", "进度" or "持续" => "#3B6693", _ => "#996723"
    };
    public string Info => string.Join(" · ", new[] { Label, Progress, Amount, Speed }.Where(v => !string.IsNullOrWhiteSpace(v)));
    public string Elapsed => Seconds.HasValue ? TimeSpan.FromSeconds(Seconds.Value).ToString(@"hh\:mm\:ss") : "—";
    public string SourceInfo => Source + "   " + Serial + (string.IsNullOrEmpty(Reason) ? "" : "   ·   " + Reason);
}
public record StepResult(string Key, string Label, string State, string Detail, string Status = "", DateTime? At=null)
{
    // Older releases wrote "done" for a check that found an unclaimed reward.
    [JsonIgnore] public bool Available => Status=="available" ||
        Status=="done" && Key is "mail" or "sign" or "estate" &&
        (Detail?.Contains("仅检查")==true && (Detail.Contains("未领取") || Detail.Contains("可领取")));
    [JsonIgnore] public bool Pending => Status == "" ?
        State is "需处理" or "失败" or "已停止" or "未执行" :
        Status is "manual" or "failed" or "stopped" or "skip";
}
public record AutomationTiming
{
    public static int[] PageChoices { get; } = [8, 12, 15, 20, 30];
    public static int[] PollChoices { get; } = [350, 500, 650, 1000, 1500];
    public static int[] TapChoices { get; } = [500, 700, 1000, 1500];
    public static int[] MonitorChoices { get; } = [2, 3, 5, 10];

    [JsonPropertyName("page_seconds")] public int PageSeconds { get; set; } = 12;
    [JsonPropertyName("poll_ms")] public int PollMs { get; set; } = 650;
    [JsonPropertyName("post_tap_ms")] public int PostTapMs { get; set; } = 700;
    [JsonPropertyName("monitor_seconds")] public int MonitorSeconds { get; set; } = 3;

    public AutomationTiming Validated() => new()
    {
        PageSeconds = PageChoices.Contains(PageSeconds) ? PageSeconds : 12,
        PollMs = PollChoices.Contains(PollMs) ? PollMs : 650,
        PostTapMs = TapChoices.Contains(PostTapMs) ? PostTapMs : 700,
        MonitorSeconds = MonitorChoices.Contains(MonitorSeconds) ? MonitorSeconds : 3
    };
}
public record Settings(bool AutoLaunch, bool Monitor, int TimeoutIndex, string[] Selected,
                       bool SidebarCollapsed = false, AutomationTiming? Timing = null, TaskOptions? Options = null,
    PracticeSettings? Practice = null, bool? FastCapture = null, bool Animations = true, int Version = 0,
    bool RestartAfterUpdate = true, DailyProfile? Daily = null, bool ShowDebugTools = false);
public record Record(string Date, string Device, string Outcome, string Duration,
                     StepResult[] Steps, Entry[] Logs, string Serial = "",
                     TaskOptions? Options = null, string Source = "", DailyReceipt? Daily = null,
                     string Instance = "", string[]? ActionIds = null)
{
    [JsonIgnore] public bool HasResources => !string.IsNullOrWhiteSpace(Serial) && ActionIds is {Length:>0};
    private static bool Free(StepResult s) => s.Key is "enter" or "mail" or "sign" or "warrant" or "estate";
    [JsonIgnore] public bool CanReplay => Steps.Length > 0 && Steps.All(Free);
    [JsonIgnore] public bool CanResume => Steps.All(s => Free(s) || s.Key=="battle") &&
        Steps.Any(s => Free(s) && s.Key!="enter" && s.Pending) &&
        (!CanReplay || Steps.Any(s => !s.Pending && s.Key != "enter"));
    [JsonIgnore] public string RetryLabel => CanReplay ? "仅重试未完成" : "重试未完成的日常";
    [JsonIgnore] public string Heading => string.IsNullOrWhiteSpace(Source) ? Date : $"{Date}  ·  {Source}";

    public string[] ReplayTasks(bool unfinishedOnly)
    {
        if (!CanReplay && !(unfinishedOnly && CanResume)) return [];
        var selected = Steps.Where(s => Free(s) && (!unfinishedOnly || s.Pending)).Select(s => s.Key).ToArray();
        return selected.Length == 0 ? [] : selected.Prepend("enter").Distinct().ToArray();
    }

    public TaskOptions ReplayOptions(TaskOptions current)
    {
        // Legacy records have no evidence of which rewards were enabled.
        if (Options == null) return current.ChecksOnly();
        var commonEvents = (Options.Events ?? []).Intersect(current.Events).ToArray();
        return Options.RestrictWarrant(current.ClaimWarrant ? current.WarrantTabs : null,current.ClaimLevels) with
        {
            ClaimMail = current.ClaimMail && Options.ClaimMail,
            ClaimEstate = current.ClaimEstate && Options.ClaimEstate,
            ClaimSign = current.ClaimSign && Options.ClaimSign && commonEvents.Length > 0,
            Events = commonEvents.Length > 0 ? commonEvents : current.Events
        };
    }
    public string Summary => string.Join("    /    ", Steps.Select(s => $"{s.Label} · {s.State}"));
    public string Details => string.Join(Environment.NewLine,
        Logs.Select(e => $"{e.Time}     {e.Text}"));
    public string Color => Outcome switch
    {
        "已完成" => "#247661", "需处理" => "#A06423", "已停止" => "#5C6C83", _ => "#B34747"
    };
}

public sealed class TaskRow(string id, string label, string description) : Bindable
{
    public string Id { get; } = id;
    public string Label { get; } = label;
    public string Description { get; private set; } = description;
    public string SettingsHint => $"设置「{Label}」";
    public void Describe(string value)
    {
        if (Description==value) return;
        Description=value;
        Changed(nameof(Description));
        Changed(nameof(TodayDescription));
        Changed(nameof(Caption));
    }
    public string Symbol => Id switch
    {
        "enter" => "\uE8AD", "mail" => "\uE715", "sign" => "\uE823", "warrant" => "\uE8D7", "estate"=>"\uEC06", "battle" => "\uE7FC", _ => "\uE7BE"
    };
    private string today="", todayDetail="";
    public void SetToday(string value,string detail)
    {
        if (value==today && detail==todayDetail) return;
        today=value;
        todayDetail=detail;
        Changed();
    }
    public string TodayDescription => Status=="running" ? Caption :
        todayDetail.Length>0 ? todayDetail : Description;
    public string RowHint => SettingsHint+" · "+Description+(todayDetail.Length>0 ? "\n今日 · "+todayDetail : "");
    public string PlanState => Status=="running" ? "进行中" : today.Length>0 ? today : Selected ? "待执行" : "未启用";
    public string PlanColor => PlanState switch
    {
        "需处理" or "精力不足" or "待领取"=>"#9D5823","未启用"=>"#718093","待执行" or "进行中"=>"#275780",_=>"#177460"
    };
    public string PlanFill => PlanState switch
    {
        "需处理" or "精力不足" or "待领取"=>"#FFF2DD","未启用"=>"#F2F4F6","待执行" or "进行中"=>"#E9F1F9",_=>"#E6F5F0"
    };
    public string RunHint => $"单独运行「{Label}」";
    public Action<TaskRow>? SelectionChanged;
    private bool selected = id is "enter" or "mail" or "sign";
    public bool Selected
    {
        get => selected;
        set
        {
            if (selected == value) return;
            selected = value;
            SelectionChanged?.Invoke(this);
            Changed();
        }
    }
    public string Status { get; private set; } = "";
    public DateTime? FinishedAt { get; private set; }
    public string Detail { get; private set; } = "";
    public string Caption => string.IsNullOrWhiteSpace(Detail) ? Description : Detail;
    public string State => Status switch
    {
        "available"=>"待领取", "claimed"=>"已领取", "reconciled"=>"已核实", "satisfied"=>"已达标", "done" when Id=="warrant"=>"已检查",
        "empty" when Id=="estate"=>"冷却中",
        "empty" when Id=="warrant"=>"暂无可领",
        "running" => "进行中", "done" => "已完成", "empty" => "无需领取", "manual" => "需处理", "limited"=>"精力不足",
        "failed" => "失败", "stopped" => "已停止", "skip" => "未执行", "quota" => "已跳过", _ => Selected ? "待执行" : "未选择"
    };
    public string Color => Status switch
    {
        "done" or "empty" or "claimed" or "reconciled" or "satisfied" => "#147659", "manual" or "available" => "#AA691B", "failed" => "#B34B3D",
        "running" => "#365D9A", _ => "#647286"
    };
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
    private static readonly string HistoryFile = Path.Combine(Worker.UserFolder, "history.json");
    private static readonly string SettingsFile = Path.Combine(Worker.UserFolder, "settings.json");
    public ObservableCollection<Entry> Logs { get; } = [];
    private List<Entry>? RunLog { get; set; }
    private readonly HashSet<string> runPreviews = [];
    private readonly HashSet<string> runActions = [];
    public void BeginRecord()
    {
        RunLog=[];
        runPreviews.Clear();
        runActions.Clear();
    }
    public ObservableCollection<Record> Records { get; } = [];
    public ObservableCollection<Observation> Observations { get; } = [];
    private Catalogue? catalogue;
    private string category = "全部分类";
    private static readonly StageInfo[] ReferenceStages = ReadStages();
    private static StageInfo[] ReadStages()
    {
        using var stream = typeof(Workspace).Assembly.GetManifestResourceStream("MSA.dungeons.json")!;
        using var data = JsonDocument.Parse(stream);
        return data.RootElement.EnumerateObject().SelectMany(group =>
            group.Value.GetProperty("stages").EnumerateObject().Select(stage =>
                new StageInfo(group.Value.GetProperty("label").GetString()!, stage.Name, stage.Value.GetString()!,
                    group.Value.GetProperty("energy").GetInt32(), "参考"))).ToArray();
    }
    private StageInfo[] DirectoryItems => catalogue != null && (!Online || catalogue.Serial == DeviceAddress)
        ? catalogue.Items : ReferenceStages;
    public string[] Categories => ["全部分类", .. DirectoryItems.Select(i => i.Category).Distinct()];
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
    public IEnumerable<StageInfo> Stages => DirectoryItems.Where(i =>
        (category == "全部分类" || i.Category == category) &&
        (i.Name.Contains(search.Trim(), StringComparison.OrdinalIgnoreCase) ||
         i.Material.Contains(search.Trim(), StringComparison.OrdinalIgnoreCase)));
    public string Energy => string.IsNullOrWhiteSpace(catalogue?.Energy) ? "未读到" : catalogue.Energy;
    public string ScanInfo => $"本地目录 · {DirectoryItems.Length} 个副本" +
        (DirectoryItems == ReferenceStages ? "" : $"    ·    {catalogue!.At.Replace('T', ' ')}");
    public string ScanHint => Stages.Any() ? "" : "当前分类没有匹配的副本或材料";
    public void SetCatalogue(Catalogue? result)
    {
        if (result?.Items == null || string.IsNullOrWhiteSpace(result.At)) return;
        catalogue = result;
        PlanFeedback = "";
        category = "全部分类";
        Changed(nameof(Categories));
        Changed(nameof(Category));
        Changed(nameof(Stages));
        Changed(nameof(ScanInfo));
        Changed(nameof(Energy));
        Changed(nameof(ScanHint));
        Changed();
    }
    public static readonly JsonSerializerOptions JsonOptions = new() { PropertyNameCaseInsensitive = true };
    public AutomationTiming Timing { get; private set; } = new();
    public AutomationTiming Draft { get; private set; } = new();
    public bool SidebarCollapsed { get; set; }
    public bool Animations { get; set; } = true;
    public bool ShowDebugTools { get; set; }
    public bool FastCapture { get; set; } = true;
    public bool DraftFastCapture { get; set; } = true;
    public bool Monitoring { get; set; } = true;
    public string ScreenState { get; set; } = "正在检测设备";
    public string LiveDetail { get; set; } = "";
    public double? LiveProgress { get; set; }
    public string LiveTime { get; set; } = "";
    public string LiveColor { get; set; } = "#728297";
    public string NothingObserved => Observations.Count == 0 ? "暂无状态记录。开启只读监测或运行任务后，状态变化会显示在这里。" : "";

    public void ReadObservations()
    {
        Observations.Clear();
        try
        {
            var folder = new DirectoryInfo(Worker.UserFolder);
            if (!folder.Exists) return;
            List<Observation> rows = [];
            foreach (var file in folder.EnumerateFiles("observations*.jsonl").OrderBy(x => x.Name))
            {
                using var reader = new StreamReader(new FileStream(file.FullName, FileMode.Open, FileAccess.Read, FileShare.ReadWrite));
                while (reader.ReadLine() is string line)
                {
                    try
                    {
                        if (JsonSerializer.Deserialize<Observation>(line, JsonOptions) is { } state)
                            rows.Add(state);
                    }
                    catch (JsonException) { /* A partial line can be read during append. */ }
                }
            }
            foreach (var row in rows.OrderBy(r => r.Date, StringComparer.Ordinal).Reverse())
                Observations.Add(row);
        }
        catch (IOException) { Log("无法读取状态记录。", "warning"); }
        Changed(nameof(NothingObserved));
    }
    public TaskRow[] Tasks { get; } =
    [
        new("enter", "进入游戏", "等待加载并确认游戏画面"),
        new("mail", "邮件奖励", "检查并领取免费邮件附件"),
        new("sign", "活动签到", "检查今日可领取的签到奖励"),
        new("estate", "地产收益", "收取证券和古董币"),
        new("battle", "自动战斗", "实战锻炼"),
        new("warrant", "侦探行令", "领取纪事和等级奖励")
    ];
    public TaskRow[] DailyTasks => Tasks[1..];
    public TaskRow EnterTask => Tasks[0];
    public TaskRow[] ConfigurableTasks => DailyTasks;
    public string DeviceName { get; set; } = "未连接设备";
    public string DeviceAddress { get; set; } = "—";
    public string GameVersion { get; set; } = "—";
    public string Android { get; set; } = "—";
    public string Resolution { get; set; } = "—";
    public string Foreground { get; set; } = "—";
    public bool Online { get; set; }
    public string Indicator => Online ? "#279270" : "#A1A9B6";
    public string SelectedText => $"{DailyTasks.Count(t => t.Selected)} / {DailyTasks.Length}";
    public int TimeoutSeconds => (TimeoutIndex + 1) * 30;
    public string SelectText => DailyTasks.All(t => t.Selected) ? "取消全选" : "全选";
    public bool Busy { get; set; }
    public bool Idle => !Busy;
    public string Elapsed { get; set; } = "00:00";
    public string Phase { get; set; } = "就绪";
    public string MainButton => Busy ? "停止运行" : IsPc && !PcReady ? "连接设置" :
        Online ? "运行队列" : CanPrepare ? "启动并运行" : "连接设备";
    public string QueueButton => Busy || (!Online && !CanPrepare) ? MainButton :
        (Online ? "运行队列" : "启动并运行队列") + $" · {DailyTasks.Count(t => t.Selected)} 项";
    public string PlaySymbol => Busy ? "\uE71A" : Online || CanPrepare || HasLauncher ? "\uE768" : "\uE839";
    public string RunHint => Busy ? StopLabel : IsPc ? (PcReady ? "运行 PC 队列，F10 停止输入" : "打开连接设置") :
        Online ? "运行已勾选的任务" : CanPrepare ? $"启动 {PlayerChoice!.Name} 并运行已勾选的任务" : "打开连接设置";
    public bool CanStart => Busy || (!Online && !AutoBoot) ||
        ((!Online || GameVersion != "未安装") && DailyTasks.Any(t => t.Selected));
    // Show a device's own last run only. An emulator name alone is not unique.
    public Record? RecentRun => HistorySerial is { Length:>0 } serial
        ? Records.FirstOrDefault(r => string.Equals(r.Serial, serial, StringComparison.Ordinal))
        : null;
    public string RecentHint => HistorySerial!="" ? "此设备还没有任务记录" : "连接设备后可查看最近一次运行结果";
    public string EmptyHistory => Records.Count == 0 ? "暂无运行记录。完成一次任务后，可以在这里查看结果。" : "";

    public Workspace()
    {
        foreach (var task in Tasks) task.SelectionChanged = UpdateSelection;
        try
        {
            string file = Path.Combine(Worker.UserFolder, "dungeons.json");
            if (File.Exists(file)) SetCatalogue(JsonSerializer.Deserialize<Catalogue>(File.ReadAllText(file), JsonOptions));
        }
        catch (Exception ex) when (ex is IOException or JsonException or UnauthorizedAccessException)
        {
            Log("无法读取本地副本资料。", "warning");
        }
        try
        {
            if (File.Exists(HistoryFile))
                foreach (var record in JsonSerializer.Deserialize<Record[]>(File.ReadAllText(HistoryFile)) ?? [])
                    Records.Add(record);
        }
        catch (Exception ex) when (ex is IOException or JsonException or UnauthorizedAccessException)
        {
            Log("无法读取本地历史记录。", "warning");
        }
        try
        {
            if (File.Exists(SettingsFile) && JsonSerializer.Deserialize<Settings>(File.ReadAllText(SettingsFile)) is { Selected: not null } s)
            {
                FastCapture = DraftFastCapture = s.FastCapture ?? true;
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
                    BattleRounds=p.Rounds;
                }
                if (s.Options != null) LoadOptions(s.Options);
                if (s.Daily is {Valid:true}) daily=s.Daily;
                Timing = s.Timing?.Validated() ?? new();
                Draft = Timing with { };
                SidebarCollapsed = s.SidebarCollapsed;
                Animations = s.Animations;
                ShowDebugTools = s.ShowDebugTools;
                Monitoring = s.Monitor;
                AutoLaunch = s.AutoLaunch;
                RestartAfterUpdate = s.RestartAfterUpdate;
                TimeoutIndex = Math.Clamp(s.TimeoutIndex, 0, 3);
                foreach (var t in DailyTasks)
                    t.Selected = s.Selected.Contains(t.Id) &&
                        (t.Id!="battle" || s.Practice is { Valid:true });
                EnterTask.Selected = DailyTasks.Any(t => t.Selected);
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
        LoadActivities();
        LoadStartup();
        LoadTimer(DateTime.Now);
        UpdateTodayRows();
    }
    public void ResetDraft()
    {
        Draft = new();
        DraftFastCapture = true;
        Changed(nameof(DraftFastCapture));
        Changed(nameof(Draft));
    }

    public bool ApplyTiming()
    {
        var next = Draft.Validated();
        if (!SaveSettings(next)) return false;
        Timing = next;
        FastCapture = DraftFastCapture;
        return true;
    }

    public bool SaveSettings(AutomationTiming? timing = null)
    {
        try
        {
            Directory.CreateDirectory(Worker.UserFolder);
            var preferences = new Settings(AutoLaunch, Monitoring, TimeoutIndex,
                SelectedQueue, SidebarCollapsed, timing ?? Timing, Options, Practice,
                timing == null ? FastCapture : DraftFastCapture, Animations, 1, RestartAfterUpdate, daily, ShowDebugTools);
            File.WriteAllText(SettingsFile + ".tmp", JsonSerializer.Serialize(preferences));
            File.Move(SettingsFile + ".tmp", SettingsFile, true);
            return true;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            Log("无法保存设置。", "warning");
            return false;
        }
    }

    private void UpdateSelection(TaskRow task)
    {
        if (task.Id == "enter")
        {
            if (!task.Selected)
                foreach (var child in DailyTasks) child.Selected = false;
        }
        else
        {
            EnterTask.Selected = DailyTasks.Any(t => t.Selected);
        }
        if (!task.Selected) task.Set("");
        if (optionsReady && !SaveSettings()) Log("任务选择保存失败","warning");
        Changed();
    }

    public void Log(string text, string type = "info")
    {
        var c = type switch
        {
            "warning" => "#AD701D", "error" => "#BF493B", "ok" => "#228465", _ => "#667993"
        };
        var entry = new Entry(DateTime.Now.ToString("HH:mm:ss"), text, c);
        Logs.Add(entry);
        RunLog?.Add(entry);
        if (Logs.Count > 200) Logs.RemoveAt(0);
    }

    public void SaveRecord(string result, string[] ids, TaskOptions options, string source, DailyReceipt? daily=null)
    {
        var logs=RunLog?.ToArray() ?? [];
        var actions=runActions.Count>0 ? runActions.ToArray() : null;
        RunLog=null;
        runPreviews.Clear();
        runActions.Clear();
        var steps = AllTasks.Where(t => ids.Contains(t.Id))
            .Select(t => new StepResult(t.Id, t.Label, t.State, t.Detail, t.Status,t.FinishedAt)).ToArray();
        var instance = IsPlayer && PlayerChoice?.Key==Startup.Instance && Startup.LastSerial==DeviceAddress
            ? Startup.Instance : "";
        Records.Insert(0, new(DateTime.Now.ToString("yyyy-MM-dd  HH:mm:ss"), DeviceName, result, Elapsed, steps, logs,
            DeviceAddress, options, source, daily, instance, actions));
        if (Records.Count > 40) Records.RemoveAt(Records.Count - 1);
        UpdateTodayRows();
        Changed(nameof(RecentRun));
        Changed(nameof(EmptyHistory));
        try
        {
            Directory.CreateDirectory(Worker.UserFolder);
            File.WriteAllText(HistoryFile + ".tmp", JsonSerializer.Serialize(Records));
            File.Move(HistoryFile + ".tmp", HistoryFile, true);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            Log("本次结果仅保留在内存，无法写入运行记录。", "warning");
        }
    }
}
