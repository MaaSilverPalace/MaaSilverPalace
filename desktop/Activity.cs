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
    [property: System.Text.Json.Serialization.JsonPropertyName("claim_at")] DateTime? ClaimAt=null,
    string? Settlement=null, bool? RewardClaimed=null)
{
    public bool Settled => Matched || Settlement=="result";
    public bool Completed => State=="complete" && (Kind!="battle" || Settled && Receipt && Claim is "single" or "double" or "weekly");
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
        if (Kind=="battle") source+=" · 标价 "+Read(Before,"cost")+" 精力";
        if (Kind=="warrant" && Read(Before,"xp") is {Length:>0} previous && Read(After,"xp") is {Length:>0} current)
            source+="\n行录经验 · "+Read(Before,"level")+" 级 "+previous+" → "+Read(After,"level")+" 级 "+current;
        if (Kind=="coffee")
        {
            source += RewardClaimed==false ? " · 已跳过领奖"
                : Read(After,"rewardCost") is {Length:>0} total
                ? (RewardClaimed==true ? " · 领奖消耗 " : " · 领奖标价 ") + total + " 行程"
                : (item=="峰值营业" ? " · 每份 " : " · 领奖需 ") + Read(Before,"cost") + " 行程";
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
                end.Length==0 ? "—" : derived ? "推算" : "实测",note);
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
            if (Settlement=="result")
            {
                // The result panel confirms the cost, but does not show a post-run balance.
                yield return new(At.ToString("MM/dd HH:mm"),Label,"精力 · "+item,Read(Before,"have"),"—",
                    Claim=="single" ? "-30" : "-60","#A05A2D","结算",note);
                if (Claim=="weekly")
                    yield return new(At.ToString("MM/dd HH:mm"),Label,"周奖励次数",Read(Before,"weekly"),"—","-1","#A05A2D","结算",note);
            }
            else
            {
                yield return Pair("精力 · "+item,"have");
                if (Read(Before,"weekly") is {Length:>0} remaining)
                    yield return Line("周奖励次数",remaining,WeeklyAfter?.ToString() ?? Read(After,"weekly"));
            }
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
        if(!Replay && !string.IsNullOrEmpty(Progress)) yield return Line(Label+"纪事",Task.Progress,Progress);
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
}

