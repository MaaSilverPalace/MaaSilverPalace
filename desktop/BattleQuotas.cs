using System.IO;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace MSA;

public sealed record BattleSelection(PracticeSettings? Settings, string Status="", string Message="")
{
    public bool BlocksClose => Status is "failed" or "skip";
    public string Outcome(string result) => BlocksClose && result=="done" ? "partial" : result;
}

// The local plan is a ceiling. It can never authorize more runs than the
// confirmed battle settings. Automatic credits are derived from the action log.
public sealed record FarmGoal(string Category, string Name, int Limit, DateTime[] Marks,
    [property: JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] int? Tier=null,
    [property: JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingNull)] string? Mode=null)
{
    public bool Matches(StageInfo stage) => Category==stage.Category && Name==stage.Name;
    [JsonIgnore] public bool ValidOptions =>
        (Tier is null || Tier>=0 && Tier<PracticeSettings.Tiers.Length) &&
        (Mode is null || PracticeSettings.Modes.Any(m=>m.Id==Mode));
    public PracticeSettings Apply(PracticeSettings settings) =>
        settings with {Tier=Tier ?? settings.Tier,Mode=Mode ?? settings.Mode};
}
public sealed record FarmPlan(Guid Revision, [property: JsonRequired] bool Enabled,
    [property: JsonRequired] bool Daily, DateTime Since, FarmGoal[] Goals, bool AllowWeekly=false);

public sealed class FarmLine(FarmGoal goal, int verified, int marked, int index, int count,
    Action<int> changeLimit, bool isPc = false)
{
    // A successful map lookup alone does not verify combat and settlement.
    public static bool VerifiedRoute(string name, bool isPc) =>
        name is "实战锻炼" or "燃烧实验" || isPc && name is ("凶手的执意" or "重力实验");
    public FarmGoal Goal => goal;
    public int Index => index;
    public bool CanUp => index>0;
    public bool CanDown => index+1<count;
    public bool Weekly => goal.Category=="重案回顾";
    public bool CanUndo => marked>0;
    public bool CanMark => Left>0;
    public bool Custom => goal.Tier!=null || goal.Mode!=null;
    public string Options => string.Join(" · ",new[]{
        goal.Tier is int t ? PracticeSettings.Tiers[t] : null,
        PracticeSettings.Modes.FirstOrDefault(m=>m.Id==goal.Mode)?.Label
    }.Where(s=>s!=null));
    public int Done => verified+marked;
    public int Left => Math.Max(0,goal.Limit-Done);
    public string Counter => $"{Done} / {goal.Limit}";
    public double Percent => Math.Min(100,100.0*Done/goal.Limit);
    public string Status => Left==0 ? "已达标" : Weekly ? "周本" : verified>0 ? "已结算" :
        VerifiedRoute(goal.Name, isPc) ? "自动" : "试跑";
    public string Color => Left==0 ? "#167557" : Weekly ? "#885700" : "#285781";
    public string Fill => Left==0 ? "#E3F5EE" : Weekly ? "#FFF0CD" : "#E6F0FB";
    public string Hint => $"{goal.Category} · {goal.Name}\n自动结算 {verified} 局，手动记录 {marked} 局，剩余 {Left} 局。"+
        (Custom ? "\n本副本单独设置了"+Options+"。" : "\n难度和策略跟随战斗设置。")+
        (Status=="试跑" ? "\n自动尝试进本和战斗。整条路线尚未验证，建议先用「仅定位难度页」。" : "")+
        (Weekly ? "\n领取一次消耗 60 精力和 1 次周奖励。开启周奖励后才会挑战，战败不重试。" :
           "\n未开放快速移动时，请在沙漏旁或难度页启动。各难度共用上限，双倍算一局。");
    public int Limit
    {
        get => goal.Limit;
        set { if(value!=goal.Limit && value is >=1 and <=99) changeLimit(value); }
    }
}

