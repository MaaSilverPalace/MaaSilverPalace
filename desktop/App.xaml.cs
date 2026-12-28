using System.Windows;
using System.Windows.Input;

namespace MSA;

// The copied updater runs without constructing a WPF window, starting a
// scheduler, discovering devices or opening the user's settings.
internal static class DesktopEntry
{
    [STAThread]
    public static int Main(string[] args)
    {
        if (args is ["--apply-update", ..])
            return UpdateInstaller.ApplyFromHelper(args);
        if (!UpdateInstaller.CanStart(args))
        {
            MessageBox.Show("当前目录正在更新，完成后助手会自动重启。", "助手更新");
            return 1;
        }
        App.Main();
        return 0;
    }
}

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
