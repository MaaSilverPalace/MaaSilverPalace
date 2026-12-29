using System.Diagnostics;
using System.Windows;
using System.Windows.Input;

namespace MSA;

// The copied updater runs without constructing a WPF window, starting a
// scheduler, discovering devices or opening the user's settings.
internal static class DesktopEntry
{
    internal const string RunSaved = "--run-saved-queue";
    internal const string QueueSource = "命令行 · 运行队列";
    private static int pendingQueue;
    internal static bool TakeSavedQueue() => Interlocked.Exchange(ref pendingQueue, 0) != 0;

    internal static bool AnotherInstance()
    {
        foreach (var name in new[] { "MaaSilverPalace", "MaaSilverPalace.Engine" })
        {
            var processes = Process.GetProcessesByName(name);
            try { if (processes.Any(p => p.Id != Environment.ProcessId)) return true; }
            finally { foreach (var p in processes) p.Dispose(); }
        }
        return false;
    }

    internal static string? QueueCommandError(string[] args, bool updating, bool busy) =>
        args is not ([RunSaved] or ["--pc", RunSaved] or [RunSaved, "--pc"]) ? "运行已保存队列的参数无效" :
        updating ? "当前程序正在更新" : busy ? "已有助手或执行器正在运行" : null;

    [STAThread]
    public static int Main(string[] args)
    {
        if (args.Contains(RunSaved))
        {
            if (QueueCommandError(args, !UpdateInstaller.CanStart(args), AnotherInstance()) is { } error)
            {
                DiagnosticLog.Error($"命令行未运行队列 · {error}");
                DiagnosticLog.FlushPending();
                return 2;
            }
            // The manifest requests elevation before Main. Never carry this
            // opt-in through a later update, manual relaunch or window reload.
            pendingQueue = 1;
        }
        else if (args is ["--apply-update", ..])
            return UpdateInstaller.ApplyFromHelper(args);
        else if (!UpdateInstaller.CanStart(args))
        {
            MessageBox.Show("当前目录正在更新，完成后助手会自动重启。", "助手更新");
            return 1;
        }
        App.Main();
        return Environment.ExitCode;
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
