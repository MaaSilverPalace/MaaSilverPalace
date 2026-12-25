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
    private void CopyLog(object sender, RoutedEventArgs e)
    {
        try { Clipboard.SetText(string.Join(Environment.NewLine, vm.Logs.Select(x => $"{x.Time}  {x.Text}"))); }
        catch (Exception ex) { Fail(ex.Message); }
    }

    private void UpdateDiagnosticActions()
    {
        if (CopyRunLogButton == null) return;
        bool available = !exportingDiagnostics;
        CopyRunLogButton.IsEnabled = available &&
            RunHistory.SelectedItem is Record { Logs.Length: > 0 };
        ExportDiagnosticsButton.IsEnabled = available;
        SettingsExportDiagnosticsButton.IsEnabled = available;
    }

    private void CopySelectedLog(object sender, RoutedEventArgs e)
    {
        if (RunHistory.SelectedItem is not Record record)
        {
            UpdateDiagnosticActions();
            return;
        }
        try
        {
            Clipboard.SetText(DiagnosticBundle.FormatRunLog(record));
            vm.Log("已复制本次脱敏日志", "ok");
        }
        catch (Exception ex)
        {
            Fail("复制日志未完成：" + DiagnosticPrivacy.Summary(ex.Message, 160));
        }
    }

    private void OpenFeedback(object sender, RoutedEventArgs e)
    {
        var environment = DiagnosticEnvironment.Capture(vm, lastError);
        OpenExternalUrl(DiagnosticBundle.FeedbackUrl(environment), "问题反馈");
    }

    private async void ExportDiagnostics(object sender, RoutedEventArgs e)
    {
        if (exportingDiagnostics) return;
        var now = DateTimeOffset.Now;
        var dialog = new SaveFileDialog
        {
            Title = "保存脱敏诊断包",
            Filter = "诊断包 (*.zip)|*.zip",
            DefaultExt = ".zip",
            AddExtension = true,
            OverwritePrompt = true,
            FileName = DiagnosticBundle.SuggestedFileName(now)
        };
        if (dialog.ShowDialog(this) != true) return;
        string destination = dialog.FileName;
        exportingDiagnostics = true;
        UpdateDiagnosticActions();
        try
        {
            var environment = DiagnosticEnvironment.Capture(vm, lastError);
            var preferences = DiagnosticPreferences.Capture(vm);
            var records = vm.Records.ToArray();
            var selected = RunHistory.SelectedItem as Record;
            byte[] zip = await Task.Run(() =>
            {
                DiagnosticLog.FlushPending();
                return DiagnosticBundle.Build(Worker.UserFolder, environment, records, preferences, selected, now);
            });
            await Task.Run(() => DiagnosticBundle.SaveAtomically(destination, zip));
            vm.Log($"诊断包已保存 · {zip.Length} 字节 · 未上传", "ok");
            try
            {
                Process.Start(new ProcessStartInfo("explorer.exe", $"/select,\"{destination}\"") { UseShellExecute = true });
            }
            catch (Exception ex) when (ex is Win32Exception or InvalidOperationException)
            {
                vm.Log("诊断包已保存，请在所选目录中查看。", "warning");
            }
        }
        catch (Exception ex)
        {
            DiagnosticLog.Error("导出诊断包失败\n" + ex);
            MessageBox.Show(this,
                "诊断包未导出。请检查目标目录是否可写后重试。\n" + DiagnosticPrivacy.Summary(ex.Message, 200),
                "导出诊断包", MessageBoxButton.OK, MessageBoxImage.Warning);
        }
        finally
        {
            exportingDiagnostics = false;
            UpdateDiagnosticActions();
        }
    }
    private void ClearLog(object sender, RoutedEventArgs e) => vm.Logs.Clear();
}
