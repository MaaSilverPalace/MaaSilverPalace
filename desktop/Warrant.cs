using System.Text.Json.Serialization;

namespace MSA;

public sealed partial record WarrantMission(string Tab, string Name, string Progress, string Status)
{
    [JsonIgnore] public string Label => string.IsNullOrWhiteSpace(Progress) ? "—" : Progress;
    [JsonIgnore] public double Percent => WarrantSnapshot.Ratio(Progress);
    [JsonIgnore] public string Color => Status switch
    {
        "已领取" => "#207560", "可领取" => "#986119", "进行中" => "#305F8D", _ => "#64758C"
    };
    [JsonIgnore] public string Tint => Status switch
    {
        "已领取" => "#E7F5EF", "可领取" => "#FFF3DD", "进行中" => "#EAF2FC", _ => "#EFF2F6"
    };
}

public sealed record WarrantSnapshot(string Serial, string At, string Level, string Xp, string Weekly,
    string Remaining, bool Offer, string[] Tabs, WarrantMission[] Items)
{
    private static double? ParseMeter(string? text) =>
        text?.Split('/') is [var a, var b] && int.TryParse(a, out var n) && int.TryParse(b, out var max)
        && n >= 0 && n <= max && max > 0 ? n * 100.0 / max : null;
    public static double Ratio(string? text) => ParseMeter(text) ?? 0;
    [JsonIgnore] public bool Valid => !string.IsNullOrWhiteSpace(Serial) && DateTime.TryParse(At,out _)
        && int.TryParse(Level, out var level) && level is >0 and <=999 && ParseMeter(Xp)!=null && ParseMeter(Weekly)!=null
        && Tabs is { Length: <= 3 } && Tabs.All(t => t is "day" or "week" or "season")
        && Tabs.Distinct().Count()==Tabs.Length && Items is { Length: <= 120 }
        && Items.All(m=>m!=null && Tabs.Contains(m.Tab) && !string.IsNullOrWhiteSpace(m.Name)
            && (m.Progress=="" || ParseMeter(m.Progress)!=null)
            && m.Status is "已领取" or "可领取" or "进行中" or "待核对" or "已完成")
        && Tabs.All(t => Items.Any(m => m.Tab==t));
}

public sealed partial class Workspace
{
    private const string WarrantFile = "warrants.json";
    private Dictionary<string,WarrantSnapshot> warrants = [];
    public TaskRow WarrantTask => Tasks.Single(t => t.Id=="warrant");
    public string WarrantRange => WarrantChoices.Count(t=>t.Selected) switch
    {
        0 => "行录", 1 => WarrantChoices.Single(t=>t.Selected).Label,
        2 => "两类纪事", _ => "全部纪事"
    };
    public string WarrantCoverage => (ClaimWarrant,ClaimLevels) switch
    {
        (true,true) => "领取纪事和等级奖励",
        (true,false) => "领取"+WarrantRange,
        (false,true) => "领取行录等级奖励",
        _ => WarrantRange+" · 仅检查"
    };
    public bool HasWarrantClaims => ClaimWarrant || ClaimLevels;
    public string WarrantButtonHint => !HasWarrantClaims ? "选择要领取的免费奖励" :
        (ClaimWarrant ? "领取"+WarrantRange+"中已达标的纪事" : "仅读取纪事进度") +
        (ClaimLevels ? "，收取已解锁的等级奖励。" : "，跳过等级奖励。") + "不购买等级或解锁付费行录。";

