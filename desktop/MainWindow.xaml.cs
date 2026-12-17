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
    private readonly Workspace vm = new();
    private readonly Worker worker = new();
    private readonly Stopwatch watch = new();
    private readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromMilliseconds(350) };
    private CancellationTokenSource? active;
    private Device? device;
    private bool updatingDevices;
    private string? png;
    private Point? cropStart;
    private int[]? box;
    private string lastError = "";
    private readonly DispatcherTimer liveTimer = new() { Interval = TimeSpan.FromSeconds(1) };
    private CancellationTokenSource? monitor;
    private Task monitorTask = Task.CompletedTask;
    private DateTime? liveSince;
    private string livePrefix = "";
    private bool closing;
    private bool reviewing;
    private readonly TaskCompletionSource firstObservation = new();

    public MainWindow()
    {
        InitializeComponent();
        DataContext = vm;
        Motion.Connect(this);
        WarrantPage.CheckRequested += async () =>
        {
            if (vm.AndroidIdle) await Execute(["enter","warrant"],vm.Options.ChecksOnly(),"检查行令");
        };
        WarrantPage.ClaimRequested += async () =>
        {
            if(vm.AndroidIdle && vm.HasWarrantClaims)
                await Execute(["enter","warrant"],vm.Options,vm.WarrantAction);
        };
        WarrantPage.ConfigureRequested += () => OnOverview("configure", vm.WarrantTask);
        WarrantPage.LocateRequested += LocateMission;
        WarrantPage.ActivityRequested += RunActivity;
        WarrantPage.BudgetRequested += OpenCharge;
        WarrantPage.EstateRequested += () => OnOverview("configure", vm.Tasks.Single(t=>t.Id=="estate"));
        GrowthPage.ReadRequested += ReadGrowth;
        GrowthPage.BudgetRequested += () => OpenPlans(false);
        OverviewPage.Requested += OnOverview;
        PlansPage.Requested += OnPlanAction;
        SetSidebar(vm.SidebarCollapsed);
        timer.Tick += (_, _) =>
        {
            vm.Elapsed = watch.Elapsed.ToString(@"mm\:ss");
            vm.Changed(nameof(Workspace.Elapsed));
        };
        vm.Logs.CollectionChanged += (_, _) => LogScroll.ScrollToBottom();
        liveTimer.Tick += (_, _) => UpdateLiveTime();
        liveTimer.Tick += (_, _) => vm.ExpireActivityPreview();
        liveTimer.Tick += (_, _) => vm.CheckCalendar(DateTime.Now);
        vm.PropertyChanged += (_, change) =>
        {
            if (string.IsNullOrEmpty(change.PropertyName)) vm.UpdateTodayRows();
        };
        liveTimer.Start();
    }

    private async void OnLoaded(object sender, RoutedEventArgs e)
    {
        vm.Log("MSA 已启动，正在检测运行平台");
        await Scan(opening:true);
        if (!closing) liveTimer.Tick += CheckSchedule;
#if DEBUG
        if (Environment.GetCommandLineArgs().Contains("--smoke")) await SmokeTest();
#endif
    }

    private async void OnOverview(string action, TaskRow? task)
    {
        switch (action)
        {
            case "monitor":
                await StopMonitor();
                StartMonitor();
                break;
            case "queue":
                if (active != null) { active.Cancel(); break; }
                if(vm.IsPc) { await OpenPC(); break; }
                HomeNav.IsChecked = true;
                await Execute(vm.SelectedQueue);
                break;
            case "single" when task != null && !vm.Busy:
                HomeNav.IsChecked = true;
                await RunSingle(task);
                break;
            case "check" when !vm.Busy:
                HomeNav.IsChecked = true;
                await Execute(vm.DailyQueue, vm.Options.ChecksOnly(), "检查日常");
                break;
            case "free" when !vm.Busy:
                HomeNav.IsChecked = true;
                await Execute(vm.DailyQueue,vm.Options,"免费日常");
                break;
            case "runDaily" when vm.AndroidIdle:
                if (!vm.CanRunDaily) OnOverview("daily",null);
                else await Execute(vm.DailyBattleQueue,vm.Options,"行令日常",dailyStage:vm.DailyStage);
                break;
            case "report":
                if(OwnedWindows.OfType<TodayReport>().FirstOrDefault() is { } opened)
                {
                    opened.Activate();
                    break;
                }
                vm.CheckCalendar(DateTime.Now);
                if(vm.Idle) vm.RefreshActivities();
                var brief=new TodayReport(vm) {Owner=this};
                brief.NavigateRequested+=target=>
                {
                    OnOverview(target,null);
                    if(target=="resources") vm.ResourcePeriod=vm.BriefPending ? 3 : 1;
                };
                brief.Show();
                break;
            case "last":
                if (vm.HasPending) OnOverview("resources",null);
                else OpenRecords(RunsTab);
                break;
            case "todo":
            case "resources":
            case "coffee":
                WarrantNav.IsChecked = true;
                WarrantPage.ShowFirst(action=="resources" ? action : "todo");
                if (action=="coffee") vm.OpenCoffee();
                if (action=="resources")
                {
                    vm.ClearRunFilter();
                    vm.RefreshActivities();
                    vm.ResourceSource=0;
                    vm.ResourcePeriod=vm.HasPending ? 3 : 0;
                }
                break;
            case "charge": OpenCharge(); break;
            case "daily":
                OnOverview("configure",vm.BattleTask);
                DailyBattleTab.IsChecked=true;
                break;
            case "timer": OpenPlans(true); break;
            case "budget": OpenPlans(false); break;
            case "records": OpenRecords(RunsTab); break;
            case "stages":
                if (vm.CurrentTarget.Length > 0 || vm.HasTarget) GrowthNav.IsChecked = true;
                else DungeonNav.IsChecked = true;
                break;
            case "tasks":
            case "configure":
                HomeNav.IsChecked = true;
                if (task != null) vm.Editing = task;
                if (task==vm.BattleTask) FarmTab.IsChecked=true;
                OptionsTab.IsChecked = true;
                TaskOptionsPanel.ScrollToTop();
                break;
        }
    }

    private void Navigate(object sender, RoutedEventArgs e)
    {
        if (!IsInitialized || sender is not RadioButton nav) return;
        PageTitle.Text = nav.Content.ToString();
        OverviewPage.Visibility = nav == OverviewNav ? Visibility.Visible : Visibility.Collapsed;
        HomePage.Visibility = nav == HomeNav ? Visibility.Visible : Visibility.Collapsed;
        PlansPage.Visibility = nav == PlanNav ? Visibility.Visible : Visibility.Collapsed;
        WarrantPage.Visibility = nav == WarrantNav ? Visibility.Visible : Visibility.Collapsed;
        GrowthPage.Visibility = nav == GrowthNav ? Visibility.Visible : Visibility.Collapsed;
        DungeonPage.Visibility = nav == DungeonNav ? Visibility.Visible : Visibility.Collapsed;
        HistoryPage.Visibility = nav == HistoryNav ? Visibility.Visible : Visibility.Collapsed;
        PreviewPage.Visibility = nav == PreviewNav ? Visibility.Visible : Visibility.Collapsed;
        DevicePage.Visibility = nav == DeviceNav ? Visibility.Visible : Visibility.Collapsed;
        if (nav == HistoryNav) ShowHistory(sender, e);
    }

    private void UpdateLiveTime()
    {
        if (liveSince is not DateTime start) return;
        vm.LiveTime = livePrefix + (DateTime.UtcNow - start).ToString(@"hh\:mm\:ss");
        vm.Changed(nameof(Workspace.LiveTime));
    }

    private void SetLiveText(string label)
    {
        liveSince = null;
        vm.LiveTime = "";
        vm.LiveDetail = "";
        vm.LiveProgress = null;
        vm.LiveColor = "#7E8FA1";
        vm.ScreenState = label;
        vm.Changed();
    }

    private void ReceiveState(JsonElement e)
    {
        string mode = e.Text("mode");
        string state = e.Text("key");
        vm.ScreenState = e.Text("label");
        if (state == "growth") vm.ObserveTarget(vm.ScreenState);
        string progress = e.Text("progress");
        vm.ObserveEnergy(e.Text("amount"));
        vm.LiveDetail = string.Join("   ·   ", new[] { progress, e.Text("amount"), e.Text("speed"), e.Text("hint") }
            .Where(s => !string.IsNullOrWhiteSpace(s)));
        vm.LiveProgress = double.TryParse(progress.TrimEnd('%'), NumberStyles.Float, CultureInfo.InvariantCulture, out var value)
            ? Math.Clamp(value, 0, 100) : null;
        vm.LiveColor = mode switch { "manual" => "#BD7E22", "wait" => "#4976AA", _ => "#21906E" };
        vm.Foreground = state switch
        {
            "away" => "未在前台", "interrupted" => "读取中断", "crash" => "异常退出",
            "exit" => "已退出", "launch" => "正在启动",
            "restarting" or "update_exit" => "更新后重启中", _ => "前台运行"
        };
        vm.Phase = vm.Busy ? e.Text("message") : "设备就绪  ·  " + vm.Foreground;
        livePrefix = mode == "ready" || state == "combat_article" ? "已持续 " : "已等待 ";
        liveSince = DateTime.UtcNow.AddSeconds(-e.GetProperty("seconds").GetInt32());
        UpdateLiveTime();
        vm.Changed();
        firstObservation.TrySetResult();
    }

    private void ReceiveObservation(JsonElement e)
    {
        var state = e.GetProperty("item").Deserialize<Observation>(Workspace.JsonOptions);
        if (state == null) return;
        if (Timeline.IsVisible)
        {
            vm.Observations.Insert(0, state);
            vm.Changed(nameof(Workspace.NothingObserved));
        }
        if (state.Event == "进入" || state.Event == "进度") vm.Log(state.Info, "info");
        else if (state.Event == "结束" && state.Seconds > 0)
            vm.Log($"{state.Label} · 持续 {state.Elapsed} · {state.Reason}");
    }

    private void StartMonitor()
    {
        if (closing || vm.Busy || monitor != null) return;
        if(vm.IsPc) { SetLiveText("PC 国服 · 仅启动器"); return; }
        if (!vm.Monitoring || !vm.Online || vm.GameVersion == "未安装" || device == null)
        {
            SetLiveText(!vm.Monitoring ? "只读监测已关闭" : vm.Online ? "游戏未安装" : "等待设备连接");
            return;
        }
        SetLiveText("正在识别游戏画面…");
        monitor = new CancellationTokenSource();
        monitorTask = MonitorLoop(device.Serial, monitor.Token);
    }
    private async Task MonitorLoop(string serial, CancellationToken ct)
    {
        try
        {
            await worker.Request(new { op = "watch", serial, fastCapture = vm.FastCapture, timing = vm.Timing }, evt =>
            {
                if (ct.IsCancellationRequested) return;
                if (evt.Text("event") == "error") SetLiveText("监测中断，请刷新设备");
                Handle(evt);
            }, ct);
        }
        catch (Exception) when (ct.IsCancellationRequested) { }
        catch (Exception ex) { SetLiveText("监测中断，请刷新设备"); vm.Log(ex.Message, "warning"); }
    }
    private async Task StopMonitor()
    {
        var token = monitor;
        if (token == null) return;
        token.Cancel();
        await monitorTask;
        if (monitor == token) monitor = null;
        token.Dispose();
    }
    private async void MonitorClick(object sender, RoutedEventArgs e)
    {
        vm.Monitoring = MonitorSwitch.IsChecked == true;
        await StopMonitor();
        StartMonitor();
    }
    private void OpenTimeline(object sender, RoutedEventArgs e) => OpenRecords(TimelineTab);
    private void OpenHistory(object sender, RoutedEventArgs e) => OpenRecords(RunsTab);

    private void OpenRecords(RadioButton tab)
    {
        tab.IsChecked = true;
        if (HistoryNav.IsChecked == true) ShowHistory(tab, new RoutedEventArgs());
        else HistoryNav.IsChecked = true;
    }
    private void ShowHistory(object sender, RoutedEventArgs e)
    {
        bool states = TimelineTab.IsChecked == true;
        Timeline.Visibility = states ? Visibility.Visible : Visibility.Collapsed;
        RunHistory.Visibility = states ? Visibility.Collapsed : Visibility.Visible;
        if (states) vm.ReadObservations();
    }
    private void ReloadTimeline(object sender, RoutedEventArgs e) => vm.ReadObservations();

    private async Task<string> Perform(string stage, Func<CancellationToken, Task<string>> work, int limit = 45,
        bool resumeMonitor=true)
    {
        if (active != null) return "busy";
        using var cancel = new CancellationTokenSource();
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(limit));
        using var combined = CancellationTokenSource.CreateLinkedTokenSource(cancel.Token, timeout.Token);
        active = cancel;
        vm.Busy = true;
        vm.Phase = stage;
        lastError = DeviceHint.Text = "";
        CancelButton.Visibility = Visibility.Visible;
        vm.Changed();
        try
        {
            await StopMonitor();
            combined.Token.ThrowIfCancellationRequested();
            var outcome = await work(combined.Token);
            if (outcome == "failed" && lastError.Length == 0) Fail("本次操作未完成，请查看运行日志。");
            return outcome;
        }
        catch (Exception) when (combined.IsCancellationRequested)
        {
            if (timeout.IsCancellationRequested) { Fail("操作超时，已终止执行器。"); return "failed"; }
            vm.Phase = "已停止";
            vm.Log("本次操作已停止", "warning");
            return "stopped";
        }
        catch (Exception ex)
        {
            Fail(ex.Message);
            return "failed";
        }
        finally
        {
            active = null;
            vm.Busy = false;
            CancelButton.Visibility = Visibility.Collapsed;
            vm.Changed();
            if(resumeMonitor) StartMonitor();
        }
    }

    private void Fail(string message)
    {
        lastError = vm.Phase = DeviceHint.Text = message;
        vm.Log(message, "error");
        if (PreviewPage.IsVisible) Scene.Text = message;
    }

    private void Handle(JsonElement e)
    {
        var msg = e.Text("message");
        switch (e.Text("event"))
        {
            case "action":
                var entry=e.GetProperty("item").Deserialize<ActivityEntry>(Workspace.JsonOptions);
                if(entry==null || entry.Serial!=vm.DeviceAddress) throw new InvalidDataException("操作记录与设备不匹配");
                vm.ApplyActivity(entry);
                break;
            case "warrant":
                if (!vm.SetWarrant(e.Deserialize<WarrantSnapshot>(Workspace.JsonOptions)))
                    throw new InvalidDataException("行令记录与设备不匹配或数据不完整");
                ShowWarrantResults();
                vm.Log("行令检查已完成，可在「侦探行令」查看", "ok");
                break;
            case "growth":
                if (vm.SetGrowth(e.Deserialize<GrowthSnapshot>(Workspace.JsonOptions)))
                {
                    GrowthPage.ResetFilter();
                    vm.Log($"已读取{vm.TargetName}的培养清单，共 {vm.Target!.Sources.Length} 个来源", "ok");
                }
                else Fail("培养来源与当前设备不符，请重新读取。");
                break;
            case "state":
                ReceiveState(e);
                break;
            case "observation":
                ReceiveObservation(e);
                break;
            case "error":
                Fail(msg);
                break;
            case "info":
                vm.Android = "Android " + e.Text("android");
                vm.GameVersion = e.Text("version") is { Length: >0 } v ? v : "未安装";
                vm.Resolution = e.Text("size").Replace("x", " × ");
                vm.Foreground = e.GetProperty("foreground").GetBoolean() ? "前台运行" : "未在前台";
                vm.Online = true;
                vm.Changed();
                break;
            case "task":
                var row = vm.AllTasks.Single(t => t.Id == e.Text("task"));
                var state = e.Text("status");
                row.Set(state, msg);
                vm.Changed(nameof(Workspace.RunPreview));
                vm.Changed(nameof(Workspace.WarrantAction));
                var kind = state switch
                {
                    "failed" => "error", "manual" or "available" => "warning", "running" => "info", _ => "ok"
                };
                vm.Log(state == "running" ? msg : $"{row.Label} · {msg}", kind);
                if (state is "failed" or "manual") lastError = msg;
                vm.Phase = msg;
                vm.Changed(nameof(Workspace.Phase));
                break;
            case "frame":
                SetImage(e);
                break;
            case "log":
                if (vm.ReadingGrowth) vm.NoteGrowth(msg);
                vm.Log(msg);
                vm.Phase = msg;
                vm.Changed(nameof(Workspace.Phase));
                break;
        }
    }

    private void ResetDevice()
    {
        vm.DeviceAddress = vm.Android = vm.GameVersion = vm.Resolution = vm.Foreground = "—";
        vm.DeviceName = "未连接设备";
        vm.Online = false;
        foreach (var row in vm.AllTasks) row.Set("");
        device = null;
        ClearImage();
    }

    private async Task<string> ReadDevice(Device chosen, CancellationToken ct)
    {
        ResetDevice();
        device = chosen;
        vm.DeviceName = chosen.Name;
        vm.DeviceAddress = chosen.Serial;
        if (chosen.Serial.StartsWith("127.0.0.1:")) Address.Text = chosen.Serial;
        vm.Changed();
        string outcome = await worker.Request(new { op = "info", serial = chosen.Serial }, Handle, ct);
        if (outcome == "done")
        {
            vm.ShowMission(null);
            ShowWarrantResults();
            vm.Log($"已连接 {chosen.Name} · {vm.Android}", "ok");
            if (vm.GameVersion == "未安装")
            {
                DeviceHint.Text = vm.Phase = "请先在所选设备安装《白银之城》安卓国服";
                vm.Log(vm.Phase, "warning");
            }
            else
            {
                vm.Phase = "设备就绪  ·  " + vm.Foreground;
                vm.Log($"检测到《白银之城》国服 v{vm.GameVersion}", "ok");
                vm.Log("游戏" + vm.Foreground + "，可开始运行");
            }
        }
        return outcome;
    }

    private Task<string> ScanAdb(string address) => Perform("正在检测安卓设备…", async ct =>
    {
        var preferred = address.Length > 0 ? address.Replace("localhost:", "127.0.0.1:") : device?.Serial;
        ResetDevice();
        List<Device> devices = [];
        var result = await worker.Request(new { op = "discover", address }, evt =>
        {
            if (evt.Text("event") == "devices")
                devices.AddRange(evt.GetProperty("items").EnumerateArray().Select(x => new Device(x.Text("serial"), x.Text("name"))));
            else Handle(evt);
        }, ct);
        updatingDevices = true;
        DevicePicker.ItemsSource = devices;
        DevicePicker.SelectedItem = devices.FirstOrDefault(d => d.Serial == preferred) ?? (devices.Count == 1 ? devices[0] : null);
        updatingDevices = false;
        if (result != "done") return result;
        if (DevicePicker.SelectedItem is Device selected) return await ReadDevice(selected, ct);
        vm.Phase = DeviceHint.Text = devices.Count > 0 ? "已发现多个设备，请选择目标设备" : "未发现 ADB 设备，请检查本地调试开关或选择安卓模拟器";
        vm.Log(vm.Phase, "warning");
        if (devices.Count > 1) ShowConnection();
        return "done";
    });

    private async void SelectDevice(object sender, SelectionChangedEventArgs e)
    {
        if (!vm.IsAdb || updatingDevices || vm.Busy || DevicePicker.SelectedItem is not Device selected) return;
        await Perform("正在读取游戏信息…", ct => ReadDevice(selected, ct));
    }

    private void OpenSettings(object sender, RoutedEventArgs e) => ShowConnection();

    private void ShowConnection()
    {
        ConnectionTab.IsChecked = true;
        DeviceNav.IsChecked = true;
    }

    private void ShowLog(object sender, RoutedEventArgs e) => LogTab.IsChecked = true;
    private void FastCaptureEdited(object sender, RoutedEventArgs e) => TimingFeedback.Text = "";

    private void TimingEdited(object sender, SelectionChangedEventArgs e)
    {
        if (TimingFeedback != null) TimingFeedback.Text = "";
    }

    private void ResetTiming(object sender, RoutedEventArgs e)
    {
        vm.ResetDraft();
        TimingFeedback.Text = "已选默认值，保存后生效";
    }

    private async void ApplyTiming(object sender, RoutedEventArgs e)
    {
        bool previousFast = vm.FastCapture;
        int previous = vm.Timing.MonitorSeconds;
        if (!vm.ApplyTiming())
        {
            TimingFeedback.Text = "保存失败，请检查目录权限";
            return;
        }
        TimingFeedback.Text = "设置已保存";
        if ((previous != vm.Timing.MonitorSeconds || previousFast != vm.FastCapture) && monitor != null)
        {
            await StopMonitor();
            StartMonitor();
        }
    }
    private async void Refresh(object sender, RoutedEventArgs e) => await Scan();
    private async void Connect(object sender, RoutedEventArgs e)
    {
        if (string.IsNullOrWhiteSpace(Address.Text)) { DeviceHint.Text = "请输入本机模拟器的 ADB 地址。"; return; }
        await Scan(Address.Text.Trim());
    }

    private void SelectAll(object sender, RoutedEventArgs e)
    {
        bool select = !vm.Tasks.All(t => t.Selected);
        foreach (var t in vm.Tasks) t.Selected = select;
    }

    private async void StartStop(object sender, RoutedEventArgs e)
    {
        if (active != null) { active.Cancel(); return; }
        if(vm.IsPc) { await OpenPC(); return; }
        await Execute(vm.SelectedQueue);
    }

    private void ConfigureTask(object sender, RoutedEventArgs e)
    {
        if (sender is Button { DataContext: TaskRow t })
        {
            vm.Editing = t;
            if (t==vm.BattleTask) FarmTab.IsChecked=true;
            OptionsTab.IsChecked = true;
            TaskOptionsPanel.ScrollToTop();
        }
    }

    private async void RunPractice(object sender, RoutedEventArgs e) => await Execute(["practice"]);
    private async void LocateBattle(object sender,RoutedEventArgs e) => await Execute(["practice"],source:"定位"+vm.NextTier,intent:"locate");
    private async void PreviewRefill(object sender,RoutedEventArgs e) => await Execute(["practice"],source:"补充预览",intent:"refill");

    private async void SingleTask(object sender, RoutedEventArgs e)
    {
        if (sender is Button { DataContext: TaskRow t })
            await RunSingle(t);
    }

    private Task RunSingle(TaskRow task) =>
        Execute(task.Id is "enter" or "practice" ? [task.Id] : ["enter", task.Id]);

    private void OpenBattleSettings(object sender, RoutedEventArgs e) => OpenCharge();
    private void EditWarrant(object sender, RoutedEventArgs e) => OnOverview("configure",vm.WarrantTask);
    private void DailyTimerClick(object sender, RoutedEventArgs e)
    {
        if(!vm.CanRunDaily) return;
        vm.FillDailyTimer();
        OpenPlans(true);
    }
    private async void RunDailyClick(object sender, RoutedEventArgs e)
    {
        if(vm.CanRunDaily)
            await Execute(vm.DailyBattleQueue,vm.Options,"行令日常",dailyStage:vm.DailyStage);
    }

    private async void SingleStageClick(object sender, RoutedEventArgs e)
    {
        if(vm.CanRunStage)
            await Execute(["enter","battle"],vm.Options.ChecksOnly(),"单次挑战",singleStage:vm.DailyStage);
    }
    private void OpenCharge()
    {
        PlanNav.IsChecked=true;
        PlansPage.ShowCharge();
    }

    private void SaveAnimations(object sender, RoutedEventArgs e)
    {
        vm.Animations = AnimationSwitch.IsChecked == true;
        if (!vm.SaveSettings()) vm.Log("无法保存界面动效偏好", "warning");
    }

    private async void ReadGrowth()
    {
        if (!vm.CanReadGrowth || device == null) return;
        vm.ReadingGrowth = true;
        vm.NoteGrowth("正在确认角色与培养清单…");
        var request = new { op = "growth", serial = device.Serial, fastCapture = vm.FastCapture };
        var result = await Perform("正在读取培养目标…", ct => worker.Request(request, Handle, ct), 120);
        vm.ReadingGrowth = false;
        if (result != "done" || lastError.Length > 0)
            vm.NoteGrowth(result == "stopped" ? "已停止，保留上次清单" :
                lastError.Length > 0 ? lastError : "读取未完成，保留上次清单");
        vm.Phase = result == "done" && lastError.Length == 0 ? "培养清单已更新" : vm.GrowthNote;
        vm.Changed();
    }

    private void OpenWarrant(object sender, RoutedEventArgs e) => WarrantNav.IsChecked = true;

    private void ShowWarrantResults()
    {
        var scan = vm.Warrant;
        WarrantPage.ShowFirst(scan?.Items.Any(r => r.IsPending) == true ? "todo" : scan?.Tabs.FirstOrDefault());
    }

    private async void RunActivity(string mode)
    {
        if(!vm.CanReadWarrant || device==null || device.Serial!=vm.DeviceAddress) return;
        var prior=vm.ResourceTab && !vm.ActivityPanel ? vm.PendingEntry : vm.CurrentActivity;
        if (mode switch { "preview"=>!vm.CanPreview, "execute"=>!vm.CanCommit, "check"=>prior?.Pending!=true,
            "archive"=>!vm.ResourceTab || vm.ActivityPanel || !vm.ShowResourceArchive || prior==null, _=>true }) return;
        var task=mode is "check" or "archive" ? prior!.Task : vm.ActivityTask!;
        if(mode=="archive")
        {
            var note=task.Tab=="level" ? "请先打开行录页。仅在等级或经验已变化时归档，后续任务可再次检查新奖励。"
                : "原周期的刷本限制会保留。";
            if(MessageBox.Show(this,$"将 {prior!.At:MM/dd HH:mm} 的「{task.Name}」归档为未核实？\n"+
                "保留原记录，不计入已核实收益，归档后不能再次复核。\n"+note,
                "归档未核实记录", MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No)!=MessageBoxResult.Yes ||
                !vm.CanReadWarrant || device?.Serial!=prior.Serial || vm.PendingEntry!=prior) return;
        }
        object options=vm.CoffeePanel
            ? new { reserve=vm.ActivityReserve, stage=vm.ChosenStage.Id, allowFirst=vm.AllowFirst }
            : vm.GiftPanel ? new { reserve=vm.ActivityReserve, recipient=vm.GiftRecipient }
            : new { reserve=vm.ActivityReserve };
        var request=new
        {
            op="activity", mode, serial=device.Serial, autoLaunch=false, fastCapture=vm.FastCapture, timing=vm.Timing,
            mission=new { tab=task.Tab, name=task.Name, progress=task.Progress },
            token=mode is "execute" or "check" or "archive" ? prior!.Id : "", activityOptions=options
        };
        if(mode=="preview") vm.ShowActivitySettings(true);
        var message=mode switch { "preview"=>"正在读取目标和库存…", "execute"=>"正在执行单次任务…",
            "archive"=>"正在归档未核实记录，不操作游戏…",
            "check" when task.Tab=="battle"=>"正在核对结算和精力，不会重新领奖…", _=>"仅核对库存和纪事…" };
        vm.NoteMission(message);
        var result=await Perform(message, ct=>worker.Request(request,e=>
        {
            Handle(e);
            if(e.Text("event")=="log") vm.NoteMission(e.Text("message"));
        },ct),mode=="execute" ? 420 : 240);
        vm.RefreshActivities();
        if(result!="done")
            vm.NoteMission(result=="stopped" ? "操作已停止，请查看资源记录" :
                lastError.Length>0 ? lastError : "未确认结果，请查看运行日志");
        else if(mode=="archive")
        {
            vm.NoteMission("");
            vm.Phase="已归档，原操作仍未核实";
        }
        else
        {
            var replayNote=task.Tab=="coffee" && mode!="preview" ? vm.LatestCoffeeMessage : null;
            vm.NoteMission(replayNote ?? "");
            vm.Phase=mode=="preview" ? "预览就绪，请核对本次操作" : replayNote ?? (task.Tab is "battle" or "estate" or "refill" or "warrant" or "level" ? "已核对资源记录" : "已核对纪事记录");
        }
    }

    private async void LocateMission(WarrantMission row)
    {
        if (!vm.CanReadWarrant || !row.CanLocate || device == null || !ReferenceEquals(row, vm.FocusedMission)) return;
        var request = new
        {
            op = "locate", serial = device.Serial, autoLaunch = false, fastCapture = vm.FastCapture,
            timing = vm.Timing, mission = new { tab = row.Tab, name = row.Name, progress = row.Progress }
        };
        vm.NoteMission("正在核对任务与进度…");
        var outcome = await Perform("正在定位行令任务…", ct => worker.Request(request, e =>
        {
            Handle(e);
            if (e.Text("event") == "log") vm.NoteMission(e.Text("message"));
        }, ct), 150);
        if (outcome != "done")
            vm.NoteMission(outcome == "stopped" ? "已停止定位" : lastError.Length > 0 ? lastError : "定位未完成，请查看运行日志");
        vm.Phase = vm.MissionNote;
        vm.Changed();
    }

    private void OpenPlans(bool schedule)
    {
        PlanNav.IsChecked = true;
        PlansPage.ShowTab(schedule);
    }

    private void OpenBudget(object sender, RoutedEventArgs e) => OpenPlans(false);

    private void AddToBudget(object sender, RoutedEventArgs e)
    {
        if (sender is Button { DataContext: StageInfo stage }) vm.AddStage(stage);
    }

    private void OnPlanAction(string action)
    {
        if (action == "browse") DungeonNav.IsChecked = true;
        else if (action=="timedBattle" && vm.TimerDaily) OnOverview("daily",null);
        else if (action is "battle" or "timedBattle") { OnOverview("configure", vm.BattleTask); CombatOptionsTab.IsChecked=true; AdvancedBattle.IsExpanded=true; }
        else if (action == "farm") { OnOverview("configure", vm.BattleTask); FarmTab.IsChecked=true; }
        else if (action=="run") OnOverview("single",vm.BattleTask);
        else if (action=="growth") GrowthNav.IsChecked=true;
        else if (action=="charge") OpenCharge();
    }

    private async void CheckSchedule(object? sender, EventArgs e)
    {
        if (closing || reviewing) return;
        var due = vm.TakeDue(DateTime.Now);
        if(due==null) return;
        if(vm.Busy || (device?.Serial!=due.Serial && !vm.BoundPlayer(due.Serial)))
        {
            vm.FinishTimer(due,null,vm.Busy ? "有任务正在运行" : "绑定设备未连接");
            return;
        }
        var before=vm.Records.FirstOrDefault();
        await Execute(due.Tasks, due.RunOptions(vm.Options),
            due.UseClaims || due.Battle != null ? "定时运行" : "定时检查", due.Serial,
            !string.IsNullOrEmpty(due.Instance), scheduledBattle: due.Battle,dailyStage:due.DailyStage);
        var latest=vm.Records.FirstOrDefault();
        vm.FinishTimer(due,ReferenceEquals(before,latest) ? null : latest,vm.Phase);
    }

    private void ClearFilter(object sender, RoutedEventArgs e)
    {
        StageFilter.Clear();
        StageFilter.Focus();
    }

    private async void Replay(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: Record record })
        {
            bool pending = sender is Button { Name: "ResumeRun" };
            if (pending ? !record.CanResume : !record.CanReplay) return;
            HomeNav.IsChecked = true;
            var tasks = record.ReplayTasks(pending);
            if (!vm.MatchesReplayDevice(record,device?.Serial))
            {
                Fail(string.IsNullOrEmpty(record.Instance)
                    ? "这条记录只有 ADB 地址，请先连接原设备再重试。"
                    : "请选回原模拟器实例并确认地址。仅手动启动时需先连接。");
                return;
            }
            await Execute(tasks, record.ReplayOptions(vm.Options), pending ? "重试未完成" : "重试",record.Serial);
        }
    }

    private async Task Execute(string[] tasks, TaskOptions? options = null, string source = "",string? requiredSerial=null,bool preparePlayer=true,string intent="lesson", PracticeSettings? scheduledBattle=null,string? dailyStage=null,string? singleStage=null)
    {
        if (active != null || reviewing || tasks.Length == 0) return;
        var daily = dailyStage!=null;
        var chosenStage=dailyStage ?? singleStage;
        var battle = tasks.Contains("battle") ? scheduledBattle ?? (chosenStage!=null ? vm.DailyBattle : vm.NextBattle) : null;
        if(singleStage!=null && (daily || scheduledBattle!=null || tasks is not ["enter","battle"] ||
                                options==null || !DailyProfile.Compatible(singleStage,battle)))
        {
            Fail("请重新确认单次挑战的目标和消耗上限。");
            return;
        }
        if (daily && (!DailyProfile.Compatible(dailyStage,battle) || !tasks.Contains("warrant") ||
                     options?.WarrantTabs?.Contains("day")!=true))
        {
            Fail("请确认行令日常设置，并勾选当日纪事。本次未执行。");
            return;
        }
        if (vm.IsPc) { ShowConnection(); return; }
        if (chosenStage!=null && scheduledBattle==null)
        {
            // Review before a cold start. Cancel and settings must not start
            // Android or change any of the saved task or timer switches.
            if (!vm.AutoBoot && (!vm.Online || device==null)) { ShowConnection(); return; }
            var expected=vm.AutoBoot ? vm.PlayerChoice!.Key : device!.Serial;
            var review = new DailyReview(vm,options!,battle!,chosenStage,singleStage!=null) { Owner=this };
            bool confirmed;
            reviewing=true;
            try { confirmed=review.ShowDialog()==true; }
            finally { reviewing=false; }
            if (closing || active!=null || vm.IsPc) return;
            if (review.EditRequested) { OnOverview("daily",null); return; }
            if (!confirmed) return;
            if (expected!=(vm.AutoBoot ? vm.PlayerChoice?.Key : device?.Serial))
            {
                Fail("目标设备已变化，请重新确认本次运行。");
                return;
            }
            options=review.Selection;
            HomeNav.IsChecked=true;
        }
        if (preparePlayer && vm.AutoBoot && tasks[0]=="enter" && vm.PlayerChoice is { } target)
        {
            var prepared=await Perform("正在核对模拟器…",ct=>ConnectPlayer(target,ct,true,requiredSerial),
                vm.Startup.Timeout+45,resumeMonitor:false);
            if(prepared!="done" || closing || vm.GameVersion=="未安装")
            {
                StartMonitor();
                if(!closing && vm.GameVersion=="未安装") ShowConnection();
                return;
            }
        }
        if(requiredSerial!=null && device?.Serial!=requiredSerial) { Fail("设备不匹配，已停止。"); return; }
        if (!vm.Online || device == null || vm.GameVersion == "未安装") { ShowConnection(); return; }
        var practice = intent == "lesson" ? vm.Practice with { Mode = "lesson", Rounds = 1 } : vm.Practice;
        string? skipBattle = null;
        string? farmRevision = intent=="locate" ? vm.FarmRevision : null;
        if (battle != null)
        {
            // Resolve the device first. A scheduled run may start with the emulator off.
            vm.RefreshActivities();
            farmRevision=vm.FarmRevision;
            if(chosenStage==null) battle=vm.EffectiveBattle(battle);
            if (battle==null)
            {
                skipBattle=vm.FarmSummary;
                if (scheduledBattle==null && tasks.All(id=>id is "enter" or "battle"))
                {
                    vm.BattleTask.Set("quota",skipBattle);
                    vm.Log("跳过自动战斗 · "+skipBattle);
                    vm.Phase=skipBattle;
                    OnOverview("configure",vm.BattleTask);
                    FarmTab.IsChecked=true;
                    vm.Changed();
                    StartMonitor();
                    return;
                }
            }
            else if(!battle.Valid)
            {
                Fail("请检查自动战斗设置，预留后须够领取一局。");
                StartMonitor();
                return;
            }
        }
        if (battle != null)
        {
            var expected = device.Serial;
            if (chosenStage==null && scheduledBattle == null &&
                (MessageBox.Show(this, vm.ConfirmBattle(battle) +
                    "\n\n开始本次运行吗？", "自动战斗 · "+vm.BattleName,
                    MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes
                 || active != null || device?.Serial != expected || vm.IsPc || closing))
            {
                if (active == null && !closing) StartMonitor();
                return;
            }
            intent = daily ? "daily_single" : singleStage!=null ? "stage_single" :
                "fight_" + battle.Reward + (battle.Refill ? "_refill_once" : "");
            if (chosenStage==null && scheduledBattle==null) vm.UseOneStabilizer=false;
        }
        LogTab.IsChecked = true;
        foreach (var t in vm.AllTasks.Where(t => tasks.Contains(t.Id))) t.Set("");
        vm.BeginRecord();
        vm.Elapsed = "00:00";
        options ??= vm.Options;
        string label = source.Length > 0 ? source : "运行队列";
        vm.CurrentRun = chosenStage!=null ? $"{label} · {chosenStage} · {battle!.TierLabel}" : label;
        vm.Log(label + " · " + string.Join("、", vm.AllTasks.Where(t => tasks.Contains(t.Id)).Select(t => t.Label)));
        if (skipBattle!=null)
        {
            vm.BattleTask.Set("quota",skipBattle);
            vm.Log("跳过自动战斗 · "+skipBattle);
        }
        else if(chosenStage==null && battle!=null && vm.FarmEnabled) vm.Log(vm.FarmMessage);
        if (battle != null) vm.Log(chosenStage!=null ?
            $"{chosenStage} · {battle.TierLabel} · {battle.Strategy} · {(daily ? "按需" : "")}单倍 1 局" : vm.BattleRunSummary(battle));
        watch.Restart();
        timer.Start();
        var serial = device.Serial;
        var request = new
        {
            op = tasks is ["practice"] ? "practice" : "run", serial,
            tasks=skipBattle==null ? tasks : tasks.Where(t=>t!="battle").ToArray(),
            dailyStage, singleStage, farmRevision, farmTargets=chosenStage!=null ? [chosenStage] : battle!=null ? vm.BattleSequence(battle.Rounds) : null,
            allowWeekly=scheduledBattle==null && battle is {WeeklyRounds:>0}, autoLaunch = vm.AutoLaunch,
            restartAfterUpdate = vm.AutoLaunch && vm.RestartAfterUpdate,
            timeout = vm.TimeoutSeconds, timing = vm.Timing, options,
            practice, battle, intent, fastCapture = vm.FastCapture
        };
        var earlierWarrant=vm.Warrant;
        var result = await Perform("正在初始化识别引擎…",
            ct => worker.Request(request, Handle, ct), 7200);
        timer.Stop();
        watch.Stop();
        vm.Elapsed = watch.Elapsed.ToString(@"mm\:ss");
        foreach (var t in vm.AllTasks.Where(t => tasks.Contains(t.Id)))
        {
            if (t.Status == "running") t.Set(result == "stopped" ? "stopped" : "failed", lastError);
            else if (t.Status == "") t.Set("skip");
        }
        var outcome = result switch { "done" => "已完成", "manual" => "需处理", "stopped" => "已停止", _ => "失败" };
        vm.Phase = lastError.Length > 0 ? lastError : "任务" + outcome;
        var available=vm.AllTasks.Where(t=>tasks.Contains(t.Id) && t.Status=="available").Select(t=>t.Label).ToArray();
        if(available.Length>0)
        {
            var note="有奖励尚未领取 · "+string.Join("、",available);
            vm.Log(note,"warning");
            if(result=="done") vm.Phase=note;
        }
        var receipt=daily && !ReferenceEquals(earlierWarrant,vm.Warrant)
            ? DailyReceipt.From(vm.Warrant,serial,vm.BattleTask.Status) : null;
        if(receipt!=null) vm.Log(receipt.Summary,receipt.Claimed==4 ? "ok" : "info");
        vm.Log($"运行结束 · {outcome} · {vm.Elapsed}", result == "done" ? "ok" : "warning");
        vm.CurrentRun = "";
        vm.SaveRecord(outcome, tasks, options, source,receipt);
        vm.Changed();
    }

    private void ViewRunResources(object sender, RoutedEventArgs e)
    {
        if(sender is not Button {DataContext:Record entry} || !entry.HasResources) return;
        if(!vm.FilterRun(entry))
        {
            MessageBox.Show(this,"请先选回这条记录对应的设备。","本次收支",MessageBoxButton.OK,MessageBoxImage.Information);
            return;
        }
        WarrantNav.IsChecked=true;
        WarrantPage.ShowFirst("resources");
        vm.RefreshActivities();
    }

    private void CopyLog(object sender, RoutedEventArgs e)
    {
        try { Clipboard.SetText(string.Join(Environment.NewLine, vm.Logs.Select(x => $"{x.Time}  {x.Text}"))); }
        catch (Exception ex) { Fail(ex.Message); }
    }
    private void ClearLog(object sender, RoutedEventArgs e) => vm.Logs.Clear();

    private void ClearImage()
    {
        png = null;
        box = null;
        cropStart = null;
        PreviewImage.Source = null;
        Marks.Children.Clear();
        ImageHint.Visibility = Visibility.Visible;
        Selection.Visibility = Visibility.Collapsed;
        Scene.Text = "等待画面";
        ImageSize.Text = CropSize.Text = "";
        SaveCropButton.IsEnabled = false;
    }

    private void SetImage(JsonElement e)
    {
        ClearImage();
        png = e.Text("png");
        var frame = new BitmapImage();
        using var stream = new MemoryStream(Convert.FromBase64String(png));
        frame.BeginInit();
        frame.CacheOption = BitmapCacheOption.OnLoad;
        frame.StreamSource = stream;
        frame.EndInit();
        frame.Freeze();
        PreviewImage.Source = frame;
        ImageCanvas.Width = PreviewImage.Width = frame.PixelWidth;
        ImageCanvas.Height = PreviewImage.Height = frame.PixelHeight;
        ImageHint.Visibility = Visibility.Collapsed;
        ImageSize.Text = $"{frame.PixelWidth} × {frame.PixelHeight}";
        foreach (var hit in e.GetProperty("boxes").EnumerateArray())
        {
            var rect = new Rectangle
            {
                Width = hit[2].GetInt32(), Height = hit[3].GetInt32(), Stroke = Brushes.Aquamarine,
                StrokeThickness = Math.Max(2, frame.PixelWidth / 600.0)
            };
            Canvas.SetLeft(rect, hit[0].GetInt32());
            Canvas.SetTop(rect, hit[1].GetInt32());
            Marks.Children.Add(rect);
        }
        var icons = e.GetProperty("icons").GetArrayLength();
        vm.Phase = e.Text("message");
        Scene.Text = $"{vm.Phase}   ·   {Marks.Children.Count} 个识别框" + (icons > 0 ? $"   ·   {icons} 个模板命中" : "");
        vm.Log($"只读识别 · {ImageSize.Text} · {vm.Phase}");
    }

    private async void Capture(object sender, RoutedEventArgs e) => await Grab();
    private async Task Grab()
    {
        if (vm.Busy) return;
        ClearImage();
        if (device == null || !vm.Online) { Fail("未连接模拟器，可导入本地图片。"); return; }
        Scene.Text = "正在截取游戏画面并识别…";
        var serial = device.Serial;
        var status = await Perform(Scene.Text, ct => worker.Request(new { op = "preview", serial }, Handle, ct));
        if (status == "stopped") Scene.Text = "已停止";
    }

    private async void ImportImage(object sender, RoutedEventArgs e)
    {
        var dialog = new OpenFileDialog { Filter = "游戏截图|*.png;*.jpg;*.jpeg;*.bmp" };
        if (dialog.ShowDialog(this) == true) await InspectFile(dialog.FileName);
    }
    private async Task InspectFile(string file)
    {
        ClearImage();
        Scene.Text = "正在识别本地图片…";
        await Perform(Scene.Text, async ct =>
        {
            if (new FileInfo(file).Length > 18 * 1024 * 1024) throw new IOException("图片超过 18 MB，请先缩小截图。");
            var data = Convert.ToBase64String(await File.ReadAllBytesAsync(file, ct));
            return await worker.Request(new { op = "inspect", png = data }, Handle, ct);
        });
        if (png == null) Scene.Text = vm.Phase;
    }

    private void ToggleMarks(object sender, RoutedEventArgs e)
    {
        if (Marks != null) Marks.Visibility = ((CheckBox)sender).IsChecked == true ? Visibility.Visible : Visibility.Collapsed;
    }

    private void StartCrop(object sender, MouseButtonEventArgs e)
    {
        if (vm.Busy || png == null) return;
        cropStart = e.GetPosition(ImageCanvas);
        ImageCanvas.CaptureMouse();
        Selection.Visibility = Visibility.Visible;
        UpdateCrop(cropStart.Value);
    }
    private void MoveCrop(object sender, MouseEventArgs e)
    {
        if (cropStart.HasValue) UpdateCrop(e.GetPosition(ImageCanvas));
    }
    private void EndCrop(object sender, MouseButtonEventArgs e)
    {
        if (!cropStart.HasValue) return;
        UpdateCrop(e.GetPosition(ImageCanvas));
        cropStart = null;
        ImageCanvas.ReleaseMouseCapture();
    }
    private void UpdateCrop(Point p)
    {
        if (cropStart is not Point origin) return;
        var area = Rect.Intersect(new Rect(origin, p), new Rect(0, 0, ImageCanvas.Width, ImageCanvas.Height));
        if (area.IsEmpty) return;
        Canvas.SetLeft(Selection, area.X); Canvas.SetTop(Selection, area.Y);
        Selection.Width = area.Width; Selection.Height = area.Height;
        box = [(int)area.X, (int)area.Y, (int)area.Width, (int)area.Height];
        CropSize.Text = $"{box[2]} × {box[3]}";
        SaveCropButton.IsEnabled = box[2] >= 12 && box[3] >= 12;
    }

    private async void SaveCrop(object sender, RoutedEventArgs e)
    {
        if (box == null || png == null || Role.SelectedItem is not ComboBoxItem role) return;
        var key = (string)role.Tag;
        var replace = File.Exists(Path.Combine(Worker.UserFolder, "templates", key + ".png"));
        var action = replace ? "替换" : "保存";
        if (MessageBox.Show(this, $"将选区{action}为「{role.Content}」？\n后续运行会根据此模板识别并操作。", "确认本机模板",
                MessageBoxButton.OKCancel, MessageBoxImage.Question) != MessageBoxResult.OK) return;
        var outcome = await Perform("正在验证模板…", ct =>
            worker.Request(new { op = "calibrate", key, png, box }, Handle, ct));
        if (outcome == "done") Scene.Text = "模板已保存   ·   " + Scene.Text;
    }

    private void OpenTemplates(object sender, RoutedEventArgs e)
    {
        try
        {
            var folder = Directory.CreateDirectory(Path.Combine(Worker.UserFolder, "templates"));
            Process.Start(new ProcessStartInfo { FileName = folder.FullName, UseShellExecute = true });
        }
        catch (Exception ex) { Fail(ex.Message); }
    }
    private void OnKey(object sender, KeyEventArgs e)
    {
        if (e.Key == Key.Escape && active != null) active.Cancel();
        if (e.Key == Key.K && Keyboard.Modifiers == ModifierKeys.Control)
        {
            OpenFinder(sender, e);
            e.Handled = true;
        }
        else if (Finder.Visibility == Visibility.Visible) FilterKey(e);
    }
    private void OnClosing(object? sender, CancelEventArgs e)
    {
        closing = true;
        monitor?.Cancel();
        active?.Cancel();
        vm.SaveSettings();
        liveTimer.Stop();
    }
    private void TogglePane(object sender, RoutedEventArgs e) => SetSidebar(!vm.SidebarCollapsed);

    private void SetSidebar(bool collapsed)
    {
        vm.SidebarCollapsed = collapsed;
        SearchLabel.Visibility = Brand.Visibility = collapsed ? Visibility.Collapsed : Visibility.Visible;
        SidebarWidth.Width = new GridLength(collapsed ? 56 : 136);
        PaneButton.ToolTip = collapsed ? "展开导航" : "收起导航";
    }

#if DEBUG
    private async Task SmokeTest()
    {
        string temp = Path.Combine(Worker.Root, ".local");
        Directory.CreateDirectory(temp);
        async Task Save(string name, double scale = 1)
        {
            await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.ApplicationIdle);
            Frame.UpdateLayout();
            var bmp = new RenderTargetBitmap((int)Math.Ceiling(Frame.ActualWidth * scale), (int)Math.Ceiling(Frame.ActualHeight * scale),
                96 * scale, 96 * scale, PixelFormats.Pbgra32);
            bmp.Render(Frame);
            var encoder = new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(bmp));
            using var image = File.Create(Path.Combine(temp, name + ".png"));
            encoder.Save(image);
        }
        try
        {
            if (monitor != null) await Task.WhenAny(firstObservation.Task, Task.Delay(12500));
            SetSidebar(false);
            await Save("home");
            await Save("home-150", 1.5);
            TogglePane(PaneButton, new RoutedEventArgs());
            await Save("collapsed");
            TogglePane(PaneButton, new RoutedEventArgs());
            if (monitor != null) await StopMonitor();
            // Local layout fixture for long download details. No task or journal input.
            vm.ScreenState = "资源下载并解压";
            vm.LiveTime = "已等待 00:09:32";
            vm.LiveColor = "#4976AA";
            vm.LiveProgress = 55.64;
            vm.LiveDetail = "55.64%   ·   11.05GB/19.85GB   ·   12.23MB/s";
            vm.Changed();
            vm.Busy = true;
            vm.Tasks[0].Set("running");
            vm.Changed();
            await Save("progress-test");
            vm.Busy = false;
            vm.Tasks[0].Set("");
            vm.Changed();
            DungeonNav.IsChecked = true;
            await Save("dungeons");
            HistoryNav.IsChecked = true;
            await Save("timeline");
            RunsTab.IsChecked = true;
            ShowHistory(RunsTab, new RoutedEventArgs());
            await Save("records");
            DeviceNav.IsChecked = true;
            await Save("settings");
            PreviewNav.IsChecked = true;
            if (File.Exists(Path.Combine(temp, "frame.png"))) await InspectFile(Path.Combine(temp, "frame.png"));
            await Save("debug");
            HomeNav.IsChecked = true;
            Width = MinWidth;
            Height = MinHeight;
            await Task.Delay(150);
            await Save("compact");
            DungeonNav.IsChecked = true;
            await Save("compact-stages");
            if (vm.Categories.Length > 1)
            {
                CategoryTabs.SelectedIndex = 1;
                string? first = vm.Stages.FirstOrDefault()?.Name;
                if (first != null)
                {
                    StageFilter.Text = first;
                    StageFilter.GetBindingExpression(TextBox.TextProperty)?.UpdateSource();
                    await Save("filtered");
                    if (vm.Stages.Count() != 1) throw new InvalidOperationException("副本筛选未生效");
                }
            }
            Console.WriteLine("UI checks completed");
        }
        finally { Close(); }
    }
#endif
}
