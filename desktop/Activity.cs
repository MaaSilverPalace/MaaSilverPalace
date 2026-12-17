using System.IO;
using System.Text.Json;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace MSA;

public sealed record ActionTask(string Tab, string Name, string Progress);
public sealed record CoffeeStage(string Id, string Name, int Goal, int RewardCost)
{
    public static CoffeeStage[] Load()
    {
        using var stream=typeof(CoffeeStage).Assembly.GetManifestResourceStream("MSA.coffee_stages.json");
        return JsonSerializer.Deserialize<CoffeeStage[]>(stream!) ?? [];
    }
}
public sealed record ActivityEntry(string Kind, string Id, string Serial, DateTime At, string State, ActionTask Task,
    string Message, JsonElement Before, JsonElement After, string? Progress, string? Status,
    bool Replay=false, int? Orders=null, int[]? Drops=null, CoffeeOrder[]? Receipts=null,
    Dictionary<string,int>? Loot=null, bool Matched=false, bool Receipt=false, string? Claim=null, int? WeeklyAfter=null,
    string? Icon=null, string[]? Icons=null, string[]? Labels=null, int[]? Owned=null,
    [property: System.Text.Json.Serialization.JsonPropertyName("claim_at")] DateTime? ClaimAt=null)
{
    public bool Pending => State is "pending" or "verified" ||
        Kind=="battle" && State=="complete" && !string.IsNullOrEmpty(Claim) && !Matched;
    public string Label => Kind switch { "craft" => "合成", "gift" => "赠礼", "battle"=>"实战", "estate"=>"地产", "refill"=>"补充", "warrant"=>"行令",
        "level"=>"行录", "free"=>Task.Tab switch {"mail"=>"邮件","previous"=>"物品","opening" or "fortnight"=>"签到",_=>"免费奖励"}, _ => "咖啡工坊" };

    private BitmapSource? RewardIcon(int index)
    {
        // The engine only stores the centre of a stable reward card as raw
        // RGB. Never treat ledger data as a URI, path or encoded image file.
        const int size=40;
        if (State!="complete" || Drops is not {Length:>0 and <=8}) return null;
        string? data=Kind=="level" && Icons?.Length==Drops.Length ? Icons[index] :
            Kind=="free" && Drops.Length==1 ? Icon : null;
        if(data?.Length!=size*size*4) return null;
        var pixels=new byte[size*size*3];
        if (!Convert.TryFromBase64String(data,pixels,out int n) || n!=pixels.Length) return null;
        var image=BitmapSource.Create(size,size,96,96,PixelFormats.Rgb24,null,pixels,size*3);
        image.Freeze();
        return image;
    }

    internal IEnumerable<ResourceChange> Changes(string history)
    {
        static string Read(JsonElement obj, string key) =>
            obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(key, out var v) ? v.ToString() : "";
        var item = Read(Before,"item");
        var source = Label + " · " + (Kind=="gift" ? Read(Before,"person") : item);
        if (Kind=="battle") source+=" · 标价 "+Read(Before,"cost")+" 精力，余额差包含自然恢复";
        if (Kind=="warrant" && Read(Before,"xp") is {Length:>0} previous && Read(After,"xp") is {Length:>0} current)
            source+="\n行录经验 · "+Read(Before,"level")+" 级 "+previous+" → "+Read(After,"level")+" 级 "+current;
        if (Kind=="coffee")
        {
            source += " · 领奖需 " + Read(Before,"cost") + " 点";
            if (Orders is int count) source += $" · 已提交 {count} 单";
            if (Receipts?.LastOrDefault(o=>o.Sales!=null)?.Sales is int sales) source += $" · 最近营收 {sales} PT";
            if (Drops is { Length:>0 }) source+="\n首通自动结算 · 反应釜晶体 "+string.Join(" + ",Drops);
        }
        var note = source + "\n" + history;
        ResourceChange Line(string name, string start, string end, bool derived=false)
        {
            static int? Number(string s) => int.TryParse(s.Split('/')[0],out int n) ? n : null;
            var comparable = start.Split('/').Skip(1).SequenceEqual(end.Split('/').Skip(1));
            var diff = comparable ? Number(end) - Number(start) : null;
            return new(At.ToString("MM/dd HH:mm"),Label,name,start.Length==0 ? "—" : start,
                end.Length==0 ? "—" : end,diff?.ToString("+0;-0;0") ?? "—",
                diff switch { >0 => "#16715B", <0 => "#A05A2D", _ => "#60728A" },
                State=="expired" ? "未核实" : end.Length==0 || (Pending && Kind=="battle") ? "待核对" : derived ? "推算" : "实测",note);
        }
        ResourceChange Pair(string name,string key) => Line(name,Read(Before,key),Read(After,key));
        if (Kind=="refill")
        {
            yield return Pair("精力","have");
            var held=Read(Before,"held");
            yield return Line("稳定剂",held, State=="complete" && int.TryParse(held,out int n) && n>0 ? (n-1).ToString() : "",true);
            yield break;
        }
        if (Kind is "free" or "level")
        {
            if(Kind=="level" && (State!="complete" || !Receipt))
            {
                yield return Line(item,"","");
                yield break;
            }
            if(Drops is {Length:>0 and <=8} && Drops.All(d=>d is >=1 and <=999999))
            {
                for(int i=0;i<Drops.Length;i++)
                {
                    var name=Kind=="level" && Labels?.Length==Drops.Length && Labels[i] is {Length:>0 and <=32}
                        ? Labels[i] : item+(Drops.Length>1 ? $" · 第 {i+1} 格" : "");
                    var end=Kind=="level" && Owned?.Length==Drops.Length && Owned[i]>=Drops[i] ? Owned[i].ToString() : "—";
                    yield return new(At.ToString("MM/dd HH:mm"),Label,name,
                        "—",end,"×"+Drops[i],"#16715B","弹窗",note,RewardIcon(i));
                }
            }
            else yield return new(At.ToString("MM/dd HH:mm"),Label,item,"—","—","已获得","#16715B","弹窗",note);
            yield break;
        }
        if (Kind=="warrant")
        {
            if(Read(Before,"level")!=Read(After,"level")) yield return Pair("行录等级","level");
            yield return Pair("本周经验","weekly");
            yield break;
        }
        if (Kind=="estate")
        {
            yield return Pair("证券","bonds");
            yield return Pair("古董币","coins");
            yield break;
        }
        if (Kind=="battle")
        {
            yield return Pair("精力 · "+item,"have");
            if (Read(Before,"weekly") is {Length:>0} remaining)
                yield return Line("周奖励次数",remaining,WeeklyAfter?.ToString() ?? Read(After,"weekly"));
            if (Loot!=null && State!="expired")
                foreach (var (name,count) in Loot.Where(pair=>pair.Value is >0 and <100000))
                    yield return new(At.ToString("MM/dd HH:mm"),Label,name,"—","—",$"+{count}","#16715B","结算",note);
            yield break;
        }
        if (Kind=="craft")
        {
            yield return Pair(item,"owned");
            yield return Pair(item+" · 原料","have");
            yield return Pair("盎司","money");
        }
        if (Kind=="gift")
        {
            var stock = Read(Before,"have");
            var inferred = Read(After,"have")=="" && Read(After,"today")!="" && Read(After,"limit")!=""
                && int.TryParse(stock,out var available) && available>0 && Read(Before,"cost")=="1";
            yield return Line(item,stock,inferred ? (int.Parse(stock)-1).ToString() : Read(After,"have"),inferred);
            yield return Pair("今日可赠送","today");
            yield return Pair(Read(Before,"person")+" · 可收礼","limit");
            yield return Pair("默契","trust");
        }
        if (Kind=="coffee") yield return Pair(Replay ? "空闲行程 · "+item : "空闲行程","have");
        if (Kind=="coffee" && Drops is { Length:>0 and <=3 } && Drops.All(x=>x is >0 and <=999)
            && int.TryParse(Read(After,"crystals"),out var owned) && owned>=Drops.Sum())
            yield return Line("反应釜晶体 · 首通",(owned-Drops.Sum()).ToString(),owned.ToString(),true);
        if(!Replay) yield return Line(Label+"纪事",Task.Progress,Progress ?? "");
    }
}

