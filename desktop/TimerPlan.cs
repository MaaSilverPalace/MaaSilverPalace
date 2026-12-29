using System.IO;
using System.Text.Json.Serialization;

namespace MSA;

public sealed record TimerPlan(Guid Revision, string Serial, bool Enabled, int Hour, int Minute,
    DayOfWeek[] Days, string[] Tasks, bool UseClaims, DateTime? LastSlot = null, string LastNote = "", string Instance = "",
    PracticeSettings? Battle = null, int Version = 0, string[]? WarrantClaims = null, string? DailyStage=null,
    bool ClaimLevels=false, bool? AutoLaunch=null, bool CloseAfterRun=false)
{
    public const int QueueVersion = 7;
    [JsonIgnore] public bool FollowsQueue => Version == QueueVersion;

    [JsonIgnore]
    public bool Valid => !string.IsNullOrWhiteSpace(Serial) && Revision != Guid.Empty &&
        Hour is >= 0 and < 24 && Minute is >= 0 and < 60 &&
        Days is { Length: > 0 and <= 7 } && Days.All(d => Enum.IsDefined(d)) && Days.Distinct().Count() == Days.Length &&
        (FollowsQueue
            ? Tasks is { Length: 0 } && !UseClaims && Battle == null && WarrantClaims == null &&
              DailyStage == null && !ClaimLevels && AutoLaunch == null && !CloseAfterRun
            : Version is >= 0 and < QueueVersion && ValidLegacyTasks);

    // Older timers keep their saved permissions until explicitly saved again.
    private bool ValidLegacyTasks =>
        Tasks is { Length: > 0 and <= 6 } && Tasks[0] == "enter" &&
        Tasks.All(t => t is "enter" or "mail" or "sign" or "warrant" or "estate" or "battle") &&
        (Tasks.Contains("battle") ? Battle is { Valid: true, Refill: false } : Battle == null) &&
        Tasks.Distinct().Count() == Tasks.Length &&
        (!ClaimLevels || Version>=4 && UseClaims && Tasks.Contains("warrant")) &&
        (!CloseAfterRun || Version>=6 && Tasks.Length>1) &&
        DailyStage==null &&
        (WarrantClaims==null || (Version>=2 && UseClaims && Tasks.Contains("warrant") &&
            WarrantClaims is {Length: >0 and <=3} && WarrantClaims.All(t=>t is "day" or "week" or "season") &&
            WarrantClaims.Distinct().Count()==WarrantClaims.Length));

    // The old one-round allowance must never become authorization for an entire plan.
    public TimerPlan MigrateLegacyDaily() => DailyStage == null || Tasks == null ? this : this with
    {
        Tasks = Tasks.Where(id => id != "battle").ToArray(),
        Battle = null, DailyStage = null
    };

    public bool Matches(TimerPlan other) => Valid && other.Valid && Enabled && other.Enabled && Version == other.Version && Revision == other.Revision &&
        Serial == other.Serial && Instance==other.Instance && Hour == other.Hour && Minute == other.Minute &&
        Battle == other.Battle && UseClaims == other.UseClaims && Days.SequenceEqual(other.Days) && Tasks.SequenceEqual(other.Tasks) &&
        AutoLaunch==other.AutoLaunch && CloseAfterRun==other.CloseAfterRun &&
        DailyStage==other.DailyStage && ClaimLevels==other.ClaimLevels && (WarrantClaims ?? []).SequenceEqual(other.WarrantClaims ?? []);

    public TaskOptions RunOptions(TaskOptions options) => Valid && UseClaims ?
        options.RestrictWarrant(WarrantClaims,ClaimLevels) : options.WithoutClaims();

    public string[] LegacyTasks(IEnumerable<string> selected)
    {
        var remaining=Tasks.Where(id=>id is "enter" or "battle" ||
            (UseClaims && selected.Contains(id))).ToArray();
        return remaining is ["enter"] && Tasks.Length>1 ? [] : remaining;
    }

    public DateTime? After(DateTime now)
    {
        if (!Enabled || !Valid) return null;
        for (var d = 0; d <= 7; d++)
        {
            var date = now.Date.AddDays(d).AddHours(Hour).AddMinutes(Minute);
            if (date > now && date != LastSlot && Days.Contains(date.DayOfWeek)) return date;
        }
        return null;
    }
}

