using System.Globalization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;

namespace MSA;

public partial class Overview : UserControl
{
    public Overview() => InitializeComponent();
    public event Action<string, TaskRow?>? Requested;
    private void TileHover(object sender, System.Windows.Input.MouseEventArgs e) => Motion.Lift(sender, e);
    private void Route(object sender, RoutedEventArgs args)
    {
        if (sender is FrameworkElement { Tag: string action } item)
            Requested?.Invoke(action, item.DataContext as TaskRow);
    }

    private void SingleMenu(object sender, RoutedEventArgs args)
    {
        if (DataContext is not Workspace vm) return;
        var menu = new ContextMenu { PlacementTarget = (Button)sender, Placement = PlacementMode.Bottom };
        var free = new MenuItem { Header = "免费日常（自动领取）", Tag = "free", ToolTip = vm.FreeHint };
        free.Click += Route;
        menu.Items.Add(free);
        var check = new MenuItem { Header = "仅检查免费日常", Tag = "check", ToolTip = vm.ClaimSign ? "邮件、签到和地产，不点击领取" : "邮件和地产，不点击领取" };
        check.Click += Route;
        menu.Items.Add(check);
        menu.Items.Add(new Separator());
        foreach (var task in vm.QueueRows.Where(t=>t.HasControls && t.Enabled))
        {
            var row = new MenuItem { Header = task.Label, DataContext = task, Tag = "single",
                Icon = new TextBlock { Text = task.Symbol, Style = (Style)FindResource("Symbol") } };
            row.Click += Route;
            menu.Items.Add(row);
        }
        menu.IsOpen = true;
    }
}

public sealed partial class Workspace
{
    private Catalogue? CurrentScan => Online && DeviceAddress == catalogue?.Serial ? catalogue : null;
    private string energySerial = "";
    private string observedEnergy = "";
    private DateTime observedTime;

    public void ObserveEnergy(string label)
    {
        if (!Online || !label.StartsWith("精力 ", StringComparison.Ordinal)) return;
        var value = label[3..].Split(" · ",2)[0].Split('/');
        if (value.Length != 2 || !int.TryParse(value[0], out var n) || n < 0 ||
            !int.TryParse(value[1], out var max) || max <= 0) return;
        var previous = LastBalance;
        energySerial = DeviceAddress;
        observedEnergy = $"{n}/{max}";
        observedTime = DateTime.Now;
        var current = LastBalance;
        if (current != previous) Changed(nameof(EnergyHint));
        if (current.Value == previous.Value) return;
        Changed(nameof(EnergyNumber));
        Changed(nameof(EnergyMax));
        Changed(nameof(EnergyPercent));
        Changed(nameof(Estimate));
        Changed(nameof(PlanNotes));
        Changed(nameof(CanUseGoal));
        Changed(nameof(GoalHint));
        Changed(nameof(Projected));
        Changed(nameof(ForecastCount));
        Changed(nameof(ForecastCost));
        Changed(nameof(ForecastBalance));
        Changed(nameof(ForecastHint));
    }

