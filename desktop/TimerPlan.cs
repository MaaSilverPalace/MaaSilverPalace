using System.IO;
using System.Text.Json.Serialization;

namespace MSA;

public sealed record TimerPlan(Guid Revision, string Serial, bool Enabled, int Hour, int Minute,
    DayOfWeek[] Days, string[] Tasks, bool UseClaims, DateTime? LastSlot = null, string LastNote = "", string Instance = "",
    PracticeSettings? Battle = null, int Version = 0, string[]? WarrantClaims = null, string? DailyStage=null,
    bool ClaimLevels=false)
{
    [JsonIgnore]
    public bool Valid => !string.IsNullOrWhiteSpace(Serial) && Revision != Guid.Empty &&
        Hour is >= 0 and < 24 && Minute is >= 0 and < 60 &&
        Days is { Length: > 0 and <= 7 } && Days.All(d => Enum.IsDefined(d)) && Days.Distinct().Count() == Days.Length &&
        Tasks is { Length: > 0 and <= 6 } && Tasks[0] == "enter" &&
        Tasks.All(t => t is "enter" or "mail" or "sign" or "warrant" or "estate" or "battle") &&
        (Tasks.Contains("battle") ? Battle is { Valid: true, Refill: false } : Battle == null) &&
        Tasks.Distinct().Count() == Tasks.Length &&
        (!ClaimLevels || Version>=4 && UseClaims && Tasks.Contains("warrant")) &&
        (DailyStage==null || Version>=3 && Tasks.Contains("warrant") && DailyProfile.Compatible(DailyStage,Battle)) &&
        (WarrantClaims==null || (Version>=2 && UseClaims && Tasks.Contains("warrant") &&
            WarrantClaims is {Length: >0 and <=3} && WarrantClaims.All(t=>t is "day" or "week" or "season") &&
            WarrantClaims.Distinct().Count()==WarrantClaims.Length));

    public bool Matches(TimerPlan other) => Valid && Enabled && Revision == other.Revision &&
        Serial == other.Serial && Instance==other.Instance && Hour == other.Hour && Minute == other.Minute &&
        Battle == other.Battle && UseClaims == other.UseClaims && Days.SequenceEqual(other.Days) && Tasks.SequenceEqual(other.Tasks) &&
        DailyStage==other.DailyStage && ClaimLevels==other.ClaimLevels && (WarrantClaims ?? []).SequenceEqual(other.WarrantClaims ?? []);

    public TaskOptions RunOptions(TaskOptions options) => Valid && UseClaims ?
        options.RestrictWarrant(WarrantClaims,ClaimLevels) : options.ChecksOnly();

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

public sealed partial class Workspace
{
    private const string TimerFile = "schedule.json";
    private TimerPlan? schedule;
    private DateTime? nextSlot;
    public string[] Hours { get; } = Enumerable.Range(0, 24).Select(i => i.ToString("00")).ToArray();
    public string[] Minutes { get; } = Enumerable.Range(0, 60).Select(i => i.ToString("00")).ToArray();
    public TaskChoice[] Days { get; } = new[] { "周一", "周二", "周三", "周四", "周五", "周六", "周日" }
        .Select((name, i) => new TaskChoice(((i + 1) % 7).ToString(), name)).ToArray();
    public TaskChoice[] TimedTasks { get; } = [new("mail","邮件奖励"), new("sign","活动签到"), new("estate","地产收益"), new("battle","自动战斗"), new("warrant","侦探行令")];
    public int Hour { get; set { if (field != value) { field = value; TimerEdited(); } } } = 9;
    public int Minute { get; set { if (field != value) { field = value; TimerEdited(); } } }
    public bool TimerEnabled { get; set { if (field != value) { field = value; TimerEdited(); } } }
    public bool TimerClaims { get; set { if (field != value) { field = value; TimerEdited(); } } }
    public bool TimerDaily { get; set { if (field != value) { field=value; TimerEdited(); } } }
    public string TimerInfo { get; private set; } = "";
    public bool TimerBattleSelected => TimedTasks.Any(t => t.Id == "battle" && t.Selected);
    public string TimerBattleHint => TimerDaily ? "按需 1 局 · 最多 30 精力 · "+DailyTargetHint : Practice.Valid ?
        $"保存后 · {Practice.Budget} · 不使用道具" + (FarmEnabled ? " · 按计划限次" : "") :
        "请调整自动战斗的消耗上限或预留精力";
    private void TimerEdited()
    {
        TimerInfo = schedule is { Enabled: true } ? "修改未保存，仍按原定时运行" : "修改未保存，保存后生效";
        Changed(nameof(TimerInfo));
        Changed(nameof(TimerButton));
        Changed(nameof(TimerBattleSelected));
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
    public string TimerResult => string.IsNullOrWhiteSpace(schedule?.LastNote) ? "暂时没有触发记录" : schedule.LastNote;
    public string TimerScope => schedule is not { Enabled: true } plan ? "保存并启用后按本机时间运行" :
        plan.DailyStage!=null ? $"按需 {plan.DailyStage} · {plan.Battle!.TierLabel} · 最多 30 精力" :
        string.Join("、", Tasks.Where(t => plan.Tasks.Contains(t.Id)).Select(t => t.Label)) +
        (plan.Battle is {} battle ? $" · {battle.Budget}" : plan.UseClaims ? " · 按任务设置" : " · 不领奖");
    public string TimerDetails => schedule is { Enabled:true, DailyStage:not null } plan ?
        TimerScope+"\n"+string.Join("、",Tasks.Where(t=>plan.Tasks.Contains(t.Id)).Select(t=>t.Label))+
        "\n"+(plan.UseClaims ? "免费奖励按任务设置领取" : "免费日常仅检查")+" · 不使用道具" : TimerScope;

    private static TimerPlan? LoadSchedule()
    {
        var saved = LocalStore.Load<TimerPlan>(TimerFile);
        if (saved is { Version:0, Battle: { } legacy })
            saved = saved with { Version=1, Battle=legacy with { Tier=1 } };
        // Retain free tasks from old schedules without opting them into combat.
        if (saved?.Tasks?.Contains("dungeon") == true && saved.Battle == null)
            return saved with { Tasks = saved.Tasks.Where(t => t != "dungeon").ToArray() };
        return saved;
    }

    private void LoadTimer(DateTime now)
    {
        foreach (var t in TimedTasks) t.Selected = t.Id is "mail" or "sign";
        try
        {
            var saved = LoadSchedule();
            if (saved == null) return;
            if (!saved.Valid) { TimerInfo = "旧定时配置无效，请重新设置"; return; }
            schedule = saved;
            nextSlot = saved.After(now);
            TimerEnabled = saved.Enabled;
            Hour = saved.Hour;
            Minute = saved.Minute;
            TimerClaims = saved.UseClaims;
            TimerDaily = saved.DailyStage!=null;
            foreach (var t in TimedTasks) t.Selected = saved.Tasks.Contains(t.Id);
            foreach (var day in Days) day.Selected = saved.Days.Contains((DayOfWeek)int.Parse(day.Id));
        }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            TimerInfo = "定时配置读取失败，请重新设置";
        }
        finally
        {
            if (schedule != null) TimerInfo = "";
            foreach (var item in Days.Concat(TimedTasks)) item.Edited = TimerEdited;
        }
    }

    private static FileStream ScheduleLock()
    {
        Directory.CreateDirectory(Worker.UserFolder);
        return File.Open(Path.Combine(Worker.UserFolder, "schedule.lock"), FileMode.OpenOrCreate,
            FileAccess.ReadWrite, FileShare.None);
    }

    public bool SaveTimer(DateTime now)
    {
        var days = Days.Where(d => d.Selected).Select(d => (DayOfWeek)int.Parse(d.Id)).ToArray();
        var ids = new[] { "enter" }.Concat(SelectedKeys(TimedTasks)).ToArray();
        var target = Online ? DeviceAddress : schedule?.Serial ?? "";
        bool useDaily = ids.Contains("battle") && TimerDaily;
        var next = new TimerPlan(Guid.NewGuid(), target, TimerEnabled, Hour, Minute,
            days, ids, TimerClaims, schedule?.LastSlot, schedule?.LastNote ?? "",
            IsPlayer && PlayerChoice!=null && Startup.LastSerial==target ? PlayerChoice.Key : "",
            useDaily ? DailyBattle : ids.Contains("battle") ? Practice : null, 4,
            ids.Contains("warrant") && TimerClaims && ClaimWarrant ? Options.WarrantTabs : null,
            useDaily ? DailyStage : null, ids.Contains("warrant") && TimerClaims && ClaimLevels);
        if (!TimerEnabled && schedule != null && !next.Valid)
            next = schedule with { Revision = Guid.NewGuid(), Enabled = false };
        if (TimerEnabled && (!Online || GameVersion == "未安装"))
            TimerInfo = "请先连接已安装游戏的设备";
        else if (TimerEnabled && useDaily && (!ids.Contains("warrant") || !HasDailyTab))
            TimerInfo = "行令日常需勾选侦探行令和当日纪事";
        else if (next.Battle is { Valid: false })
            TimerInfo = "请先检查自动战斗设置和预留精力";
        else if (!next.Valid)
            TimerInfo = days.Length == 0 ? "请选择至少一天" : "请检查设备和时间";
        else
        {
            try
            {
                using var locked = ScheduleLock();
                var current = LoadSchedule();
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
    public TimerPlan? TakeDue(DateTime now)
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
            var reason = now >= due.AddMinutes(1) ? "已错过运行时间" :
                Busy ? "有任务正在运行" :
                !match || (!Online || DeviceAddress != schedule.Serial) && !reconnect ? "绑定设备未连接" :
                GameVersion == "未安装" ? "游戏未安装" : "";
            var note = due.ToString("MM/dd HH:mm") + "  " + (reason == "" ? "已触发 · 等待结果" : "跳过 · " + reason);
            var marked = schedule with { LastSlot = due, LastNote = note };
            LocalStore.Save(TimerFile, marked);
            schedule = marked;
            nextSlot = schedule.After(now);
            Log("定时任务 · " + note, reason == "" ? "info" : "warning");
            Changed();
            return reason == "" ? marked : null;
        }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            // Failing closed is safer than running without a durable deduplication marker.
            nextSlot = schedule?.After(now);
            TimerInfo = "定时记录写入失败，本次跳过";
            Log(TimerInfo, "warning");
            Changed();
            return null;
        }
    }

    // A reserved occurrence may end during device startup, before a run
    // record exists. Never replace another window's plan or a newer result.
    public void FinishTimer(TimerPlan due, Record? record, string reason)
    {
        if(due.LastSlot is not DateTime slot || schedule==null || !due.Matches(schedule)) return;
        var outcome="未开始 · "+(string.IsNullOrWhiteSpace(reason) ? "请检查设备和任务设置" : reason);
        if(record!=null && record.Serial==due.Serial && record.Source is "定时运行" or "定时检查" &&
           record.Steps.Select(s=>s.Key).SequenceEqual(due.Tasks))
        {
            var unresolved=record.Steps.FirstOrDefault(s=>s.Pending && s.Status!="skip");
            var waiting=record.Steps.Count(s=>s.Available);
            var detail=unresolved!=null ? unresolved.Label+" · "+unresolved.Detail :
                waiting>0 ? $"{waiting} 项待领" : record.Daily?.Summary ??
                record.Steps.FirstOrDefault(s=>s.Status is "limited" or "quota")?.Detail;
            outcome=record.Outcome+" · "+record.Duration+(string.IsNullOrWhiteSpace(detail) ? "" : " · "+detail);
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
