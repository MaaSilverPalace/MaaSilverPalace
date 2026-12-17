using System.Text.Json;
using System.Text.Json.Serialization;

namespace MSA;

public sealed record MissionGuide(string Tab, string Task, string Unit, string Place, string Steps,
    string Notice, string? Route)
{
    private static MissionGuide[] Load()
    {
        using var file = typeof(MissionGuide).Assembly.GetManifestResourceStream("MSA.warrant_guides.json");
        return JsonSerializer.Deserialize<MissionGuide[]>(file!) ?? [];
    }
    private static readonly MissionGuide[] Guides = Load();

    public static MissionGuide? Find(WarrantMission row)
    {
        if (row.Progress.Split('/') is not [_, var total]) return null;
        // Require an exact task and target. A wrong OCR digit must not select a similar guide.
        string name = row.Name.Replace(" ", "").Replace("：", ":");
        var hits = Guides.Where(g => g.Tab == row.Tab &&
            g.Task.Replace("{n}", total) == name && (g.Task.Contains("{n}") || total == "1")).ToArray();
        return hits.Length == 1 ? hits[0] : null;
    }
}

public sealed partial record WarrantMission
{
    [JsonIgnore] public MissionGuide? Guide => MissionGuide.Find(this);
    [JsonIgnore] public string Period => Tab switch { "day" => "当日", "week" => "本周", _ => "本期" };
    [JsonIgnore] public bool IsPending => Status is not ("已领取" or "已完成");
    [JsonIgnore] public int? Left => Progress.Split('/') is [var a, var b] && int.TryParse(a, out var n)
        && int.TryParse(b, out var goal) && n >= 0 && goal >= n && goal > 0 ? goal - n : null;
    [JsonIgnore] public bool Active => Status == "进行中" && Left is > 0 && Guide != null;
    [JsonIgnore] public bool CanLocate => Active && Guide?.Route != null;
    // These links open editors only. A route into the game still goes through
    // live mission verification and the separate preview/commit flow.
    [JsonIgnore] public string Editor => !Active ? "" : Guide!.Task switch
    {
        "累计领取{n}次房产证券" => "estate", "消耗任意精力" => "energy",
        _ => Guide.Route is "energy" or "gift" or "coffee" or "craft" ? Guide.Route : ""
    };
    [JsonIgnore] public string Shortcut => Editor switch
    {
        "craft" => "去合成", "gift" => "去赠礼", "coffee" => "去营业", "energy" => "体力计划",
        "estate" => "地产设置",
        _ => ""
    };
    [JsonIgnore] public bool HasShortcut => Shortcut.Length>0;
    [JsonIgnore] public string Handling => Status switch
    {
        "可领取" => "待领取",
        "进行中" when Editor is "craft" or "gift" or "coffee" => "单次确认",
        "进行中" when HasShortcut => "任务设置",
        "进行中" when CanLocate => "仅定位",
        _ => "手动处理"
    };
    [JsonIgnore] public string HandlingHint => Handling switch
    {
        "单次确认" => "先预览物品和消耗，确认后最多执行一次。",
        "任务设置" => "可打开对应任务的配置，检查行令不会代为运行。",
        "仅定位" => "可前往对应入口，后续操作需要手动完成。",
        _ => Instructions
    };
    [JsonIgnore] public string LinkText => HasShortcut ? "详情" : !IsPending ? "已达标" :
        Status=="可领取" ? "领取说明" : CanLocate ? "查看入口" : "看做法";
    [JsonIgnore] public string Remaining => Status switch
    {
        "已领取" or "已完成" => "已达标",
        "可领取" => "待领取",
        _ when Active && Guide!.Unit == "幕" => "待完成",
        _ when Active => $"还差 {Left} {Guide!.Unit}",
        _ => "待核对"
    };
    [JsonIgnore] public string Location => Guide?.Place ?? "尚未匹配到可靠的任务说明";
    [JsonIgnore] public string Instructions => Status switch
    {
        "已领取" => "这一项已经领取，无需重复操作。",
        "已完成" => "游戏显示任务已完成，回到纪事确认奖励状态即可。",
        "可领取" => "在行令设置中勾选对应纪事，开启「领取达标纪事」，然后点击行令页的领取按钮。无需再次完成任务。",
        _ when Active => Guide!.Steps,
        _ => "请重新检查行令，核对游戏内的任务名称、计数和按钮。信息不明确时不会定位或推算次数。"
    };
    [JsonIgnore] public string Caution => Active ? Guide!.Notice : !IsPending && Guide!=null
        ? Guide.Steps : "点击「领取行令」按设置收取已达标的奖励。助手不会购买等级或解锁付费行录。";
    [JsonIgnore] public string LocateCaption => Guide?.Route switch
    {
        "energy" => "打开历练目录", "leisure" => "打开城中动向", "gift" => "打开角色侧写",
        "craft" => "打开材料合成", "cards" or "coffee" => "定位活动地图", _ => ""
    };
}

public sealed partial class Workspace
{
    private WarrantMission? focusedMission;
    public WarrantMission? FocusedMission => Warrant?.Items.Any(r => ReferenceEquals(r, focusedMission)) == true
        ? focusedMission : null;
    public bool ViewingMission => ReplayMode || FocusedMission != null;
    public bool ShowBudgetLink => FocusedMission?.Editor=="energy";
    public bool ShowLocate => FocusedMission?.CanLocate == true;
    public string MissionNote { get; private set; } = "";
    public string TodoCaption => $"待办  {Warrant?.Items.Count(r => r.IsPending) ?? 0}";
    public string MissionFootnote
    {
        get
        {
            var row = FocusedMission;
            if (row == null) return "";
            if (row.Active && row.Guide?.Route=="energy")
            {
                var prices = DirectoryItems.Where(s => s.Category=="日常筹备" && s.Cost>0 && s.Entry is "前往" or "一阶")
                    .Select(s => s.Cost!.Value).Distinct().ToArray();
                if (prices is [var cost] && row.Left is int left)
                {
                    var units = (left + (long)cost - 1) / cost;
                    return $"还差 {left} 点，折合单倍 {units} 次或双倍 {(units+1)/2} 次。最近精力 {EnergyNumber}。";
                }
            }
            if (row.Active && row.Guide?.Route == "craft" && ScreenState=="材料合成" && Online && Monitoring)
                return LiveDetail;
            if (row.Status=="可领取") return ClaimWarrant && Options.WarrantTabs?.Contains(row.Tab)==true
                ? $"已在领取范围内，点击「{WarrantAction}」即可收取。" : "请在行令设置中开启对应的纪事领取。";
            if (!row.IsPending) return "已完成，无需再做。";
            return row.CanLocate ? "只打开入口。请先回到游戏主界面、菜单或行令页。" :
                row.Active ? "该任务没有直达入口，需手动推进。" : "无法安全定位，请先核对进度。";
        }
    }
    public void ShowMission(WarrantMission? row)
    {
        if (row != null && !WarrantRows.Any(r => ReferenceEquals(r,row))) return;
        replay=false;
        showingSettings=false;
        activePreview=null;
        focusedMission = row;
        MissionNote = "";
        Changed();
    }
    public void NoteMission(string message)
    {
        MissionNote = message;
        Changed(nameof(MissionNote));
        Changed(nameof(ActivityTip));
        Changed(nameof(MissionFootnote));
    }
}