    public WarrantSnapshot? Warrant => HistorySerial is {Length:>0} serial ? warrants.GetValueOrDefault(serial) : null;
    public string WarrantLevel => Warrant?.Level is { Length: > 0 } level ? $"{level} 级" : "—";
    public string WarrantXp => Warrant?.Xp ?? "—";
    public string WarrantCap => Warrant?.Weekly ?? "—";
    public string WarrantRemaining => Warrant?.Remaining is { Length: > 0 } text ? text : "—";
    public double WarrantLevelPercent => WarrantSnapshot.Ratio(Warrant?.Xp);
    public double WarrantWeekPercent => WarrantSnapshot.Ratio(Warrant?.Weekly);
    public string WarrantTime => Warrant is { } w && DateTime.TryParse(w.At,out var date)
        ? $"上次检查  {date:MM/dd HH:mm}" : "尚未检查";
    private ActivityEntry? LastLevel => HistorySerial is {Length:>0} serial ?
        latest.GetValueOrDefault(serial+"|level") : null;
    public string WarrantOffer => LastLevel switch
    {
        {Pending:true} => "等级奖励待核对 · 查看资源记录",
        {State:"complete",Receipt:true} row => $"上次收取等级奖励  {row.At:MM/dd HH:mm}",
        {State:"expired"} => "上次等级奖励未核实",
        _ => ClaimLevels ? "自动收取已解锁的等级奖励" : "已关闭等级奖励领取"
    };
    public string WarrantOfferHint => LastLevel?.Message ?? "不会购买等级或解锁付费行录。";
    public string WarrantAction => Busy && WarrantTask.Status=="running" ? "运行中…" :
        !HasWarrantClaims ? "领取设置" : ClaimLevels && ClaimWarrant ? "领取行令" :
        ClaimLevels ? "领等级奖励" : "领取纪事";
    public bool CanReadWarrant => Idle && Online && GameVersion != "未安装";
    public string WarrantSection { get; private set; } = "day";
    public bool IsTodo => WarrantSection=="todo";
    public string[] TodoFilters {get;} = ["全部待办","单次确认","任务设置","仅定位","待领取","手动处理"];
    private int todoFilter;
    public int TodoFilter
    {
        get=>todoFilter;
        set
        {
            if(!IsTodo || value==todoFilter || value<0 || value>=TodoFilters.Length) return;
            todoFilter=value;
            tabSource=null;
            tabRows=[];
            ShowMission(null);
        }
    }
    private WarrantMission[] tabRows = [];
    private WarrantSnapshot? tabSource;
    public WarrantMission[] WarrantRows
    {
        get
        {
            if (tabSource!=Warrant)
            {
                tabSource=Warrant;
                var items=Warrant?.Items ?? [];
                tabRows=IsTodo
                    ? items.Where(m=>m.IsPending && (todoFilter==0 || m.Handling==TodoFilters[todoFilter]))
                        .OrderBy(m=>Array.IndexOf(TodoFilters,m.Handling)).ToArray()
                    : items.Where(m=>m.Tab==WarrantSection).ToArray();
            }
            return tabRows;
        }
    }
    public void ChooseWarrantTab(string key)
    {
        WarrantSection=key;
        todoFilter=0;
        tabSource=null;
        tabRows=[];
        ShowMission(null);
        Changed(nameof(WarrantRows));
        Changed(nameof(WarrantHint));
        Changed(nameof(WarrantEmpty));
    }
    public string WarrantHint => IsTodo && Warrant!=null ?
        $"显示 {WarrantRows.Length} / {Warrant.Items.Count(m=>m.IsPending)} 项    领取行令不会执行待办" :
        WarrantRows.Length==0 ? WarrantCoverage :
        $"共 {WarrantRows.Length} 项    已领取 {WarrantRows.Count(r=>r.Status=="已领取")}    可领取 {WarrantRows.Count(r=>r.Status=="可领取")}";
    public string WarrantEmpty => WarrantRows.Length>0 ? "" :
        Warrant==null ? "点击「仅检查」读取进度，或按领取设置收取奖励" :
        Warrant.Tabs.Length==0 ? "上次只读取了等级和经验，可在行令设置中勾选纪事" :
        IsTodo && todoFilter!=0 ? "当前没有「"+TodoFilters[todoFilter]+"」的待办" :
        IsTodo ? "上次检查的纪事均已完成" :
        "上次未检查这一类纪事，请在行令设置中勾选";
    private void LoadWarrants()
    {
        try
        {
            var data=LocalStore.Load<Dictionary<string,WarrantSnapshot>>(WarrantFile);
            if (data!=null) warrants=data.Where(p=>p.Value is { Valid:true } && p.Key==p.Value.Serial)
                .ToDictionary(p=>p.Key,p=>p.Value);
        }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            Log("无法读取上次行令记录", "warning");
        }
    }

    public bool SetWarrant(WarrantSnapshot? value)
    {
        if (!Online || value is not { Valid:true } || value.Serial!=DeviceAddress) return false;
        replay=false;
        showingSettings=false;
        activePreview=null;
        focusedMission=null;
        MissionNote="";
        warrants[value.Serial]=value;
        try { LocalStore.Save(WarrantFile,warrants); }
        catch (Exception ex) when (LocalStore.StorageError(ex)) { Log("行令进度仅保留在内存中", "warning"); }
        Changed();
        return true;
    }
}
