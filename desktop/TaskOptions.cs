using System.Text.Json.Serialization;

namespace MSA;

public sealed record PracticeSettings(
    [property: JsonPropertyName("presses")] int Presses = 8,
    [property: JsonPropertyName("hold_ms")] int HoldMs = 65,
    [property: JsonPropertyName("interval_ms")] int IntervalMs = 500,
    [property: JsonPropertyName("mode")] string Mode = "skills",
    [property: JsonPropertyName("seconds")] int Seconds = 120,
    [property: JsonPropertyName("reward")] string Reward = "auto",
    [property: JsonPropertyName("reserve")] int Reserve = 0,
    [property: JsonPropertyName("burst_ms")] int BurstMs = 650,
    [property: JsonPropertyName("rounds")] int Rounds = 1,
    [property: JsonPropertyName("tier")] int Tier = 0,
    [property: JsonPropertyName("cap")] int Cap = 0,
    [property: JsonPropertyName("refill")] bool Refill = false)
{
    public static int[] Reserves { get; } = Enumerable.Range(0,25).Select(n => n*10).ToArray();
    public static int[] RoundChoices { get; } = Enumerable.Range(1,8).ToArray();
    public static string[] Tiers { get; } = ["最高已解锁","一阶","二阶","三阶","四阶","五阶","六阶"];
    public static TaskChoice[] Rewards { get; } = [new("auto","智能 · 30 / 60"), new("single","单倍 · 30 精力"),new("double","双倍 · 60 精力")];
    [JsonIgnore] public int WeeklyRounds { get; init; }
    [JsonIgnore] public bool WeeklyFirst { get; init; }
    [JsonIgnore] public int Cost => Reward=="double" || WeeklyFirst ? 60 : 30;
    [JsonIgnore] public int Maximum => Math.Max(0, Math.Min(Math.Min(240-Reserve, Cap==0 ? 240 : Cap),
        Reward=="single" ? (Rounds + WeeklyRounds)*30 : Rounds*60) / Unit * Unit);
    private int Unit => Reward=="double" || WeeklyRounds==Rounds ? 60 : 30;
    [JsonIgnore] public int RoundLimit => Math.Min(Rounds, Maximum / Unit);
    [JsonIgnore] public string TierLabel => Tier >= 0 && Tier < Tiers.Length ? Tiers[Tier] : "未知阶数";
    [JsonIgnore] public string Multiplier => WeeklyRounds==Rounds ? "周奖励" : Reward switch { "auto"=>"智能", "single"=>"单倍", "double"=>"双倍", _=>"未知" };
    [JsonIgnore] public string Summary => $"{TierLabel} · {Multiplier} · {RoundLimit} 局";
    [JsonIgnore] public bool Valid => Modes.Any(m => m.Id==Mode) && Rewards.Any(m => m.Id==Reward)
        && RoundChoices.Contains(Rounds) && Reserves.Contains(Reserve) && Reserves.Contains(Cap) && Maximum>=Cost
        && Tier >= 0 && Tier < Tiers.Length && Durations.Contains(HoldMs) && Intervals.Contains(IntervalMs)
        && Limits.Contains(Seconds) && Counts.Contains(Presses) && Holds.Contains(BurstMs);
    [JsonIgnore] public string LimitsSummary => $"{Multiplier} · {RoundLimit} 局以内 · 最多 {Maximum} 精力 · 预留 {Reserve}";
    [JsonIgnore] public string Budget => $"{TierLabel} · {LimitsSummary}";
    [JsonIgnore] public string Strategy => Modes.FirstOrDefault(m => m.Id == Mode)?.Label ?? "未知策略";
    [JsonIgnore] public string Confirmation =>
        $"战斗策略 · {Strategy}\n{Budget}\n"+SpendingNotice(Mode=="party");
    public string SpendingNotice(bool party) =>
        (party ? "多角色轮换使用当前编队，按角色蓄力，低生命或反应釜高亮时优先换人。\n" : "") +
        (Reward=="auto" && WeeklyRounds<Rounds ? "普通本扣除预留后优先双倍，剩余可用 30–59 时领单倍。\n" : "") +
        (Refill ? "不够单倍时允许使用 1 支稳定剂，整次运行最多补充 60 精力。" : "精力不足时结束，不自动补充。") +
        "不会消耗晶体。";
    public static int[] Holds { get; } = [400,650,900,1200];
    public static int[] Limits { get; } = [60,90,120,150,300,600];
    public static TaskChoice[] Modes { get; } = [new("basic","实战普攻"),new("skills","技能轮换"),new("burst","角色蓄力"),new("party","多角色轮换")];
    public static int[] Counts { get; } = [1, 3, 5, 8];
    public static int[] Durations { get; } = [50, 65, 80, 100];
    public static int[] Intervals { get; } = [300, 400, 500, 600];
}

