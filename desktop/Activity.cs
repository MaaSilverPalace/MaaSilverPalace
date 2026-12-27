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
    Dictionary<string,int>? Loot=null, bool? Matched=null, bool Receipt=false, string? Claim=null, int? WeeklyAfter=null,
    string? Icon=null, string[]? Icons=null, string[]? Labels=null, int[]? Owned=null,
    [property: System.Text.Json.Serialization.JsonPropertyName("claim_at")] DateTime? ClaimAt=null,
    string? Settlement=null, bool? RewardClaimed=null,
    [property: System.Text.Json.Serialization.JsonPropertyName("submitted_at")] DateTime? SubmittedAt=null)
{
    public bool Settled => Matched==true || Settlement=="result";
    internal bool RoamReceipt => Kind=="free" && Task.Tab is
        "roam_row_0" or "roam_row_1" or "roam_row_2" or
        "roam_gift_20" or "roam_gift_40" or "roam_gift_60" or "roam_gift_80" or "roam_gift_100";
    public bool Completed => State=="complete" && (Kind!="battle" || Settled && Receipt && Claim is "single" or "double" or "weekly");
    // Mirrors ledger.needs_review. A completed result-only battle is settled.
    public bool NeedsReview => Kind is "gift" or "coffee" or "battle" or "estate" or "refill" or "level" or "warrant"
        && (State is "pending" or "verified" ||
            Kind=="battle" && State=="complete" && !string.IsNullOrEmpty(Claim)
            && Matched==false && Settlement!="result");
    [System.Text.Json.Serialization.JsonIgnore]
    public bool CanArchiveUnverified => NeedsReview && !string.IsNullOrWhiteSpace(Id) &&
        (Kind=="level" && Task is {Tab:"level",Name:"行录等级奖励",Progress:""} ||
         Kind=="warrant" && Task.Tab=="warrant" && State=="pending" &&
         Read(Before,"tab")=="season" && Read(Before,"window")=="season" &&
         (SubmittedAt ?? At)!=default && (SubmittedAt ?? At)<Workspace.GameDayStart(DateTime.Now) ||
         Kind=="battle" && Task is {Tab:"battle",Progress:""} && Matched==false &&
         Settlement!="result" && Claim is "single" or "double" or "weekly");
    public string Label => Kind switch { "gift" => "赠礼", "battle"=>"实战", "estate"=>"地产", "refill"=>"补充", "warrant"=>"行令",
        "level"=>"行录", "free" when RoamReceipt=>"漫游",
        "free"=>Task.Tab switch {"mail"=>"邮件","previous"=>"物品","opening" or "fortnight"=>"签到",_=>"免费奖励"}, _ => "咖啡工坊" };

    private Lazy<BitmapSource>? RewardIcon(int index)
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
        // Keep only validated RGB bytes for history. Most summaries need
        // counts alone, so avoid creating WPF bitmaps until an icon is read.
        return new(() =>
        {
            var image=BitmapSource.Create(size,size,96,96,PixelFormats.Rgb24,null,pixels,size*3);
            image.Freeze();
            return image;
        });
    }

    private static string Read(JsonElement obj,string key) =>
        obj.ValueKind==JsonValueKind.Object && obj.TryGetProperty(key,out var v) ? v.ToString() : "";

    internal IEnumerable<ResourceChange> Changes(string history)
    {
        var item = Read(Before,"item");
        var source = Label + " · " + (Kind=="gift" ? Read(Before,"person") : item);
        if (Kind=="battle") source+=" · 标价 "+Read(Before,"cost")+" 精力";
        if (Kind=="warrant" && Read(Before,"xp") is {Length:>0} previous && Read(After,"xp") is {Length:>0} current)
            source+="\n行录经验 · "+Read(Before,"level")+" 级 "+previous+" → "+Read(After,"level")+" 级 "+current;
        if (Kind=="coffee")
        {
            if (Receipts?.Any(order => order == null) == true) throw new JsonException();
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
                        "—",end,"×"+Drops[i],"#16715B","弹窗",note) { Reward = RewardIcon(i) };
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
        if (Kind=="gift")
        {
            var stock = Read(Before,"have");
            var cost = int.TryParse(Read(Before,"cost"), out var parsedCost) && parsedCost>0 ? parsedCost : 1;
            var inferred = Read(After,"have")=="" && Read(After,"today")!="" && Read(After,"limit")!="";
            var itemRows = Before.ValueKind==JsonValueKind.Object && Before.TryGetProperty("items", out var picks) &&
                picks.ValueKind==JsonValueKind.Array ? picks : default;
            if (itemRows.ValueKind==JsonValueKind.Array)
            {
                foreach (var pick in itemRows.EnumerateArray())
                {
                    if (pick.ValueKind!=JsonValueKind.Object || Read(pick,"item") is not { Length: >0 } name) continue;
                    var have = Read(pick,"have");
                    var take = int.TryParse(Read(pick,"count"), out var amount) && amount>0 ? amount : 1;
                    var left = inferred && int.TryParse(have, out var available) && available>=take
                        ? (available-take).ToString() : "";
                    yield return Line(name,have,left,inferred);
                }
            }
            else
            {
                var left = inferred && int.TryParse(stock, out var available) && available>=cost
                    ? (available-cost).ToString() : Read(After,"have");
                yield return Line(item,stock,left,inferred);
            }
            yield return Pair("今日可赠送","today");
            yield return Pair(Read(Before,"person")+" · 可收礼","limit");
            yield return Pair("默契","trust");
        }
        if (Kind=="coffee") yield return Pair(Replay ? "空闲行程 · "+item : "空闲行程","have");
        if (Kind=="coffee" && Drops is { Length:>0 and <=3 } && Drops.All(x=>x is >0 and <=999)
            && int.TryParse(Read(After,"crystals"),out var owned) && owned>=Drops.Sum())
            yield return Line("反应釜晶体 · 首通",(owned-Drops.Sum()).ToString(),owned.ToString(),true);
        if(!Replay && !string.IsNullOrEmpty(Progress))
            yield return Line(Label+"纪事",Task.Progress ?? throw new JsonException(),Progress);
    }
}