public sealed partial class Workspace
{
    private const string ActivityFile="activity-settings.json";
    private const string StageFile="coffee-selection.json";
    private const string GiftFile="gift-recipient.json";
    private Dictionary<string,string> recipients=[];
    public static TaskChoice[] GiftChoices { get; } = LoadGiftChoices();
    private static TaskChoice[] LoadGiftChoices()
    {
        using var stream=typeof(Workspace).Assembly.GetManifestResourceStream("MSA.gift_portraits.json");
        using var portraits=JsonDocument.Parse(stream!);
        return [.. portraits.RootElement.EnumerateObject().Select(p=>new TaskChoice(p.Name,p.Name)),new("","当前角色")];
    }
    public static CoffeeStage[] CoffeeStages { get; } = CoffeeStage.Load();
    private Dictionary<string,string> selectedStages=[];
    public bool ActivityPanel => Editing.IsActivity;
    public string ActivityKind => ActivityPanel ? Editing.Id : "";
    public bool CoffeePanel => ActivityKind=="coffee";
    public bool GiftPanel => ActivityKind=="gift";
    public bool ItemPanel => ActivityKind=="craft";
    public bool CanEditActivity => Idle && ActivityPanel && (Online || GiftPanel);
    public ActionTask? ActivityTask => ActivityPanel ? new(Editing.Id,Editing.Label,"") : null;
    public object ActivityOptions(string kind)
    {
        int reserve=ReserveFor(kind);
        return kind switch
        {
            "craft" => new { reserve },
            "gift" => new { reserve, recipient=GiftRecipient },
            "coffee" when ChosenStage.Id=="peak" => new { reserve, stage="peak", allowFirst=false, claimReward=true, peakLimit=100 },
            "coffee" => new { reserve, stage=ChosenStage.Id, allowFirst=AllowFirst, claimReward=true },
            _ => throw new ArgumentOutOfRangeException(nameof(kind))
        };
    }
    public string ActivityNote { get; private set; } = "";
    public void NoteActivity(string text)
    {
        ActivityNote=text;
        Changed(nameof(ActivityTip));
    }
    public void ResetActivity()
    {
        allowFirst=false;
        NoteActivity("");
        Changed(nameof(AllowFirst));
    }
    // An offline edit belongs to the selected instance, even before it has an ADB address.
    private string NextGiftKey => $"pending:{Startup.Platform}";
    private string GiftInstance => IsPlayer ? PlayerChoice?.Key ?? Startup.Instance : "";
    private string GiftDraftKey => GiftInstance.Length>0 ? NextGiftKey+":"+GiftInstance : NextGiftKey;
    private string GiftKey => Online ? DeviceAddress : GiftDraftKey;
    private T GiftSetting<T>(Dictionary<string,T> settings,string suffix,T fallback)
    {
        if(Online) return settings.GetValueOrDefault(DeviceAddress+suffix,fallback);
        if(settings.TryGetValue(GiftDraftKey+suffix,out var draft) ||
           settings.TryGetValue(NextGiftKey+suffix,out draft)) return draft;
        if(!IsPlayer) return fallback;
        var serial=PlayerChoice?.Serial is {Length:>0} address ? address :
            GiftInstance==Startup.Instance ? Startup.LastSerial : "";
        return serial.Length>0 ? settings.GetValueOrDefault(serial+suffix,fallback) : fallback;
    }
    public void DeviceConnected()
    {
        Online=true;
        void ApplyDraft<T>(Dictionary<string,T> settings,string suffix,string file)
        {
            bool changed=settings.Remove(NextGiftKey+suffix,out var value);
            if(GiftDraftKey!=NextGiftKey && settings.Remove(GiftDraftKey+suffix,out var specific))
            {
                changed=true;
                value=specific;
            }
            if(!changed) return;
            settings[DeviceAddress+suffix]=value!;
            try { LocalStore.Save(file,settings); }
            catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("未能保存设备的赠礼设置","warning"); }
        }
        ApplyDraft(recipients,"",GiftFile);
        ApplyDraft(reserves,"|gift",ActivityFile);
    }
    public string GiftRecipient
    {
        get => GiftSetting(recipients,"","灰姑娘");
        set
        {
            if(value==null || !GiftPanel || !CanEditActivity || value==GiftRecipient ||
               !GiftChoices.Any(c=>c.Id==value)) return;
            recipients[GiftKey]=value;
            ActivityNote="";
            try { LocalStore.Save(GiftFile,recipients); }
            catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("收礼人仅在本次运行有效","warning"); }
            Changed(); Changed(nameof(ActivityTarget)); Changed(nameof(ActivityTip));
        }
    }
    public CoffeeStage ChosenStage
    {
        get
        {
            return CoffeeStages.FirstOrDefault(s=>s.Id==selectedStages.GetValueOrDefault(DeviceAddress)) ?? CoffeeStages[0];
        }
        set
        {
            if(value==null || value==ChosenStage || !Idle || !Online || !CoffeePanel || !CoffeeStages.Contains(value)) return;
            selectedStages[DeviceAddress]=value.Id;
            allowFirst=false;
            ActivityNote="";
            try { LocalStore.Save(StageFile,selectedStages); }
            catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("本次关卡选择未能保存","warning"); }
            Changed();
        }
    }
    public bool ShowFirstClear => CoffeePanel && ChosenStage.Id!="peak";
    public string CoffeeGoal => ChosenStage.Id=="peak" ? "50 份 × 2 行程" : $"{ChosenStage.Goal} PT · 领奖 {ChosenStage.RewardCost} 行程";
    private bool allowFirst;
    public bool AllowFirst
    {
        get=>allowFirst;
        set
        {
            if(value==allowFirst || !CanRunActivity || !CoffeePanel) return;
            allowFirst=value;
            ActivityNote="";
            Changed();
        }
    }
    private Dictionary<string,int> reserves = [];
    private readonly Dictionary<string,ActivityEntry> latest = [];
    private readonly Dictionary<string,ResourceChange[]> history = [];
    private string ledgerError="";
    public ResourceChange[] ResourceRows => HistorySerial is {Length:>0} serial ? history.GetValueOrDefault(serial) ?? [] : [];
    public string[] ResourcePeriods { get; } = ["全部时间","今日","近 7 天"];
    public string[] ResourceSources { get; } = ["全部操作","邮件","签到","地产","行令","行录","实战","补充","合成","赠礼","咖啡工坊","物品"];
    private Record? scopedRun;
    private readonly HashSet<string> scopedActions=[];
    public bool HasRunFilter => scopedRun!=null && scopedRun.Serial==HistorySerial;
    public bool ShowResourcePeriod => !HasRunFilter;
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
        Changed(nameof(HasRunFilter)); Changed(nameof(ShowResourcePeriod));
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
            var spent=rows.Sum(r=>r.Claim=="single" ? 30 : 60);
            if(HasRunFilter)
            {
                var date=DateTime.TryParse(scopedRun!.Date,out var at) ? at.ToString("MM/dd HH:mm") : "本次";
                return date+" · "+count+(rows.Length>0 ? $" · 消耗 {spent} 精力" : "");
            }
            if(rows.Length==0) return count + (DailyLoot==null ? " · 悬停查看操作过程" : " · 悬停查看今日汇总");
            return $"{count} · 今日已结算 {rows.Length} 局 · 消耗 {spent} 精力";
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
            yield return new(group.Key+"奖励",$"{receipts} 次",$"{group.Key} · 收到 {receipts} 次奖励");
        }
        foreach(var group in battles.SelectMany(r=>r.Loot ?? []).Where(p=>p.Value is >0 and <100000).GroupBy(p=>p.Key))
        {
            string delta=$"+{group.Sum(p=>(long)p.Value):N0}";
            yield return new(group.Key,delta,$"{group.Key}  {delta}");
        }
    }
    private static string? SummarizeResources(ActivityEntry[] rows,IEnumerable<ResourceChange> entries,string heading)
    {
        var confirmed=entries.ToArray();
        var lines=Tally(rows,confirmed).Select(t=>t.Hint).ToList();
        int credits=confirmed.Where(r=>r.Source=="行令" && r.Evidence=="实测").Select(r=>r.ActionId).Distinct().Count();
        if(credits>0) lines.Add($"行令 · 已领取 {credits} 项纪事");
        lines.AddRange(rows.GroupBy(r=>r.Task.Name).Select(group=>$"{group.Key} × {group.Count()}"));
        if(lines.Count==0) return null;
        int missing=rows.Count(r=>r.Loot is not {Count:>0});
        return heading+"\n"+string.Join("\n",lines)+
            (missing>0 ? $"\n另有 {missing} 局未识别到掉落明细。" : "")+
            (rows.Length>0 ? "\n精力消耗按领奖档位统计。" : "");
    }
    public string ActivityCaption => ActivityKind switch { "craft" => "合成 1 份", "gift" => "赠送 1 件", _ => "营业 1 局" };
    public string ActivityTarget => ActivityKind switch
    {
        "craft" => "使用游戏中当前选中的单原料配方，合成 1 份。",
        "gift" => (GiftRecipient=="" ? "按当前角色读取，" : "角色未解锁时停止，") + "只送一件角色偏好的紫色礼物。",
        "coffee" when ChosenStage.Id=="peak" => "行程不足 100 加预留值时跳过本局。未满 25,000 PT 跳过领奖。",
        _ => "自动配单并领取营业奖励，行程不足时跳过本局。"
    };
    public string ReserveLabel => ActivityKind switch
    {
        "craft" => "原料预留", "gift" => "礼物预留", _ => "行程下限"
    };
    public string ReserveHint => ActivityKind switch
    {
        "craft" => "合成后至少保留的原料数量", "gift" => "送出后至少保留的同名礼物数量",
        _ => "领奖后保留"
    };
    public int[] ReserveChoices => ActivityKind=="coffee" ? [0,4,20,40,80,100,200,300] : [0,1,2,3,5,10,20,50,100];
    private int ReserveFor(string kind) => kind=="gift" ? GiftSetting(reserves,"|gift",0) :
        reserves.GetValueOrDefault(DeviceAddress+"|"+kind);
    public int ActivityReserve
    {
        get => ReserveFor(ActivityKind);
        set
        {
            if (!CanEditActivity || value==ActivityReserve || !ReserveChoices.Contains(value)) return;
            reserves[(GiftPanel ? GiftKey : DeviceAddress)+"|"+ActivityKind]=value;
            ActivityNote="";
            try { LocalStore.Save(ActivityFile,reserves); }
            catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("预留数量仅在本次运行有效","warning"); }
            Changed();
        }
    }
    public bool CanRunActivity => TaskIdle && Online && GameVersion!="未安装" && ActivityPanel && ledgerError=="";
    public string ActivityTip => ledgerError!="" ? ledgerError : ActivityNote!="" ? ActivityNote :
        !Online && GiftPanel ? (GiftInstance.Length>0 ? "可离线修改，连接所选模拟器后生效。" :
            "可离线修改，下次连接此平台的设备时生效。") :
        !Online ? "连接设备后即可执行" : ActivityKind switch
        {
            "craft" => "请在游戏里打开材料合成，选好配方。",
            "gift" => "可从主界面开始，自动进入「角色 → 同谋 → 赠礼」。",
            "coffee" when ChosenStage.Id=="peak" => "满 25,000 PT 才领奖，消耗 100 行程。",
            _ => "行程不足以领奖并保留指定数量时，跳过本局。"
        };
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
                    history[device.Key]=device.GroupBy(e=>e.Id).Where(g=>g.Last().Completed)
                        .OrderByDescending(g=>g.Last().At).SelectMany(g=>
                        {
                            var last=g.Last();
                            var details=string.Join("\n",g.Select(e=>$"{e.At:HH:mm:ss}   {(e.State=="preview" ? "预览 · " : "")}{e.Message}"));
                            return last.Changes(details).Select(r=>r with {ActionId=last.Id,RecordedAt=last.At});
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
        if(entry.State!="preview" && entry.Kind=="coffee") allowFirst=false;
        RefreshActivities();
        if(entry.State!="verified" || entry.Kind is not ("craft" or "gift" or "coffee"))
            Log(entry.Message, entry.State=="complete" ? "ok" : entry.State=="failed" ? "warning" : "info");
        NoteActivity("");
    }
}