public sealed record TaskOptions(
    [property: JsonPropertyName("claim_mail")] bool ClaimMail,
    [property: JsonPropertyName("claim_sign")] bool ClaimSign,
    [property: JsonPropertyName("events")] string[] Events,
    [property: JsonPropertyName("warrant_tabs"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    string[]? WarrantTabs = null,
    [property: JsonPropertyName("claim_estate")] bool ClaimEstate = true,
    [property: JsonPropertyName("claim_warrant")] bool ClaimWarrant = false,
    [property: JsonPropertyName("claim_levels")] bool ClaimLevels = false)
{
    public TaskOptions ChecksOnly() => this with
    {
        ClaimMail=false, ClaimSign=false, ClaimEstate=false, ClaimWarrant=false, ClaimLevels=false
    };
    public TaskOptions RestrictWarrant(string[]? allowed, bool levels=false)
    {
        var overlap=(WarrantTabs ?? []).Intersect(allowed ?? []).ToArray();
        return this with
        {
            WarrantTabs=ClaimWarrant && overlap.Length>0 ? overlap : WarrantTabs,
            ClaimWarrant=ClaimWarrant && overlap.Length>0, ClaimLevels=ClaimLevels && levels
        };
    }
}

public sealed class TaskChoice(string id, string label) : Bindable
{
    public string Id { get; } = id;
    public string Label { get; } = label;
    internal Action? Edited;
    private bool selected = true;
    public bool Selected
    {
        get => selected;
        set
        {
            if (value == selected || (!value && !CanChange)) return;
            selected = value;
            Changed(nameof(Selected));
            Edited?.Invoke();
        }
    }

    public bool CanChange { get; private set; } = true;
    internal void AllowChange(bool value)
    {
        CanChange = value;
        Changed(nameof(CanChange));
    }
}

public sealed partial class Workspace
{
    public TaskChoice[] Events { get; } = [new("fortnight", "十四日推演"), new("opening", "开幕签到")];
    public TaskChoice[] WarrantChoices { get; } = [new("day", "当日纪事"), new("week", "本周纪事"), new("season", "本期纪事")];
    public TaskRow PracticeTask { get; } = new("practice", "侦探教学", "普攻短按 · 单独运行");
    public TaskRow BattleTask => Tasks.Single(t=>t.Id=="battle");
    public int BattleRounds
    {
        get=>Practice.Rounds;
        set { if(PracticeSettings.RoundChoices.Contains(value) && value!=BattleRounds) { Practice=Practice with { Rounds=value }; OptionChanged(); } }
    }
    public string BattleBudget => EffectiveBattle(Practice) is not {} battle ? "本次跳过战斗" :
        battle.Valid ? $"最多 {battle.RoundLimit} 局 · 上限 {battle.Maximum} 精力" : "请调整预留或消耗上限";
    public string BattleMode
    {
        get=>Practice.Mode;
        set
        {
            if(!PracticeSettings.Modes.Any(m=>m.Id==value) || value==BattleMode) return;
            Practice=Practice with { Mode=value };
            Changed(nameof(IsBurst)); Changed(nameof(BattleHint)); Changed(nameof(RoleHint)); OptionChanged();
        }
    }
    public int BattleSeconds
    {
        get=>Practice.Seconds;
        set { if(PracticeSettings.Limits.Contains(value) && value!=BattleSeconds) { Practice=Practice with { Seconds=value }; OptionChanged(); } }
    }
    public bool IsBurst => BattleMode is "burst" or "party";
    public string RoleHint => BattleMode switch
    {
        "skills" => "按角色使用短按技能和绝技，保持当前角色。",
        "burst" => "侦探蓄力按技能，灰姑娘和馨西亚二世蓄力按普攻。",
        "party" => "按角色蓄力。低生命或反应釜高亮时可提前换人。",
        _ => "只短按普攻。要自动识别角色手法，请切换策略。"
    };
    public string BattleReward
    {
        get=>Practice.Reward;
        set { if(value is "auto" or "single" or "double" && value!=BattleReward) { Practice=Practice with { Reward=value }; OptionChanged(); } }
    }
    public int BattleReserve
    {
        get=>Practice.Reserve;
        set { if(PracticeSettings.Reserves.Contains(value) && value!=BattleReserve) { Practice=Practice with { Reserve=value }; OptionChanged(); } }
    }
    public int BurstMs
    {
        get=>Practice.BurstMs;
        set { if(PracticeSettings.Holds.Contains(value) && value!=BurstMs) { Practice=Practice with { BurstMs=value }; OptionChanged(); } }
    }
    public string BattleHint => BattleReward=="auto" ? "优先双倍，可用精力 30–59 时领单倍。" : "按所选倍率领奖，精力不足时结束。";
    private bool claimEstate=true;
    private bool claimWarrant=true, claimLevels=true;
    public bool ClaimLevels
    {
        get=>claimLevels;
        set { if(claimLevels!=value) { claimLevels=value; OptionChanged(); } }
    }
    public bool HasWarrantTabs => WarrantChoices.Any(t=>t.Selected);
    public bool ClaimWarrant
    {
        get=>claimWarrant && HasWarrantTabs;
        set { if(claimWarrant!=value) { claimWarrant=value && HasWarrantTabs; OptionChanged(); } }
    }
    public bool ClaimEstate
    {
        get=>claimEstate;
        set { if(claimEstate!=value) { claimEstate=value; OptionChanged(); } }
    }
    public TaskRow[] AllTasks { get; private set; } = [];
    public PracticeSettings Practice { get; private set; } = new();
    public int Presses
    {
        get => Practice.Presses;
        set { if (PracticeSettings.Counts.Contains(value) && value != Presses) { Practice = Practice with { Presses = value }; OptionChanged(); } }
    }
    public int HoldMs
    {
        get => Practice.HoldMs;
        set { if (PracticeSettings.Durations.Contains(value) && value != HoldMs) { Practice = Practice with { HoldMs = value }; OptionChanged(); } }
    }
    public int IntervalMs
    {
        get => Practice.IntervalMs;
        set { if (PracticeSettings.Intervals.Contains(value) && value != IntervalMs) { Practice = Practice with { IntervalMs = value }; OptionChanged(); } }
    }
    private bool autoLaunch = true, claimMail = true, claimSign = true;
    private int timeoutIndex = 2;
    private bool optionsReady;
    private TaskRow? editing;
    public TaskRow Editing
    {
        get => editing ?? DailyTasks[0];
        set
        {
            if (value == null || value == Editing || !AllTasks.Contains(value)) return;
            editing = value;
            Changed(nameof(Editing));
            Changed(nameof(EditingEnter));
            Changed(nameof(EditingMail));
            Changed(nameof(EditingSign));
            Changed(nameof(EditingBattle));
            Changed(nameof(EditingWarrant));
            Changed(nameof(EditingPractice));
            Changed(nameof(EditingEstate));
        }
    }
    public bool EditingPractice => Editing.Id == "practice";
    public bool EditingEstate => Editing.Id == "estate";
    public bool EditingEnter => Editing.Id == "enter";
    public bool EditingMail => Editing.Id == "mail";
    public bool EditingSign => Editing.Id == "sign";
    public bool EditingBattle => Editing.Id == "battle";
    public bool EditingWarrant => Editing.Id == "warrant";
    public string OptionFeedback { get; private set; } = "修改后自动保存";
    public bool AutoLaunch
    {
        get => autoLaunch;
        set { if (autoLaunch != value) { autoLaunch = value; OptionChanged(); } }
    }
    private bool restartAfterUpdate = true;
    public bool RestartAfterUpdate
    {
        get => restartAfterUpdate;
        set { if (restartAfterUpdate != value) { restartAfterUpdate = value; OptionChanged(); } }
    }
    public int TimeoutIndex
    {
        get => timeoutIndex;
        set { if (value is >= 0 and <= 3 && value != timeoutIndex) { timeoutIndex = value; OptionChanged(); } }
    }
    public bool ClaimMail
    {
        get => claimMail;
        set { if (claimMail != value) { claimMail = value; OptionChanged(); } }
    }
    public bool ClaimSign
    {
        get => claimSign;
        set { if (claimSign != value) { claimSign = value; OptionChanged(); } }
    }

    private static string[] SelectedKeys(TaskChoice[] choices) =>
        choices.Where(c => c.Selected).Select(c => c.Id).ToArray();

    public TaskOptions Options => new(ClaimMail, ClaimSign, SelectedKeys(Events), SelectedKeys(WarrantChoices),ClaimEstate,ClaimWarrant,ClaimLevels);
    private void LoadOptions(TaskOptions saved)
    {
        claimMail = saved.ClaimMail;
        claimEstate = saved.ClaimEstate;
        claimSign = saved.ClaimSign;
        if (saved.WarrantTabs != null)
            foreach (var choice in WarrantChoices) choice.Selected = saved.WarrantTabs.Contains(choice.Id);
        claimWarrant = saved.ClaimWarrant && saved.WarrantTabs is {Length:>0} && HasWarrantTabs;
        claimLevels = saved.ClaimLevels;
        // Missing activity ids must never broaden an automatic claim.
        if (saved.Events?.Any(id => Events.Any(c => c.Id == id)) == true)
            foreach (var item in Events) item.Selected = saved.Events.Contains(item.Id);
        else claimSign = false;
    }

    private void InitializeOptions()
    {
        AllTasks = [.. Tasks, PracticeTask];
        foreach (var item in Events.Concat(WarrantChoices)) item.Edited = OptionChanged;
        UpdateOptions();
        optionsReady = true;
    }

    private void OptionChanged()
    {
        if (!optionsReady) return;
        UpdateOptions();
        OptionFeedback = SaveSettings() ? "已保存" : "保存失败，请检查目录权限";
        Changed();
    }

    private void UpdateOptions()
    {
        if(!HasWarrantTabs) claimWarrant=false;
        bool multiple = Events.Count(c => c.Selected) > 1;
        foreach (var choice in Events) choice.AllowChange(!choice.Selected || multiple);
        string events = Events.Count(c => c.Selected) == 2 ? "两项活动" : Events.Single(c => c.Selected).Label;
        Tasks[0].Describe($"{(AutoLaunch ? "自动启动" : "手动启动")} · {TimeoutSeconds} 秒");
        Tasks[1].Describe(ClaimMail ? "领取免费附件" : "只检查附件");
        Tasks[2].Describe(events + (ClaimSign ? " · 自动领" : " · 只检查"));
        WarrantTask.Describe(WarrantCoverage);
        Tasks.Single(t=>t.Id=="estate").Describe(ClaimEstate ? "收取证券和古董币" : "只检查收益");
        BattleTask.Describe(FarmCaption);
        Changed(nameof(BattleBudget));
        Changed(nameof(TimerBattleHint));
        Changed(nameof(WarrantCoverage));
        Changed(nameof(WarrantHint));
    }
}
