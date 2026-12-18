using System.Windows;
using System.Windows.Controls;

namespace MSA;

public partial class Growth : UserControl
{
    public Growth() => InitializeComponent();
    public event Action? ReadRequested;
    public event Action? BudgetRequested;
    private void Scan(object sender, RoutedEventArgs e) => ReadRequested?.Invoke();
    private void Budget(object sender, RoutedEventArgs e) => BudgetRequested?.Invoke();
    private void Add(object sender, RoutedEventArgs e)
    {
        if (DataContext is Workspace vm && sender is Button { DataContext: MaterialSource row })
            vm.AddMaterial(row);
    }
    private void AddToFarm(object sender, RoutedEventArgs e)
    {
        if (DataContext is Workspace vm && sender is Button { DataContext: MaterialSource row })
            vm.AddMaterialToFarm(row);
    }
    private void Filter(object sender, RoutedEventArgs e)
    {
        if (DataContext is not Workspace vm || sender is not RadioButton { Tag: string tag }) return;
        vm.GrowthFilter = tag;
        SourceList.ScrollToTop();
        if (Motion.Allowed(SourceList)) Motion.Enter(SourceList, 5, 155);
    }
    public void ResetFilter()
    {
        All.IsChecked = true;
        SourceList.ScrollToTop();
    }
}