// Capture the actual queue once per occurrence. It can change before the run finishes.
public sealed record TimerRun(TimerPlan Plan, string[] Tasks, TaskOptions Options, PracticeSettings? Battle,
    bool AutoLaunch, bool CloseAfterRun)
{
    public string Source => "定时运行";
}

public sealed partial class Workspace
{
    private const string TimerFile = "schedule.json";
    private TimerPlan? schedule;
    private DateTime? nextSlot;
    public string[] Hours { get; } = Enumerable.Range(0, 24).Select(i => i.ToString("00")).ToArray();
    public string[] Minutes { get; } = Enumerable.Range(0, 60).Select(i => i.ToString("00")).ToArray();
    public TaskChoice[] Days { get; } = new[] { "周一", "周二", "周三", "周四", "周五", "周六", "周日" }
        .Select((name, i) => new TaskChoice(((i + 1) % 7).ToString(), name)).ToArray();
    public int Hour { get; set { if (field != value) { field = value; TimerEdited(); } } } = 9;
    public int Minute { get; set { if (field != value) { field = value; TimerEdited(); } } }
    public bool TimerEnabled { get; set { if (field != value) { field = value; TimerEdited(); } } }
    public string TimerInfo { get; private set; } = "";
    private DayOfWeek[] SelectedDays() => Days.Where(d=>d.Selected).Select(d=>(DayOfWeek)int.Parse(d.Id)).ToArray();
    // The saved scope remains active until SaveTimer. While editing a new
    // time or weekday the lower preview shows what saving would activate.
    private TimerPlan? LegacyPreview => schedule is {Enabled:true,FollowsQueue:false} plan &&
        TimerEnabled && Hour==plan.Hour && Minute==plan.Minute && plan.Days.ToHashSet().SetEquals(SelectedDays())
            ? plan : null;
    private const string NoWarrantWork="未开启行令领取，到点跳过";

