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
    private readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromSeconds(1) };
    private CancellationTokenSource? active;
    private Device? device;
    private bool updatingDevices;
    private string? png;
    private Point? cropStart;
    private int[]? box;
    private string lastError = "";
    private string scheduleSummary = "";
    private string energySummary = "";
    private readonly DispatcherTimer liveTimer = new() { Interval = TimeSpan.FromSeconds(1) };
    private DateTime? liveSince;
    private string livePrefix = "";
    private bool closing;
    private bool exportingDiagnostics;

    public MainWindow()
    {
        InitializeComponent();
        RestoreWindowSize();
        AdvancedTiming.Expanded += (_, _) => PreferencesScroll.ScrollToEnd();
        AdvancedTiming.Collapsed += (_, _) => PreferencesScroll.ScrollToTop();
        AutomationTab.Checked += (_, _) => PreferencesScroll.ScrollToTop();
        if (Environment.GetCommandLineArgs().Contains("--pc")) vm.UsePcForSession();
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
        vm.Logs.CollectionChanged += (_, _) =>
        {
            if (LogScroll.IsVisible) LogScroll.ScrollToBottom();
        };
        LogScroll.IsVisibleChanged += (_, _) =>
        {
            if (LogScroll.IsVisible) LogScroll.ScrollToBottom();
        };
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
        var checkUpdatesOnStartup = vm.AutoCheckUpdates;
        if (vm.CanElevatePc && !Environment.GetCommandLineArgs().Contains("--pc-restarted"))
        {
            // Loaded can fire inside WindowChrome's initial frame setup. Let it finish
            // before the handoff closes this window and destroys its native handle.
            await Dispatcher.Yield(DispatcherPriority.Loaded);
            if (closing || RequestPcAdmin()) return;
        }
        vm.Log("MaaSilverPalace 已启动，正在检测运行平台");
        if (vm.IsPc) vm.Log(vm.PcPermission);
        await Scan(opening:true);
        if (vm.IsPc && vm.IsAdministrator && vm.PcReady &&
            Environment.GetCommandLineArgs().Contains("--pc-probe") && !closing)
            await ProbePc();
        if (!closing) liveTimer.Tick += CheckSchedule;
#if DEBUG
        if (Environment.GetCommandLineArgs().Contains("--smoke")) { await SmokeTest(); return; }
#endif
        if (closing || Environment.GetCommandLineArgs().Contains("--pc-probe")) return;
        if (checkUpdatesOnStartup && vm.AutoCheckUpdates) await vm.Updates.CheckAsync(automatic: true);
    }

    private void ToggleUpdateChecks(object sender, RoutedEventArgs e)
    {
        if (!vm.SaveSettings()) vm.Log("无法保存自动检查更新设置", "warning");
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
                if(vm.Idle) vm.RefreshActivities();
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
        var state = e.GetProperty("item").Deserialize<Observation>(Workspace.JsonOptions);
        if (state == null) return;
        if (state.Event == "进入" || state.Event == "进度") vm.Log(state.Info, "info");
        else if (state.Event == "结束" && state.Seconds > 0)
            vm.Log($"{state.Label} · 持续 {state.Elapsed} · {state.Reason}");
    }

    private void OpenHistory(object sender, RoutedEventArgs e) =>
        OpenRecords(ResultTab.IsChecked == true ? vm.RecentRun : null);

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
        HistoryScroll?.ScrollToTop();
        UpdateDiagnosticActions();
    }

    private async Task<string> Perform(string stage, Func<CancellationToken, Task<string>> work, int limit = 45,
        bool foregroundGame = false, Action<string>? onFinished = null)
    {
        if (active != null) return "busy";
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
        var previousState = WindowState;
        bool minimize = foregroundGame && IsVisible && previousState != WindowState.Minimized;
        async Task<string> RunWorker()
        {
            try
            {
                combined.Token.ThrowIfCancellationRequested();
                if (minimize)
                {
                    // A foreground game can still be covered by our window.
                    // Keep the worker's per-click occlusion check in effect.
                    WindowState = WindowState.Minimized;
                    vm.Log("已最小化助手，游戏中按 F10 停止 PC 操作");
                }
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
            // Persist the outcome before the UI is idle, including on manual stops.
            onFinished?.Invoke(result);
            return result;
        }
        finally
        {
            // Restoring a minimized WPF window can dispatch another timer tick.
            // Do not advertise an idle worker while that happens.
            if (minimize && !closing && WindowState == WindowState.Minimized)
                WindowState = previousState;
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
            case "pc_capabilities":
                ReadPcCapabilities(e);
                break;
            case "notice":
                ShowActivityNotice(msg);
                break;
            case "action":
                var entry=e.GetProperty("item").Deserialize<ActivityEntry>(Workspace.JsonOptions);
                if(entry==null || entry.Serial!=vm.DeviceAddress) throw new InvalidDataException("操作记录与设备不匹配");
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
                    "failed" => "error", "available" or "skip" => "warning", "running" => "info", _ => "ok"
                };
                var prefix = row.Label + " · ";
                vm.Log(state=="running" || msg.StartsWith(prefix, StringComparison.Ordinal) ? msg : prefix + msg, kind);
                if (state == "failed") lastError = msg;
                vm.Phase = msg;
                break;
            case "frame":
                SetImage(e);
                break;
            case "schedule":
                scheduleSummary = msg;
                break;
            case "energy_clock":
                energySummary = msg;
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

    private void SaveAnimations(object sender, RoutedEventArgs e)
    {
        vm.Animations = AnimationSwitch.IsChecked == true;
        if (!vm.SaveSettings()) vm.Log("无法保存界面动效偏好", "warning");
    }

    private void SaveFastCapture(object sender, RoutedEventArgs e)
    {
        vm.FastCapture = FastCaptureSwitch.IsChecked == true;
        if (!vm.SaveSettings()) vm.Log("无法保存截图加速偏好", "warning");
    }

    private void SaveDebugTools(object sender, RoutedEventArgs e)
    {
        vm.ShowDebugTools = DebugToolsSwitch.IsChecked == true;
        vm.Changed(nameof(Workspace.ShowDebugTools));
        if (!vm.ShowDebugTools && PreviewNav.IsChecked == true) DeviceNav.IsChecked = true;
        if (!vm.SaveSettings()) vm.Log("无法保存调试工具显示偏好", "warning");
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

    private async Task RunCoffeeClear()
    {
        if(device==null || !vm.MatchesDevice(device.Serial)) return;
        var row=vm.Tasks.Single(t=>t.Id=="coffee");
        const string label="通关普通关卡";
        var request=new
        {
            op="activity", mode="run", clearCoffee=true, serial=device.Serial, pc=vm.IsPc, reportSchedule=true,
            autoLaunch=vm.AutoLaunch, fastCapture=vm.FastCapture, timing=vm.Timing, timeout=vm.TimeoutSeconds,
            mission=new { tab="coffee", name="咖啡工坊", progress="" }, activityOptions=new { }
        };
        HomeNav.IsChecked=true;
        LogTab.IsChecked=true;
        scheduleSummary = energySummary = "";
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
                vm.RefreshActivities();
                vm.Phase=lastError.Length>0 ? lastError : label+" · "+RunOutcome(result);
                timer.Stop();
                watch.Stop();
                vm.Elapsed=watch.Elapsed.ToString(@"mm\:ss");
                vm.CurrentRun="";
                row.Set(result,vm.Phase);
                FinishRecord(result, [row.Id], vm.Options.WithoutClaims(), label);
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
        if (closing) return;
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
        if (device == null || !vm.MatchesDevice(device.Serial)) { Fail("未连接所选设备，可导入本地图片。"); return; }
        Scene.Text = "正在截取游戏画面并识别…";
        var serial = device.Serial;
        var status = await Perform(Scene.Text,
            ct => worker.Request(new { op = "preview", serial, pc=vm.IsPc, fastCapture=vm.FastCapture }, Handle, ct),
            foregroundGame: vm.IsPc);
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
            return await worker.Request(new { op = "inspect", pc=vm.IsPc, png = data }, Handle, ct);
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
        var outcome = await Perform("正在验证模板…", ct =>
            worker.Request(new { op = "calibrate", pc=vm.IsPc, key, png, box }, Handle, ct));
        if (outcome == "done") Scene.Text = "模板已保存   ·   " + Scene.Text;
    }

    private void OpenTemplates(object sender, RoutedEventArgs e)
    {
        try
        {
            var folder = Directory.CreateDirectory(vm.TemplateDirectory);
            Process.Start(new ProcessStartInfo { FileName = folder.FullName, UseShellExecute = true });
        }
        catch (Exception ex) { Fail(ex.Message); }
    }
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
        closing = true;
        vm.Updates.Cancel();
        try { active?.Cancel(); } catch (ObjectDisposedException) { }
        worker.Shutdown(500);
        SaveWindowSize();
        vm.SaveSettings();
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
