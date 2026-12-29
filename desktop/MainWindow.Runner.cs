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
    private async void Refresh(object sender, RoutedEventArgs e) => await Scan();
    private async void Connect(object sender, RoutedEventArgs e)
    {
        if (string.IsNullOrWhiteSpace(Address.Text)) { DeviceHint.Text = "请输入本机模拟器的 ADB 地址。"; return; }
        await Scan(Address.Text.Trim());
    }

    private void SelectAll(object sender, RoutedEventArgs e)
    {
        vm.ToggleAllTasks();
    }

    private async Task RunQueue(string source = "")
    {
        if (active != null) { active.Cancel(); return; }
        if ((vm.IsPc && !vm.PcReady) || (!vm.Online && !vm.CanPrepare)) { ShowConnection(); return; }
        HomeNav.IsChecked = true;
        await Execute(vm.QueueTasks,source:source,autoLaunch:vm.AutoLaunch,closeAfterRun:vm.CloseAfterRun);
    }

    private async void StartStop(object sender, RoutedEventArgs e) => await RunQueue();

    private void ConfigureTask(object sender, RoutedEventArgs e)
    {
        if (sender is Button { DataContext: TaskRow task }) OpenTaskSettings(task);
    }

    private void OpenTaskSettings(TaskRow task)
    {
        if (!task.HasSettings) return;
        if (task == vm.EnterTask || task == vm.ExitTask)
        {
            ShowConnection();
            if (vm.IsPc)
            {
                var picker=task==vm.ExitTask ? PcExitPicker : PcStartPicker;
                Dispatcher.InvokeAsync(() => { picker.BringIntoView(); picker.Focus(); });
            }
            return;
        }
        if (task == vm.BattleTask) { OpenCharge(); return; }
        HomeNav.IsChecked = true;
        vm.Editing = task;
        OptionsTab.IsChecked = true;
        TaskOptionsPanel.ScrollToTop();
    }

    private async void RunPractice(object sender, RoutedEventArgs e) =>
        await Execute(["practice"], source:vm.IsPc ? "PC 普攻测试" : "安卓普攻测试");
    private async void LocateBattle(object sender,RoutedEventArgs e) => await Execute(["practice"],source:"定位"+vm.NextTier,intent:"locate");
    private async void PreviewRefill(object sender,RoutedEventArgs e) => await Execute(["practice"],source:"补充预览",intent:"refill");

    private async void SingleTask(object sender, RoutedEventArgs e)
    {
        if (sender is Button { DataContext: TaskRow t })
            await RunSingle(t);
    }

    private Task RunSingle(TaskRow task)
    {
        if (task==vm.WarrantTask && vm.CanClaimWarrant)
            return Execute(["enter","warrant"],vm.AllWarrantRewards,"一键领取行令");
        if (!task.Enabled)
        {
            OpenTaskSettings(task);
            return Task.CompletedTask;
        }
        return Execute(task.Id is "enter" or "practice" ? [task.Id] : ["enter", task.Id],
            autoLaunch:task==vm.EnterTask ? true : null);
    }

    private void OpenSingleStage()
    {
        PlanNav.IsChecked=true;
        PlansPage.ShowSingleStage();
    }

    private void OpenCharge()
    {
        PlanNav.IsChecked=true;
        PlansPage.ShowCharge();
    }


    private async Task Execute(string[] tasks, TaskOptions? options = null, string source = "",string? requiredSerial=null,bool preparePlayer=true,string intent="lesson", PracticeSettings? scheduledBattle=null,string? singleStage=null,
        bool? autoLaunch=null,bool closeAfterRun=false,bool clearCoffee=false)
    {
        if (active != null || tasks.Length == 0 || updateHandoff || executingQueue) return;
        executingQueue = true;
        try
        {
            await ExecuteQueue(tasks, options, source, requiredSerial, preparePlayer, intent,
                scheduledBattle, singleStage, autoLaunch, closeAfterRun, clearCoffee);
        }
        finally { executingQueue = false; }
    }

    private async Task ExecuteQueue(string[] tasks, TaskOptions? options, string source, string? requiredSerial,
        bool preparePlayer, string intent, PracticeSettings? scheduledBattle, string? singleStage,
        bool? autoLaunch, bool closeAfterRun, bool clearCoffee)
    {
        CancelTaskDrag();
        tasks=[..tasks];
        var battle = tasks.Contains("battle") ? scheduledBattle ?? (singleStage!=null ? vm.SingleBattle : vm.NextBattle) : null;
        if(singleStage!=null && (scheduledBattle!=null || tasks is not ["enter","battle"] ||
                                options==null || !DailyProfile.Compatible(singleStage,battle,vm.IsPc)))
        {
            Fail("单次挑战的副本或消耗上限无效。");
            return;
        }
        options=(options ?? vm.Options).ForRun();
        var steps=closeAfterRun ? [..tasks, "exit"] : tasks;
        var rows=vm.RowsFor(steps);
        // No game input is authorized by this queue. In particular, avoid
        // booting an emulator or triggering the monthly pass on entry.
        if(options.SkipWarrantOnly(tasks))
        {
            foreach(var row in rows) row.Set("skip");
            vm.WarrantTask.Set("quota","未开启行令领取");
            vm.BeginRecord();
            vm.Elapsed="00:00";
            vm.CurrentRun="";
            vm.Phase="已跳过 · 未开启行令领取";
            vm.Log(vm.Phase,"warning");
            await FinishRecord(Record.RunOutcome("skip",rows),steps,options,source);
            return;
        }
        var binding=vm.CaptureRun(clearCoffee ? [] : tasks,requiredSerial);
        var launch=autoLaunch ?? vm.AutoLaunch;
        var restartAfterUpdate=launch && vm.RestartAfterUpdate;
        if (vm.IsPc && !vm.PcReady) { ShowConnection(); return; }
        if (preparePlayer && vm.AutoBoot && tasks[0]=="enter" && vm.PlayerChoice is { } target)
        {
            var prepared=await Perform("正在核对模拟器…",ct=>ConnectPlayer(target,ct,true,binding),
                vm.Startup.Timeout+45);
            if(prepared!="done" || closing || vm.GameVersion=="未安装")
            {
                if(!closing && vm.GameVersion=="未安装") ShowConnection();
                return;
            }
        }
        if (!vm.Online || device == null || vm.GameVersion == "未安装") { ShowConnection(); return; }
        if (!vm.MatchesDevice(device.Serial)) { Fail("所选平台与连接设备不匹配，请重新连接。"); return; }
        if (vm.CheckRunBinding(binding,device.Serial) is {} mismatch) { Fail(mismatch); return; }
        vm.RefreshActivities();
        if (clearCoffee) { await RunCoffeeClear(launch,restartAfterUpdate); return; }
        var practice = intent == "lesson"
            ? vm.Practice with { Mode = "lesson", Rounds = 1, Refill = false, RefillLimit = 1 }
            : vm.Practice;
        BattleSelection? selection = null;
        string? farmRevision = intent=="locate" ? vm.FarmRevision : null;
        if (battle != null)
        {
            selection=vm.SelectBattle(battle,binding,singleStage!=null);
            battle=selection.Settings;
            if(battle!=null) farmRevision=binding.FarmRevision;
        }
        var allowWeekly=singleStage==null && binding.AllowWeekly && battle is {WeeklyRounds:>0};
        if (battle != null)
        {
            intent = singleStage!=null ? "stage_single" : battle.FightIntent;
        }
        LogTab.IsChecked = true;
        var noWarrant = !options.ClaimWarrant && !options.ClaimLevels;
        var reportSchedule=tasks.Contains(vm.ResourceTask.Id);
        var runTasks=tasks.Where(t=>t!=vm.ResourceTask.Id && (t!="battle" || battle!=null) && (t!="warrant" || !noWarrant)).ToArray();
        var close=closeAfterRun && selection?.BlocksClose!=true && (runTasks.Length>1 || reportSchedule);
        foreach (var t in rows) t.Set("");
        vm.BeginRecord();
        vm.Elapsed = "00:00";
        string label = source.Length > 0 ? source : "运行队列";
        vm.CurrentRun = singleStage!=null && battle!=null ? $"{label} · {singleStage} · {battle.TierLabel}" : label;
        vm.Log(label + " · " + string.Join("、", rows.Select(t => t.Label)));
        if(noWarrant && tasks.Contains("warrant"))
        {
            vm.WarrantTask.Set("quota","未开启行令领取");
            vm.Log("跳过侦探行令 · 未开启领取");
        }
        if (selection is {Settings:null})
        {
            vm.BattleTask.Set(selection.Status,selection.Message);
            vm.Log("跳过自动战斗 · "+selection.Message, selection.BlocksClose ? "warning" : "info");
            if(closeAfterRun && selection.BlocksClose) vm.ExitTask.Set("skip","战斗未执行，保留游戏现场");
            if(!reportSchedule && runTasks is ["enter"])
            {
                foreach(var row in rows.Where(row=>row.Status=="")) row.Set("skip");
                vm.Phase=selection.Message;
                vm.CurrentRun="";
                await FinishRecord(Record.RunOutcome(selection.Status=="failed" ? "failed" : "skip",rows),steps,options,source);
                if(scheduledBattle==null) OpenCharge();
                return;
            }
        }
        else if(singleStage==null && battle!=null && vm.FarmEnabled) vm.Log(vm.FarmMessage(battle));
        if (battle != null) vm.Log(singleStage!=null ?
            $"{singleStage} · {battle.TierLabel} · {battle.Strategy} · 单倍 1 局" : vm.BattleRunSummary(battle));
        watch.Restart();
        timer.Start();
        var serial = device.Serial;
        var request = new
        {
            op = tasks is ["practice"] ? "practice" : "run", serial, pc=vm.IsPc,
            reportSchedule,
            activities=binding.Activities,
            tasks=runTasks, closeAfterRun=close,
            pcDisplay=tasks.Contains("enter") ? vm.PcDisplayRequest(launch,close) : null,
            singleStage, farmRevision, farmTargets=singleStage!=null ? [singleStage] : battle!=null ? vm.BattleSequence(battle.Rounds) : null,
            allowWeekly, autoLaunch = launch,
            restartAfterUpdate,
            timeout = vm.TimeoutSeconds, timing = vm.Timing, options,
            practice, battle, intent, fastCapture = vm.FastCapture
        };
        if (source == DesktopEntry.QueueSource)
            vm.Log($"下发队列 · {string.Join(",", runTasks)} · 资源检查 {reportSchedule} · 关闭游戏 {close}");
        await Perform("正在初始化识别引擎…",
            ct => worker.Request(request, Handle, ct), 7200, foregroundGame: vm.IsPc, onFinished: result =>
            {
                timer.Stop();
                watch.Stop();
                vm.Elapsed = watch.Elapsed.ToString(@"mm\:ss");
                foreach (var t in rows) t.FinishIfPending(result,lastError);
                if(selection!=null) result=selection.Outcome(result);
                var outcome = Record.RunOutcome(result,rows);
                vm.Phase = lastError.Length==0 ? "任务"+outcome :
                    result is "manual" or "partial" ? outcome+" · "+lastError : lastError;
                if(result=="partial" && selection?.BlocksClose==true)
                    vm.Phase="部分完成 · "+selection.Message;
                var available=rows.Where(t=>t.Status=="available").Select(t=>t.Label).ToArray();
                if(available.Length>0)
                {
                    var note="有奖励尚未领取 · "+string.Join("、",available);
                    vm.Log(note,"warning");
                    if(result=="done") vm.Phase=note;
                }
                vm.CurrentRun = "";
                return FinishRecord(outcome, steps, options, source);
            });
    }

    private async Task FinishRecord(string outcome, string[] steps, TaskOptions options, string source)
    {
        vm.Log($"运行结束 · {outcome} · {vm.Elapsed}", outcome=="已完成" ? "ok" : "warning");
        var write = vm.SaveRecordAsync(outcome, steps, options, source);
        if (HistoryNav.IsChecked == true && RunHistory.SelectedIndex <= 1)
            SelectRecord(vm.Records[0]);
        // A local skip never enters Perform, which normally updates the UI.
        if (vm.Idle) vm.Changed();
        if (!await write) vm.Log("本次结果仅保留在内存，无法写入运行记录。", "warning");
    }
}
