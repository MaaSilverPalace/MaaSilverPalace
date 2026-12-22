using System.Windows;
using System.Windows.Controls;

namespace MSA;

public partial class Schedule : UserControl
{
    public Schedule() => InitializeComponent();

    public event Action? QueueRequested;
    private void OpenQueue(object sender, RoutedEventArgs e) => QueueRequested?.Invoke();

    private void ApplyTimer(object sender, RoutedEventArgs e)
    {
        if (DataContext is Workspace { Idle:true } vm) vm.SaveTimer(DateTime.Now);
    }
}
