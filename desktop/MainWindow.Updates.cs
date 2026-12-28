using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;
using Microsoft.Win32;
using Path = System.IO.Path;

namespace MSA;

public partial class MainWindow : Window
{
    private async void ToggleUpdateChecks(object sender, RoutedEventArgs e)
    {
        if (!await vm.QueueSettingsWrite()) vm.Log("无法保存自动检查更新设置", "warning");
    }

    private async void CheckUpdates(object sender, RoutedEventArgs e)
    {
        PreferencesScroll.ScrollToTop();
        await vm.Updates.CheckAsync();
    }

    private void ShowUpdates()
    {
        DeviceNav.IsChecked = true;
        AutomationTab.IsChecked = true;
        PreferencesScroll.ScrollToTop();
    }

    private void ShowUpdateNotice(object sender, RoutedEventArgs e) => ShowUpdates();

    private bool updateHandoff;
    private bool closeAfterCancel;
    private bool executingQueue;

    private void RequireIdleForUpdate()
    {
        if (closing || vm.Busy || active != null || executingQueue || exportingDiagnostics || !IsEnabled)
            throw new InvalidOperationException("助手正忙，请在任务结束并关闭其他对话框后重试。");
    }

    private async void ReleaseAction(object sender, RoutedEventArgs e)
    {
        var updates = vm.Updates;
        if (updates.IsInstalling) { updates.CancelInstall(); return; }
        if (!updates.CanInstall) { OpenRelease(sender, e); return; }
        if (closing || updateHandoff) return;
        bool handedOff = await updates.InstallAsync(async (release, progress, cancel) =>
        {
            RequireIdleForUpdate();
            await UpdateInstaller.PrepareAsync(release, progress, cancel, () =>
            {
                // Last check on the dispatcher, after the entire download. Nothing
                // can start between granting the helper permission and closing.
                RequireIdleForUpdate();
                if (!vm.HistoryWrite.IsCompletedSuccessfully || !vm.HistoryWrite.Result || !vm.SaveSettings())
                    throw new IOException("运行记录或设置尚未保存，已暂停安装。");
                updateHandoff = true;
            });
        });
        if (handedOff || closeAfterCancel) Close();
        else updateHandoff = false;
    }

    private void OpenExternalUrl(string? url, string title = "助手更新")
    {
        if (string.IsNullOrWhiteSpace(url)) return;
        try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException)
        { MessageBox.Show(this, "无法打开浏览器，请手动访问\n" + url, title); }
    }

    private void OpenRelease(object sender, RoutedEventArgs e) => OpenExternalUrl(vm.Updates.ReleaseUrl);

    private void OpenPackageUrl(object sender, RoutedEventArgs e) => OpenExternalUrl(vm.Updates.PackageUrl);

    private void ToggleIgnoreRelease(object sender, RoutedEventArgs e) => vm.Updates.ToggleIgnoreCurrent();

    private void CopyHashToClipboard(string? sha, string label)
    {
        if (string.IsNullOrWhiteSpace(sha)) return;
        try
        {
            Clipboard.SetText(sha);
            vm.Updates.SetHelper($"已复制{label} SHA-256：{sha[..12]}…", "ok");
        }
        catch (System.Runtime.InteropServices.ExternalException)
        {
            vm.Updates.SetHelper("剪贴板正被其他程序占用，请稍后重试。", "error");
        }
    }

    private void CopyReleaseSha(object sender, RoutedEventArgs e) =>
        CopyHashToClipboard(vm.Updates.PackageSha256, "官方发布包");

    private void CopyVerifiedSha(object sender, RoutedEventArgs e) =>
        CopyHashToClipboard(vm.Updates.VerifiedSha256, "本地文件");

    private async void VerifyLocalPackage(object sender, RoutedEventArgs e)
    {
        if (!vm.Updates.CanVerify) return;
        var dialog = new OpenFileDialog
        {
            Title = "选择下载的 MaaSilverPalace 更新压缩包",
            Filter = "ZIP 更新压缩包 (*.zip)|*.zip|所有文件 (*.*)|*.*",
            CheckFileExists = true
        };
        if (dialog.ShowDialog(this) == true)
            await vm.Updates.VerifyPackageAsync(dialog.FileName);
    }

    private void OpenUserDataFolder(object sender, RoutedEventArgs e)
    {
        try
        {
            Directory.CreateDirectory(Worker.UserFolder);
            Process.Start(new ProcessStartInfo(Worker.UserFolder) { UseShellExecute = true });
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or Win32Exception or InvalidOperationException)
        {
            MessageBox.Show(this, "无法直接打开数据目录，请手动前往：\n" + Worker.UserFolder, "数据目录");
        }
    }
}
