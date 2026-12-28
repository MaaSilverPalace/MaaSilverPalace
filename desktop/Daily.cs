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

public sealed record DailyProfile(string Stage="燃烧实验", int Tier=2, string Mode=PracticeSettings.DefaultMode)
{
    public static string[] Stages { get; } = ["燃烧实验","实战锻炼","英雄的道路","重力实验"];
    public string Mode { get; init; } = BattleStrategy.Upgrade(Mode);
    public static BattleStrategy[] Modes => PracticeSettings.Modes;

    // Keep the saved selection when switching platforms. Execution always
    // checks the active platform separately, without substituting a stage.
    [JsonIgnore] public bool Valid => Workspace.PcSingleStages.Contains(Stage) &&
        Tier>=0 && Tier<PracticeSettings.Tiers.Length && Modes.Any(m=>m.Id==Mode);

    public PracticeSettings WithBudget(PracticeSettings defaults) => defaults with
    {
        Tier=Tier, Mode=Mode, Rounds=1, Reward="single", Cap=defaults.Cap==0 ? 30 : Math.Min(30,defaults.Cap),
        WeeklyFirst=false, WeeklyRounds=0
    };

    public static bool Compatible(string? stage,PracticeSettings? battle,bool pc=false) =>
        stage!=null && (pc ? Workspace.PcSingleStages : Stages).Contains(stage) &&
        battle is { Valid:true, Cap:30, Rounds:1, Reward:"single" } &&
        Modes.Any(m=>m.Id==battle.Mode);
}

public sealed partial class Workspace
{
    private DailyProfile daily = new();
    public string[] SingleStages => IsPc ? PcSingleStages : DailyProfile.Stages;
    public string? SelectedSingleStage
    {
        get => SingleStages.Contains(DailyStage) ? DailyStage : null;
        set { if(value!=null) DailyStage=value; }
    }
    public string DailyStage
    {
        get => daily.Stage;
        set { if(value!=DailyStage && SingleStages.Contains(value)) { daily=daily with {Stage=value}; OptionChanged(); } }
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
    public PracticeSettings SingleBattle => daily.WithBudget(NextBattle);
    // Quick actions have a fixed scope independent of the user's queue.
    public TaskRow[] DailyTasks => OrderedTasks.Where(t=>t.Enabled && (t.Id=="battle" || (t.Selected && t.Id is "mail" or "sign" or "estate" or "warrant"))).ToArray();
    private string[] DailySteps(IEnumerable<TaskRow> tasks)
    {
        var steps=tasks.Select(t=>t.Id).ToList();
        if (steps.Count>0 && ResourceTask.Selected) steps.Add(ResourceTask.Id);
        return ["enter", ..steps];
    }
    public string[] DailyBattleQueue => DailySteps(DailyTasks);
    public string[] DailyQueue => DailySteps(DailyTasks.Where(t=>t.Id!="battle"));
    public bool CanRunStage => TaskIdle && DailyProfile.Compatible(DailyStage,SingleBattle,IsPc);
    public bool CanRunDaily => TaskIdle && !InvalidBattleBudget;
    public string SingleStageHint => !SingleStages.Contains(DailyStage) ? "请重新选择当前平台可挑战的副本。" :
        $"{DailyStage} · {SingleBattle.TierLabel} · {SingleBattle.Strategy}\n单独挑战 1 局，单倍 30 精力，不影响日常计划。" +
        (IsPc && !FarmLine.VerifiedRoute(DailyStage, true) ? "\n已核实选关，完整战斗待验证。未开放快速移动时需先到入口。" : "");
    public string DailyRunHint => string.Join(" → ", RowsFor(DailyBattleQueue.Skip(1)).Select(t=>t.Label))+"\n"+BattleBudget+
        (NextBattle.Refill ? " · "+NextBattle.RefillSummary : "") + (CloseAfterRun ? " · 完成后关闭游戏" : "");
}
