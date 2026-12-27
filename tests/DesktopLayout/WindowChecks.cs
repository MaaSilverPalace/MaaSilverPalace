using System.IO;
using System.Reflection;
using System.Windows;
using System.Windows.Threading;
using MSA;

internal static class WindowChecks
{
    // Exercise real WindowChrome / RestoreBounds with no startup scan, worker or live user data.
    public static void Run(App app)
    {
        app.ShutdownMode = ShutdownMode.OnExplicitShutdown;
        var file = Path.Combine(Worker.UserFolder, "window.json");
        var loaded = typeof(MainWindow).GetMethod("OnLoaded", BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.DeclaredOnly)!;
        void Ready() => app.Dispatcher.Invoke(() => { }, DispatcherPriority.ApplicationIdle);
        MainWindow Open()
        {
            var window = new MainWindow { ShowActivated=false, ShowInTaskbar=false, Opacity=0 };
            window.Loaded -= loaded.CreateDelegate<RoutedEventHandler>(window);
            // ShowActivated=false cannot be combined with an initially maximized window.
            var requested=window.WindowState;
            window.WindowState=WindowState.Normal;
            window.Show();
            Ready();
            window.WindowState=requested;
            Ready();
            return window;
        }
        static void Expect(MainWindow window, double width, double height, WindowState state)
        {
            var size = state==WindowState.Normal ? new Size(window.ActualWidth, window.ActualHeight) : window.RestoreBounds.Size;
            if (window.WindowState!=state || Math.Abs(size.Width-width)>1 || Math.Abs(size.Height-height)>1)
                throw new InvalidOperationException($"Expected {width} x {height} {state}, got {size} {window.WindowState}");
        }
        void ExerciseTask(MainWindow window, bool foreground, bool fail = false)
        {
            var initial = window.WindowState;
            WindowState? during = null;
            var vm=(Workspace)window.DataContext;
            string? recorded=null;
            Task OnFinished(string result)
            {
                if(!vm.Busy || window.WindowState!=during || recorded!=null)
                    throw new InvalidOperationException("The task must finish recording while busy without changing the window state.");
                recorded=result;
                return Task.CompletedTask;
            }
            Task<string> Work(CancellationToken cancellation)
            {
                during = window.WindowState;
                if (fail) throw new InvalidOperationException("Simulated task error");
                return Task.FromResult("done");
            }
            var method = typeof(MainWindow).GetMethod("Perform", BindingFlags.Instance | BindingFlags.NonPublic)!;
            var run = (Task<string>)method.Invoke(window,
                ["测试", (Func<CancellationToken,Task<string>>)Work, 10, foreground, (Func<string,Task>)OnFinished])!;
            if (run.GetAwaiter().GetResult() != (fail ? "failed" : "done") ||
                recorded != (fail ? "failed" : "done") || vm.Busy ||
                during != initial || window.WindowState != initial)
                throw new InvalidOperationException("Unexpected window state during a foreground task or after completion.");
            Ready();
        }
        var first = Open();
        first.Width=966;
        first.Height=608;
        Ready();
        first.Close();
        var normal = Open();
        Expect(normal,966,608,WindowState.Normal);
        ExerciseTask(normal, false);
        ExerciseTask(normal, true);
        Expect(normal,966,608,WindowState.Normal);
        normal.WindowState=WindowState.Maximized;
        Ready();
        ExerciseTask(normal, true, fail:true);
        normal.WindowState=WindowState.Minimized;
        Ready();
        ExerciseTask(normal, true);
        normal.Close();
        var maximized = Open();
        Expect(maximized,966,608,WindowState.Maximized);
        maximized.WindowState=WindowState.Normal;
        Ready();
        Expect(maximized,966,608,WindowState.Normal);
        maximized.WindowState=WindowState.Minimized;
        Ready();
        maximized.Close();
        var restored = Open();
        Expect(restored,966,608,WindowState.Normal);
        restored.Close();
        File.WriteAllText(file,"{\"Width\":99999,\"Height\":1}");
        var clamped = Open();
        Expect(clamped,Math.Max(clamped.MinWidth,SystemParameters.WorkArea.Width),clamped.MinHeight,WindowState.Normal);
        clamped.Close();
        File.WriteAllText(file, "{");
        var invalid = Open();
        Expect(invalid,1016,636,WindowState.Normal);
        invalid.Close();
        Console.WriteLine("Window restore, minimize, maximize, work area clamp and damaged file checks passed.");
    }
}
