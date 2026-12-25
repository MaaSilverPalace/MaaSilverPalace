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

    private async Task RunQueue()
    {
        if (active != null) { active.Cancel(); return; }
        if ((vm.IsPc && !vm.PcReady) || (!vm.Online && !vm.CanPrepare)) { ShowConnection(); return; }
        HomeNav.IsChecked = true;
        await Execute(vm.QueueTasks,autoLaunch:vm.AutoLaunch,closeAfterRun:vm.CloseAfterRun);
    }

    private async void StartStop(object sender, RoutedEventArgs e) => await RunQueue();

    private void ConfigureTask(object sender, RoutedEventArgs e)
    {
        if (sender is Button { DataContext: TaskRow task }) OpenTaskSettings(task);
    }

    private void OpenTaskSettings(TaskRow task)
    {
        if (!task.HasSettings) return;
        if (task == vm.EnterTask) { ShowConnection(); return; }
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
        if (active != null || tasks.Length == 0) return;
        CancelTaskDrag();
        var battle = tasks.Contains("battle") ? scheduledBattle ?? (singleStage!=null ? vm.SingleBattle : vm.NextBattle) : null;
        if(singleStage!=null && (scheduledBattle!=null || tasks is not ["enter","battle"] ||
                                options==null || !DailyProfile.Compatible(singleStage,battle)))
        {
            Fail("单次挑战的副本或消耗上限无效。");
            return;
        }
        if (vm.IsPc && !vm.PcReady) { ShowConnection(); return; }
        if (preparePlayer && vm.AutoBoot && tasks[0]=="enter" && vm.PlayerChoice is { } target)
        {
            var prepared=await Perform("正在核对模拟器…",ct=>ConnectPlayer(target,ct,true,requiredSerial),
                vm.Startup.Timeout+45);
            if(prepared!="done" || closing || vm.GameVersion=="未安装")
            {
                if(!closing && vm.GameVersion=="未安装") ShowConnection();
                return;
            }
        }
        if(requiredSerial!=null && device?.Serial!=requiredSerial) { Fail("设备不匹配，已停止。"); return; }
        if (!vm.Online || device == null || vm.GameVersion == "未安装") { ShowConnection(); return; }
        if (!vm.MatchesDevice(device.Serial)) { Fail("所选平台与连接设备不匹配，请重新连接。"); return; }
        if (clearCoffee) { await RunCoffeeClear(); return; }
        var practice = intent == "lesson"
            ? vm.Practice with { Mode = "lesson", Rounds = 1, Refill = false, RefillLimit = 1 }
            : vm.Practice;
        string? skipBattle = null;
        string? farmRevision = intent=="locate" ? vm.FarmRevision : null;
        if (battle != null)
        {
            // Resolve the device first. A scheduled run may start with the emulator off.
            vm.RefreshActivities();
            farmRevision=vm.FarmRevision;
            if(singleStage==null) battle=vm.EffectiveBattle(battle);
            if (battle==null)
            {
                skipBattle=vm.FarmSummary;
                if (scheduledBattle==null && tasks.All(id=>id is "enter" or "battle"))
                {
                    vm.BattleTask.Set("quota",skipBattle);
                    vm.Log("跳过自动战斗 · "+skipBattle);
                    vm.Phase=skipBattle;
                    OpenCharge();
                    vm.Changed();
                    return;
                }
            }
            else if(!battle.Valid)
            {
                Fail("请检查自动战斗设置，预留后须够领取一局。");
                return;
            }
        }
        var allowWeekly=singleStage==null && vm.AllowWeekly && battle is {WeeklyRounds:>0};
        if (battle != null)
        {
            intent = singleStage!=null ? "stage_single" : battle.FightIntent;
        }
        LogTab.IsChecked = true;
        options ??= vm.Options;
        var noWarrant = !options.ClaimWarrant && !options.ClaimLevels;
        var runTasks=tasks.Where(t=>(t!="battle" || skipBattle==null) && (t!="warrant" || !noWarrant)).ToArray();
        if(!options.ClaimWarrant) options=options with {WarrantTabs=[]};
        var steps=closeAfterRun ? [..tasks, "exit"] : tasks;
        var rows=vm.RowsFor(steps);
        var launch=autoLaunch ?? vm.AutoLaunch;
        foreach (var t in rows) t.Set("");
        scheduleSummary = energySummary = "";
        vm.BeginRecord();
        vm.Elapsed = "00:00";
        string label = source.Length > 0 ? source : "运行队列";
        vm.CurrentRun = singleStage!=null ? $"{label} · {singleStage} · {battle!.TierLabel}" : label;
        vm.Log(label + " · " + string.Join("、", rows.Select(t => t.Label)));
        if(noWarrant && tasks.Contains("warrant"))
        {
            vm.WarrantTask.Set("quota","未开启行令领取");
            vm.Log("跳过侦探行令 · 未开启领取");
        }
        if (skipBattle!=null)
        {
            vm.BattleTask.Set("quota",skipBattle);
            vm.Log("跳过自动战斗 · "+skipBattle);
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
            reportSchedule=tasks is not ["practice"] || intent!="lesson",
            activities=vm.OrderedTasks.Where(t=>t.IsActivity && runTasks.Contains(t.Id)).ToDictionary(t=>t.Id,t=>vm.ActivityOptions(t.Id)),
            tasks=runTasks, closeAfterRun=closeAfterRun && runTasks.Length>1,
            singleStage, farmRevision, farmTargets=singleStage!=null ? [singleStage] : battle!=null ? vm.BattleSequence(battle.Rounds) : null,
            allowWeekly, autoLaunch = launch,
            restartAfterUpdate = launch && vm.RestartAfterUpdate,
            timeout = vm.TimeoutSeconds, timing = vm.Timing, options,
            practice, battle, intent, fastCapture = vm.FastCapture
        };
        await Perform("正在初始化识别引擎…",
            ct => worker.Request(request, Handle, ct), 7200, foregroundGame: vm.IsPc, onFinished: result =>
            {
                timer.Stop();
                watch.Stop();
                vm.Elapsed = watch.Elapsed.ToString(@"mm\:ss");
                foreach (var t in rows)
                {
                    if (t.Status == "running") t.Set(result == "stopped" ? "stopped" : "failed", lastError);
                    else if (t.Status == "") t.Set("skip");
                }
                var outcome = RunOutcome(result);
                vm.Phase = lastError.Length > 0 ? lastError : "任务" + outcome;
                var available=rows.Where(t=>t.Status=="available").Select(t=>t.Label).ToArray();
                if(available.Length>0)
                {
                    var note="有奖励尚未领取 · "+string.Join("、",available);
                    vm.Log(note,"warning");
                    if(result=="done") vm.Phase=note;
                }
                vm.CurrentRun = "";
                FinishRecord(result, steps, options, source, runTasks.Contains("battle") && vm.BattleTask.Status!="skip", request.reportSchedule);
            });
    }

    private static string RunOutcome(string result) =>
        result switch { "done" => "已完成", "partial" => "部分完成", "skip" => "已跳过", "stopped" => "已停止", _ => "失败" };

    private void FinishRecord(string result, string[] steps, TaskOptions options, string source,
        bool reportEnergy = false, bool reportSchedule = true)
    {
        var outcome = RunOutcome(result);
        vm.Log($"运行结束 · {outcome} · {vm.Elapsed}", result == "done" ? "ok" : "warning");
        if (reportEnergy)
        {
            if (energySummary.Length == 0) vm.Log("精力 · 本次未能核实回满时间");
            foreach (var line in energySummary.Split('\n', StringSplitOptions.RemoveEmptyEntries))
                vm.Log(line);
        }
        if (reportSchedule)
            vm.Log(scheduleSummary.Length > 0 ? scheduleSummary : "空闲行程 · 本次未能核实回满时间");
        vm.SaveRecord(outcome, steps, options, source);
        if (HistoryNav.IsChecked == true && RunHistory.SelectedIndex <= 1)
            SelectRecord(vm.Records[0]);
        vm.Changed();
    }
}