    private string[] LegacyLabels(TimerPlan plan)
    {
        var tasks=plan.LegacyTasks(SelectedQueue);
        if(tasks.Length==0) return ["无已勾选的旧任务，到点跳过"];
        var options=plan.RunOptions(Options);
        if(options.SkipWarrantOnly(tasks)) return [NoWarrantWork];
        var labels=new List<string>();
        foreach(var row in RowsFor(tasks))
        {
            if(row==EnterTask && !(plan.AutoLaunch ?? AutoLaunch)) continue;
            if(row!=WarrantTask) { labels.Add(row.QueueLabel); continue; }
            var rewards=(options.WarrantTabs ?? []).Select(tab=>tab switch
            {
                "day"=>"每日纪事", "week"=>"每周纪事", _=>"本期纪事"
            }).ToList();
            if(options.ClaimLevels) rewards.Add("等级奖励");
            labels.Add(row.Label+"（"+(rewards.Count==0 ? "未开启，跳过" : string.Join("、",rewards))+"）");
        }
        if(labels.Count==0) labels.Add("检查游戏画面");
        if(plan.CloseAfterRun && tasks.Length>1) labels.Add(ExitTask.QueueLabel);
        return labels.ToArray();
    }
    public string[] TimerQueueSteps
    {
        get
        {
            var labels=LegacyPreview is {} legacy ? LegacyLabels(legacy) :
                Options.SkipWarrantOnly(QueueTasks) ? [NoWarrantWork] :
                HasQueue ? QueueRows.Where(t=>t.Selected).Select(t=>t.QueueLabel).ToArray() :
                ["请先在任务中心勾选要运行的任务"];
            return labels.Select((label,i)=>(i==0 ? "" : " → ")+label).ToArray();
        }
    }
    public string TimerQueuePreview => string.Concat(TimerQueueSteps);
    public string TimerQueueHint => schedule is { Enabled:true, FollowsQueue:false }
        ? LegacyPreview!=null ? "当前按旧定时执行。重新保存后，将跟随任务中心的勾选、顺序和设置。"
            : "这里预览保存后的队列。保存前仍按上方旧定时执行。"
        : "到点按任务中心最新的勾选、顺序和设置执行，修改队列后无需重新保存定时。";
    public bool ShowTimerBattle => LegacyPreview is {} legacy ? legacy.Battle!=null : BattleTask.Selected;
    public string TimerBattleHint => LegacyPreview is {} legacy
        ? (legacy.Battle is {} saved ? $"旧定时自动战斗 · {saved.Budget}" : "")
        : NextBattle.Valid
        ? $"自动战斗 · {NextBattle.Budget}{(AllowWeekly ? " · 可领周奖励" : "")}"
        : "请先检查自动战斗的消耗上限和预留精力";
    private void TimerEdited()
    {
        TimerInfo = schedule is { Enabled: true } ? "修改未保存，仍按原定时运行" : "修改未保存，保存后生效";
        Changed(nameof(TimerInfo));
        Changed(nameof(TimerButton));
        Changed(nameof(TimerQueueSteps));
        Changed(nameof(TimerQueuePreview));
        Changed(nameof(TimerQueueHint));
        Changed(nameof(ShowTimerBattle));
        Changed(nameof(TimerBattleHint));
    }
    public string ScheduleSummary => nextSlot is DateTime due ?
        (due.Date == DateTime.Today ? "今天 " : due.Date == DateTime.Today.AddDays(1) ? "明天 " : due.ToString("MM/dd ")) +
        due.ToString("HH:mm") : "未启用";
    public string ScheduledDevice => schedule is { Enabled: true } plan ? $"绑定设备  {plan.Serial}" :
        Online ? $"当前设备  {DeviceAddress}" : "启用前请先连接设备";
    public string TimerButton => schedule is { Enabled: true } plan && Online && TimerEnabled &&
        (DeviceAddress != plan.Serial || (plan.Instance ?? "")!=(IsPlayer ? PlayerChoice?.Key ?? "" : "")) ?
        "改绑当前设备" : "保存定时";
    public string TimerResult => string.IsNullOrWhiteSpace(schedule?.LastNote) ? "暂时没有触发记录" : StepResult.DisplayStatus(schedule.LastNote);
    public string TimerScope => schedule is not { Enabled: true } plan ? "保存并启用后按本机时间运行" :
        plan.FollowsQueue ? (Options.SkipWarrantOnly(QueueTasks) ? NoWarrantWork :
            HasQueue ? $"跟随任务中心 · {QueueCount} 项" : "队列为空，到点跳过") :
        "旧定时 · " + string.Join("、", LegacyLabels(plan)) +
        (plan.Battle is {} battle ? $" · {battle.Budget}" : "");
    public string TimerDetails => schedule is { Enabled:true, FollowsQueue:true }
        ? TimerQueuePreview + (BattleTask.Selected ? "\n" + TimerBattleHint : "") : TimerScope;

    private static TimerPlan? LoadSchedule() => LoadSchedule(out _);

    private static TimerPlan? LoadSchedule(out bool migratedDaily)
    {
        var saved = LocalStore.Load<TimerPlan>(TimerFile);
        migratedDaily = saved is {FollowsQueue:false, DailyStage:not null};
        if (saved is { FollowsQueue:true }) return saved;
        saved = saved?.MigrateLegacyDaily();
        if (saved is { Version:0, Battle: { } legacy })
            saved = saved with { Version=1, Battle=legacy with { Tier=1 } };
        // Retain free tasks from old schedules without opting them into combat.
        if (saved?.Tasks?.Contains("dungeon") == true && saved.Battle == null)
            return saved with { Tasks = saved.Tasks.Where(t => t != "dungeon").ToArray() };
        return saved;
    }

