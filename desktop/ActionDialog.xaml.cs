using System.Windows;
using System.Windows.Input;

namespace MSA;

public enum DialogTone { Normal, Destructive, Run }

public partial class ActionDialog : Window
{
    public ActionDialog(string context, string heading, string message, string? action = null,
        DialogTone tone = DialogTone.Normal, string? note = null, string? cost = null)
    {
        InitializeComponent();
        Title=context;
        Heading.Text=heading;
        Message.Text=message;
        if(cost!=null)
        {
            Width=552;
            Cost.Visibility=Visibility.Visible;
            Limit.Text=cost;
        }
        else if(message.Contains('\n')) Width=518;
        Details.MaxHeight=Math.Clamp(SystemParameters.WorkArea.Height-250,120,360);
        if(note!=null)
        {
            Note.Text=note;
            Notice.Visibility=Visibility.Visible;
        }
        Accept.Content=action ?? "知道了";
        if(action==null)
        {
            Cancel.Visibility=Visibility.Collapsed;
            Cancel.IsCancel=Cancel.IsDefault=false;
            Accept.IsCancel=Accept.IsDefault=true;
        }
        else if(tone!=DialogTone.Normal)
            Accept.Style=(Style)FindResource(tone==DialogTone.Run ? "GoldAction" : "Destructive");
        FocusManager.SetFocusedElement(this,action==null ? Accept : Cancel);
    }

    public static ActionDialog Battle(Workspace vm, PracticeSettings battle) =>
        new("自动战斗", "开始本次运行？", vm.ConfirmBattle(battle), "开始运行", DialogTone.Run,
            cost:$"最多 {battle.Maximum} 精力");

    public static ActionDialog Timer(Workspace vm)
    {
        var battle=vm.TimerDaily ? vm.DailyBattle : vm.Practice;
        var message=vm.TimerDaily ? vm.DailyTimerConfirmation : battle.Confirmation +
            "\n\n每次触发以本次参数为默认值。顺序、单独设置的难度和策略跟随当前设备的刷本计划。遇到周本时停止，不使用周奖励。";
        return new("定时自动战斗", "保存并启用定时任务？", message, "保存并启用",
            cost:$"每次最多 {battle.Maximum} 精力");
    }

    public bool Ask(DependencyObject source)
    {
        Owner=Window.GetWindow(source);
        return ShowDialog()==true;
    }

    private void AcceptClick(object sender, RoutedEventArgs e) => DialogResult=true;
}