public sealed record CoffeeOrder(int Order,string Recipe,int? Sales);
public sealed record ResourceTotal(string Name,string Value,string Hint)
{
    public string Color => Value.StartsWith('-') ? "#995624" : Value.StartsWith('+') ? "#147659" : "#28557D";
}
public sealed record ResourceChange(string Time, string Source, string Name, string Before, string After,
    string Delta, string Color, string Evidence, string History)
{
    internal Lazy<BitmapSource>? Reward { get; init; }
    public BitmapSource? Thumbnail => Reward?.Value;
    public string ActionId { get; init; } = "";
    public DateTime RecordedAt { get; init; }
}

public sealed record RunBinding(string? Instance, string? Serial, string? FarmRevision, bool AllowWeekly,
    IReadOnlyDictionary<string,object> Activities);

public sealed partial class Workspace
{
    private const string ActivityFile="activity-settings.json";
    private const string GiftFile="gift-recipient.json";
    private const string GiftRarityFile="gift-rarity.json";
    private Dictionary<string,string> recipients=[];
    private Dictionary<string,string> giftRarities=[];
    public static TaskChoice[] GiftChoices { get; } = LoadGiftChoices();
    public static int[] GiftCounts { get; } = [1, 2, 3];
    public static TaskChoice[] GiftRarityChoices { get; } = [
        new("favorite", "喜爱优先"),
        new("purple", "紫色优先"),
        new("gold", "金色优先")
    ];
    // Old settings and the fallback portrait palette used the skin name.
    private static string GiftCharacter(string name) => name=="灰姑娘" ? "厄什栗" : name;
    private static TaskChoice[] LoadGiftChoices()
    {
        using var stream=typeof(Workspace).Assembly.GetManifestResourceStream("MSA.gift_portraits.json");
        using var portraits=JsonDocument.Parse(stream!);
        var characters=portraits.RootElement.EnumerateObject().Select(p=>GiftCharacter(p.Name)).Distinct();
        return [.. characters.Select(name=>new TaskChoice(name,name)),new("","当前角色")];
    }
    public static CoffeeStage[] OrdinaryStages { get; } = CoffeeStage.Load().Where(s=>s.Id!="peak").ToArray();
    public bool GiftPanel => Editing.Id=="gift";
    public bool CoffeePanel => Editing.Id=="coffee";
    public object ActivityOptions(string kind) => kind switch
    {
        "gift" => new { reserve=0, recipient=GiftRecipient, count=GiftCount, rarity=GiftRarity, fillDaily=true },
        "coffee" => new { reserve=CoffeeReserve, stage="peak", allowFirst=false, claimReward=true, autoPeak=true },
        _ => throw new ArgumentOutOfRangeException(nameof(kind))
    };
    // An offline edit belongs to the selected instance, even before it has an ADB address.
    private string NextActivityKey => $"pending:{Startup.Platform}";
    private string ActivityInstance => IsPlayer ? PlayerChoice?.Key ?? Startup.Instance : "";
    private string SavedInstanceSerial => ActivityInstance.Length==0 ? "" :
        ActivityInstance==Startup.Instance && Startup.LastSerial.Length>0 ? Startup.LastSerial :
        Records.FirstOrDefault(r=>r.Instance==ActivityInstance && !string.IsNullOrWhiteSpace(r.Serial))?.Serial ?? "";
    private string ActivityDraftKey => ActivityInstance.Length>0 ? NextActivityKey+":"+ActivityInstance : NextActivityKey;
    private string ActivityKey => Online ? DeviceAddress : ActivityDraftKey;
    private T DeviceSetting<T>(Dictionary<string,T> settings,string suffix,T fallback)
    {
        if(Online) return settings.GetValueOrDefault(DeviceAddress+suffix,fallback);
        if(settings.TryGetValue(ActivityDraftKey+suffix,out var draft) ||
           settings.TryGetValue(NextActivityKey+suffix,out draft)) return draft;
        if(!IsPlayer) return fallback;
        var serial=SavedInstanceSerial;
        return serial.Length>0 ? settings.GetValueOrDefault(serial+suffix,fallback) : fallback;
    }

