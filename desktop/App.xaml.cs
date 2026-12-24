using System.Windows;
using System.Windows.Input;

namespace MSA;

public partial class App : Application
{
    public App()
    {
        DiagnosticLog.Attach(this);
        DiagnosticLog.Write("桌面端已启动");
    }

    protected override void OnExit(ExitEventArgs e)
    {
        DiagnosticLog.FlushPending();
        base.OnExit(e);
    }

    private void DragDialog(object sender, MouseButtonEventArgs e)
    {
        if(e.LeftButton==MouseButtonState.Pressed) Window.GetWindow((DependencyObject)sender)?.DragMove();
    }

    private void DismissDialog(object sender, RoutedEventArgs e) => Window.GetWindow((DependencyObject)sender)?.Close();
}
