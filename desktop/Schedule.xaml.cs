using System.Windows;
using System.Windows.Controls;

namespace MSA;

public partial class Schedule : UserControl
{
    public Schedule() => InitializeComponent();

    public event Action? BattleRequested;
    private void OpenBattle(object sender, RoutedEventArgs e) => BattleRequested?.Invoke();

    private void FillDailyClick(object sender, RoutedEventArgs e)
    {
        if (DataContext is Workspace vm) vm.FillDailyTimer();
    }

    private void ApplyTimer(object sender, RoutedEventArgs e)
    {
        if (DataContext is Workspace { Idle:true } vm) vm.SaveTimer(DateTime.Now);
    }
}
