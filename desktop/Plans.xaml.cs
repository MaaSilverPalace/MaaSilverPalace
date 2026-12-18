using System.Windows;
using System.Windows.Controls;

namespace MSA;

public partial class Plans : UserControl
{
    public Plans()
    {
        InitializeComponent();
        GrowthPage.ReadRequested += () => ReadGrowthRequested?.Invoke();
        GrowthPage.BudgetRequested += () => ShowTab(false);
    }
    public event Action<string>? Requested;
    public event Action? ReadGrowthRequested;

    public void ShowCharge(bool expandAdvanced = false)
    {
        ChargeTab.IsChecked = true;
        if (expandAdvanced) AdvancedBattle.IsExpanded = true;
    }

    public void ShowCatalog(string sub = "stages")
    {
        CatalogTab.IsChecked = true;
        if (sub == "growth") GrowthSubTab.IsChecked = true;
        else if (sub == "budget") BudgetSubTab.IsChecked = true;
        else StagesSubTab.IsChecked = true;
    }

    public void ResetGrowthFilter() => GrowthPage.ResetFilter();

    private void UseGoal(object sender, RoutedEventArgs e)
    {
        if (DataContext is not Workspace vm || !vm.CanUseGoal) return;
        if (new ActionDialog("材料估算", "替换并启用当前设备的刷本计划？",
            vm.GoalHint + "。\n同名副本保留已记局数、难度和策略。普通本按单倍领奖，周本每局 60 精力。导入后不会立即开打。",
            "导入计划").Ask(this) && vm.ApplyMaterialPlan())
            ShowCharge();
    }

    public void ShowTab(bool schedule)
    {
        if (schedule) TimerTab.IsChecked = true;
        else ShowCatalog("budget");
    }

    private void ActionClick(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: string action }) Requested?.Invoke(action);
    }

    private void ShowChargeClick(object sender, RoutedEventArgs e) => ShowCharge();
    private void ShowStagesClick(object sender, RoutedEventArgs e) => ShowCatalog("stages");

    private void ClearFilter(object sender, RoutedEventArgs e)
    {
        StageFilter.Clear();
        StageFilter.Focus();
    }

    private void AddToBudget(object sender, RoutedEventArgs e)
    {
        if (DataContext is Workspace vm && sender is Button { DataContext: StageInfo stage })
            vm.AddStage(stage);
    }

    private void AddStageToFarm(object sender, RoutedEventArgs e)
    {
        if (DataContext is Workspace vm && sender is Button { DataContext: StageInfo stage })
            vm.AddStageToFarm(stage);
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