    public string Greeting => DateTime.Now.Hour switch
    {
        < 5 => "夜深了，侦探", < 12 => "早上好，侦探", < 14 => "中午好，侦探",
        < 18 => "下午好，侦探", _ => "晚上好，侦探"
    };
    public string OverviewStatus => Busy ? "运行中" : IsPc ? "PC 国服" : !Online ? AutoBoot ? "待启动" : "未连接" : GameVersion == "未安装" ? "未安装" : "就绪";
    public string OverviewPlan => IsPc ? (PcReady ? $"前台运行 {QueueCount} 项 · F10 停止" : "请检测 PC 国服安装目录") :
        !HasQueue ? "选择要运行的任务" : $"本次将运行 {QueueCount} 项任务";
    public double SelectedPercent => QueueCount * 100.0 / QueueRows.Length;
    public string StageUnit => "个";
    public string StageCount => DirectoryItems.Length.ToString();
    public string ScanDate => CurrentScan is { } s ? $"记录于 {ShortTime(s.At)}" : "本地目录";
    private static string ShortTime(string value) =>
        DateTime.TryParse(value, CultureInfo.InvariantCulture, DateTimeStyles.None, out var time) ?
        time.ToString(time.Date == DateTime.Today ? "HH:mm" : "MM/dd HH:mm") : "—";
    private (string Value,string Hint) LastBalance
    {
        get
        {
            var serial=HistorySerial;
            if (serial=="") return ("","连接游戏后查看");
            var scan=catalogue?.Serial==serial ? catalogue : null;
            var goal=goalsByDevice.GetValueOrDefault(serial);
            var useGoal=goal!=null && !string.IsNullOrWhiteSpace(goal.Energy) &&
                (scan==null || string.CompareOrdinal(goal.At,scan.At)>0);
            var value=useGoal ? goal!.Energy : scan?.Energy ?? "";
            var stamp=useGoal ? goal!.At : scan?.At ?? "";
            var hint=value=="" ? "进入历练后可识别" : $"记录于 {ShortTime(stamp)}";
            DateTime.TryParse(stamp,out var at);
            foreach(var kind in new[]{"battle","refill"})
            {
                if (latest.GetValueOrDefault(serial+"|"+kind) is not { } entry || entry.At<at) continue;
                if(entry.State!="complete" || entry.Settlement=="result" || entry.Claim!=null && !entry.Completed)
                {
                    at=entry.At;
                    value="";
                    hint="等待识别最新精力";
                    continue;
                }
                if (entry.After.ValueKind!=System.Text.Json.JsonValueKind.Object ||
                    !entry.After.TryGetProperty("have",out var found) || found.ToString().Split('/') is not [var n,"240"] ||
                    !int.TryParse(n,out int have) || have is <0 or >240) continue;
                at=entry.At;
                value=$"{have}/240";
                hint=$"记录于 {ShortTime(at.ToString("s"))}";
            }
            if (Online && energySerial==serial && observedEnergy!="" && observedTime>at)
                return (observedEnergy,$"识别于 {ShortTime(observedTime.ToString("s"))}");
            return (value,hint);
        }
    }
    private string EnergyValue => LastBalance.Value;
    public string EnergyNumber => EnergyValue.Split('/') is [var amount, _] ? amount : "—";
    public string EnergyMax => EnergyValue.Split('/') is [_, var max] ? "/ " + max : "";
    public string EnergyHint => LastBalance.Hint + (HasLedger ? $"\n今日已结算 {BriefBattles} · 领奖消耗 {BriefSpent}" : "");
    public double EnergyPercent => EnergyValue.Split('/') is [var a, var b] && int.TryParse(a, out var n) &&
        int.TryParse(b, out var max) && max > 0 ? Math.Clamp(n * 100.0 / max, 0, 100) : 0;
    public string LastHeading => RecentRun is { } run ? run.Source switch
    {
        "日常清体力" or "行令日常" or "单次挑战" or "免费日常" or "检查日常" or "定时运行" or "定时检查" => "上次 · " + run.Source,
        _ => "上次运行"
    } : "上次运行";
    public string LastDuration => RecentRun is { } run ? "用时 " + run.Duration : "";
    public string LastDate => RecentRun is { } run ? ShortTime(run.Date) : "";
    public string LastSummary => RecentRun is { } run ? run.Steps.Length==0 ? run.RunName : string.Join("、", run.Steps.Select(s => s.Label)) : RecentHint;
    public string LastOutcome => RecentRun?.DisplayOutcome ?? "暂无记录";
    public string LastColor => RecentRun?.Color ?? "#64778D";
    public string OverviewCaption => Busy ? "当前画面" : "当前设备";
    public string OverviewIndicator => Busy ? LiveColor : Indicator;
    public string OverviewDetail => Busy ? ScreenState : DeviceName;
    public string LiveHint => !Online && !Busy && HistorySerial!="" ? "下方显示此实例上次连接的记录" :
        Busy && !string.IsNullOrWhiteSpace(LiveDetail) ? LiveDetail :
        IsPc ? PcDisplay : Online ? DeviceAddress : AutoBoot ? "任务开始时连接所选实例" : "打开设置选择启动平台";
}