    private void LoadTimer(DateTime now)
    {
        try
        {
            var saved = LoadSchedule(out var migratedDaily);
            if (saved == null) return;
            if (!saved.Valid) { TimerInfo = "旧定时配置无效，请重新设置"; return; }
            schedule = saved;
            nextSlot = saved.After(now);
            TimerEnabled = saved.Enabled;
            Hour = saved.Hour;
            Minute = saved.Minute;
            foreach (var day in Days) day.Selected = saved.Days.Contains((DayOfWeek)int.Parse(day.Id));
            TimerInfo = migratedDaily ? "旧版单局定时已移除战斗。重新保存后跟随任务中心。" : "";
        }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            TimerInfo = "定时配置读取失败，请重新设置";
        }
        finally
        {
            foreach (var item in Days) item.Edited = TimerEdited;
        }
    }

    // Serialize queue edits and slot reservation across desktop instances.
    private static FileStream ScheduleLock(bool writingSettings=false)
    {
        if (!writingSettings) WaitForSettings();
        Directory.CreateDirectory(Worker.UserFolder);
        return File.Open(Path.Combine(Worker.UserFolder, "schedule.lock"), FileMode.OpenOrCreate,
            FileAccess.ReadWrite, FileShare.None);
    }

    public bool SaveTimer(DateTime now)
    {
        var days = SelectedDays();
        var target = Online ? DeviceAddress : schedule?.Serial ?? "";
        var next = new TimerPlan(Guid.NewGuid(), target, TimerEnabled, Hour, Minute,
            days, [], false, schedule?.LastSlot, schedule?.LastNote ?? "",
            IsPlayer && PlayerChoice!=null && Startup.LastSerial==target ? PlayerChoice.Key : "",
            Version:TimerPlan.QueueVersion);
        if (!TimerEnabled && schedule != null && !next.Valid)
            next = schedule with { Revision = Guid.NewGuid(), Enabled = false };
        if (TimerEnabled && (!Online || GameVersion == "未安装"))
            TimerInfo = "请先连接已安装游戏的设备";
        else if (TimerEnabled && !HasQueue)
            TimerInfo = "请先在任务中心勾选要运行的任务";
        else if (TimerEnabled && BattleTask.Selected && !NextBattle.Valid)
            TimerInfo = "请先检查自动战斗设置和预留精力";
        else if (!next.Valid)
            TimerInfo = days.Length == 0 ? "请选择至少一天" : "请检查设备和时间";
        else
        {
            try
            {
                using var locked = ScheduleLock();
                var current = LoadSchedule();
                if (current is {Valid:true} && current.Revision!=schedule?.Revision ||
                    TimerEnabled && (!QueueCurrent() || !ActivitySettingsCurrent(QueueTasks)))
                {
                    TimerInfo = "任务或定时设置未同步，请重新打开助手后再保存";
                    Changed(nameof(TimerInfo));
                    return false;
                }
                if (current != null && current.Serial == next.Serial)
                    next = next with { LastSlot = current.LastSlot, LastNote = current.LastNote };
                else if (current != null) next = next with { LastSlot = null, LastNote = "" };
                LocalStore.Save(TimerFile, next);
                schedule = next;
                nextSlot = next.After(now);
                TimerInfo = TimerEnabled ? "已保存并启用" : "定时任务已关闭";
                Changed();
                return true;
            }
            catch (Exception ex) when (LocalStore.StorageError(ex))
            {
                TimerInfo = "保存失败，请检查目录权限或其他实例";
            }
        }
        Changed(nameof(TimerInfo));
        return false;
    }

    // Reserve the occurrence on disk before submitting any input. Another MSA
    // process, a clock rollback or a restart cannot trigger the same slot twice.
    public TimerRun? TakeDue(DateTime now)
    {
        if (schedule == null || nextSlot is not DateTime due || now < due) return null;
        try
        {
            using var locked = ScheduleLock();
            var persisted = LoadSchedule();
            if (persisted == null || !persisted.Matches(schedule))
            {
                schedule = null;
                nextSlot = null;
                TimerEnabled = false;
                TimerInfo = "定时设置已在其他窗口更改，本窗口已停用";
                Changed();
                return null;
            }
            if (persisted.LastSlot >= due)
            {
                schedule = persisted;
                nextSlot = schedule.After(now);
                Changed();
                return null;
            }
            bool match = IsPc==IsPcSerial(schedule.Serial) && (IsPc
                ? PcReady && string.IsNullOrEmpty(schedule.Instance) && schedule.Serial==DeviceAddress
                : string.IsNullOrEmpty(schedule.Instance) || IsPlayer && PlayerChoice?.Key==schedule.Instance);
            bool reconnect=match && !string.IsNullOrEmpty(schedule.Instance) && BoundPlayer(schedule.Serial);
            var tasks = schedule.FollowsQueue ? QueueTasks : schedule.LegacyTasks(SelectedQueue);
            // Leave the slot unclaimed for the window holding the latest permissions.
            if (!QueueCurrent() || !ActivitySettingsCurrent(tasks))
            {
                nextSlot = schedule.After(now);
                TimerInfo = "任务设置未同步，本窗口未触发，请检查保存结果或重新打开助手";
                Log(TimerInfo, "warning");
                Changed();
                return null;
            }
            var reason = now >= due.AddMinutes(1) ? "已错过运行时间" :
                Busy ? "有任务正在运行" :
                !match || (!Online || DeviceAddress != schedule.Serial) && !reconnect ? "绑定设备未连接" :
                GameVersion == "未安装" ? "游戏未安装" :
                tasks.Length==0 ? (schedule.FollowsQueue ? "任务队列为空" : "没有已勾选的旧任务") :
                schedule.FollowsQueue && BattleTask.Selected && !NextBattle.Valid ? "自动战斗设置无效" : "";
            var note = due.ToString("MM/dd HH:mm") + "  " + (reason == "" ? "已触发 · 等待结果" : "跳过 · " + reason);
            var marked = schedule with { LastSlot = due, LastNote = note };
            LocalStore.Save(TimerFile, marked);
            schedule = marked;
            nextSlot = schedule.After(now);
            Log("定时任务 · " + note, reason == "" ? "info" : "warning");
            Changed();
            if (reason != "") return null;
            return marked.FollowsQueue
                ? new(marked, tasks, Options, BattleTask.Selected ? NextBattle : null, AutoLaunch, CloseAfterRun)
                : new(marked, tasks, marked.RunOptions(Options), marked.Battle,
                    marked.AutoLaunch ?? AutoLaunch, marked.CloseAfterRun);
        }
        catch (IOException ex) when ((ex.HResult & 0xffff)==32)
        {
            // Another window may be checking an outdated queue. Retry on the next tick.
            return null;
        }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            // Failing closed is safer than running without a durable deduplication marker.
            nextSlot = schedule?.After(now);
            TimerInfo = "定时设置核对或记录写入失败，本次跳过";
            Log(TimerInfo, "warning");
            Changed();
            return null;
        }
    }

    // A reserved occurrence may end during device startup, before a run
    // record exists. Never replace another window's plan or a newer result.
    public void FinishTimer(TimerRun run, Record? record, string reason)
    {
        var due = run.Plan;
        if(due.LastSlot is not DateTime slot || schedule==null || !due.Matches(schedule)) return;
        var outcome="未开始 · "+(string.IsNullOrWhiteSpace(reason) ? "请检查设备和任务设置" : reason);
        if(record!=null && record.Serial==due.Serial && record.Source==run.Source &&
           record.Steps.Select(s=>s.Key).SequenceEqual(run.CloseAfterRun ? [..run.Tasks,"exit"] : run.Tasks))
        {
            var detail=record.StepSummary;
            // A disabled task can already be marked skipped before the first worker event.
            if(record.Outcome=="失败" && record.Steps is [{Unstarted:true},..] &&
                record.Steps.All(s=>s.Unstarted || s.Skipped) && !string.IsNullOrWhiteSpace(reason) && !detail.Contains(reason))
                detail=detail.Length==0 ? reason : reason+" · "+detail;
            outcome=record.DisplayOutcome+" · "+record.Duration+(string.IsNullOrWhiteSpace(detail) ? "" : " · "+detail);
        }
        try
        {
            using var locked=ScheduleLock();
            var current=LoadSchedule();
            if(current==null || !current.Matches(due) || current.LastSlot!=slot || current.LastNote!=due.LastNote) return;
            var finished=current with { LastNote=slot.ToString("MM/dd HH:mm")+"  "+outcome };
            LocalStore.Save(TimerFile,finished);
            schedule=finished;
            Changed(nameof(TimerResult));
        }
        catch(Exception ex) when(LocalStore.StorageError(ex))
        {
            TimerInfo="定时结果保存失败，请查看运行记录";
            Log(TimerInfo,"warning");
            Changed(nameof(TimerInfo));
        }
    }
}
