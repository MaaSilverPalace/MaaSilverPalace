using System.Windows;
using System.Windows.Controls;

namespace MSA;

public partial class Plans : UserControl
{
    public Plans() => InitializeComponent();
    public event Action<string>? Requested;
    public void ShowCharge() => ChargeTab.IsChecked = true;
    private void UseGoal(object sender,RoutedEventArgs e)
    {
        if(DataContext is not Workspace vm || !vm.CanUseGoal) return;
        if(MessageBox.Show(Window.GetWindow(this), vm.GoalHint+"。\n这会替换并启用当前设备的刷本计划，保留已记局数、难度和策略。普通本按单倍，周本每局 60 精力。不会直接开打。",
            "导入刷本计划",MessageBoxButton.OKCancel,MessageBoxImage.Question,MessageBoxResult.Cancel)==MessageBoxResult.OK && vm.ApplyMaterialPlan())
            ShowCharge();
    }

    public void ShowTab(bool schedule)
    {
        if (schedule) TimerTab.IsChecked = true;
        else BudgetTab.IsChecked = true;
    }

    private void ActionClick(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: string action }) Requested?.Invoke(action);
    }

    private void ChangeGoal(object sender, RoutedEventArgs e)
    {
        if (DataContext is Workspace vm && sender is Button { Tag: string action, DataContext: PlanLine line })
            vm.EditGoal(line.Goal, action);
    }

    private void ApplyTimer(object sender, RoutedEventArgs e)
    {
        if (DataContext is not Workspace vm) return;
        if (vm.TimerEnabled && vm.TimerBattleSelected && (vm.TimerDaily ? vm.DailyBattle : vm.Practice).Valid &&
            MessageBox.Show(Window.GetWindow(this), vm.TimerDaily ?
                vm.DailyTimerConfirmation + "\n\n按以上配置保存并启用定时吗？" :
                vm.Practice.Confirmation +
                "\n\n每次触发以本次参数为默认值。顺序、单独设置的难度和策略跟随当前设备的刷本计划。遇到周本时停止，不使用周奖励。保存并启用吗？",
                "定时自动战斗", MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes)
            return;
        vm.SaveTimer(DateTime.Now);
    }
}
