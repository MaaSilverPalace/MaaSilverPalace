using System.Windows;
using System.Windows.Controls;

namespace MSA;

public partial class Plans : UserControl
{
    public Plans()
    {
        InitializeComponent();
        GrowthPage.ReadRequested += () => ReadGrowthRequested?.Invoke();
        GrowthPage.BudgetRequested += () => ShowCatalog("budget");
    }
    public event Action<string>? Requested;
    public event Action? ReadGrowthRequested;

    public void ShowCharge(bool expandAdvanced = false)
    {
        ChargeTab.IsChecked = true;
        SingleChallenge.IsExpanded = false;
        if (expandAdvanced)
        {
            AdvancedBattle.IsExpanded = true;
            ChargeScroll.ScrollToBottom();
        }
        else ChargeScroll.ScrollToTop();
    }

    public void ShowSingleStage()
    {
        ShowCharge();
        SingleChallenge.IsExpanded = true;
        Dispatcher.InvokeAsync(() => SingleChallenge.BringIntoView(),
            System.Windows.Threading.DispatcherPriority.Loaded);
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
        if (vm.ApplyMaterialPlan()) ShowCharge();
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
}
