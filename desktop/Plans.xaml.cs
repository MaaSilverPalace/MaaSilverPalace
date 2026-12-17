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
        if(new ActionDialog("材料估算", "替换并启用当前设备的刷本计划？",
            vm.GoalHint+"。\n同名副本保留已记局数、难度和策略。普通本按单倍领奖，周本每局 60 精力。导入后不会立即开打。",
            "导入计划").Ask(this) && vm.ApplyMaterialPlan())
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
            !ActionDialog.Timer(vm).Ask(this))
            return;
        vm.SaveTimer(DateTime.Now);
    }
}