public sealed partial class Workspace
{
    private const string FarmFile="battle-plans.json";
    private Dictionary<string,FarmPlan> farmPlans=[];
    private string farmError="";
    private (string Serial,bool Pc,FarmPlan? Plan,DateTime Day) farmCache;
    private FarmLine[] farmLines=[];
    private FarmPlan? CurrentFarm => LocalPlan(farmPlans);
    public string[] LegacyFarmKeys => LegacyKeys(farmPlans);
    internal string LegacyFarmLabel(string key)
    {
        var plan=farmPlans[key];
        var first=plan.Goals.FirstOrDefault()?.Name ?? "空计划";
        return $"刷本 · {key} · {first} · 共 {plan.Goals.Length} 个副本"+(plan.AllowWeekly ? " · 周奖励开启" : "");
    }
    private bool NeedsFarmChoice => NeedsChoice(farmPlans);
    public static string[] FarmPeriods { get; }=["每日","累计"];
    public StageInfo[] FarmStages => ReferenceStages;
    public bool FarmEditable => Idle && farmError=="" && ledgerError=="";
    public string? FarmRevision => CurrentFarm?.Revision.ToString("D");
    public bool FarmEnabled
    {
        get => CurrentFarm?.Enabled==true;
        set
        {
            if(value==FarmEnabled || !FarmEditable || CurrentFarm is not {} plan) return;
            SaveFarm(plan with {Enabled=value});
        }
    }
    public bool HasWeeklyGoals => CurrentFarm?.Goals.Any(g=>g.Category=="重案回顾")==true;
    public bool AllowWeekly
    {
        get => HasWeeklyGoals && CurrentFarm?.AllowWeekly==true;
        set
        {
            if(value==AllowWeekly || !HasWeeklyGoals || CurrentFarm is not {} plan) return;
            SaveFarm(plan with { AllowWeekly=value });
        }
    }
    public int FarmPeriod
    {
        get => CurrentFarm?.Daily==false ? 1 : 0;
        set
        {
            if(value is not (0 or 1) || value==FarmPeriod || !FarmEditable) return;
            SaveFarm(FarmDraft with {Daily=value==0});
        }
    }
    private FarmPlan FarmDraft => CurrentFarm ?? new(Guid.Empty,false,true,day,[]);
    private DateTime FarmFrom => CurrentFarm is { } p && (!p.Daily || p.Since>day) ? p.Since : day;
    public FarmLine[] FarmLines
    {
        get
        {
            // Goals and manual adjustments are local. Receipts only count on
            // the device which actually earned them.
            var serial=IsPc && !PcReady ? "" : HistorySerial;
            var snapshot=(serial,IsPc,CurrentFarm,day);
            if(snapshot==farmCache) return farmLines;
            var goals=CurrentFarm?.Goals ?? [];
            var since=FarmFrom;
            farmLines=goals.Select((g,i)=>new FarmLine(g,
                activities.Cleared.GetValueOrDefault((serial,g.Name))?.Count(at=>at>=since) ?? 0,
                g.Marks.Count(at=>at>=since),i,goals.Length,
                n=>ChangeFarm(g,"limit",n),IsPc)).ToArray();
            farmCache=snapshot;
            return farmLines;
        }
    }
    public bool HasFarmGoals => FarmLines.Length>0;
    public bool CanAdjustFarm => FarmEditable && HasFarmGoals;
    public bool ShowFarmSwitch => HasFarmGoals || FarmEnabled;
    public bool ShowFarmOptions => HasFarmGoals || CanImportFarm;
    public bool CanSwitchFarm => FarmEditable && ShowFarmSwitch;
    public bool CanImportFarm => FarmEditable && Plan.Goals.Any(g=>
        FarmStages.Any(s=>s.Category==g.Category && s.Name==g.Name) &&
        !FarmLines.Any(l=>l.Goal.Category==g.Category && l.Goal.Name==g.Name));
    private FarmLine? NextFarm => FarmLines.FirstOrDefault(l=>l.Left>0);
    public bool FarmInEffect => FarmEnabled || NeedsFarmChoice || farmError!="" || ledgerError!="";
    public string FarmProgress => HasFarmGoals ?
        $"已刷 {FarmLines.Sum(l=>l.Done)} 局 · 还差 {FarmLines.Sum(l=>l.Left)} 局" : "未添加副本";
    private string FarmBlock => farmError!="" ? farmError : ledgerError!="" ? ledgerError :
        NeedsFarmChoice ? "请在体力计划中选择旧计划或添加副本新建计划" :
        !FarmEnabled ? "" : !HasFarmGoals ? "计划为空，已暂停自动战斗" :
        NextFarm==null ? "刷本计划已完成" :
        NextFarm.Weekly && !AllowWeekly ? "周奖励未开启，请在体力计划中设置" : "";
    public string BattleName => FarmEnabled ? NextFarm?.Goal.Name ?? "刷本计划" : "实战锻炼";
    public string BattleMaterial => ReferenceStages.FirstOrDefault(s=>s.Name==BattleName)?.Material ?? "";
    public string[] BattleSequence(int limit) => FarmEnabled ?
        FarmLines.SelectMany(l=>Enumerable.Repeat(l.Goal.Name,l.Left)).Take(limit).ToArray() : [];
    private PracticeSettings NextSettings => FarmEnabled && NextFarm!=null ? NextFarm.Goal.Apply(Practice) : Practice;
    public string NextTier => NextSettings.TierLabel;
    public bool HasNextOverride => FarmEnabled && NextFarm is { Custom:true };
    public string NextRule => HasNextOverride ? $"下局按副本设置 · {NextTier} · {NextSettings.Strategy}" : BattleMaterial;
    private FarmLine[] Planned(PracticeSettings battle)
    {
        var names=BattleSequence(battle.RoundLimit);
        return FarmLines.Where(l=>names.Contains(l.Goal.Name)).ToArray();
    }
    public string SequenceSummary(PracticeSettings battle) => FarmEnabled ?
        string.Join(" → ",BattleSequence(battle.RoundLimit).GroupBy(n=>n).Select(g=>
        {
            var line=FarmLines.First(l=>l.Goal.Name==g.Key);
            var count=battle.AutoEnergy ? "" : $" × {g.Count()}";
            return g.Key+count+(line.Custom ? $"（{line.Options}）" : "");
        })) : BattleName;
    public string BattleRunSummary(PracticeSettings battle) =>
        SequenceSummary(battle)+" · "+(Planned(battle).Any(l=>l.Custom) ? "默认设置 · " : "")+
        battle.Strategy+" · "+battle.Budget;
    private static class BattleStages
    {
        public static readonly HashSet<string> Weekly = ReferenceStages.Where(s=>s.Category=="重案回顾")
            .Select(s=>s.Name).ToHashSet();
        public static readonly HashSet<string> WithTier = ReferenceStages.SelectMany(s =>
            PracticeSettings.Tiers.Skip(1).Select(t => s.Name+"·"+t)).ToHashSet();
    }
    public bool IsWeeklyStage(string name) => BattleStages.Weekly.Contains(name);
    public string FarmSummary => FarmBlock!="" ? FarmBlock :
        !HasFarmGoals ? "添加副本后按顺序执行" :
        !FarmEnabled ? "计划已停用，按战斗设置运行实战锻炼" :
        $"{BattleName}剩 {NextFarm!.Left} 局 · "+(NextBattle.AutoEnergy ? "按可用精力刷本" :
            $"本次共 ≤ {EffectiveBattle(NextBattle)?.RoundLimit ?? 0} 局");
    public string FarmHint => "按顺序执行，结算后计数，达标后切换下一个副本。双倍奖励算一局。\n"+
        (FarmPeriod==0 ? "国服每天 04:00 刷新。" : $"累计从 {FarmFrom:MM/dd HH:mm} 起的进度。")+
        "点副本右侧的「…」可单独设置难度和策略。所有副本共用预留精力和消耗上限。";
    public string FarmMessage(PracticeSettings battle) => $"刷本计划 · {FarmProgress}"+
        (battle.AutoEnergy ? "" : $" · 本次共 ≤ {battle.RoundLimit} 局");
    public string FarmCaption => !FarmInEffect ? Practice.Summary :
        FarmBlock!="" ? FarmBlock : $"{BattleName} · 剩 {NextFarm!.Left} 局";

