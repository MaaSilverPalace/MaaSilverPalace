using System.Windows;
using System.Windows.Controls;

namespace MSA;

public partial class Warrant : UserControl
{
    public Warrant() => InitializeComponent();
    public event Action? CheckRequested;
    public event Action? ClaimRequested;
    public event Action? ConfigureRequested;
    public event Action? BudgetRequested;
    public event Action? EstateRequested;
    public event Action<WarrantMission>? LocateRequested;
    public event Action<string>? ActivityRequested;
    private void OpenActivity(object sender, RoutedEventArgs e)
    {
        if(DataContext is not Workspace vm || sender is not Button b) return;
        if(b.Tag as string=="coffee") vm.OpenCoffee();
        else vm.ShowActivitySettings(b.Tag as string=="open");
        SettingsScroll.ScrollToTop();
    }
    private void RunActivity(object sender, RoutedEventArgs e)
    {
        if(sender is Button {Tag:string mode}) ActivityRequested?.Invoke(mode);
    }
    private void Budget(object sender, RoutedEventArgs e) => BudgetRequested?.Invoke();
    private void Shortcut(object sender, RoutedEventArgs e)
    {
        if (sender is Button {DataContext:WarrantMission row}) OpenEditor(row);
    }
    public void OpenEditor(WarrantMission row)
    {
        if(DataContext is not Workspace { Idle:true } vm || !row.HasShortcut ||
            !vm.WarrantRows.Any(r=>ReferenceEquals(r,row))) return;
        if (row.Editor=="energy") { BudgetRequested?.Invoke(); return; }
        if (row.Editor=="estate") { EstateRequested?.Invoke(); return; }
        vm.ShowMission(row);
        if (!vm.ShowActivity) return;
        vm.ShowActivitySettings(true);
        SettingsScroll.ScrollToTop();
    }
    private void ShowGuide(object sender, RoutedEventArgs e)
    {
        if (DataContext is Workspace vm && sender is Button { DataContext: WarrantMission row })
        {
            vm.ShowMission(row);
            GuideScroll.ScrollToTop();
        }
    }
    private void Back(object sender, RoutedEventArgs e)
    {
        if (DataContext is Workspace vm) vm.ShowMission(null);
    }
    private void Locate(object sender, RoutedEventArgs e)
    {
        if (DataContext is Workspace { CanReadWarrant: true, FocusedMission: { CanLocate: true } row })
            LocateRequested?.Invoke(row);
    }
    private void Check(object sender, RoutedEventArgs e) => CheckRequested?.Invoke();
    private void Claim(object sender, RoutedEventArgs e)
    {
        if(DataContext is not Workspace { AndroidIdle:true } vm) return;
        if(vm.HasWarrantClaims) ClaimRequested?.Invoke();
        else ConfigureRequested?.Invoke();
    }
    private void Configure(object sender, RoutedEventArgs e) => ConfigureRequested?.Invoke();
    private void ResourceFilterChanged(object sender, SelectionChangedEventArgs e) => ResourceList?.ScrollToTop();
    private void ClearRun(object sender, RoutedEventArgs e)
    {
        if(DataContext is Workspace vm) vm.ClearRunFilter();
        ResourceList.ScrollToTop();
    }
    private void SwitchTab(object sender, RoutedEventArgs e)
    {
        if (DataContext is not Workspace vm || sender is not RadioButton { Tag: string key }) return;
        vm.ChooseWarrantTab(key);
        if(key=="resources")
        {
            vm.RefreshActivities();
            ResourceList.ScrollToTop();
            return;
        }
        MissionList.ScrollToTop();
        if (Motion.Allowed(MissionList)) Motion.Enter(MissionList, 5, 155);
    }
    public void ShowFirst(string? key)
    {
        if (DataContext is Workspace { ReplayMode:true, Busy:false } vm) vm.ShowActivitySettings(false);
        var tab = key switch { "todo" => Todo, "week" => Week, "season" => Season, "resources" => ResourcesTab, _ => Day };
        if(tab.IsChecked==true && DataContext is Workspace current)
            current.ChooseWarrantTab((string)tab.Tag);
        else tab.IsChecked = true;
        if(tab==ResourcesTab) ResourceList.ScrollToTop();
        MissionList.ScrollToTop();
    }
}
