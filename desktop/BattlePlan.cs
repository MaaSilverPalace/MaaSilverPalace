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

    // Only the next manual battle receives the item allowance. Never save it in Practice.
    public int StabilizerMode
    {
        get;
        set { if (value is >=0 and <=2 && field!=value) { field=value; Changed(); } }
    }
    public static int[] StabilizerCounts { get; } = Enumerable.Range(1,99).ToArray();
    public int StabilizerCount
    {
        get;
        set { if (value is >=1 and <=99 && field!=value) { field=value; Changed(); } }
    } = 1;
    public bool SpecifyStabilizers => StabilizerMode == 1;
    public string StabilizerHint => StabilizerMode switch
    {
        1 => $"最多补 {StabilizerCount*60} 精力，仅下次手动运行有效。",
        2 => "仅下次手动运行，按需逐支使用，达到消耗上限或副本目标即停。",
        _ => "每支补 60 精力，仅下次手动运行有效。"
    };
    public PracticeSettings NextBattle => StabilizerMode == 0 ? Practice :
        (Practice with { Refill=true, RefillLimit=SpecifyStabilizers ? StabilizerCount : -1 }).WithEnergyLimit();
    public bool CanStartBattle => TaskIdle && EffectiveBattle(NextBattle) is { Valid:true };
    public bool ScheduledDiffers => schedule is { Enabled: true, Battle: { } saved } && saved != Practice;
    public string BattleNotice => ScheduledDiffers ? "旧定时仍用原参数，重新保存后跟随队列。" :
        StabilizerMode!=0 ? "手动运行 · " + NextBattle.RefillSummary : OptionFeedback;
    public static BattleEstimate Forecast(PracticeSettings p, int current, string[]? route=null)
    {
        if (!p.Valid || current is < 0 or > 240) return new(0,0,current,0,0,0);
        int single=0, twice=0, weekly=0, restored=0, spent=0, balance=current;
        for(int index=0;index<p.RoundLimit;index++)
        {
            var isWeekly=route is {Length:>0} ? index<route.Length && ReferenceStages.Any(s=>s.Name==route[index] && s.Category=="重案回顾") :
                p.WeeklyRounds==p.Rounds || index==0 && p.WeeklyFirst;
            int unit=isWeekly || p.Reward=="double" ? 60 : 30;
            if (p.Maximum-spent<unit) break;
            if (!isWeekly && balance-p.Reserve < unit && restored/60 < p.RefillAllowance && balance<=180 && balance+60-p.Reserve>=unit)
            {
                balance+=60;
                restored+=60;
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
    private PracticeSettings? ForecastSettings => EffectiveBattle(NextBattle);
    public BattleEstimate? Projected => EnergyValue.Split('/') is [var have,"240"] &&
        int.TryParse(have,out int n) && n is >=0 and <=240 && ForecastSettings is {Valid:true,StockLimited:false} effective ?
        Forecast(effective,n,BattleSequence(effective.Rounds)) : null;
    public string ForecastCount => Projected is { } f ? $"{f.Runs} 局" :
        ForecastSettings is not {} p ? "0 局" : p.StockLimited ? "按库存" :
        !p.Valid ? "—" : p.AutoEnergy ? "按精力" : $"≤ {p.RoundLimit} 局";
    public string ForecastCost => Projected is { } f ? $"{f.Spent} 点" :
        ForecastSettings is not {} p ? "0 点" : p.StockLimited ? "按库存" : p.Valid ? $"≤ {p.Maximum} 点" : "—";
    public string ForecastBalance => Projected is { } f ? $"{f.Left} / 240" : "—";
    public string ForecastHint => FarmBlock!="" ? FarmBlock : ForecastSettings is { Valid:false } p ?
        $"{(p.WeeklyFirst ? "周本" : p.Reward=="double" ? "双倍" : "单倍")}至少需要 {p.Cost} 点精力，当前设置不足一局。" :
        ForecastSettings is { StockLimited:true } ? "精力不足一局时核对库存，每次补 1 支。" :
        Projected is not { } f ? "等待进入历练后读取余额，再决定实际局数。" :
        f.Runs==0 ? "按最近余额暂时无法开局，运行时会重新读取。" :
        "按最近余额估算 · " + string.Join("，", new[] {
            f.Doubles>0 ? $"双倍 {f.Doubles} 局" : "",
            f.Singles>0 ? $"单倍 {f.Singles} 局" : "",
            f.Weekly>0 ? $"周奖励 {f.Weekly} 次" : "",
            f.Restored>0 ? $"需 {f.Restored/60} 支稳定剂" : "" }.Where(s=>s.Length>0));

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
        var candidate=(Practice with { Reward="single",Reserve=Plan.Reserve,Cap=Plan.Limit }).WithEnergyLimit();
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
        StabilizerMode=0;
        OptionChanged();
        return true;
    }
}
