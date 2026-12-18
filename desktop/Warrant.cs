using System.Text.Json.Serialization;

namespace MSA;

public sealed partial record WarrantMission(string Tab, string Name, string Progress, string Status)
{
    [JsonIgnore] public double Percent => WarrantSnapshot.Ratio(Progress);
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
        _ => "未开启领取"
    };
    public bool HasWarrantClaims => ClaimWarrant || ClaimLevels;
    public bool CanClaimWarrant => TaskIdle && HasWarrantClaims;
    public string WarrantAction => Busy && WarrantTask.Status=="running" ? "领取中…" :
        ClaimLevels && !ClaimWarrant ? "领取等级奖励" : ClaimWarrant && !ClaimLevels ? "领取纪事奖励" : "领取行令";
    public WarrantSnapshot? Warrant => HistorySerial is {Length:>0} serial ? warrants.GetValueOrDefault(serial) : null;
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
        warrants[value.Serial]=value;
        try { LocalStore.Save(WarrantFile,warrants); }
        catch (Exception ex) when (LocalStore.StorageError(ex)) { Log("行令进度仅保留在内存中", "warning"); }
        Changed();
        return true;
    }
}
