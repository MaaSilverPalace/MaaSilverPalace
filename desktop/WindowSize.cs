using System.Windows;

namespace MSA;

public partial class MainWindow
{
    private const string WindowFile = "window.json";
    private sealed record WindowSize(double Width, double Height, bool Maximized);
    private bool lastMaximized;

    private void RestoreWindowSize()
    {
        try
        {
            var size = LocalStore.Load<WindowSize>(WindowFile);
            if (size is not { Width: > 0, Height: > 0 } ||
                !double.IsFinite(size.Width) || !double.IsFinite(size.Height)) return;

            // Keep WPF units and the existing centered startup position across DPI changes.
            var work = SystemParameters.WorkArea;
            Width = Math.Clamp(size.Width, MinWidth, Math.Max(work.Width, MinWidth));
            Height = Math.Clamp(size.Height, MinHeight, Math.Max(work.Height, MinHeight));
            lastMaximized = size.Maximized;
            if (lastMaximized) WindowState = WindowState.Maximized;
        }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            vm.Log("窗口尺寸记录无法读取，已使用默认大小", "warning");
        }
    }

    private void SaveWindowSize()
    {
        if (!IsLoaded) return;
        var normal = WindowState == WindowState.Normal ? new Size(ActualWidth, ActualHeight) : RestoreBounds.Size;
        if (normal.IsEmpty || normal.Width <= 0 || normal.Height <= 0 ||
            !double.IsFinite(normal.Width) || !double.IsFinite(normal.Height)) return;
        try
        {
            LocalStore.Save(WindowFile, new WindowSize(normal.Width, normal.Height, lastMaximized));
        }
        catch (Exception ex) when (LocalStore.StorageError(ex))
        {
            vm.Log("无法保存窗口尺寸", "warning");
        }
    }
}
