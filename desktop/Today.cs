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
    public string[] DailyQueue => ["enter","mail","sign","estate","warrant"];
    public string[] SelectedQueue => DailyTasks.Where(t => t.Selected).Select(t => t.Id).ToArray() is { Length: > 0 } ids
        ? ["enter", .. ids] : [];
    private IEnumerable<StepResult> TodaySteps
    {
        get
        {
            if(HistorySerial is not {Length:>0} serial) yield break;
            foreach(var record in Records)
            {
                if(record.Serial!=serial || !DateTime.TryParse(record.Date,out var end)) continue;
                foreach(var step in record.Steps)
                    if(GameDayStart(step.At ?? end)==day) yield return ResolveTodayStep(record,step,end);
            }
        }
    }
    private StepResult ResolveTodayStep(Record record,StepResult step,DateTime end)
    {
        // A one-round run can be interrupted and its original submission
        // reconciled later. Do not rewrite history or infer that a whole plan
        // succeeded just because a different fight used the same stage.
        if(step.Key!="battle" || step.Status is not ("manual" or "stopped" or "failed") ||
           record.Source is not ("单次挑战" or "行令日常") || record.ActionIds is not {Length:>0} ids)
            return step;
        var matched=TodayBattles.Where(e=>ids.Contains(e.Id)).ToArray();
        if(matched is not [{Claim:"single"} receipt] || receipt.At < end) return step;
        return step with {State="已核实",Status="reconciled",At=receipt.At,
            Detail=$"{receipt.Task.Name} · 单倍 30 精力 · 中断后已核实结算"};
    }
    private StepResult? RecentStep(string key) => TodaySteps
        .FirstOrDefault(s=>s.Key==key && s.Status!="skip" && s.State!="未执行");
    private string Badge(string key)
    {
        var step=RecentStep(key);
        if(step==null) return "";
        if(step.Status=="quota") return "已跳过";
        if(step.Pending) return "需处理";
        if(step.Status=="limited") return "精力不足";
        if(step.Available) return "待领取";
        if(step.Status=="claimed") return "已领取";
        if(step.Status=="reconciled") return "已核实";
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
            row.SetToday(Badge(row.Id), RecentStep(row.Id)?.Detail ?? "");
    }
    private TaskRow[] Tracked => Tasks.Where(t=>t.Id!="enter" && t.Selected).ToArray();
    private int Completed => Tracked.Count(t=>RecentStep(t.Id) is { Pending:false, Status:not ("limited" or "quota") });
    public string TodayCount => HistorySerial=="" || Tracked.Length==0 ? "—" : $"{Completed} / {Tracked.Length}";
    public string TodayAvailable => Tracked.Count(t=>RecentStep(t.Id)?.Available==true) is >0 and var count
        ? $"{count} 项待领" : "";
    public double TodayPercent => HistorySerial=="" || Tracked.Length==0 ? 0 : 100d*Completed/Tracked.Length;
    public string TodayHint => HistorySerial=="" ? "连接设备后读取今天的记录" : "点击查看今日简报。已选任务含检查，不含进入游戏。\n"+
        string.Join("\n",Tracked.Select(t=>t.Label+" · "+(RecentStep(t.Id)?.Detail ?? "尚未运行")));
    private WarrantSnapshot? TodayPass => Warrant is { } w && DateTime.TryParse(w.At,out var time) && GameDayStart(time)==day ? w : null;
    private WarrantMission[] PassRows(string tab) => TodayPass?.Items.Where(x=>x.Tab==tab).ToArray() ?? [];
    private static int Met(WarrantMission[] items) => items.Count(i=>i.Status is "已完成" or "已领取" or "可领取");
    private static string RatioText(WarrantMission[] rows) => rows.Length==0 ? "—" : $"{Met(rows)} / {rows.Length}";
    private bool PartialDay => PassRows("day") is {Length:>0} rows && !DailyReceipt.CompleteList(rows);
    public string DailyMeter => PartialDay ? "待核对" : RatioText(PassRows("day"));
    public string PassCaption => TodayPass is { } pass ? $"行令 · {pass.Level} 级" : "行令日常";
    public string PassExtra => TodayPass?.Items.Count(i=>i.Status=="可领取") is >0 and var n ? $"{n} 待领" :
        PartialDay ? "" :
        PassRows("day") is { Length:>0 } rows ? (Met(rows)==rows.Length ? "已达标" : "进度") : "待检查";
    public string PassHint => TodayPass is { } w ?
        $"当日 {DailyMeter}    本周 {RatioText(PassRows("week"))}    本期 {RatioText(PassRows("season"))}\n"+
        $"最近检查 {ShortTime(w.At)} · 已达标的奖励仍可能待领取" :
        Warrant is { } old ? $"最近检查 {ShortTime(old.At)}，今天尚未更新" : "检查行令后查看日常与周常进度";
    public string ResourceCaption => HasPending ? "待核对" : "资源明细";
    public string BriefDate => day.ToUniversalTime().AddHours(8).ToString("MM 月 dd 日") + "   ·   国服 04:00 刷新";
    public string BriefDevice => HistorySerial=="" ? "尚未连接设备" :
        Online ? DeviceName : PlayerChoice!.Name+" · 上次连接";
    public string BriefClaimed => PartialDay || PassRows("day").Length==0 ? "—" :
        $"{PassRows("day").Count(m=>m.Status=="已领取")} 项";
    private bool HasLedger => HistorySerial!="" && ledgerError=="";
    public string BriefBattles => HasLedger ? $"{TodayBattles.Length} 局" : "—";
    public string BriefSpent => HasLedger ? $"{TodayBattles.Sum(e=>e.Claim=="single" ? 30 : 60)} 点" : "—";
    public ResourceTotal[] BriefTotals => !HasLedger ? [] :
        Tally(TodayBattles,ResourceRows.Where(r=>!r.NeedsReview && GameDayStart(r.RecordedAt)==day).ToArray()).ToArray();
    public string BriefEmpty => !HasLedger ? (ledgerError!="" ? ledgerError : "连接游戏后可查看本机记录。") :
        TodayBattles.Length>0 ? "已核实结算，未读到掉落明细。" : "今天还没有核实的日常收益。";
    public bool BriefPending => HasPending;
    public string BriefNote => BriefPending ? "有操作待核对，未计入已核实的收支。" :
        TodayBattles.Any(e=>e.Loot is not { Count:>0 }) ? "部分战斗未识别出掉落，本页仅统计已核实的数量。" :
        "任务显示最近一次结果，收益按今天已核实的数量合计。";
    public TaskRow[] BriefTasks => Tasks.Where(t=>t.Id!="enter").ToArray();
    public string ResultHint
    {
        get
        {
            if(RecentRun is not { } last) return RecentHint;
            var failure=last.Steps.FirstOrDefault(s=>s.Pending && s.Status!="skip");
            if(failure?.Key=="battle" && RecentStep("battle") is {Status:"reconciled"} settled)
                return settled.Detail;
            if(failure!=null) return failure.Label+" · "+failure.Detail;
            var ready=last.Steps.Where(s=>s.Available).Select(s=>s.Label).ToArray();
            if(ready.Length>0) return "有奖励尚未领取 · "+string.Join("、",ready);
            if(last.Daily!=null) return last.Daily.Summary;
            var battle=last.Steps.FirstOrDefault(s=>s.Key=="battle");
            if(battle!=null) return battle.Detail;
            var detail=last.Steps.FirstOrDefault(s=>s.Key=="estate" && s.Status=="done");
            return detail?.Detail ?? LastSummary;
        }
    }
    public string SuggestedAction => HasPending ? "核对资源" : RecentRun?.Steps.Any(s=>s.Pending && s.Status!="skip")==true ? "查看原因" : "查看记录";
    public string CurrentRun { get; set; } = "";
    public string RunPreview => Busy && CurrentRun.Length>0 ?
        CurrentRun + (AllTasks.FirstOrDefault(t=>t.Status=="running") is {} running ? " · "+running.Label : "") :
        IsPc && !PcReady ? "PC 国服 · 请先检测游戏" :
        DailyTasks.All(t => !t.Selected) ? "尚未勾选任务" :
        $"已选 {DailyTasks.Count(t => t.Selected)} 项 · " + (BattleTask.Selected ?
            EffectiveBattle(Practice) is not {} battle ? "跳过战斗 · "+FarmSummary :
            battle.Valid ? $"{BattleName} · {NextTier} · 最多消耗 {battle.Maximum} 精力" : "请检查体力计划" : "不消耗精力");
    public string FreeHint => "进入游戏，按设置收取邮件、签到、地产、行令纪事及等级奖励。不进本，不赠礼，不用道具。";
}