    public RunBinding CaptureRun(string[] tasks, string? requiredSerial=null)
    {
        var activities=OrderedTasks.Where(t=>t.IsActivity && tasks.Contains(t.Id))
            .ToDictionary(t=>t.Id,t=>ActivityOptions(t.Id));
        bool spending=activities.Count>0 || tasks.Contains("battle");
        // An enumerated ADB port is a hint. A saved binding is stronger
        // and must be checked before applying drafts to a new connection.
        string? serial=requiredSerial;
        if(spending && serial==null)
            serial=Online ? DeviceAddress : SavedInstanceSerial is {Length:>0} saved ? saved : null;
        // Connecting also applies offline activity drafts. Even a mail-only
        // run must reject a port known to belong to another instance.
        return new(IsPlayer ? PlayerChoice?.Key : null, serial,
            FarmRevision, AllowWeekly, activities);
    }

    private string? CheckRunIdentity(RunBinding binding, string serial)
    {
        if(binding.Serial!=null && binding.Serial!=serial)
            return "设备地址已变化，请重新核对实例和任务设置。";
        if(binding.Instance is {} key && (PlayerChoice?.Key!=key ||
            Players.Any(p=>p.Key!=key && p.Running && p.Serial==serial) ||
            // A verified rebind supersedes old history even for free jobs,
            // which intentionally do not pin the emulator's previous port.
            binding.Serial==null && !(Startup.Instance==key && Startup.LastSerial==serial) &&
                Records.FirstOrDefault(r=>r.Serial==serial && !string.IsNullOrEmpty(r.Instance))
                is { } previous && previous.Instance!=key))
            return "模拟器实例已变化或设备地址被其他实例占用，请重新连接。";
        return null;
    }