    public BattleSelection SelectBattle(PracticeSettings original, RunBinding binding, bool single=false)
    {
        if(ledgerError!="") return new(null,"failed",ledgerError);
        if(farmError!="" || NeedsFarmChoice) return new(null,"failed",FarmBlock);
        if(binding.FarmRevision!=FarmRevision || FarmEnabled && AllowWeekly && !binding.AllowWeekly)
            return new(null,"failed","刷本计划已变化，请重新核对目标和授权");
        if(!single)
        {
            if(FarmEnabled && !HasFarmGoals) return new(null,"failed",FarmBlock);
            if(FarmEnabled && NextFarm==null) return new(null,"quota",FarmBlock);
        }
        // A fresh ledger can reduce the remaining rounds without changing
        // the plan itself. Never substitute the default drill for a bad plan.
        var settings=single ? original : EffectiveBattle(original);
        if(settings==null) return new(null,"skip",FarmBlock);
        if(!settings.Valid) return new(null,"skip","请检查自动战斗设置，预留后须够领取一局");
        return new(settings);
    }

    public PracticeSettings? EffectiveBattle(PracticeSettings original)
    {
        if(FarmBlock!="") return null;
        if(!FarmEnabled) return original;
        var route=BattleSequence(original.Rounds);
        int budget=original.EnergyLimit;
        int runs=0,uses=0;
        foreach(var stage in route)
        {
            bool weeklyStage=IsWeeklyStage(stage);
            if(weeklyStage && !AllowWeekly)
            {
                if(runs==0) return null;
                break;
            }
            int minimum=weeklyStage || original.Reward=="double" ? 60 : 30;
            if(budget<minimum || (weeklyStage && uses>=3)) break;
            budget-=minimum;
            if(weeklyStage) uses++;
            runs++;
        }
        // Keep the first target visible if even one run exceeds the budget.
        route=route.Take(Math.Max(1,runs)).ToArray();
        int weekly=route.Count(IsWeeklyStage);
        return original with { Rounds=route.Length, WeeklyRounds=weekly, WeeklyFirst=IsWeeklyStage(route[0]) };
    }

