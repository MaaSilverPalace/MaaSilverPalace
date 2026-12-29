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
    private readonly Workspace vm = new(deferHistory:true);
    private readonly Worker worker = new();
    private readonly Stopwatch watch = new();
    private readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromSeconds(1) };
    private CancellationTokenSource? active;
    private Device? device;
    private bool updatingDevices;
    private string? png;
    private Point? cropStart;
    private int[]? box;
    private string lastError = "";
    private readonly DispatcherTimer liveTimer = new() { Interval = TimeSpan.FromSeconds(1) };
    private DateTime? liveSince;
    private string livePrefix = "";
    private bool closing;
    private bool savedQueuePending;
    private bool exportingDiagnostics;
    private bool logScrollPending;

    public MainWindow()
    {
        InitializeComponent();
        RestoreWindowSize();
        PracticeTools.Expanded += (_, _) => PreferencesScroll.ScrollToEnd();
        PracticeTools.Collapsed += (_, _) => PreferencesScroll.ScrollToTop();
        AutomationTab.Checked += (_, _) => PreferencesScroll.ScrollToTop();
        var args = Environment.GetCommandLineArgs();
        if (args.Contains("--pc") && !args.Contains(DesktopEntry.RunSaved)) vm.UsePcForSession();
        DataContext = vm;
        Motion.Connect(this);
        WarrantPage.ClaimRequested += async () =>
        {
            if(vm.CanClaimWarrant)
                await Execute(["enter","warrant"],vm.AllWarrantRewards,"一键领取行令");
        };
        OverviewPage.Requested += OnOverview;
        PlansPage.Requested += OnPlanAction;
        PlansPage.ReadGrowthRequested += ReadGrowth;
        TimerPage.QueueRequested += () => HomeNav.IsChecked = true;
        SetSidebar(vm.SidebarCollapsed);
        timer.Tick += (_, _) => vm.Elapsed = watch.Elapsed.ToString(@"mm\:ss");
        vm.LiveView.RowAppended += () => FollowLiveLog();
        LiveLog.IsVisibleChanged += (_, _) => FollowLiveLog(force:true);
        liveTimer.Tick += (_, _) => UpdateLiveTime();
        liveTimer.Tick += (_, _) => vm.CheckCalendar(DateTime.Now);
        vm.PropertyChanged += (_, change) =>
        {
            if (string.IsNullOrEmpty(change.PropertyName)) vm.UpdateTodayRows();
        };
        liveTimer.Start();
    }

    private async void OnLoaded(object sender, RoutedEventArgs e)
    {
        Loaded -= OnLoaded;
        savedQueuePending = DesktopEntry.TakeSavedQueue();
        var updated = UpdateInstaller.OnWindowLoaded();
        var checkUpdatesOnStartup = vm.AutoCheckUpdates && !updated;
        vm.Log("MaaSilverPalace 已启动，正在检测运行平台");
        if (vm.IsPc) vm.Log(vm.PcPermission);
        if (savedQueuePending && (updated || !vm.IsPc || !vm.IsAdministrator))
        {
            Environment.ExitCode = 2;
            Fail("命令行未运行队列 · 请核对更新状态、保存的 PC 国服配置和运行权限");
            return;
        }
        // Load the large files alongside discovery. Perform awaits the result
        // before the UI becomes idle or the scheduler can submit a task.
        vm.RequestActivityRefresh(includeHistory:true);
        var scan = await Scan(opening:!updated && !savedQueuePending);
        if (HistoryNav.IsChecked == true && RunHistory.SelectedIndex < 0) SelectRecord(vm.Records.FirstOrDefault());
        if (savedQueuePending)
        {
            // The one-shot session owns neither a timer slot nor an update restart.
            if (closing) return;
            var reason = active != null || executingQueue || DesktopEntry.AnotherInstance() ? "已有助手或任务运行中" :
                updateHandoff || vm.Updates.IsInstalling || !UpdateInstaller.CanStart([]) ? "当前程序正在更新" :
                vm.SavedQueueError(scan, device?.Serial);
            if (reason != null)
            {
                Environment.ExitCode = 2;
                Fail("命令行未运行队列 · " + reason);
                return;
            }
            savedQueuePending = false;
            await RunQueue(DesktopEntry.QueueSource);
            return;
        }
        if (vm.IsPc && vm.PcReady &&
            Environment.GetCommandLineArgs().Contains("--pc-probe") && !closing)
            await ProbePc();
        if (!closing) liveTimer.Tick += CheckSchedule;
#if DEBUG
        if (Environment.GetCommandLineArgs().Contains("--smoke")) { await SmokeTest(); return; }
#endif
        if (closing || Environment.GetCommandLineArgs().Contains("--pc-probe")) return;
        if (checkUpdatesOnStartup && vm.AutoCheckUpdates) await vm.Updates.CheckAsync(automatic: true);
    }


    private async void OnOverview(string action, TaskRow? task)
    {
        switch (action)
        {
            case "queue":
                await RunQueue();
                break;
            case "single" when task != null && !vm.Busy:
                HomeNav.IsChecked = true;
                await RunSingle(task);
                break;
            case "free" when !vm.Busy && vm.DailyQueue.Length>1:
                HomeNav.IsChecked = true;
                await Execute(vm.DailyQueue,vm.Options,"免费日常",closeAfterRun:vm.CloseAfterRun);
                break;
            case "runDaily" when vm.TaskIdle:
                if (!vm.CanRunDaily) OpenCharge();
                else await Execute(vm.DailyBattleQueue, vm.Options, "日常清体力",
                    closeAfterRun:vm.CloseAfterRun);
                break;
            case "report":
                if(OwnedWindows.OfType<TodayReport>().FirstOrDefault() is { } opened)
                {
                    opened.Activate();
                    break;
                }
                vm.CheckCalendar(DateTime.Now);
                if (vm.Idle)
                {
                    if (vm.PendingActivities.IsCompleted) vm.RequestActivityRefresh();
                    await vm.PendingActivities;
                    if (closing || OwnedWindows.OfType<TodayReport>().Any()) break;
                }
                var brief=new TodayReport(vm) {Owner=this};
                brief.NavigateRequested+=target=>OnOverview(target,null);
                brief.Show();
                break;
            case "last": OpenRecords(vm.RecentRun); break;
            case "warrant": OpenTaskSettings(vm.WarrantTask); break;
            case "coffee": CoffeeNav.IsChecked=true; break;
            case "charge": OpenCharge(); break;
            case "singleStage":
                OpenSingleStage();
                break;
            case "timer": OpenTimer(); break;
            case "budget": OpenBudget(); break;
            case "records": OpenRecords(); break;
            case "stages":
                PlanNav.IsChecked = true;
                PlansPage.ShowCatalog(vm.CurrentTarget.Length > 0 || vm.HasTarget ? "growth" : "stages");
                break;
            case "tasks":
                HomeNav.IsChecked = true;
                break;
            case "configure":
                if (task != null) OpenTaskSettings(task);
                break;
        }
    }

    private void Navigate(object sender, RoutedEventArgs e)
    {
        if (!IsInitialized || sender is not RadioButton nav) return;
        PageTitle.Text = nav.Content.ToString();
        OverviewPage.Visibility = nav == OverviewNav ? Visibility.Visible : Visibility.Collapsed;
        HomePage.Visibility = nav == HomeNav ? Visibility.Visible : Visibility.Collapsed;
        CoffeePage.Visibility = nav == CoffeeNav ? Visibility.Visible : Visibility.Collapsed;
        PlansPage.Visibility = nav == PlanNav ? Visibility.Visible : Visibility.Collapsed;
        TimerPage.Visibility = nav == TimerNav ? Visibility.Visible : Visibility.Collapsed;
        HistoryPage.Visibility = nav == HistoryNav ? Visibility.Visible : Visibility.Collapsed;
        PreviewPage.Visibility = nav == PreviewNav ? Visibility.Visible : Visibility.Collapsed;
        DevicePage.Visibility = nav == DeviceNav ? Visibility.Visible : Visibility.Collapsed;
        if (nav == HistoryNav) SelectRecord(vm.Records.FirstOrDefault());
    }

    private void UpdateLiveTime()
    {
        if (liveSince is not DateTime start) return;
        vm.LiveTime = livePrefix + (DateTime.UtcNow - start).ToString(@"hh\:mm\:ss");
    }

    private void SetLiveText(string label)
    {
        liveSince = null;
        vm.LiveTime = "";
        vm.LiveDetail = "";
        vm.LiveProgress = null;
        vm.LiveColor = "#7E8FA1";
        vm.ScreenState = label;
    }

    private void ReceiveState(JsonElement e)
    {
        string mode = e.Text("mode");
        string state = e.Text("key");
        vm.ScreenState = e.Text("label");
        if (state == "growth") vm.ObserveTarget(vm.ScreenState);
        string progress = e.Text("progress");
        string amount = e.Text("amount");
        vm.ObserveEnergy(amount);
        vm.LiveDetail = string.Join("   ·   ", new[] { progress, amount, e.Text("speed"), e.Text("hint") }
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
    }

    private void ReceiveObservation(JsonElement e)
    {
        var item = e.GetProperty("item");
        var state = item.Deserialize<Observation>(Workspace.JsonOptions);
        if (state == null) return;
        // LiveDetail already shows changing percentages, countdowns and screen state.
        if (state.Event is "进入" or "进度")
        {
            var action = state.Event == "进入" ? item.Text("key") switch
            {
                "world_loading" => "开始加载游戏场景",
                "battle_active" => "战斗中 · " + state.Label,
                "home" when vm.EnterTask.Status == "running" => "已到达游戏主界面",
                "battle_finished" or "battle_arrived" or "weekly_arrived" or "battle_success" => state.Label,
                _ when state.Source == "只读监测" => state.Label,
                _ => ""
            } : "";
            vm.Log(state.Info, highlight: action);
        }
        else if (state.Event == "结束" && state.Seconds > 0)
            vm.Log($"{state.Label} · 持续 {state.Elapsed} · {state.Reason}", highlight: "");
    }

    private static ScrollViewer? LogViewer(ItemsControl log) =>
        log.Template?.FindName("LogViewer", log) as ScrollViewer;

    private void FollowLiveLog(bool force = false)
    {
        if (logScrollPending || !LiveLog.IsVisible || vm.Logs.Count == 0) return;
        // Reading earlier lines pauses following until the user scrolls back.
        if (!force && LogViewer(LiveLog) is { } viewer && viewer.ScrollableHeight - viewer.VerticalOffset > 1) return;
        // One pass after layout covers bursts and the paired add/remove at the log limit.
        logScrollPending = true;
        Dispatcher.InvokeAsync(() =>
        {
            logScrollPending = false;
            if (LiveLog.IsVisible) LogViewer(LiveLog)?.ScrollToBottom();
        }, DispatcherPriority.Loaded);
    }

    private void OpenHistory(object sender, RoutedEventArgs e) =>
        OpenRecords(ResultTab.IsChecked == true ? vm.RecentRun : null);

    private void ToggleLogView(object sender, RoutedEventArgs e)
    {
        if (sender == LiveLogMode)
        {
            vm.LiveView.Toggle();
            FollowLiveLog(force:true);
        }
        else
        {
            vm.HistoryView.Toggle();
            LogViewer(HistoryLog)?.ScrollToTop();
        }
    }

    private void OpenRecords(Record? record = null)
    {
        HistoryNav.IsChecked = true;
        SelectRecord(record ?? vm.Records.FirstOrDefault());
    }

    private void SelectRecord(Record? record)
    {
        RunHistory.SelectedItem = record;
        if (record != null) RunHistory.ScrollIntoView(record);
        UpdateDiagnosticActions();
    }

    private void SelectRun(object sender, SelectionChangedEventArgs e)
    {
        vm.HistoryView.Select((RunHistory.SelectedItem as Record)?.Logs ?? []);
        if (HistoryLog != null) LogViewer(HistoryLog)?.ScrollToTop();
        UpdateDiagnosticActions();
    }

    private async Task<string> Perform(string stage, Func<CancellationToken, Task<string>> work, int limit = 45,
        bool foregroundGame = false, Func<string,Task>? onFinished = null)
    {
        if (active != null || updateHandoff) return "busy";
        using var cancel = new CancellationTokenSource();
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(limit));
        using var combined = CancellationTokenSource.CreateLinkedTokenSource(cancel.Token, timeout.Token);
        active = cancel;
        vm.Busy = true;
        vm.Phase = stage;
        SetLiveText(stage);
        lastError = DeviceHint.Text = "";
        CancelButton.Visibility = Visibility.Visible;
        vm.Changed();
        async Task<string> RunWorker()
        {
            try
            {
                combined.Token.ThrowIfCancellationRequested();
                // A verified client can request a one-time minimize if this window blocks its target.
                if (foregroundGame)
                    vm.Log("请保持游戏在前台，按 F10 停止 PC 操作");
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
        }

        try
        {
            var result = await RunWorker();
            // A stop can cut off the final event after a durable ledger write.
            // Start the last read before callbacks so history can save in parallel.
            if (onFinished != null || vm.ActivityChangesPending) vm.RequestActivityRefresh();
            if (onFinished != null) await onFinished(result);
            await vm.PendingActivities;
            return result;
        }
        finally
        {
            active = null;
            vm.Busy = false;
            CancelButton.Visibility = Visibility.Collapsed;
            vm.Changed();
            liveSince = null;
            vm.LiveTime = "";
        }
    }

    private void Fail(string message)
    {
        lastError = vm.Phase = DeviceHint.Text = message;
        vm.Log(message, "error");
        if (PreviewPage.IsVisible) Scene.Text = message;
    }

    private int noticeVersion;

    private void ShowPendingReviews(object sender, RoutedEventArgs e)
    {
        if (!vm.Idle || device==null || !vm.MatchesDevice(device.Serial)) return;
        vm.RefreshActivities();
        var menu=new ContextMenu
        {
            PlacementTarget=ReviewPending, Placement=System.Windows.Controls.Primitives.PlacementMode.Top
        };
        var archiveMenu=new MenuItem { Header="归档为未核实…" };
        foreach (var entry in vm.PendingReviews)
        {
            var label=$"{entry.Label} · {entry.Task.Name} · {entry.At:MM/dd HH:mm}";
            var item=new MenuItem
            {
                Header="核对"+label,
                ToolTip=entry.Message
            };
            item.Click+=async (_,_)=>await ReviewActivity(entry);
            menu.Items.Add(item);
            if(!entry.CanArchiveUnverified) continue;
            var archive=new MenuItem { Header=label, ToolTip="仅用于无法核实的旧记录。归档后不计入收益，无法再次核对。" };
            archive.Click+=async (_,_)=>await ReviewActivity(entry,archive:true);
            archiveMenu.Items.Add(archive);
        }
        if(archiveMenu.HasItems)
        {
            menu.Items.Add(new Separator());
            menu.Items.Add(archiveMenu);
        }
        if (menu.HasItems) menu.IsOpen=true;
        else ShowActivityNotice("记录已更新，请重新查看待核对项。");
    }

    private async Task ReviewActivity(ActivityEntry entry,bool archive=false)
    {
        if(archive)
        {
            var reason=entry.Kind switch
            {
                "level" => "请将行录页置于前台。仅当等级或经验已变化，无法核实原领取结果时才能归档。",
                "warrant" => "这条本期纪事已跨游戏日，无法核实原领取结果。请将游戏置于前台。",
                _ => "领奖扣费未核实。请将游戏置于前台，归档后仍保留原周期限制。"
            };
            if(MessageBox.Show(this,
                $"{entry.Task.Name} · {entry.At:yyyy-MM-dd HH:mm:ss}\n设备 {entry.Serial}\n\n{reason}\n"+
                "归档不会重新领取，原记录不计入收益，也无法再核对。确认归档为未核实？",
                "归档为未核实",MessageBoxButton.YesNo,MessageBoxImage.Warning,MessageBoxResult.No)!=MessageBoxResult.Yes)
                return;
        }
        // Re-read the selected token and verify its device after the dialog.
        if (active!=null || device?.Serial!=entry.Serial || vm.ReviewRequest(entry,archive) is not { } request)
        {
            ShowActivityNotice("设备或记录已变化，请重新选择待核对项。");
            return;
        }
        HomeNav.IsChecked=true;
        LogTab.IsChecked=true;
        vm.Log(archive ? $"申请归档为未核实 · {entry.Task.Name}" : $"核对{entry.Label} · {entry.Task.Name}，不会重复提交消耗");
        await Perform(archive ? "正在核对归档条件…" : "正在核对上次操作…", ct=>worker.Request(request,Handle,ct), 180,
            foregroundGame:vm.IsPc, onFinished:async result=>
            {
                await vm.PendingActivities;
                vm.Phase=vm.ReviewResult(entry,result,lastError,archive);
                vm.Log(vm.Phase, result=="done" && !archive ? "ok" : "warning");
                if(result=="manual") ShowActivityNotice(vm.Phase);
            });
    }

    private async void ShowActivityNotice(string message)
    {
        var version=++noticeVersion;
        ActivityNoticeText.Text=message;
        ActivityNotice.Visibility=Visibility.Visible;
        await Task.Delay(9000);
        if (version==noticeVersion) ActivityNotice.Visibility=Visibility.Collapsed;
    }

    private void Handle(JsonElement e)
    {
        var msg = e.Text("message");
        switch (e.Text("event"))
        {
            case "assistant_occluded":
                if (vm.IsPc && active != null && !active.IsCancellationRequested && IsVisible && !IsActive &&
                    WindowState != WindowState.Minimized)
                {
                    WindowState = WindowState.Minimized;
                    vm.Log("助手挡住了游戏操作区域，已自动最小化。按 F10 可停止。");
                }
                break;
            case "pc_capabilities":
                ReadPcCapabilities(e);
                break;
            case "notice":
                ShowActivityNotice(msg);
                break;
            case "action":
                var entry=e.GetProperty("item").Deserialize<ActivityEntry>(Workspace.JsonOptions);
                if(entry is not { Task:not null, Id.Length:>0, Kind.Length:>0 } || entry.Serial!=vm.DeviceAddress)
                    throw new InvalidDataException("操作记录与设备不匹配");
                vm.ApplyActivity(entry);
                break;
            case "warrant":
                if (!vm.SetWarrant(e.Deserialize<WarrantSnapshot>(Workspace.JsonOptions)))
                    throw new InvalidDataException("行令记录与设备不匹配或数据不完整");
                vm.Log("行令奖励状态已更新", "ok");
                break;
            case "growth":
                if (vm.SetGrowth(e.Deserialize<GrowthSnapshot>(Workspace.JsonOptions)))
                {
                    PlansPage.ResetGrowthFilter();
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
                vm.Android = vm.IsPc ? "Windows" : "Android " + e.Text("android");
                vm.GameVersion = e.Text("version") is { Length: >0 } v ? v : "未安装";
                vm.Resolution = e.Text("size").Replace("x", " × ");
                if(vm.IsPc) vm.PcDisplay=e.Text("mode")+"  ·  "+vm.Resolution;
                vm.Foreground = e.GetProperty("foreground").GetBoolean() ? "前台运行" : "未在前台";
                vm.DeviceConnected();
                vm.Changed();
                break;
            case "task":
                var row = vm.AllTasks.Single(t => t.Id == e.Text("task"));
                row.Set(e.Text("status"), msg);
                var state = row.Status;
                if (row==vm.ExitTask && state=="done")
                {
                    vm.Foreground="游戏已关闭";
                    if (vm.IsPc) vm.PcDisplay="未启动 · 待启动核实";
                }
                vm.Changed(nameof(Workspace.RunPreview));
                vm.Changed(nameof(Workspace.WarrantAction));
                var kind = state switch
                {
                    "failed" => "error", "available" or "skip" or "manual" => "warning", "running" => "info", _ => "ok"
                };
                var prefix = row.Label + " · ";
                vm.Log(state=="running" || msg.StartsWith(prefix, StringComparison.Ordinal) ? msg : prefix + msg, kind);
                if (state is "failed" or "manual") lastError = msg;
                vm.Phase = msg;
                break;
            case "frame":
                SetImage(e);
                break;
            case "schedule":
            case "energy_clock":
                foreach (var line in msg.Split('\n', StringSplitOptions.RemoveEmptyEntries))
                    vm.Log(line);
                break;
            case "log":
                if (vm.ReadingGrowth) vm.NoteGrowth(msg);
                vm.Log(msg);
                vm.Phase = msg;
                break;
        }
    }

    private void ResetDevice()
    {
        vm.DeviceAddress = vm.Android = vm.GameVersion = vm.Resolution = vm.Foreground = "—";
        vm.DeviceName = "未连接设备";
        vm.PcCapability = "等待检查 PC 识别模板";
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
        string outcome = await worker.Request(new { op = "info", serial = chosen.Serial, pc = vm.IsPc }, Handle, ct);
        if (outcome == "done")
        {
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


    private void OnKey(object sender, KeyEventArgs e)
    {
        if (e.Key == Key.Escape && draggedTask!=null)
        {
            CancelTaskDrag();
            e.Handled=true;
            return;
        }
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
        if (vm.Updates.IsInstalling && !updateHandoff)
        {
            // Allow cancellation to release the ZIP and delete the staging
            // directory before the WPF dispatcher shuts down.
            e.Cancel = true;
            closeAfterCancel = true;
            vm.Updates.CancelInstall();
            return;
        }
        closing = true;
        vm.Updates.Cancel();
        try { active?.Cancel(); } catch (ObjectDisposedException) { }
        worker.Shutdown(500);
        vm.HistoryWrite.GetAwaiter().GetResult();
        SaveWindowSize();
        // Do not turn fallback defaults into a saved queue after a rejected launch.
        if (!savedQueuePending) vm.SaveSettings();
        timer.Stop();
        liveTimer.Stop();
    }
    private void TogglePane(object sender, RoutedEventArgs e) => SetSidebar(!vm.SidebarCollapsed);

    private void MinimizeWindow(object sender, RoutedEventArgs e) => WindowState = WindowState.Minimized;
    private void MaximizeWindow(object sender, RoutedEventArgs e) =>
        WindowState = WindowState == WindowState.Maximized ? WindowState.Normal : WindowState.Maximized;
    private void CloseWindow(object sender, RoutedEventArgs e) => Close();
    private void OnStateChanged(object? sender, EventArgs e)
    {
        if (WindowState == WindowState.Minimized) return;
        bool max = WindowState == WindowState.Maximized;
        lastMaximized = max;
        Frame.Margin = max ? new Thickness(7) : new Thickness(0);
        MaximizeButton.Content = max ? "\uE923" : "\uE922";
        MaximizeButton.ToolTip = max ? "向下还原" : "最大化";
    }

    private void SetSidebar(bool collapsed)
    {
        vm.SidebarCollapsed = collapsed;
        SearchLabel.Visibility = BrandText.Visibility = collapsed ? Visibility.Collapsed : Visibility.Visible;
        Brand.Margin = collapsed ? new Thickness(15,0,0,0) : new Thickness(7,0,5,0);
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
            SetSidebar(false);
            await Save("home");
            await Save("home-150", 1.5);
            TogglePane(PaneButton, new RoutedEventArgs());
            await Save("collapsed");
            TogglePane(PaneButton, new RoutedEventArgs());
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
            PlanNav.IsChecked = true;
            await Save("plans");
            HistoryNav.IsChecked = true;
            await Save("records");
            DeviceNav.IsChecked = true;
            await Save("settings");
            vm.ShowDebugTools = true;
            vm.Changed(nameof(Workspace.ShowDebugTools));
            PreviewNav.IsChecked = true;
            if (File.Exists(Path.Combine(temp, "frame.png"))) await InspectFile(Path.Combine(temp, "frame.png"));
            await Save("debug");
            HomeNav.IsChecked = true;
            Width = MinWidth;
            Height = MinHeight;
            await Task.Delay(150);
            await Save("compact");
            PlanNav.IsChecked = true;
            PlansPage.ShowCatalog("stages");
            await Save("compact-stages");
            Console.WriteLine("UI checks completed");
        }
        finally { Close(); }
    }
#endif
}
