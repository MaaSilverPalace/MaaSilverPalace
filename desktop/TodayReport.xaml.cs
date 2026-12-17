using System.Windows;
using System.Windows.Input;

namespace MSA;

// Modeless so the main stop button and the current task remain accessible.
public partial class TodayReport : Window
{
    public event Action<string>? NavigateRequested;

    public TodayReport(Workspace vm)
    {
        InitializeComponent();
        DataContext=vm;
    }

    private void Navigate(object sender, RoutedEventArgs e)
    {
        if(sender is not FrameworkElement {Tag:string target}) return;
        Close();
        NavigateRequested?.Invoke(target);
    }

    private void Dismiss(object sender,RoutedEventArgs e) => Close();

    private void ReportKey(object sender, KeyEventArgs e)
    {
        if(e.Key!=Key.Escape) return;
        e.Handled=true;
        Close();
    }
}
