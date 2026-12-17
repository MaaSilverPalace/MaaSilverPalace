namespace MSA;

public sealed record BattleEstimate(int Runs, int Spent, int Left, int Restored, int Singles, int Doubles, int Weekly=0);

public sealed partial class Workspace
{
    public int BattleTier
    {
        get => Practice.Tier;
        set
        {
            if (value < 0 || value >= PracticeSettings.Tiers.Length || value == BattleTier) return;
            Practice = Practice with { Tier=value };
            OptionChanged();
        }
    }
    public int BattleCapIndex
    {
        get => Practice.Cap/10;
        set
        {
            if (value is < 0 or > 24 || value == BattleCapIndex) return;
            Practice = Practice with { Cap=value*10 };
            OptionChanged();
        }
    }

    // Consumable consent belongs to one foreground run. Never serialize it into
    // the shared settings, a timer, or a retry.
    public bool UseOneStabilizer
    {
        get;
        set { if(field!=value) { field=value; Changed(); } }
    }
    public PracticeSettings NextBattle => Practice with { Refill = UseOneStabilizer };
    public bool CanStartBattle => AndroidIdle && EffectiveBattle(Practice) is { Valid:true };
    public bool ScheduledDiffers => schedule is { Enabled: true, Battle: { } saved } && saved != Practice;
    public string BattleNotice => FarmInEffect ? FarmSummary : ScheduledDiffers ? "已保存的定时仍按原参数运行，需另行保存定时。" :
        IsBurst ? "按角色判断蓄力时机。每局重新确认档位和余额。" : "参数与任务队列同步。每局以游戏实际精力为准。";
    public static BattleEstimate Forecast(PracticeSettings p, int current, string[]? route=null)
    {
        if (!p.Valid || current is < 0 or > 240) return new(0,0,current,0,0,0);
        int single=0, twice=0, weekly=0, restored=0, spent=0, balance=current;
        for(int index=0;index<p.RoundLimit;index++)
        {
            var isWeekly=route is {Length:>0} ? index<route.Length && route[index]=="永恒与瞬息" :
                p.WeeklyRounds==p.Rounds || index==0 && p.WeeklyFirst;
            int unit=isWeekly || p.Reward=="double" ? 60 : 30;
            if (p.Maximum-spent<unit) break;
            if (!isWeekly && balance-p.Reserve < 30 && p.Refill && restored==0 && balance<=180 && balance+60-p.Reserve>=unit)
            {
                balance+=60;
                restored=60;
            }
            var available=Math.Min(p.Maximum-spent,balance-p.Reserve);
            if (available < unit) break;
            var amount=isWeekly || p.Reward!="single" && available>=60 ? 60 : 30;
            balance-=amount;
            spent+=amount;
            if (isWeekly) weekly++; else if (amount==60) twice++; else single++;
        }
        return new(single+twice+weekly,spent,balance,restored,single,twice,weekly);
    }
    public BattleEstimate? Projected => EnergyValue.Split('/') is [var have,"240"] &&
        int.TryParse(have,out int n) && n is >=0 and <=240 && Practice.Valid ?
        EffectiveBattle(NextBattle) is { } effective ? Forecast(effective,n,BattleSequence(effective.Rounds)) : new(0,0,n,0,0,0) : null;
    public string ForecastCount => Projected is { } f ? $"{f.Runs} 局" :
        EffectiveBattle(Practice) is not {} p ? "0 局" : p.Valid ? $"≤ {p.RoundLimit} 局" : "—";
    public string ForecastCost => Projected is { } f ? $"{f.Spent} 点" :
        EffectiveBattle(Practice) is not {} p ? "0 点" : p.Valid ? $"≤ {p.Maximum} 点" : "—";
    public string ForecastBalance => Projected is { } f ? $"{f.Left} / 240" : "—";
    public string ForecastHint => FarmBlock!="" ? FarmBlock : !Practice.Valid ? "预留和上限不足一局，请调整。" :
        Projected is not { } f ? "等待进入历练后读取余额，再决定实际局数。" :
        f.Runs==0 ? "按最近余额暂时无法开局，运行时会重新读取。" :
        "按最近余额估算 · " + string.Join("，", new[] {
            f.Doubles>0 ? $"双倍 {f.Doubles} 局" : "",
            f.Singles>0 ? $"单倍 {f.Singles} 局" : "",
            f.Weekly>0 ? $"周奖励 {f.Weekly} 次" : "",
            f.Restored>0 ? "需 1 支稳定剂" : "" }.Where(s=>s.Length>0));

    private StageGoal[] MaterialGoals => Estimate.Lines.Where(l=>l.Price is >0 &&
        FarmStages.Any(s=>s.Category==l.Goal.Category && s.Name==l.Goal.Name && s.Cost==l.Price))
        .Select(l=>l.Goal).ToArray();
    public bool CanUseGoal => FarmEditable && PlanId==FarmSerial && MaterialGoals.Length>0;
    public string GoalHint => CanUseGoal ?
        $"导入 {MaterialGoals.Length} 个副本共 {MaterialGoals.Sum(g=>g.Count)} 局、预留与上限，跳过未确认项" :
        "添加已知标价的副本后可导入";
    public bool ApplyMaterialPlan()
    {
        if (!CanUseGoal) return false;
        var draft=FarmDraft;
        var goals=MaterialGoals.Select(g=>
            draft.Goals.FirstOrDefault(old=>old.Category==g.Category && old.Name==g.Name) is {} existing
                ? existing with {Limit=g.Count} : new FarmGoal(g.Category,g.Name,g.Count,[])).ToArray();
        var candidate=Practice with { Rounds=Math.Min(8,goals.Sum(g=>g.Limit)),Reward="single",Reserve=Plan.Reserve,Cap=Plan.Limit };
        if(!candidate.Valid || (goals[0].Category=="重案回顾" &&
            Math.Min(240-candidate.Reserve,candidate.Cap==0 ? 240 : candidate.Cap)<60))
        {
            PlanFeedback="预算不足一局，请调整预留或上限";
            Changed();
            return false;
        }
        SaveFarm(draft with { Enabled=true,Goals=goals });
        if(CurrentFarm?.Goals!=goals) return false;
        Practice=candidate;
        UseOneStabilizer=false;
        OptionChanged();
        return true;
    }
}