    private static Dictionary<string,FarmPlan> ReadFarms()
    {
        var data=LocalStore.Load<Dictionary<string,FarmPlan>>(FarmFile) ??
            (File.Exists(Path.Combine(Worker.UserFolder,FarmFile)) ? throw new JsonException() : []);
        foreach(var (serial,p) in data)
        {
            if(string.IsNullOrWhiteSpace(serial) || p is not {Goals:not null} || p.Revision==Guid.Empty ||
               p.Since==default || p.Since.Kind!=DateTimeKind.Unspecified || p.Goals.Length>ReferenceStages.Length ||
               !p.Goals.All(g=>g is {Limit:>=1 and <=99,Marks:not null,ValidOptions:true} && ReferenceStages.Any(g.Matches) &&
                    g.Marks.All(at=>at!=default && at.Kind==DateTimeKind.Unspecified)) ||
               p.Goals.DistinctBy(g=>(g.Category,g.Name)).Count()!=p.Goals.Length)
                throw new JsonException("刷本计划数据不完整");
        }
        return data;
    }
    private static void ReadFarmProgress(IEnumerable<ActivityEntry> events, ActivitySnapshot snapshot)
    {
        var claims=events.Where(e=>e.Kind=="battle").GroupBy(e=>(e.Serial,e.Id)).Select(g=>g.Last())
            .Where(e=>!string.IsNullOrEmpty(e.Claim) && e.State!="failed" && e.Task.Tab=="battle" &&
                BattleStages.WithTier.Contains(e.Task.Name)).ToArray();
        bool Verified(ActivityEntry e) => e.State=="complete" && e.Settled && e.Receipt &&
            (BattleStages.Weekly.Contains(e.Task.Name.Split('·')[0]) ? e.Claim=="weekly" : e.Claim is "single" or "double");
        var settled=claims.Where(Verified).ToArray();
        snapshot.Settled=settled.GroupBy(e=>e.Serial).ToDictionary(g=>g.Key,g=>g.ToArray());
        snapshot.Cleared=settled
            .GroupBy(e=>(e.Serial,e.Task.Name.Split('·')[0])).ToDictionary(g=>g.Key,g=>g.Select(e=>e.ClaimAt ?? e.At).ToArray());
        try { snapshot.Plans=ReadFarms(); }
        catch(Exception ex) when(LocalStore.StorageError(ex)) { snapshot.Plans=null; }
    }
    public void UseLegacyFarm(string key)
    {
        if(NeedsFarmChoice && farmPlans.TryGetValue(key,out var plan))
            SaveFarm(plan,key);
    }
    private static FileStream LockPlans()
    {
        Directory.CreateDirectory(Worker.UserFolder);
        return File.Open(Path.Combine(Worker.UserFolder,"actions.lock"),
            FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None);
    }
    private void SaveFarm(FarmPlan next,string? legacyKey=null)
    {
        if(!FarmEditable) return;
        try
        {
            using var locked=LockPlans();
            var data=ReadFarms();
            if(NeedsChoice(data)!=NeedsFarmChoice || LocalPlan(data)?.Revision!=CurrentFarm?.Revision ||
                (legacyKey!=null && data.GetValueOrDefault(legacyKey)?.Revision!=next.Revision))
            {
                farmPlans=data;
                OptionFeedback="计划已在其他窗口修改，请重试";
            }
            else
            {
                data[LocalPlanKey]=next with
                {
                    Revision=Guid.NewGuid(), Since=DateTime.SpecifyKind(next.Since,DateTimeKind.Unspecified),
                    AllowWeekly=next.AllowWeekly && next.Goals.Any(g=>g.Category=="重案回顾")
                };
                LocalStore.Save(FarmFile,data);
                farmPlans=data;
                OptionFeedback="已保存";
            }
            farmCache=default;
        }
        catch(Exception ex) when(LocalStore.StorageError(ex))
        {
            OptionFeedback="计划保存失败，请检查文件或运行中的任务";
            Log(OptionFeedback,"warning");
        }
        // An idle report can be reading the old file while the editor saves.
        if (!PendingActivities.IsCompleted) RequestActivityRefresh();
        Changed();
    }
    public void AddFarm(StageInfo stage, int limit=1)
    {
        var plan=FarmDraft;
        if(!FarmEditable || !ReferenceStages.Any(s=>s.Category==stage.Category && s.Name==stage.Name)
            || plan.Goals.Any(g=>g.Matches(stage)) || limit is <1 or >99) return;
        SaveFarm(plan with { Enabled=plan.Enabled || plan.Goals.Length==0,
            Goals=[..plan.Goals,new(stage.Category,stage.Name,limit,[])] });
    }
    public bool AddStageToFarm(StageInfo stage)
    {
        if(!FarmEditable) return false;
        var matched=ReferenceStages.FirstOrDefault(s=>s.Category==stage.Category && s.Name==stage.Name);
        if(matched==null) return false;
        var existing=FarmLines.FirstOrDefault(l=>l.Goal.Matches(matched));
        if(existing!=null)
        {
            if(existing.Goal.Limit>=99) { PlanFeedback=$"「{matched.Name}」已达上限 99 局"; Changed(nameof(PlanFeedback)); return false; }
            ChangeFarm(existing.Goal,"limit",existing.Goal.Limit+1);
            PlanFeedback=$"刷本计划「{matched.Name}」已加至 {existing.Goal.Limit+1} 局";
            Changed(nameof(PlanFeedback));
            return true;
        }
        AddFarm(matched,1);
        PlanFeedback=$"已加入刷本计划「{matched.Name}」";
        Changed(nameof(PlanFeedback));
        return true;
    }
    public void ImportFarm()
    {
        if(!CanImportFarm) return;
        var plan=FarmDraft;
        var added=Plan.Goals.Where(g=>ReferenceStages.Any(s=>s.Category==g.Category && s.Name==g.Name) &&
            !plan.Goals.Any(row=>row.Category==g.Category && row.Name==g.Name));
        SaveFarm(plan with { Enabled=plan.Enabled || plan.Goals.Length==0,
            Goals=[..plan.Goals,..added.Select(g=>new FarmGoal(g.Category,g.Name,g.Count,[]))] });
    }
    public void RestartFarm()
    {
        if(!CanAdjustFarm) return;
        SaveFarm(FarmDraft with {Since=DateTime.Now,Goals=FarmDraft.Goals.Select(g=>g with {Marks=[]}).ToArray()});
    }
    public void ConfigureFarm(FarmGoal goal,int? tier,string? mode)
    {
        if(!FarmEditable || CurrentFarm is not {} plan) return;
        int i=Array.FindIndex(plan.Goals,g=>ReferenceEquals(g,goal));
        var next=goal with {Tier=tier, Mode=mode};
        if(i<0 || next==goal || !next.ValidOptions) return;
        var rows=plan.Goals.ToArray();
        rows[i]=next;
        SaveFarm(plan with {Goals=rows});
    }
    public void ChangeFarm(FarmGoal goal,string action,int limit=0)
    {
        if(!FarmEditable || CurrentFarm is not { } plan) return;
        int i=Array.FindIndex(plan.Goals,g=>ReferenceEquals(g,goal));
        if(i<0) return;
        var rows=plan.Goals.ToList();
        var line=FarmLines[i];
        switch(action)
        {
            case "limit" when limit is >=1 and <=99: rows[i]=goal with {Limit=limit}; break;
            case "up" when line.CanUp: (rows[i-1],rows[i])=(rows[i],rows[i-1]); break;
            case "down" when line.CanDown: (rows[i+1],rows[i])=(rows[i],rows[i+1]); break;
            case "remove": rows.RemoveAt(i); break;
            case "mark" when line.CanMark:
                rows[i]=goal with {Marks=[..goal.Marks,DateTime.SpecifyKind(DateTime.Now,DateTimeKind.Unspecified)]}; break;
            case "undo" when line.CanUndo:
                var marks=goal.Marks.ToList();
                marks.RemoveAt(marks.FindLastIndex(at=>at>=FarmFrom));
                rows[i]=goal with {Marks=marks.ToArray()}; break;
            default: return;
        }
        SaveFarm(plan with {Goals=rows.ToArray()});
    }
}
