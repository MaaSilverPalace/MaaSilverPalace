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
    private void TimingEdited(object sender, System.Windows.Data.DataTransferEventArgs e) => UpdateTimingFeedback();

    private void UpdateTimingFeedback(string? message = null)
    {
        bool pending = vm.Draft != vm.Timing;
        SaveTimingButton.IsEnabled = UndoTimingButton.IsEnabled = pending;
        TimingFeedback.Text = message ?? (pending ? "有未保存的修改" : "");
    }

    private void UndoTiming(object sender, RoutedEventArgs e)
    {
        vm.DiscardTiming();
        UpdateTimingFeedback();
    }

    private void ResetTiming(object sender, RoutedEventArgs e)
    {
        vm.ResetDraft();
        UpdateTimingFeedback(vm.Draft != vm.Timing ? "已选默认值，保存后生效" : "已使用默认值");
    }

    private void ApplyTiming(object sender, RoutedEventArgs e)
    {
        if (!vm.ApplyTiming())
        {
            TimingFeedback.Text = "保存失败，请检查目录权限";
            return;
        }
        UpdateTimingFeedback("设置已保存");
    }


    private async void SaveAnimations(object sender, RoutedEventArgs e)
    {
        vm.Animations = AnimationSwitch.IsChecked == true;
        if (!await vm.QueueSettingsWrite()) vm.Log("无法保存界面动效偏好", "warning");
    }

    private async void SaveFastCapture(object sender, RoutedEventArgs e)
    {
        vm.FastCapture = FastCaptureSwitch.IsChecked == true;
        if (!await vm.QueueSettingsWrite()) vm.Log("无法保存截图加速偏好", "warning");
    }

    private async void SaveDebugTools(object sender, RoutedEventArgs e)
    {
        vm.ShowDebugTools = DebugToolsSwitch.IsChecked == true;
        vm.Changed(nameof(Workspace.ShowDebugTools));
        if (!vm.ShowDebugTools && PreviewNav.IsChecked == true) DeviceNav.IsChecked = true;
        if (!await vm.QueueSettingsWrite()) vm.Log("无法保存调试工具显示偏好", "warning");
    }


    private async void ReadGrowth()
    {
        if (!vm.CanReadGrowth || device == null || !vm.MatchesDevice(device.Serial)) return;
        vm.ReadingGrowth = true;
        vm.NoteGrowth("正在确认角色与培养清单…");
        var request = new { op = "growth", serial = device.Serial, pc=vm.IsPc, fastCapture = vm.FastCapture };
        var result = await Perform("正在读取培养目标…", ct => worker.Request(request, Handle, ct), 120,
            foregroundGame: vm.IsPc);
        vm.ReadingGrowth = false;
        if (result != "done" || lastError.Length > 0)
            vm.NoteGrowth(result == "stopped" ? "已停止，保留上次清单" :
                lastError.Length > 0 ? lastError : "读取未完成，保留上次清单");
        vm.Phase = result == "done" && lastError.Length == 0 ? "培养清单已更新" : vm.GrowthNote;
        vm.Changed();
    }


    private async void ClearCoffeeStages(object sender, RoutedEventArgs e)
    {
        if(vm.Idle) await Execute(["enter","coffee"],clearCoffee:true);
    }

    private async Task RunCoffeeClear(bool autoLaunch,bool restartAfterUpdate)
    {
        if(device==null || !vm.MatchesDevice(device.Serial)) return;
        var row=vm.Tasks.Single(t=>t.Id=="coffee");
        const string label="通关普通关卡";
        var request=new
        {
            op="activity", mode="run", clearCoffee=true, serial=device.Serial, pc=vm.IsPc,
            autoLaunch, restartAfterUpdate, fastCapture=vm.FastCapture, timing=vm.Timing, timeout=vm.TimeoutSeconds,
            mission=new { tab="coffee", name="咖啡工坊", progress="" }, activityOptions=new { }
        };
        HomeNav.IsChecked=true;
        LogTab.IsChecked=true;
        vm.BeginRecord();
        vm.CurrentRun=label;
        vm.Log(label);
        row.Set("running",label+"执行中");
        vm.Elapsed="00:00";
        watch.Restart();
        timer.Start();
        await Perform("正在"+label+"…", ct=>worker.Request(request,Handle,ct),3600,
            foregroundGame: vm.IsPc, onFinished: result =>
            {
                var outcome=Record.RunOutcome(result,[row]);
                vm.Phase=lastError.Length==0 ? label+" · "+outcome :
                    result=="manual" ? outcome+" · "+lastError : lastError;
                timer.Stop();
                watch.Stop();
                vm.Elapsed=watch.Elapsed.ToString(@"mm\:ss");
                vm.CurrentRun="";
                if(row.Status=="running" || result!="done") row.Set(result,vm.Phase);
                return FinishRecord(outcome, [row.Id], vm.Options.WithoutClaims(), label);
            });
    }


    private void OpenBudget()
    {
        PlanNav.IsChecked = true;
        PlansPage.ShowCatalog("budget");
    }

    private void OpenTimer() => TimerNav.IsChecked = true;

    private async void OnPlanAction(string action)
    {
        if (action == "browse") { PlanNav.IsChecked = true; PlansPage.ShowCatalog("stages"); }
        else if (action == "timer") OpenTimer();
        else if (action == "runSingleStage" && vm.CanRunStage)
            await Execute(["enter","battle"], vm.Options.WithoutClaims(), "单次挑战", singleStage:vm.DailyStage);
        else if (action == "claims") OpenTaskSettings(vm.WarrantTask);
        else if (action is "battle" or "farm" or "charge") OpenCharge();
        else if (action == "run") OnOverview("single", vm.BattleTask);
        else if (action == "growth") { PlanNav.IsChecked = true; PlansPage.ShowCatalog("growth"); }
        else if (action == "locate") LocateBattle(this, new RoutedEventArgs());
        else if (action == "refill") PreviewRefill(this, new RoutedEventArgs());
    }


    private async void CheckSchedule(object? sender, EventArgs e)
    {
        if (closing || updateHandoff || closeAfterCancel) return;
        var due = vm.TakeDue(DateTime.Now);
        if(due==null) return;
        if(vm.Busy || (device?.Serial!=due.Plan.Serial && !vm.BoundPlayer(due.Plan.Serial)))
        {
            vm.FinishTimer(due,null,vm.Busy ? "有任务正在运行" : "绑定设备未连接");
            return;
        }
        var before=vm.Records.FirstOrDefault();
        await Execute(due.Tasks, due.Options, due.Source, due.Plan.Serial,
            !string.IsNullOrEmpty(due.Plan.Instance), scheduledBattle: due.Battle,
            autoLaunch:due.AutoLaunch, closeAfterRun:due.CloseAfterRun);
        var latest=vm.Records.FirstOrDefault();
        vm.FinishTimer(due,ReferenceEquals(before,latest) ? null : latest,vm.Phase);
    }
}
