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

    private bool copyingRunLog;

    private void UpdateDiagnosticActions()
    {
        if (CopyRunLogButton == null) return;
        bool available = !exportingDiagnostics;
        CopyRunLogButton.IsEnabled = available && !copyingRunLog &&
            RunHistory.SelectedItem is Record { Logs.Length: > 0 };
        ExportDiagnosticsButton.IsEnabled = available;
        SettingsExportDiagnosticsButton.IsEnabled = available;
    }

    private async void CopySelectedLog(object sender, RoutedEventArgs e)
    {
        if (copyingRunLog || exportingDiagnostics) return;
        if (RunHistory.SelectedItem is not Record record)
        {
            UpdateDiagnosticActions();
            return;
        }
        copyingRunLog = true;
        UpdateDiagnosticActions();
        try
        {
            // Sanitize the complete saved run off the dispatcher. Only the
            // clipboard operation itself requires the UI thread.
            var text = await Task.Run(() => DiagnosticBundle.FormatRunLog(record));
            if (closing || !ReferenceEquals(record, RunHistory.SelectedItem)) return;
            Clipboard.SetText(text);
            vm.Log("已复制本次脱敏日志", "ok");
        }
        catch (Exception ex)
        {
            Fail("复制日志未完成：" + DiagnosticPrivacy.Summary(ex.Message, 160));
        }
        finally
        {
            copyingRunLog = false;
            UpdateDiagnosticActions();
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
