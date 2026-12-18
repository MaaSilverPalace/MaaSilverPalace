using System.Text.Json.Serialization;

namespace MSA;

// Persist a run's own post-check. Later checks and the next game day cannot
// change the receipt for a past run.
public sealed record DailyReceipt(int Met, int Claimed, int Energy)
{
    public static bool CompleteList(WarrantMission[] rows) =>
        rows.Length==4 && rows.All(r=>r.Tab=="day" && r.Progress.Length>0 && r.Guide!=null) &&
        rows.Select(r=>r.Guide!.Task).Distinct().Count()==4 &&
        rows.All(r=>
            (r.Status is "已完成" or "可领取" or "已领取" ? r.Percent==100 :
             r.Status=="进行中" && r.Percent<100));

    public static DailyReceipt? From(WarrantSnapshot? report, string serial, string battleStatus)
    {
        if(report is not {Valid:true} || report.Serial!=serial || battleStatus is not ("done" or "satisfied"))
            return null;
        var rows=report.Items.Where(r=>r.Tab=="day").ToArray();
        return CompleteList(rows) ? new(rows.Count(r=>r.Percent==100),
            rows.Count(r=>r.Status=="已领取"),battleStatus=="done" ? 30 : 0) : null;
    }

    [JsonIgnore] public string Summary => $"当日 {Met}/4 · 已领 {Claimed} 项 · " +
        (Energy==0 ? "无需战斗" : $"消耗 {Energy} 精力");
}

public sealed record DailyProfile(string Stage="燃烧实验", int Tier=2, string Mode="party")
{
    public static string[] Stages { get; } = ["燃烧实验","实战锻炼","英雄的道路","重力实验"];
    public static TaskChoice[] Modes { get; } = PracticeSettings.Modes.Where(m=>m.Id!="basic").ToArray();

    [JsonIgnore] public bool Valid => Stages.Contains(Stage) &&
        Tier>=0 && Tier<PracticeSettings.Tiers.Length && Modes.Any(m=>m.Id==Mode);

    public PracticeSettings WithBudget(PracticeSettings defaults) => defaults with
    {
        Tier=Tier, Mode=Mode, Rounds=1, Reward="single", Cap=defaults.Cap==0 ? 30 : Math.Min(30,defaults.Cap),
        Refill=false, WeeklyFirst=false, WeeklyRounds=0
    };

    public static bool Compatible(string? stage,PracticeSettings? battle) =>
        stage!=null && Stages.Contains(stage) && battle is { Valid:true, Refill:false, Cap:30, Rounds:1, Reward:"single" } &&
        Modes.Any(m=>m.Id==battle.Mode);
}

public sealed partial class Workspace
{
    private DailyProfile daily = new();
    public string DailyStage
    {
        get => daily.Stage;
        set { if(value!=DailyStage && DailyProfile.Stages.Contains(value)) { daily=daily with {Stage=value}; OptionChanged(); } }
    }
    public int DailyTier
    {
        get => daily.Tier;
        set { if(value!=DailyTier && value>=0 && value<PracticeSettings.Tiers.Length) { daily=daily with {Tier=value}; OptionChanged(); } }
    }
    public string DailyMode
    {
        get => daily.Mode;
        set { if(value!=DailyMode && DailyProfile.Modes.Any(m=>m.Id==value)) { daily=daily with {Mode=value}; OptionChanged(); } }
    }
    public PracticeSettings DailyBattle => daily.WithBudget(Practice);
    public string[] DailyBattleQueue => ["enter","mail","sign","estate","battle","warrant"];
    public bool HasDailyTab => WarrantChoices.Any(t=>t.Id=="day" && t.Selected);
    public bool CanRunStage => TaskIdle && DailyBattle.Valid;
    public bool CanRunDaily => CanRunStage && HasDailyTab;
    public string DailyHint => !HasDailyTab ? "请在侦探行令设置里勾选「当日纪事」。" :
        !DailyBattle.Valid ? "战斗上限或预留不足一局，请调整战斗设置。" :
        "免费日常 + 按需打 1 局，最多 30 精力";
    public string DailyTargetHint => $"{DailyStage} · {DailyBattle.TierLabel} · {DailyBattle.Strategy} · 预留 {DailyBattle.Reserve}";
    public string SingleStageHint => DailyTargetHint+"\n单独挑战 1 局并领取单倍奖励。即使行令已达标也会消耗 30 精力，点击即执行。";
    private string DailyScope(string[] tasks, bool allowClaims)
    {
        bool enabled(string key) => tasks.Contains(key) && allowClaims;
        var free = new List<string>();
        if (enabled("mail") && ClaimMail) free.Add("邮件附件");
        if (enabled("sign") && ClaimSign) free.AddRange(Events.Where(t=>t.Selected).Select(t=>t.Label));
        if (enabled("estate") && ClaimEstate) free.Add("地产收益");
        if (enabled("warrant") && ClaimLevels) free.Add("行录等级奖励");
        var tabs = enabled("warrant") && ClaimWarrant ?
            string.Join("、", WarrantChoices.Where(t=>t.Selected).Select(t=>t.Label)) : "";
        return "免费领取 · " + (free.Count==0 ? "无" : string.Join("、",free)) +
            "\n行令纪事 · " + (tabs.Length==0 ? "仅检查" : "领取已达标的"+tabs);
    }
    public string DailyConfirmation => "独立运行，与左侧队列勾选无关，不更改刷本计划和定时设置。";
    public string DailyTimerConfirmation => ConfirmationForDaily(
        "定时只执行勾选的任务，免费领取按各任务设置。\n"+DailyScope(SelectedKeys(TimedTasks), TimerClaims));
    private string ConfirmationForDaily(string scope) => DailyTargetHint+"\n\n"+scope+
        "\n\n先检查当日纪事。只有「消耗任意精力」未完成时才打一局，单倍领奖最多消耗 30 精力。不会使用稳定剂、晶体或周奖励。"+
        "\n\n只打这里指定的普通本，同名副本仍受计划上限限制。战后复查当日纪事，不追加战斗。";
    public string DailyShortcut => "设置行令日常和定时 · "+DailyTargetHint+"\n"+DailyHint;
    public string DailyRunHint => CanRunDaily ? DailyTargetHint+"\n"+DailyHint+"。按当前设置直接执行，包含城中漫游和地产协助。" : DailyHint;
    public void FillDailyTimer()
    {
        if(!CanRunDaily) return;
        foreach(var task in TimedTasks) task.Selected=true;
        TimerClaims=true;
        TimerDaily=true;
        TimerEdited();
        Changed();
    }
}