    public string? CheckRunBinding(RunBinding binding, string serial)
    {
        if(CheckRunIdentity(binding,serial) is {} mismatch) return mismatch;
        foreach(var (id, options) in binding.Activities)
            if(!Equals(options,ActivityOptions(id)))
                return id=="coffee" ? "连接后的咖啡预留已变化，请重新核对。" : "连接后的赠礼设置已变化，请重新核对。";
        return null;
    }
    public void DeviceConnected()
    {
        Online=true;
        void ApplyDraft<T>(Dictionary<string,T> settings,string suffix,string file)
        {
            bool changed=settings.Remove(NextActivityKey+suffix,out var value);
            if(ActivityDraftKey!=NextActivityKey && settings.Remove(ActivityDraftKey+suffix,out var specific))
            {
                changed=true;
                value=specific;
            }
            if(!changed) return;
            settings[DeviceAddress+suffix]=value!;
            try { LocalStore.Save(file,settings); }
            catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("未能保存设备的任务设置","warning"); }
        }
        ApplyDraft(recipients,"",GiftFile);
        ApplyDraft(giftRarities,"",GiftRarityFile);
        ApplyDraft(reserves,"|gift_count",ActivityFile);
        ApplyDraft(reserves,"|coffee",ActivityFile);
    }
    public string GiftRecipient
    {
        get => DeviceSetting(recipients,"","厄什栗");
        set
        {
            if(value==null || !GiftPanel || !Idle) return;
            value=GiftCharacter(value);
            if(value==GiftRecipient || !GiftChoices.Any(c=>c.Id==value)) return;
            recipients[ActivityKey]=value;
            try { LocalStore.Save(GiftFile,recipients); }
            catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("收礼人仅在本次运行有效","warning"); }
            Changed(nameof(GiftRecipient));
        }
    }
    public int GiftCount
    {
        get => DeviceSetting(reserves,"|gift_count",3);
        set
        {
            if(!GiftPanel || !Idle || value==GiftCount || !GiftCounts.Contains(value)) return;
            reserves[ActivityKey+"|gift_count"]=value;
            try { LocalStore.Save(ActivityFile,reserves); }
            catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("赠送数量仅在本次运行有效","warning"); }
            Changed(nameof(GiftCount));
        }
    }
    public string GiftRarity
    {
        get => DeviceSetting(giftRarities,"","purple");
        set
        {
            if(value==null || !GiftPanel || !Idle || value==GiftRarity ||
               !GiftRarityChoices.Any(c=>c.Id==value)) return;
            giftRarities[ActivityKey]=value;
            try { LocalStore.Save(GiftRarityFile,giftRarities); }
            catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("选礼顺序仅在本次运行有效","warning"); }
            Changed(nameof(GiftRarity));
            Changed(nameof(GiftOrderHint));
        }
    }
    public string GiftOrderHint => GiftRarity switch
    {
        "favorite" => "先送带爱心的礼物，再送普通礼物。两组都先紫色、后金色。",
        "gold" => "先送金色礼物，再送紫色礼物。同一品质先送带爱心的礼物。",
        _ => "先送紫色礼物，再送金色礼物。同一品质先送带爱心的礼物。"
    };
    public static int[] CoffeeReserves { get; } = [0,2,4,10,20,40,60,80,100,150,200,250,300];
    public int CoffeeReserve
    {
        get => DeviceSetting(reserves,"|coffee",0);
        set
        {
            if(!Idle || value==CoffeeReserve || !CoffeeReserves.Contains(value)) return;
            reserves[ActivityKey+"|coffee"]=value;
            try { LocalStore.Save(ActivityFile,reserves); }
            catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("行程预留未能保存","warning"); }
            Changed(nameof(CoffeeReserve));
        }
    }
    private Dictionary<string,int> reserves = [];
    private sealed class ActivitySnapshot
    {
        public readonly Dictionary<string,ActivityEntry> Latest = [];
        public readonly Dictionary<string,ResourceChange[]> History = [];
        public string Error = "";
        public Dictionary<string,ActivityEntry[]> Settled = [];
        public Dictionary<(string Serial,string Name),DateTime[]> Cleared = [];
        public Dictionary<string,FarmPlan>? Plans;
    }

    private ActivitySnapshot activities = new();
    private string ledgerError => activities.Error;
    internal bool ActivityChangesPending { get; private set; }
    public ActivityEntry[] PendingReviews => ledgerError=="" && MatchesDevice(DeviceAddress)
        ? activities.Latest.Values.Where(e=>e.Serial==DeviceAddress && e.NeedsReview).OrderByDescending(e=>e.At).ToArray()
        : [];
    public bool ShowReviews => Idle && PendingReviews.Length>0;
    public string ReviewLabel => $"待核对 {PendingReviews.Length} 项";
    public string ReviewHint => "请将原游戏置于前台，选择一项核对。不会重新提交消耗。\n"+
        string.Join("\n",PendingReviews.Select(e=>$"{e.Label} · {e.Message}"));

    public object? ReviewRequest(ActivityEntry selected,bool archive=false)
    {
        if(!Idle || !MatchesDevice(selected.Serial) || archive && !selected.CanArchiveUnverified) return null;
        RefreshActivities();
        // A second window may have settled or replaced the selected record.
        var entry=PendingReviews.FirstOrDefault(e=>e.Kind==selected.Kind && e.Id==selected.Id &&
            e.Task==selected.Task && e.State==selected.State && e.At==selected.At);
        if(entry==null || archive && (!entry.CanArchiveUnverified || entry.Claim!=selected.Claim ||
            entry.SubmittedAt!=selected.SubmittedAt)) return null;
        return Worker.ReviewRequest(entry,IsPc,FastCapture,Timing,archive);
    }

    public string ReviewResult(ActivityEntry selected, string result, string error,bool archive=false)
    {
        if(ledgerError!="") return ledgerError;
        var current=activities.Latest.GetValueOrDefault(selected.Serial+"|"+selected.Kind);
        if(current?.Id!=selected.Id) return "原设备或操作记录已变化，请重新查看。";
        if(current.State=="expired") return archive && result=="done"
            ? $"{current.Label}记录已归档为未核实，不计入收益。"
            : $"{current.Label}记录已过期，原操作未核实，不计入收益。";
        if(error.Length>0) return result=="manual" ? "需确认 · "+error : error;
        if(archive) return result=="stopped" ? "归档已停止，请查看原记录。" : "未归档，请查看运行日志。";
        if(result=="done" && !current.NeedsReview) return $"{current.Label}记录已核对";
        if(result=="stopped") return "本次核对已停止，保留原记录。";
        return $"{current.Label}仍需核对，请查看运行日志。";
    }
    public ResourceChange[] ResourceRows => HistorySerial is {Length:>0} serial ? activities.History.GetValueOrDefault(serial) ?? [] : [];
    public string[] ResourcePeriods { get; } = ["全部时间","今日","近 7 天"];
    public string[] ResourceSources { get; } = ["全部操作","邮件","签到","地产","行令","行录","实战","补充","赠礼","咖啡工坊","物品","漫游"];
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
        HistorySerial!="" ? "完成一次操作后，这里会记录物品、额度和进度变化" :
        IsPc ? "连接 PC 国服后查看设备记录" : "连接安卓设备后查看设备记录";
    private ActivityEntry[] ResourceBattles => ledgerError=="" && HistorySerial is {Length:>0} serial &&
        activities.Settled.TryGetValue(serial,out var rows) ? rows : [];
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
    private void LoadActivitySettings()
    {
        try
        {
            var stored=LocalStore.Load<Dictionary<string,string>>(GiftFile);
            if(stored!=null) recipients=stored.Select(p=>(p.Key,Name:GiftCharacter(p.Value)))
                .Where(p=>GiftChoices.Any(c=>c.Id==p.Name)).ToDictionary(p=>p.Key,p=>p.Name);
        }
        catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("未能读取上次收礼人","warning"); }
        try
        {
            var storedRarity=LocalStore.Load<Dictionary<string,string>>(GiftRarityFile);
            if(storedRarity!=null) giftRarities=storedRarity.Where(p=>GiftRarityChoices.Any(c=>c.Id==p.Value))
                .ToDictionary(p=>p.Key,p=>p.Value);
        }
        catch(Exception ex) when(LocalStore.StorageError(ex)) { Log("未能读取选礼顺序","warning"); }
        try { reserves=LocalStore.Load<Dictionary<string,int>>(ActivityFile) ?? []; }
        catch (Exception ex) when (LocalStore.StorageError(ex)) { Log("未能读取任务预留数量","warning"); }
    }
    private static ActivitySnapshot ReadActivities()
    {
        var snapshot = new ActivitySnapshot();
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
                    if(e is not { Task: not null, Id.Length:>0, Serial.Length:>0, Kind.Length:>0 })
                        throw new JsonException();
                    if(e.Kind is not ("gift" or "coffee" or "estate" or "battle" or "refill" or "warrant" or "free" or "level")) continue;
                    events.Add(e);
                    snapshot.Latest[e.Serial+"|"+e.Kind]=e;
                }
                foreach(var device in events.GroupBy(e=>e.Serial))
                    snapshot.History[device.Key]=device.GroupBy(e=>e.Id).Where(g=>g.Last().Completed)
                        .OrderByDescending(g=>g.Last().At).SelectMany(g=>
                        {
                            var last=g.Last();
                            var details=string.Join("\n",g.Select(e=>$"{e.At:HH:mm:ss}   {(e.State=="preview" ? "预览 · " : "")}{e.Message}"));
                            return last.Changes(details).Select(r=>r with {ActionId=last.Id,RecordedAt=last.At});
                        }).ToArray();
            }
        }
        catch(Exception ex) when(LocalStore.StorageError(ex)) { snapshot.Error="操作记录读取不完整，已暂停提交"; }
        ReadFarmProgress(events, snapshot);
        return snapshot;
    }

    private void PublishActivities(ActivitySnapshot snapshot)
    {
        activities = snapshot;
        ActivityChangesPending = false;
        farmCache = default;
        if (snapshot.Plans != null) farmPlans = snapshot.Plans;
        farmError = snapshot.Plans == null ? "刷本计划读取失败，已暂停战斗" : "";
        Changed();
    }

    // The dispatcher owns both the revision and the published state. A manual
    // refresh (including the pre-run check) always reads the files afresh.
    private int activityRevision;
    private bool activityRequested;
    public Task PendingActivities { get; private set; } = Task.CompletedTask;

    public void RefreshActivities()
    {
        ++activityRevision;
        activityRequested = false;
        PublishActivities(ReadActivities());
    }

    internal void RequestActivityRefresh(bool includeHistory = false)
    {
        ++activityRevision;
        activityRequested = true;
        if (PendingActivities.IsCompleted) PendingActivities = DrainActivityRequests(includeHistory);
    }

    private async Task DrainActivityRequests(bool includeHistory)
    {
        // Coalesce a burst of worker messages, without dropping any receipt IDs
        // or publishing an older snapshot over a newer read.
        await Task.Yield();
        if (includeHistory) LoadHistory(await Task.Run(ReadHistory));
        while (activityRequested)
        {
            activityRequested = false;
            var revision = activityRevision;
            ActivitySnapshot snapshot;
            try { snapshot = await Task.Run(ReadActivities); }
            catch (Exception ex)
            {
                // A failed background read must not poison the next command
                // or leave the previous ledger eligible for a new submission.
                DiagnosticLog.Error("读取操作记录失败\n" + ex);
                snapshot = new() { Error = "操作记录读取不完整，已暂停提交" };
            }
            if (revision == activityRevision) PublishActivities(snapshot);
        }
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
               entry is {Kind:"free", State:"complete", Task.Tab:"mail" or "opening" or "fortnight"} ||
               entry is {RoamReceipt:true, State:"complete"})
                runActions.Add(entry.Id);
        }
        // Preserve the newest operation token immediately. Rebuild the derived
        // history and remaining quotas in batches, off the dispatcher.
        activities.Latest[entry.Serial+"|"+entry.Kind]=entry;
        ActivityChangesPending=true;
        if (Busy || !PendingActivities.IsCompleted) RequestActivityRefresh();
        if(entry.State!="verified" || entry.Kind is not ("gift" or "coffee"))
            Log(entry.Message, entry.State=="complete" ? "ok" : entry.State is "failed" or "expired" ? "warning" : "info");
    }
}
