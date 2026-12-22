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
    [property: JsonPropertyName("refill")] bool Refill = false,
    [property: JsonPropertyName("refill_limit")] int RefillLimit = 1)
{
    public static int[] Reserves { get; } = Enumerable.Range(0,25).Select(n => n*10).ToArray();
    public static string[] Caps { get; } = ["不另设上限", .. Reserves.Skip(1).Select(n => $"{n} 点")];
    public const int MaxRounds = 240 / 30;
    // A verified inventory has at most four digits. The actual stock is checked before each use.
    private const int MaxStock = 9999;
    [JsonIgnore] public int RefillAllowance => !Refill ? 0 : RefillLimit == -1 ? MaxStock : RefillLimit;
    [JsonIgnore] public int EnergyLimit
    {
        get
        {
            int available = 240 - Reserve;
            if (available >= Cost) available += 60 * RefillAllowance;
            return Cap == 0 ? available : Math.Min(available, Cap);
        }
    }
    [JsonIgnore] public string FightIntent => "fight_" + Reward + (!Refill ? "" :
        "_refill_" + (RefillLimit switch { -1 => "all", 1 => "once", _ => RefillLimit.ToString() }));
    [JsonIgnore] public string RefillSummary => !Refill ? "" : RefillLimit == -1 ?
        "稳定剂按需用完" : $"最多用 {RefillLimit} 支稳定剂";
    public PracticeSettings WithEnergyLimit() => this with { Rounds = Math.Max(1, EnergyLimit / Cost) };
    public static string[] Tiers { get; } = ["最高已解锁","一阶","二阶","三阶","四阶","五阶","六阶"];
    public static TaskChoice[] Rewards { get; } = [new("auto","智能 · 30 / 60"), new("single","单倍 · 30 精力"),new("double","双倍 · 60 精力")];
    [JsonIgnore] public int WeeklyRounds { get; init; }
    [JsonIgnore] public bool WeeklyFirst { get; init; }
    [JsonIgnore] public int Cost => Reward=="double" || WeeklyFirst ? 60 : 30;
    [JsonIgnore] public int Maximum => Math.Max(0, Math.Min(EnergyLimit,
        Reward=="single" ? (Rounds + WeeklyRounds)*30 : Rounds*60) / Unit * Unit);
    private int Unit => Reward=="double" || WeeklyRounds==Rounds ? 60 : 30;
    [JsonIgnore] public int RoundLimit => Math.Min(Rounds, Maximum / Unit);
    [JsonIgnore] public string TierLabel => Tier >= 0 && Tier < Tiers.Length ? Tiers[Tier] : "未知阶数";
    [JsonIgnore] public string Multiplier => WeeklyRounds==Rounds ? "周奖励" : Reward switch { "auto"=>"智能", "single"=>"单倍", "double"=>"双倍", _=>"未知" };
    [JsonIgnore] public bool AutoEnergy => Reward=="auto" && WeeklyRounds<Rounds;
    [JsonIgnore] public string Summary => $"{TierLabel} · {Multiplier} · 清体力";
    [JsonIgnore] public bool Valid => Modes.Any(m => m.Id==Mode) && Rewards.Any(m => m.Id==Reward)
        && (Refill ? RefillLimit is -1 or >=1 and <=99 : RefillLimit==1)
        && Rounds >= 1 && Rounds <= MaxRounds+2*RefillAllowance && Reserves.Contains(Reserve) && Reserves.Contains(Cap) && Maximum>=Cost
        && Tier >= 0 && Tier < Tiers.Length && Durations.Contains(HoldMs) && Intervals.Contains(IntervalMs)
        && Limits.Contains(Seconds) && Counts.Contains(Presses) && Holds.Contains(BurstMs);
    [JsonIgnore] public bool StockLimited => Refill && RefillLimit == -1 && Cap == 0 && Rounds == EnergyLimit / Cost;
    // In auto mode RoundLimit assumes every payout costs 30. It bounds the
    // approved route, but the live balance decides how many runs are needed.
    [JsonIgnore] public string LimitsSummary => (AutoEnergy ? "智能清体力 · " : $"{Multiplier} · ") +
        (AutoEnergy || StockLimited ? "" : $"{RoundLimit} 局以内 · ") +
        (StockLimited ? "" : $"最多 {Maximum} 精力 · ") +
        $"预留 {Reserve}" + (Refill ? " · " + RefillSummary : "");
    [JsonIgnore] public string Budget => $"{TierLabel} · {LimitsSummary}";
    [JsonIgnore] public string Strategy => Modes.FirstOrDefault(m => m.Id == Mode)?.Label ?? "未知策略";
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
    // Only an explicit inspection may visit sign-in without claiming.
    [JsonPropertyName("check_sign"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    public bool CheckSign { get; init; }
    public TaskOptions ChecksOnly() => this with
    {
        ClaimMail=false, CheckSign=ClaimSign || CheckSign, ClaimSign=false,
        ClaimEstate=false, ClaimWarrant=false, ClaimLevels=false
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
    public bool InvalidBattleBudget => EffectiveBattle(NextBattle) is { Valid:false };
    public string BattleBudget => EffectiveBattle(NextBattle) is not {} battle ? "本次跳过战斗" :
        battle.StockLimited ? "按可用精力和稳定剂库存刷本" :
        battle.Valid ? $"自动清体力 · 上限 {battle.Maximum} 精力" :
        battle.Cap > 0 && battle.Cap < battle.Cost ? $"上限至少 {battle.Cost} 点" : $"最多预留 {240-battle.Cost} 点";
    public string BattleMode
    {
        get=>Practice.Mode;
        set
        {
            if(!PracticeSettings.Modes.Any(m=>m.Id==value) || value==BattleMode) return;
            Practice=Practice with { Mode=value };
            OptionChanged();
        }
    }
    public int BattleSeconds
    {
        get=>Practice.Seconds;
        set { if(PracticeSettings.Limits.Contains(value) && value!=BattleSeconds) { Practice=Practice with { Seconds=value }; OptionChanged(); } }
    }
    public bool ShowChargeTime => BattleMode is "burst" or "party" ||
        FarmEnabled && FarmLines.Any(line => line.Left>0 && line.Goal.Mode is "burst" or "party");
    public string RoleHint => DescribeRole(BattleMode);
    public string NextRoleHint => DescribeRole(NextSettings.Mode);
    private string DescribeRole(string mode) => mode switch
    {
        "skills" => IsPc ? "短按左键、E 和 Q，不蓄力、不换人。" : "短按普攻、技能和绝技，不蓄力、不换人。",
        "burst" => IsPc ? "侦探可长按左键或 E，灰姑娘和馨西亚二世长按左键。" : "侦探长按技能，灰姑娘和馨西亚二世长按普攻。",
        "party" => IsPc ? "按角色长按左键或 E，用 1–3 换人。" : "按角色蓄力，低生命或反应釜高亮时优先换人。",
        _ => IsPc ? "仅短按鼠标左键。需要长按时可选「角色蓄力」。" : "仅短按普攻。需要长按时可选「角色蓄力」。"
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
    public string BattleHint => "按可用精力连续刷本。普通本" + (BattleReward=="auto" ? "优先双倍，剩 30–59 点领单倍，不足 30 点时结束。达到计划目标或消耗上限也会停止。" : "按所选倍率领奖，精力不足时结束。") +
        "周本每局固定消耗 60 精力和 1 次周奖励。";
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
    public PracticeSettings Practice
    {
        get;
        private set => field=value.WithEnergyLimit();
    } = new(Rounds:PracticeSettings.MaxRounds);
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
    private bool claimMail = true, claimSign = true;
    private int timeoutIndex = 2;
    private bool optionsReady;
    private TaskRow? editing;
    public TaskRow Editing
    {
        get => editing ?? DailyTasks.First(t => t.Id is "mail" or "estate" or "sign");
        set
        {
            if (value == null || value == Editing || !AllTasks.Contains(value)) return;
            editing = value;
            ResetActivity();
            Changed();
        }
    }
    public bool EditingWarrant => Editing == WarrantTask;
    public bool EditingEstate => Editing.Id == "estate";
    public bool EditingMail => Editing.Id == "mail";
    public bool EditingSign => Editing.Id == "sign";
    public string OptionFeedback { get; private set; } = "修改后自动保存";
    public bool AutoLaunch
    {
        get => EnterTask.Selected;
        set => EnterTask.Selected=value;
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
        AllTasks = [.. Tasks, PracticeTask, ExitTask];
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
        EnterTask.Describe(AutoLaunch ? $"自动启动 · 超时 {TimeoutSeconds} 秒" : "需先手动打开游戏");
        Tasks[1].Describe(ClaimMail ? "领取免费附件" : "只检查附件");
        Tasks[2].Enabled = ClaimSign;
        Tasks[2].Describe(ClaimSign ? events + " · 自动领" : "已关闭 · 跳过签到");
        WarrantTask.Describe(WarrantCoverage);
        Tasks.Single(t=>t.Id=="estate").Describe(ClaimEstate ? "收取证券和古董币" : "只检查收益");
        BattleTask.Describe(FarmCaption);
        Changed(nameof(BattleBudget));
        Changed(nameof(WarrantCoverage));
    }
}
