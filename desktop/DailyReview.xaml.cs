using System.Windows;

namespace MSA;

// Per-run switches are deliberately detached from the saved task and timer options.
public partial class DailyReview : Window
{
    private readonly TaskOptions original;
    public bool ShowClaims { get; }
    public string Heading => ShowClaims ? "确认本次日常" : "确认单次挑战";
    public string StartCaption => ShowClaims ? "开始日常" : "挑战一局";
    public string RewardNotice => ShowClaims ?
        "仅在「消耗任意精力」未完成时打一局，单倍领奖。战后复查当日纪事，不追加战斗、不补精力、不使用周奖励。" :
        "无论当日纪事是否完成，都将挑战一局并领取单倍奖励，消耗 30 精力。不补精力、不使用周奖励，失败后不重试。";
    public string Target { get; }
    public string Strategy { get; }
    public string Device { get; }
    public string SignCaption { get; }
    public string WarrantCaption { get; }
    public string Scope { get; }
    public bool EditRequested { get; private set; }

    public DailyReview(Workspace workspace, TaskOptions options, PracticeSettings battle, string stage, bool single=false)
    {
        ShowClaims=!single;
        original=single ? options.ChecksOnly() : options;
        Scope=single ? "只运行这个副本。结算计入同名副本进度，不改动计划顺序和定时。" : workspace.DailyConfirmation;
        Target=stage+" · "+battle.TierLabel;
        Strategy=$"{battle.Strategy} · 预留 {battle.Reserve} 精力 · 同名副本沿用计划上限";
        Device=workspace.AutoBoot && workspace.PlayerChoice is {} player ?
            player.Name+" · 实例 "+player.Index : workspace.DeviceName+" · "+workspace.DeviceAddress;
        SignCaption="活动签到 · "+string.Join("、",workspace.Events
            .Where(t=>options.Events.Contains(t.Id)).Select(t=>t.Label));
        WarrantCaption="行令纪事 · "+string.Join("、",workspace.WarrantChoices
            .Where(t=>options.WarrantTabs?.Contains(t.Id)==true).Select(t=>t.Label));
        InitializeComponent();
        if(single) Title="单次挑战 · MSA";
        DataContext=this;
        Mail.IsChecked=original.ClaimMail;
        Estate.IsChecked=original.ClaimEstate;
        Sign.IsChecked=original.ClaimSign;
        Warrant.IsChecked=original.ClaimWarrant;
        Levels.IsChecked=original.ClaimLevels;
    }

    public TaskOptions Selection => !ShowClaims ? original : original with
    {
        ClaimMail=Mail.IsChecked==true, ClaimEstate=Estate.IsChecked==true,
        ClaimSign=Sign.IsChecked==true, ClaimWarrant=Warrant.IsChecked==true,
        ClaimLevels=Levels.IsChecked==true
    };

    private void EditClick(object sender, RoutedEventArgs e)
    {
        EditRequested=true;
        DialogResult=false;
    }

    private void RunClick(object sender, RoutedEventArgs e) => DialogResult=true;
}