public sealed record CoffeeOrder(int Order,string Recipe,int? Sales);
public sealed record ResourceTotal(string Name,string Value,string Hint)
{
    public string Color => Value.StartsWith('-') ? "#995624" : Value.StartsWith('+') ? "#147659" : "#28557D";
}
public sealed record ResourceChange(string Time, string Source, string Name, string Before, string After,
    string Delta, string Color, string Evidence, string History, BitmapSource? Thumbnail=null)
{
    public string ActionId { get; init; } = "";
    public DateTime RecordedAt { get; init; }
    public bool NeedsReview { get; init; }
}

public sealed partial class Workspace
{
    private const string ActivityFile="activity-settings.json";
    private const string StageFile="coffee-selection.json";
    private const string GiftFile="gift-recipient.json";
    private Dictionary<string,string> recipients=[];
    public static TaskChoice[] GiftChoices { get; } =
        [new("灰姑娘","灰姑娘"), new("馨西亚二世","馨西亚二世"), new("","当前角色")];
    public static CoffeeStage[] CoffeeStages { get; } = CoffeeStage.Load();
    private Dictionary<string,string> selectedStages=[];
    private bool replay;
    public bool ReplayMode => replay;
    public bool CoffeePanel => ActivityPanel && ActivityKind=="coffee";
    public bool GiftPanel => ActivityPanel && ActivityKind=="gift";
    public bool ItemPanel => ActivityPanel && !CoffeePanel && !GiftPanel;
    public string GiftRecipient
    {
        get => recipients.GetValueOrDefault(DeviceAddress,"灰姑娘");
        set
        {
            if(value==null || !GiftPanel || !CanPreview || value==GiftRecipient ||
               !GiftChoices.Any(c=>c.Id==value)) return;
            recipients[DeviceAddress]=value;
            activePreview=null;
            MissionNote="";
            try { LocalStore.Save(GiftFile,recipients); }
            catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("收礼人仅在本次运行有效","warning"); }
            Changed();
        }
    }
    public string ActivityBack => replay ? "返回纪事" : "返回做法";
    public string ActivityTitle => replay ? "咖啡工坊 · 日常营业" : FocusedMission?.Name ?? "";
    public string ActivityProgress => replay ? "独立练习" : FocusedMission?.Label ?? "";
    public ActionTask? ActivityTask => replay ? new("coffee","咖啡工坊","") :
        FocusedMission is { } m ? new(m.Tab,m.Name,m.Progress) : null;
    public CoffeeStage ChosenStage
    {
        get
        {
            if (CoffeePanel && CurrentActivity is { Pending:true, Before.ValueKind:JsonValueKind.Object } a &&
                CoffeeStages.FirstOrDefault(s=>s.Name==a.Before.Text("item")) is { } pending) return pending;
            return CoffeeStages.FirstOrDefault(s=>s.Id==selectedStages.GetValueOrDefault(DeviceAddress)) ?? CoffeeStages[0];
        }
        set
        {
            if(value==null || value==ChosenStage || !CanPreview || !CoffeeStages.Contains(value)) return;
            selectedStages[DeviceAddress]=value.Id;
            allowFirst=false;
            activePreview=null;
            MissionNote="";
            try { LocalStore.Save(StageFile,selectedStages); }
            catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("本次关卡选择未能保存","warning"); }
            Changed();
        }
    }
    public string CoffeeGoal => $"目标 {ChosenStage.Goal} PT    跳过 {ChosenStage.RewardCost} 点奖励";
    private bool allowFirst;
    public bool AllowFirst
    {
        get=>allowFirst;
        set
        {
            if(value==allowFirst || !CanPreview || !CoffeePanel) return;
            allowFirst=value;
            activePreview=null;
            MissionNote="";
            Changed();
        }
    }
    public void OpenCoffee()
    {
        if(Busy) return;
        focusedMission=null;
        replay=true;
        allowFirst=false;
        ShowActivitySettings(true);
    }
    private Dictionary<string,int> reserves = [];
    private readonly Dictionary<string,ActivityEntry> latest = [];
    private readonly Dictionary<string,ResourceChange[]> history = [];
    private string? activePreview;
    private string ledgerError="";
    private bool showingSettings;
    public bool ResourceTab => WarrantSection=="resources";
    public ResourceChange[] ResourceRows => HistorySerial is {Length:>0} serial ? history.GetValueOrDefault(serial) ?? [] : [];
    public string[] ResourcePeriods { get; } = ["全部时间","今日","近 7 天","待核对"];
    public string[] ResourceSources { get; } = ["全部操作","邮件","签到","地产","行令","行录","实战","补充","合成","赠礼","咖啡工坊","物品"];
    private Record? scopedRun;
    private readonly HashSet<string> scopedActions=[];
    public bool HasRunFilter => scopedRun!=null && scopedRun.Serial==HistorySerial;
    public bool ShowResourcePeriod => !HasRunFilter;
    public bool ShowResourceReview => PendingEntry!=null;
    public bool ShowResourceArchive => PendingEntry is {Kind:"level"} ||
        PendingEntry is {Kind:"battle",Claim.Length:>0} b &&
        (b.After.ValueKind==JsonValueKind.Object || GameDayStart(b.ClaimAt ?? b.At)<day);
    public string ResourceReviewHint
    {
        get
        {
            if(PendingEntry is not { } item) return "";
            var instruction=item.Kind switch
            {
                "battle" when item.After.ValueKind==JsonValueKind.Object =>
                    "请打开历练目录或对应难度页复查余额，周本还需核对次数。不会重新领奖。",
                "battle" when item.Claim=="single" =>
                    "3 分钟内可从历练成功页核对掉落。已有结算凭据时可从主界面前往历练目录查余额。不会再次领取。",
                "battle" => "请打开历练目录或对应难度页。周本需在对应难度页核对次数。不会重新进本。",
                "estate" => "请打开城市地产页。只核对余额，不会再次收取。",
                "warrant" => "在原纪事页或主界面核对领取状态，不会重新领取。",
                "level" => "可在原行录物品弹窗或行录页核对。不会重发一键收取或解锁付费奖励。",
                "refill" => "请打开对应历练难度页。只核对余额，不会再次补充。",
                _ => "只核对上次操作，不会重新执行。"
            };
            return $"{item.At:MM/dd HH:mm} · {item.Label} · {item.Task.Name}\n"+instruction;
        }
    }
    public string RunFilterHint => HasRunFilter ? scopedRun!.Heading+"\n点击返回全部记录" : "";
    public bool FilterRun(Record record)
    {
        if(!record.HasResources || record.Serial!=HistorySerial) return false;
        scopedActions.Clear();
        foreach(var id in record.ActionIds!)
            if(!string.IsNullOrWhiteSpace(id)) scopedActions.Add(id);
        scopedRun=scopedActions.Count==0 ? null : record;
        resourcePeriod=resourceSource=0;
        FilterChanged();
        return HasRunFilter;
    }
    public void ClearRunFilter()
    {
        scopedRun=null;
        scopedActions.Clear();
        resourcePeriod=resourceSource=0;
        FilterChanged();
    }
    private int resourcePeriod,resourceSource;
    public int ResourcePeriod
    {
        get => resourcePeriod;
        set { if(value>=0 && value<ResourcePeriods.Length && value!=resourcePeriod) { resourcePeriod=value; FilterChanged(); } }
    }
    public int ResourceSource
    {
        get => resourceSource;
        set { if(value>=0 && value<ResourceSources.Length && value!=resourceSource) { resourceSource=value; FilterChanged(); } }
    }
    private void FilterChanged()
    {
        Changed(nameof(HasRunFilter)); Changed(nameof(ShowResourcePeriod)); Changed(nameof(ShowResourceReview));
        Changed(nameof(PendingEntry)); Changed(nameof(ResourceReviewHint)); Changed(nameof(ShowResourceArchive));
        Changed(nameof(RunFilterHint)); Changed(nameof(ResourceSummary));
        Changed(nameof(ResourcePeriod)); Changed(nameof(ResourceSource));
        Changed(nameof(VisibleResources)); Changed(nameof(ResourceEmpty)); Changed(nameof(ResourceHint));
    }
    public ResourceChange[] VisibleResources => !HasRunFilter && resourcePeriod==0 && resourceSource==0 ? ResourceRows :
        ResourceRows.Where(row=>(!HasRunFilter || scopedActions.Contains(row.ActionId)) &&
            (resourceSource==0 || row.Source==ResourceSources[resourceSource]) &&
            (resourcePeriod switch
            {
                1 => GameDayStart(row.RecordedAt)==day,
                2 => GameDayStart(row.RecordedAt)>=day.AddDays(-6) && GameDayStart(row.RecordedAt)<=day,
                3 => row.NeedsReview,
                _ => true
            })).ToArray();
    public string ResourceEmpty => ledgerError!="" ? ledgerError : VisibleResources.Length>0 ? "" :
        HasRunFilter && resourceSource==0 ? "没有找到该次运行的操作记录" :
        ResourceRows.Length>0 ? "当前筛选下没有记录" :
        HistorySerial!="" ? "完成一次操作后，这里会记录物品、额度和进度变化" : "连接安卓设备后查看设备记录";
    private ActivityEntry[] ResourceBattles => ledgerError=="" && HistorySerial is {Length:>0} serial &&
        settledBattles.TryGetValue(serial,out var rows) ? rows : [];
    private ActivityEntry[] TodayBattles => ResourceBattles.Where(e=>GameDayStart(e.At)==day).ToArray();
    private ActivityEntry[] RunBattles => ResourceBattles.Where(e=>scopedActions.Contains(e.Id)).ToArray();
    public string ResourceHint
    {
        get
        {
            var rows=HasRunFilter ? RunBattles : TodayBattles;
            var count=$"{VisibleResources.Length} 条明细";
            if(PendingEntry is { } pending) return $"待核对 · {pending.Task.Name}";
            var spent=rows.Sum(r=>r.Claim=="single" ? 30 : 60);
            if(HasRunFilter)
            {
                var date=DateTime.TryParse(scopedRun!.Date,out var at) ? at.ToString("MM/dd HH:mm") : "本次";
                return date+" · "+count+(rows.Length>0 ? $" · 消耗 {spent} 精力" : "");
            }
            if(rows.Length==0) return count + (DailyLoot==null ? " · 悬停查看操作过程" : " · 悬停查看今日汇总");
            return $"{count} · 今日已核实 {rows.Length} 局 · 消耗 {spent} 精力";
        }
    }
    public string? DailyLoot => SummarizeResources(TodayBattles,
        ResourceRows.Where(r=>GameDayStart(r.RecordedAt)==day), "今日汇总 · 国服每天 04:00 刷新");
    public string? ResourceSummary => !HasRunFilter ? DailyLoot :
        SummarizeResources(RunBattles,ResourceRows.Where(r=>scopedActions.Contains(r.ActionId)),scopedRun!.Heading) ?? RunFilterHint;
    private static IEnumerable<ResourceTotal> Tally(ActivityEntry[] battles,ResourceChange[] confirmed)
    {
        foreach(var group in confirmed.Where(r=>r.Source is "地产" or "行令" && r.Evidence=="实测")
            .GroupBy(r=>(r.Source,r.Name)))
        {
            var net=group.Sum(r=>int.TryParse(r.Delta,out int amount) ? (long)amount : 0);
            if(net==0) continue;
            var delta=net.ToString("+#,0;-#,0;0");
            yield return new(group.Key.Name,delta,$"{group.Key.Source} · {group.Key.Name}  {delta}");
        }
        foreach(var group in confirmed.Where(r=>r.Evidence=="弹窗").GroupBy(r=>r.Source))
        {
            var receipts=group.Select(x=>x.ActionId).Distinct().Count();
            yield return new(group.Key+"奖励",$"{receipts} 次",$"{group.Key} · 核对 {receipts} 次物品结果");
        }
        foreach(var group in battles.SelectMany(r=>r.Loot ?? []).Where(p=>p.Value is >0 and <100000).GroupBy(p=>p.Key))
        {
            string delta=$"+{group.Sum(p=>(long)p.Value):N0}";
            yield return new(group.Key,delta,$"{group.Key}  {delta}");
        }
    }
    private static string? SummarizeResources(ActivityEntry[] rows,IEnumerable<ResourceChange> entries,string heading)
    {
        var confirmed=entries.Where(r=>!r.NeedsReview).ToArray();
        var lines=Tally(rows,confirmed).Select(t=>t.Hint).ToList();
        int credits=confirmed.Where(r=>r.Source=="行令" && r.Evidence=="实测").Select(r=>r.ActionId).Distinct().Count();
        if(credits>0) lines.Add($"行令 · 已核对 {credits} 项纪事");
        lines.AddRange(rows.GroupBy(r=>r.Task.Name).Select(group=>$"{group.Key} × {group.Count()}"));
        if(lines.Count==0) return null;
        int missing=rows.Count(r=>r.Loot is not {Count:>0});
        return heading+"\n"+string.Join("\n",lines)+
            (missing>0 ? $"\n另有 {missing} 局未识别到掉落明细。" : "")+
            (rows.Length>0 ? "\n按核实的档位统计，余额变化包含自然恢复。" : "");
    }
    public bool ShowActivity => FocusedMission is { Active:true, Guide.Route: "craft" or "gift" or "coffee" };
    public bool ActivityPanel => (replay || ShowActivity) && showingSettings;
    public bool GuidePanel => ViewingMission && !ActivityPanel;
    public string ActivityKind => replay ? "coffee" : FocusedMission?.Guide?.Route ?? "";
    public string ActivityCaption => ActivityKind switch { "craft" => "合成 1 份", "gift" => "赠送 1 件", _ => "营业 1 局" };
    public string ActivityTarget => ActivityKind switch
    {
        "craft" => "游戏中当前选中的单原料配方。预览后请核对成品名称和用量。",
        "gift" => (GiftRecipient=="" ? "按当前角色读取，" : "角色未解锁时停止，") + "仅选一件偏好的紫色礼物，确认后送出。",
        _ => "自动配单并跳过消耗行程的营业奖励，首次挑战需单独允许。"
    };
    public string ReserveLabel => ActivityKind switch
    {
        "craft" => "原料预留", "gift" => "礼物预留", _ => "行程下限"
    };
    public string ReserveHint => ActivityKind switch
    {
        "craft" => "合成后至少保留的原料数量", "gift" => "送出后至少保留的同名礼物数量",
        _ => "低于此值时不营业"
    };
    public int[] ReserveChoices => ActivityKind=="coffee" ? [0,4,20,40,80,100,200,300] : [0,1,2,3,5,10,20,50,100];
    private string ActivityKey => DeviceAddress + "|" + ActivityKind;
    public int ActivityReserve
    {
        get => reserves.GetValueOrDefault(ActivityKey);
        set
        {
            if (!ActivityPanel || Busy || value==ActivityReserve || !ReserveChoices.Contains(value)) return;
            reserves[ActivityKey]=value;
            activePreview=null;
            MissionNote="";
            try { LocalStore.Save(ActivityFile,reserves); }
            catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("预留数量仅在本次运行有效","warning"); }
            Changed();
        }
    }
    public ActivityEntry? CurrentActivity => Online ? latest.GetValueOrDefault(ActivityKey) : null;
    public string? LatestCoffeeMessage => Online ? latest.GetValueOrDefault(DeviceAddress+"|coffee")?.Message : null;
    public bool NeedsCheck => CurrentActivity?.Pending==true;
    public bool CanPreview => CanReadWarrant && ActivityPanel && !NeedsCheck && ledgerError=="";
    public bool CanCommit => CanPreview && CurrentActivity is { State:"preview" } a && activePreview==a.Id
        && a.Task==ActivityTask && (!CoffeePanel || (a.Before.ValueKind==JsonValueKind.Object && a.Before.Text("item")==ChosenStage.Name))
        && (!GiftPanel || (a.Before.ValueKind==JsonValueKind.Object && a.Before.Text("person") is {Length:>0} person &&
            (GiftRecipient=="" || GiftRecipient==person) && a.Before.TryGetProperty("cost",out var cost) && cost.ToString()=="1"))
        && (DateTime.Now-a.At).TotalSeconds is >=0 and <=180;
    public string ActivitySummary => NeedsCheck ? CurrentActivity!.Message :
        CurrentActivity is { State:"preview" } a && a.Id==activePreview ? a.Message :
        CoffeePanel ? (AllowFirst ? "首通道具会自动发放，跳过消耗行程的奖励" : "仅读取已通关的关卡，跳过消耗行程的奖励") : "先读取游戏画面，核对本次用量";
    public string ActivityTip => ledgerError!="" ? ledgerError : MissionNote!="" ? MissionNote :
        NeedsCheck && CurrentActivity?.Replay==true ? "可从主界面前往原关卡核对行程和历史，不会重新营业。" :
        NeedsCheck ? "上次已提交，只核对结果，不会重新执行。" :
        CanCommit ? "预览 3 分钟内有效，执行前会再次核对。" :
        replay ? "可从主界面、行令、城中动向或工坊开始，读取预览会自动前往。" : "可从游戏主界面、行令页或对应操作页开始。";
    public ActivityEntry? PendingEntry
    {
        get
        {
            if(!Online || ledgerError!="" || HistorySerial!=DeviceAddress) return null;
            // Scope the command to exactly the same receipt ids, device and
            // filters as the list. Never open an invisible, newer operation.
            var first=VisibleResources.FirstOrDefault(row=>row.NeedsReview);
            return first==null ? null : latest.Values.FirstOrDefault(entry=>
                entry.Serial==DeviceAddress && entry.Pending && entry.Id==first.ActionId);
        }
    }
    public bool HasPending => ResourceRows.Any(row=>row.NeedsReview);
    public void ExpireActivityPreview()
    {
        if(!ActivityPanel || Busy || activePreview==null || CanCommit) return;
        activePreview=null;
        MissionNote="预览已失效，请重新读取。";
        Changed();
    }
    public void ShowActivitySettings(bool open)
    {
        if(!open || !showingSettings) allowFirst=false;
        if(!open) replay=false;
        showingSettings=open;
        activePreview=null;
        MissionNote="";
        Changed();
    }
    private void LoadActivities()
    {
        try
        {
            var stored=LocalStore.Load<Dictionary<string,string>>(GiftFile);
            if(stored!=null) recipients=stored.Where(p=>GiftChoices.Any(c=>c.Id==p.Value))
                .ToDictionary(p=>p.Key,p=>p.Value);
        }
        catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("未能读取上次收礼人","warning"); }
        try { selectedStages=LocalStore.Load<Dictionary<string,string>>(StageFile) ?? []; }
        catch (Exception ex) when (LocalStore.StorageError(ex)) { Log("未能读取上次关卡选择","warning"); }
        try { reserves=LocalStore.Load<Dictionary<string,int>>(ActivityFile) ?? []; }
        catch (Exception ex) when (LocalStore.StorageError(ex)) { Log("未能读取任务预留数量","warning"); }
        RefreshActivities();
    }
    public void RefreshActivities()
    {
        latest.Clear();
        history.Clear();
        ledgerError="";
        var path=Path.Combine(Worker.UserFolder,"actions.jsonl");
        var events=new List<ActivityEntry>();
        try
        {
            if(File.Exists(path))
            {
                using var reader=new StreamReader(new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite));
                while(reader.ReadLine() is string line)
                {
                    var e=JsonSerializer.Deserialize<ActivityEntry>(line,JsonOptions);
                    if(e is not { Task: not null, Id.Length:>0, Serial.Length:>0, Kind: "craft" or "gift" or "coffee" or "estate" or "battle" or "refill" or "warrant" or "free" or "level" })
                        throw new JsonException();
                    events.Add(e);
                    latest[e.Serial+"|"+e.Kind]=e;
                }
                foreach(var device in events.GroupBy(e=>e.Serial))
                    history[device.Key]=device.GroupBy(e=>e.Id).Where(g=>g.Last().State is not ("preview" or "cancelled"))
                        .OrderByDescending(g=>g.Last().At).SelectMany(g=>
                        {
                            var last=g.Last();
                            var details=string.Join("\n",g.Select(e=>$"{e.At:HH:mm:ss}   {(e.State=="preview" ? "预览 · " : "")}{e.Message}"));
                            return last.Changes(details).Select(r=>r with {ActionId=last.Id,RecordedAt=last.At,NeedsReview=last.Pending});
                        }).ToArray();
            }
        }
        catch(Exception ex) when(LocalStore.StorageError(ex)) { ledgerError="操作记录读取不完整，已暂停提交"; }
        ReadFarmProgress(events);
        Changed();
    }
    public void ApplyActivity(ActivityEntry entry)
    {
        if(!Online || entry.Serial!=DeviceAddress) return;
        // Match the engine's actual event IDs. Never infer membership from
        // timestamps, which can coincide across runs or cross a server reset.
        if(RunLog!=null && !string.IsNullOrWhiteSpace(entry.Id))
        {
            // A later run may reconcile an old submission. Attach its final
            // receipt to the initiating run only, never both.
            if(entry.State=="preview") runPreviews.Add(entry.Id);
            if(entry.State=="pending" && runPreviews.Contains(entry.Id) ||
               entry is {Kind:"free", State:"complete", Task.Tab:"mail" or "opening" or "fortnight"})
                runActions.Add(entry.Id);
        }
        activePreview=entry.State=="preview" && entry.Kind==ActivityKind ? entry.Id : null;
        if(entry.State!="preview" && entry.Kind=="coffee") allowFirst=false;
        RefreshActivities();
        Log(entry.Message, entry.State=="complete" ? "ok" : "info");
        if(entry.State=="complete" && Warrant is { } w && entry.Progress!=null && entry.Status!=null)
        {
            var rows=w.Items.Select(m=>m.Tab==entry.Task.Tab && m.Name==entry.Task.Name && m.Progress==entry.Task.Progress
                ? m with { Progress=entry.Progress, Status=entry.Status } : m).ToArray();
            if(!rows.SequenceEqual(w.Items)) SetWarrant(w with { Items=rows });
        }
        NoteMission("");
    }
}
