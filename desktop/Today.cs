namespace MSA;

public sealed partial class Workspace
{
    // Operations are stored in local time. The mainland server resets at 04:00 UTC+8.
    public static DateTime GameDayStart(DateTime at)
    {
        var zone = TimeSpan.FromHours(8);
        var server = new DateTimeOffset(at).ToOffset(zone);
        var reset = server.AddHours(-4).Date.AddHours(4);
        return new DateTimeOffset(reset,zone).LocalDateTime;
    }
    private DateTime day = GameDayStart(DateTime.Now);
    public void CheckCalendar(DateTime now)
    {
        var reset = GameDayStart(now);
        if (reset == day) return;
        day = reset;
        UpdateTodayRows();
        Changed();
    }
    private (string Serial, DateTime Day, Dictionary<string,StepResult> Steps)? todayIndex;

    private StepResult? RecentStep(string key)
    {
        var serial = HistorySerial;
        if (serial.Length == 0) return null;
        if (todayIndex is not { } index || index.Serial != serial || index.Day != day)
        {
            // Records are newest first. An unexecuted step must not mask an
            // earlier result, and a run may straddle the daily reset.
            index = (serial, day, new());
            foreach(var record in Records)
            {
                if(record.Serial!=serial || !DateTime.TryParse(record.Date,out var end)) continue;
                foreach(var step in record.Steps)
                    if(step.Key is {Length:>0} && step.Status!="skip" && step.State!="未执行" &&
                       GameDayStart(step.At ?? end)==day)
                        index.Steps.TryAdd(step.Key, step);
            }
            todayIndex = index;
        }
        return index.Steps.GetValueOrDefault(key);
    }
    private static string Badge(string key, StepResult? step)
    {
        if(step==null) return "";
        if(step.Status=="quota") return "已跳过";
        if(step.Pending) return step.Status=="stopped" || step.State=="已停止" ? "已停止" : "失败";
        if(step.Status=="limited") return "精力不足";
        if(step.Available) return "待领取";
        if(step.Status=="clicked") return "已点击";
        if(step.Status=="claimed") return "已领取";
        if(step.Status=="satisfied") return "已达标";
        if(step.Status=="empty" && key=="estate") return "冷却中";
        if(step.Status=="empty" && key=="warrant") return "暂无可领";
        if(step.Detail.Contains("仅检查") || key=="warrant") return "已检查";
        if(step.Status=="empty") return "无需领取";
        return step.Status=="done" || step.State=="已完成" ? "已完成" : "";
    }
    public void UpdateTodayRows()
    {
        BattleTask.Describe(FarmCaption);
        foreach(var row in Tasks)
        {
            var step = RecentStep(row.Id);
            row.SetToday(Badge(row.Id, step), step?.DisplayDetail ?? "");
        }
    }
    private TaskRow[] Tracked => OrderedTasks.Where(t=>t.Selected).ToArray();
    private int Completed => Tracked.Count(t=>RecentStep(t.Id) is { Pending:false, Status:not ("limited" or "quota") });
    public string TodayCount => HistorySerial=="" || Tracked.Length==0 ? "—" : $"{Completed} / {Tracked.Length}";
    public string TodayAvailable => Tracked.Count(t=>RecentStep(t.Id)?.Available==true) is >0 and var count
        ? $"{count} 项待领" : "";
    public double TodayPercent => HistorySerial=="" || Tracked.Length==0 ? 0 : 100d*Completed/Tracked.Length;
    public string TodayHint => HistorySerial=="" ? "连接设备后读取今天的记录" : "点击查看今日简报。统计已勾选的任务，不计游戏启停。\n"+
        string.Join("\n",Tracked.Select(t=>t.Label+" · "+(RecentStep(t.Id)?.DisplayDetail ?? "尚未运行")));
    // A one-click collection does not produce a fresh mission list. Keep
    // the saved snapshot, but do not display pre-click counts as current.
    private string RecentCollection
    {
        get
        {
            if (RecentStep("warrant") is not { Status: "clicked" or "empty" } step) return "";
            if (step.At is { } at && Warrant is { } w && DateTime.TryParse(w.At,out var time) && time>at) return "";
            return step.Status;
        }
    }
    private WarrantSnapshot? TodayPass => RecentCollection=="" && Warrant is { } w &&
        DateTime.TryParse(w.At,out var time) && GameDayStart(time)==day ? w : null;
    private WarrantMission[] PassRows(string tab) => TodayPass?.Items.Where(x=>x.Tab==tab).ToArray() ?? [];
    private static int Met(WarrantMission[] items) => items.Count(i=>i.Status is "已完成" or "已领取" or "可领取");
    private static string RatioText(WarrantMission[] rows) => rows.Length==0 ? "—" : $"{Met(rows)} / {rows.Length}";
    private bool PartialDay => PassRows("day") is {Length:>0} rows && !DailyReceipt.CompleteList(rows);
    public string DailyMeter => PartialDay ? "—" : RatioText(PassRows("day"));
    public string PassCaption => "侦探行令";
    public string PassExtra => TodayPass?.Items.Count(i=>i.Status=="可领取") is >0 and var n ? $"{n} 待领" : "";
    public string PassHint => WarrantCoverage+" · 点击打开领取设置";
    public string PassState => !HasWarrantClaims ? "未开启" :
        RecentCollection=="clicked" ? "已点击" :
        RecentCollection=="empty" ? "暂无可领" :
        TodayPass?.Items.Count(i=>i.Status=="已领取") is >0 and var n ? $"已领 {n} 项" : "领取设置";
    public string BriefDate => day.ToUniversalTime().AddHours(8).ToString("MM 月 dd 日") + "   ·   国服 04:00 刷新";
    public string BriefDevice => HistorySerial=="" ? "尚未连接设备" :
        Online ? DeviceName : PlayerChoice!.Name+" · 上次连接";
    public string BriefClaimed => PartialDay || PassRows("day").Length==0 ? "—" :
        $"{PassRows("day").Count(m=>m.Status=="已领取")} 项";
    private bool HasLedger => HistorySerial!="" && ledgerError=="";
    public string BriefBattles => HasLedger ? $"{TodayBattles.Length} 局" : "—";
    public string BriefSpent => HasLedger ? $"{TodayBattles.Sum(e=>e.Claim=="single" ? 30 : 60)} 点" : "—";
    public ResourceTotal[] BriefTotals => !HasLedger ? [] :
        Tally(TodayBattles,ResourceRows.Where(r=>GameDayStart(r.RecordedAt)==day).ToArray()).ToArray();
    public string BriefEmpty => !HasLedger ? (ledgerError!="" ? ledgerError : "连接游戏后可查看本机记录。") :
        TodayBattles.Length>0 ? "已结算，未读到掉落明细。" : "今天还没有日常收益。";
    public string BriefNote => TodayBattles.Any(e=>e.Loot is not { Count:>0 })
        ? "部分战斗未识别出掉落明细，仅统计已识别的数量。"
        : "任务显示最近一次结果，收益按今天的记录合计。";
    public TaskRow[] BriefTasks => OrderedTasks;
    public string ResultHint
    {
        get
        {
            if(RecentRun is not { } last) return RecentHint;
            var failure=last.Steps.FirstOrDefault(s=>s.Pending && s.Status!="skip");
            if(failure!=null) return failure.Label+" · "+failure.DisplayDetail;
            var ready=last.Steps.Where(s=>s.Available).Select(s=>s.Label).ToArray();
            if(ready.Length>0) return "有奖励尚未领取 · "+string.Join("、",ready);
            if(last.Daily!=null) return last.Daily.Summary;
            var battle=last.Steps.FirstOrDefault(s=>s.Key=="battle");
            if(battle!=null) return battle.DisplayDetail;
            var detail=last.Steps.FirstOrDefault(s=>s.Key=="estate" && s.Status=="done");
            return detail?.DisplayDetail ?? LastSummary;
        }
    }
    public string SuggestedAction => RecentRun?.Steps.Any(s=>s.Pending && s.Status!="skip")==true ? "查看原因" : "查看记录";
    public string CurrentRun { get; set; } = "";
    public string RunPreview => Busy && CurrentRun.Length>0 ?
        CurrentRun + (AllTasks.FirstOrDefault(t=>t.Status=="running") is {} running ? " · "+running.Label : "") :
        IsPc && !PcReady ? "PC 国服 · 请先检测游戏" :
        !HasQueue ? (CloseAfterRun ? "关闭游戏需搭配其他任务" : "尚未勾选任务") :
        QueueCount==1 && AutoLaunch ? "仅启动游戏" :
        $"队列 {QueueCount} 项 · " + (BattleTask.Selected ?
            EffectiveBattle(NextBattle) is not {} battle ? "跳过战斗 · "+FarmSummary :
            !battle.Valid ? "请检查体力计划" : battle.Refill ? $"{BattleName} · {battle.RefillSummary}" :
            $"{BattleName} · {NextTier} · 最多消耗 {battle.Maximum} 精力" : "不消耗精力");
    public string FreeHint => DailyQueue.Length>1 ? "领取已勾选的免费奖励 · "+string.Join("、",RowsFor(DailyQueue.Skip(1)).Select(t=>t.Label)) : "请先在任务中心勾选免费奖励任务";
}
