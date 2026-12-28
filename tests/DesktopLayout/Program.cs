using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using MSA;

// Offline layout regression by default. Startup integration tests require explicit opt-in.
internal static class Program
{
    [STAThread]
    private static void Main()
    {
        string output = Path.GetFullPath(Path.Combine(".local", "layout"));
        Directory.CreateDirectory(output);
        Environment.SetEnvironmentVariable("MSA_DATA", Path.Combine(output, Guid.NewGuid().ToString("N")));
        if (Environment.GetCommandLineArgs().Contains("--update-checks"))
        {
            UpdateDownloadChecks.Run().GetAwaiter().GetResult();
            UpdateFilesChecks.Run();
            Console.WriteLine("Download, installation and rollback checks passed.");
            return;
        }
        if (Environment.GetCommandLineArgs().Contains("--live-release"))
        {
            UpdateChecks.Live().GetAwaiter().GetResult();
            return;
        }
        var app = new App();
        Application.LoadComponent(app, new Uri("/MaaSilverPalace;component/App.xaml", UriKind.Relative));
        if (app.StartupUri != null) throw new InvalidOperationException("Unexpected startup window.");
        if (Environment.GetCommandLineArgs().Contains("--queue-checks"))
        {
            PlanningChecks.CheckOptions(new Workspace());
            PlanningChecks.CheckBinding();
            PlanningChecks.CheckOutcomes();
            Directory.CreateDirectory(Worker.UserFolder);
            File.WriteAllText(Path.Combine(Worker.UserFolder,"actions.jsonl"),"");
            FarmChecks.Run(Worker.UserFolder);
            PlanningChecks.CheckLegacyPreview();
            Console.WriteLine("Queue checks passed.");
            return;
        }
        if (Environment.GetEnvironmentVariable("MSA_WINDOW_TEST")=="1")
        {
            WindowChecks.Run(app);
            return;
        }
        var window = new MainWindow();
        var frame = (Grid)window.Content;
        var vm = (Workspace)window.DataContext;
        var startupTest=Environment.GetEnvironmentVariable("MSA_STARTUP_TEST");
        if(startupTest is "1" or "standby")
        {
            StartupSmoke.Run(app,window,vm,startupTest=="standby");
            return;
        }
        T Named<T>(string name) where T : DependencyObject => (T)window.FindName(name);

        // IsVisible is always false without a presentation source. Check the
        // arranged control and its ancestors up to the detached content root.
        bool OnPage(FrameworkElement control)
        {
            if (control.ActualWidth <= 0 || control.ActualHeight <= 0) return false;
            for (DependencyObject? node = control; node != null; node = VisualTreeHelper.GetParent(node))
            {
                if (node is UIElement { Visibility: not Visibility.Visible }) return false;
                if (node == frame) return true;
            }
            return false;
        }

        void Save(string name, int w = 1000, int h = 597, double scale = 1)
        {
            vm.Changed();
            window.Dispatcher.Invoke(() => { }, DispatcherPriority.ApplicationIdle);
            if (window.IsLoaded || Application.Current.Windows.Count != 1)
                throw new InvalidOperationException("The test must never show a window.");
            frame.Measure(new Size(w, h));
            frame.Arrange(new Rect(0, 0, w, h));
            frame.UpdateLayout();
            var bitmap = new RenderTargetBitmap((int)Math.Ceiling(w * scale), (int)Math.Ceiling(h * scale),
                96 * scale, 96 * scale, PixelFormats.Pbgra32);
            bitmap.Render(frame);
            var encoder = new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(bitmap));
            using var file = File.Create(Path.Combine(output, name + ".png"));
            encoder.Save(file);
        }

        vm.ScreenState = "等待设备连接";
        vm.Phase = "正在检测模拟器";
        Save("offline");
        if(vm.BriefBattles!="—" || vm.BriefSpent!="—" || vm.BriefClaimed!="—")
            throw new InvalidOperationException("Unbound device showed invented balances.");
        Named<RadioButton>("PlanNav").IsChecked = true;
        var offlinePlanner = Named<Plans>("PlansPage");
        offlinePlanner.ShowCharge();
        Save("offline-plan", 874, 523);
        var offlineFarm = (FarmPlanner)offlinePlanner.FindName("FarmEditor");
        if (((Button)offlineFarm.FindName("FarmAdd")) is not { IsEnabled:true } add || !OnPage(add) ||
            !((TextBlock)offlinePlanner.FindName("LocalPlanLabel")).Text.Contains("本地计划") ||
            ((Button)offlinePlanner.FindName("ChooseLegacyPlan")).Visibility!=Visibility.Collapsed ||
            !vm.CanAddStage || vm.FarmSummary.Contains("连接"))
            throw new InvalidOperationException("The local plan still requires a connection.");
        Named<RadioButton>("OverviewNav").IsChecked = true;

        void SaveBrief(Workspace data, string name)
        {
            data.UpdateTodayRows();
            var dialog=new TodayReport(data);
            dialog.Dispatcher.Invoke(() => { }, DispatcherPriority.ApplicationIdle);
            var body=(Grid)dialog.Content;
            body.Measure(new Size(524,700));
            body.Arrange(new Rect(0,0,524,body.DesiredSize.Height));
            body.UpdateLayout();
            if(body.ActualHeight>523 || body.ActualHeight<330)
                throw new InvalidOperationException($"Bad report height {body.ActualHeight}");
            DialogChecks.Save(dialog,output,name);
            string? route=null;
            dialog.NavigateRequested+=target=>route=target;
            ((Button)dialog.FindName("OpenDetails")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            if(route!="records") throw new InvalidOperationException("Brief details went to a different view.");
        }

        vm.DeviceName = "MuMu 安卓设备 1";
        vm.DeviceAddress = "127.0.0.1:16416";
        vm.Online = true;
        vm.Phase = "设备就绪  ·  前台运行";
        vm.ScreenState = "历练 · 重案回顾";
        vm.LiveTime = "已持续 00:02:38";
        vm.LiveDetail = "精力 204/240";
        vm.LiveColor = "#21906E";
        vm.Logs.Add(new("09:20:01", "MaaSilverPalace 已启动，正在检测安卓设备", "#667993"));
        vm.Logs.Add(new("09:20:02", "已连接 MuMu 安卓设备 1 · Android 15", "#228465"));
        vm.Logs.Add(new("09:20:02", "检测到《白银之城》国服 v1.0.0.0", "#228465"));
        vm.Logs.Add(new("09:20:03", "游戏前台运行，可开始运行", "#667993"));
        vm.Logs.Add(new("09:20:05", "历练 · 重案回顾 · 精力 204/240", "#667993"));
        vm.Foreground = "前台运行";
        vm.ObserveEnergy("精力 204/240");
        Save("overview-new");
        Named<RadioButton>("HomeNav").IsChecked = true;
        Save("home");
        if (Environment.GetCommandLineArgs().Contains("--ui-load"))
        {
            UiLoadChecks.Run(window, vm);
            return;
        }
        if(Environment.GetEnvironmentVariable("MSA_UI_PERF")=="1")
        {
            vm.Busy=true;
            vm.Changed();
            var receive=typeof(MainWindow).GetMethod("ReceiveState",System.Reflection.BindingFlags.Instance |
                System.Reflection.BindingFlags.NonPublic)!.CreateDelegate<Action<JsonElement>>(window);
            var frames=Enumerable.Range(0,100).Select(i => JsonSerializer.SerializeToElement(new {
                mode="ready", key="battle", label="历练 · 重案回顾", amount="精力 204/240",
                progress=$"{i}%", hint="", speed="", seconds=i })).ToArray();
            receive(frames[0]);
            frame.UpdateLayout();
            int fullRefreshes=0;
            vm.PropertyChanged+=(_,e)=>{ if(string.IsNullOrEmpty(e.PropertyName)) fullRefreshes++; };
            var allocated=GC.GetAllocatedBytesForCurrentThread();
            var clock=System.Diagnostics.Stopwatch.StartNew();
            foreach(var message in frames)
            {
                receive(message);
                frame.UpdateLayout();
            }
            clock.Stop();
            var bytes=GC.GetAllocatedBytesForCurrentThread()-allocated;
            Console.WriteLine($"100 status updates: {clock.Elapsed.TotalMilliseconds:F1} ms, {bytes:N0} bytes on UI thread, {fullRefreshes} full refreshes");
            // At 204 energy, smart rewards allow three doubles and leave 24.
            if(vm.LiveProgress!=99 || !vm.LiveDetail.Contains("99%") || vm.ForecastCount!="3 局" ||
               vm.Projected is not { Doubles:3, Left:24, Restored:0 } || fullRefreshes!=0)
                throw new InvalidOperationException($"Unexpected live state {vm.LiveProgress}, {vm.LiveDetail}, {vm.Projected}.");
            Named<RadioButton>("PlanNav").IsChecked=true;
            frame.UpdateLayout();
            receive(JsonSerializer.SerializeToElement(new { mode="ready",key="growth",label="培养目标 · 侦探",
                amount="精力 45/240",progress="",hint="",speed="",seconds=0 }));
            frame.UpdateLayout();
            if(vm.CurrentTarget!="侦探" || vm.LiveProgress!=null || vm.EnergyNumber!="45" ||
               ((TextBlock)Named<Plans>("PlansPage").FindName("ForecastCostLabel")).Text!="30 点")
                throw new InvalidOperationException("Live binding for energy, growth or battle cost is stale.");
            return;
        }
        Save("home-large", scale: 1.5);
        Save("wide", 1184, 680);
        if (window.Width != 1016 || window.Height != 636 ||
            Named<ColumnDefinition>("SidebarWidth").ActualWidth != 136 ||
            Named<ColumnDefinition>("QueueWidth").ActualWidth != 276)
            throw new InvalidOperationException("Unexpected window or left column sizes.");
        var taskList = Named<ItemsControl>("TaskList");
        if (StepResult.FormatDetail("battle","第 1/8 局 · 未确认奖励位置")!="未确认奖励位置" ||
            StepResult.FormatDetail("battle","已完成 2/8 局 · 精力 8/240")!="已完成 2 局 · 精力 8/240")
            throw new InvalidOperationException("Internal round caps leaked into the task details.");
        var initialOrder=vm.TaskOrder;
        var initialSelected=vm.SelectedQueue;
        ContentPresenter QueueItem(TaskRow task) => (ContentPresenter)taskList.ItemContainerGenerator.ContainerFromItem(task);
        CheckBox QueueCheck(TaskRow task) => (CheckBox)taskList.ItemTemplate.FindName("QueueCheck",QueueItem(task));
        void CheckQueueLayout()
        {
            if (taskList.Items.Cast<TaskRow>().Select(t=>t.Id).ToArray() is not
                ["enter","mail","sign","estate","battle","roam","warrant","gift","coffee","resources","exit"] ||
                vm.QueueRows.Any(t=>QueueItem(t).ActualHeight is <26 or >48 || QueueItem(t).ActualHeight!=QueueItem(vm.EnterTask).ActualHeight) || Named<ScrollViewer>("QueueScroll").ScrollableHeight>0)
                throw new InvalidOperationException("The fixed-height queue was clipped or stretched.");
        }
        CheckQueueLayout();
        Save("queue-tall",1184,820);
        CheckQueueLayout();
        Save("queue-compact",874,523);
        CheckQueueLayout();
        vm.MoveTask(vm.EnterTask,2);
        vm.MoveTask(vm.ResourceTask,2);
        vm.MoveTask(vm.ExitTask,3);
        if (vm.QueueCount!=3 || vm.QueueRows.Length!=11 || vm.EnterTask.CanReorder || vm.ExitTask.CanReorder ||
            vm.ResourceTask.CanReorder || !vm.ResourceTask.HasControls || QueueCheck(vm.ResourceTask).IsChecked!=false ||
            !vm.TaskOrder.SequenceEqual(initialOrder) || QueueCheck(vm.EnterTask).IsChecked!=true ||
            QueueCheck(vm.ExitTask).IsChecked!=false || vm.ExitTask.HasControls)
            throw new InvalidOperationException("Invalid startup or shutdown row.");

        var flags=System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic;
        var previewMove=typeof(MainWindow).GetMethod("PreviewTaskMove",flags)!.CreateDelegate<Action<TaskRow,double>>(window);
        var clearMove=typeof(MainWindow).GetMethod("ClearTaskPreview",flags)!.CreateDelegate<Action>(window);
        double Offset(TaskRow row) => QueueItem(row).RenderTransform.Value.OffsetY;
        var mail=vm.DailyTasks[0];
        var signTask=vm.DailyTasks[1];
        if(Environment.GetEnvironmentVariable("MSA_QUEUE_BENCHMARK")=="1")
        {
            // Use real WPF bindings in the isolated store. Do not send input to the game.
            var check=QueueCheck(mail);
            var all=Named<Button>("SelectQueue");
            void Measure(string label,Action action,int repeats)
            {
                var samples=new List<double>();
                for(int i=0;i<repeats+2;i++)
                {
                    var start=System.Diagnostics.Stopwatch.GetTimestamp();
                    action();
                    frame.UpdateLayout();
                    if(i>=2) samples.Add(System.Diagnostics.Stopwatch.GetElapsedTime(start).TotalMilliseconds);
                }
                samples.Sort();
                Console.WriteLine($"{label}: median {samples[repeats/2]:F2} ms, p90 {samples[(repeats*9-1)/10]:F2} ms");
            }
            Measure("save",()=>vm.SaveSettings(),20);
            Measure("one",()=>check.IsChecked=!check.IsChecked,30);
            Measure("all",()=>all.RaiseEvent(new RoutedEventArgs(Button.ClickEvent)),12);
            return;
        }
        var rowHeight=QueueItem(mail).ActualHeight;
        previewMove(mail,rowHeight/3);
        if (Offset(mail)!=rowHeight/3 || Offset(signTask)!=0) throw new InvalidOperationException("Drag preview too sensitive.");
        previewMove(mail,rowHeight);
        Save("queue-sort",874,523);
        if (Offset(mail)!=rowHeight || Offset(signTask)!=-rowHeight || !vm.TaskOrder.SequenceEqual(initialOrder) ||
            !new Workspace().TaskOrder.SequenceEqual(initialOrder))
            throw new InvalidOperationException("Preview changed the saved queue before drop.");
        previewMove(mail,1000);
        if (Offset(mail)!=7*rowHeight || Offset(vm.ResourceTask)!=0 || Offset(vm.ExitTask)!=0)
            throw new InvalidOperationException("Dragged past the fixed resource check.");
        clearMove();
        previewMove(vm.WarrantTask,-1000);
        if (Offset(mail)!=rowHeight || Offset(vm.WarrantTask)!=-5*rowHeight || Offset(vm.EnterTask)!=0)
            throw new InvalidOperationException("Dragged past launch.");
        clearMove();
        if (vm.QueueRows.Any(t=>Offset(t)!=0) || !vm.SelectedQueue.SequenceEqual(initialSelected))
            throw new InvalidOperationException("Drag cancellation failed.");
        vm.MoveTask(mail,1);
        if (vm.TaskOrder is not ["sign","mail","estate","battle","roam","warrant","gift","coffee"] ||
            vm.SelectedQueue is not ["enter","sign","mail"] || !vm.SelectedQueue.SequenceEqual(new Workspace().SelectedQueue))
            throw new InvalidOperationException("Moved row or selection was not persisted.");
        vm.MoveTask(vm.WarrantTask,0);
        if (vm.DailyQueue is not ["enter","sign","mail"] ||
            vm.DailyBattleQueue is not ["enter","sign","mail","battle"] ||
            new Workspace().TaskOrder[0]!="warrant")
            throw new InvalidOperationException("Disabled task order missing from a queue.");
        vm.Busy=true;
        vm.MoveTask(vm.WarrantTask,3);
        vm.Busy=false;
        if (vm.TaskOrder[0]!="warrant") throw new InvalidOperationException("Active queue changed.");
        vm.RestoreTaskOrder();
        frame.UpdateLayout();
        if(!vm.TaskOrder.SequenceEqual(initialOrder) || !vm.SelectedQueue.SequenceEqual(initialSelected) ||
           vm.CloseAfterRun || !vm.AutoLaunch) throw new InvalidOperationException("Queue restore changed task choices.");
        QueueCheck(vm.EnterTask).IsChecked=false;
        QueueCheck(vm.ExitTask).IsChecked=true;
        if(new Workspace() is not {AutoLaunch:false,CloseAfterRun:true,SelectedQueue:["mail","sign","exit"]} ||
           vm.QueueTasks is not ["enter","mail","sign"] || vm.QueueCountText!="3 / 11" ||
           Named<CheckBox>("ToggleAutoLaunch").IsChecked!=false)
            throw new InvalidOperationException("Launch and close choices did not persist independently of daily tasks.");
        mail.Selected=signTask.Selected=false;
        if(vm.CanStart || vm.QueueTasks.Length!=0) throw new InvalidOperationException("Exit-only queue enabled.");
        QueueCheck(vm.ResourceTask).IsChecked=true;
        if(!vm.CanStart || vm.QueueTasks is not ["enter","resources"] || vm.DailyQueue is not ["enter"] ||
           new Workspace().SelectedQueue is not ["resources","exit"] || vm.TimerQueuePreview!="资源检查 → 关闭游戏")
            throw new InvalidOperationException("Resource check cannot run alone or before shutdown.");
        QueueCheck(vm.ResourceTask).IsChecked=false;
        vm.AutoLaunch=true;
        if(vm.CanStart || vm.QueueTasks.Length!=0) throw new InvalidOperationException("Empty launch and exit loop enabled.");
        vm.CloseAfterRun=false;
        if(!vm.CanStart || vm.QueueTasks is not ["enter"] || QueueCheck(vm.EnterTask).IsChecked!=true ||
           QueueCheck(vm.ExitTask).IsChecked!=false) throw new InvalidOperationException("Launch-only queue failed.");
        mail.Selected=signTask.Selected=true;
        frame.UpdateLayout();
        foreach(var simple in vm.Tasks.Where(t=>t.Id is "mail" or "sign" or "estate"))
            if(simple.HasSettings || ((Button)taskList.ItemTemplate.FindName("TaskGear",QueueItem(simple))).Visibility!=Visibility.Collapsed)
                throw new InvalidOperationException("Unexpected settings for "+simple.Id);
        void EditTask(TaskRow task)
        {
            frame.UpdateLayout();
            var row=(ContentPresenter)taskList.ItemContainerGenerator.ContainerFromItem(task);
            ((Button)taskList.ItemTemplate.FindName("TaskGear",row)).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        }
        foreach (var task in vm.OrderedTasks.Where(t=>t.HasSettings))
        {
            EditTask(task);
            Save("task-" + task.Id);
            if (task == vm.BattleTask)
            {
                if (Named<RadioButton>("PlanNav").IsChecked != true || vm.Editing == task ||
                    Named<ComboBox>("StrategyPicker") != null)
                    throw new InvalidOperationException("Battle gear should only open the planner.");
                Named<RadioButton>("HomeNav").IsChecked = true;
                continue;
            }
            if (task==vm.WarrantTask && (Named<RadioButton>("WarrantNav")!=null ||
                Named<Warrant>("WarrantPage").Visibility!=Visibility.Visible || Named<RadioButton>("OptionsTab").IsChecked!=true))
                throw new InvalidOperationException("Warrant gear did not open the embedded claim settings.");
            if (vm.Editing != task || Named<TextBlock>("EditingTitle").Text!=task.Label ||
                Named<ScrollViewer>("TaskOptionsPanel").ScrollableHeight > 0)
                throw new InvalidOperationException($"Cannot display {task.Id} settings.");
        }
        var planner = Named<Plans>("PlansPage");
        Named<RadioButton>("PlanNav").IsChecked = true;
        planner.ShowCharge();
        Save("farm-empty");
        var farmEditor = (FarmPlanner)planner.FindName("FarmEditor");
        if (((Button)farmEditor.FindName("FarmAdd")).ActualWidth < 50 || ((CheckBox)farmEditor.FindName("FarmSwitch")).Visibility!=Visibility.Collapsed ||
            farmEditor.ActualHeight is < 32 or > 48)
            throw new InvalidOperationException("Empty plan should retain the add action and hide unused controls.");
        vm.BattleTask.Selected = true;
        if(vm.Practice.Rounds!=8 || vm.Practice.Maximum!=240 || planner.FindName("Charge2")!=null)
            throw new InvalidOperationException("Regular battle must default to spending available energy.");
        vm.AddFarm(vm.FarmStages.Single(s => s.Name == "实战锻炼"), 4);
        vm.AddFarm(vm.FarmStages.Single(s => s.Name == "动机分析"), 2);
        vm.AddFarm(vm.FarmStages.Single(s => s.Name == "资金筹集"), 1);
        vm.ChangeFarm(vm.FarmLines[2].Goal, "mark");
        Save("farm-first");
        var farmItems = (ItemsControl)farmEditor.FindName("FarmRows");
        T FirstFarm<T>(string name) where T : DependencyObject =>
            (T)farmItems.ItemTemplate.FindName(name, (ContentPresenter)farmItems.ItemContainerGenerator.ContainerFromIndex(0));
        var limitBox = FirstFarm<TextBox>("FarmLimit");
        limitBox.Text = "3";
        limitBox.RaiseEvent(new RoutedEventArgs(UIElement.LostFocusEvent));
        Save("farm-edited");
        FirstFarm<Button>("Mark").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Save("task-farm");
        if (vm.FarmLines is not [{ Limit: 3, Done: 1, Left: 2 }, { Left: 2 }, { Left: 0 }] || !vm.FarmEnabled ||
            vm.EffectiveBattle(vm.NextBattle) is not { Rounds: 4, Maximum: 240 } || vm.Projected?.Runs != 3 ||
            !vm.BattleRunSummary(vm.EffectiveBattle(vm.NextBattle)!).Contains("动机分析"))
            throw new InvalidOperationException("Plan editor didn't apply a per-dungeon limit. " + vm.FarmSummary);
        ContextMenu RowMenu() => (ContextMenu)typeof(FarmPlanner).GetMethod("RowMenu",
            System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic)!
            .Invoke(farmEditor, [FirstFarm<Button>("RowMore"), vm.FarmLines[0]])!;
        void SelectRule(int column, int index)
        {
            var branch = (MenuItem)RowMenu().Items[column];
            if (branch.Items.OfType<MenuItem>().Count(i => i.IsChecked) != 1 ||
                branch.Items.OfType<MenuItem>().Any(i => i.FontFamily.Source.Contains("Icons")))
                throw new InvalidOperationException("Missing selection or invalid submenu font.");
            ((MenuItem)branch.Items[index]).RaiseEvent(new RoutedEventArgs(MenuItem.ClickEvent));
            farmEditor.UpdateLayout();
        }
        SelectRule(0, 3);
        SelectRule(1, 4);
        Save("task-farm");
        if (!vm.NextRule.Contains("二阶 · 多角色轮换") || !vm.ShowChargeTime ||
            ((ComboBox)planner.FindName("ChargeTime")).ActualWidth < 100 || vm.BattleMode!="skills" || vm.BattleTier!=0)
            throw new InvalidOperationException("Plan overrides should explain the next battle without changing the defaults.");
        if (FirstFarm<TextBlock>("Rules").Text != "二阶 · 多角色轮换" || vm.FarmLines[0].Done != 1)
            throw new InvalidOperationException("Failed to configure a single dungeon.");
        SelectRule(1, 1 + Array.FindIndex(PracticeSettings.Modes, m => m.Id == "adaptive"));
        var reloadedFarm = new Workspace { DeviceAddress=vm.DeviceAddress, Online=true };
        if (FirstFarm<TextBlock>("Rules").Text != "二阶 · 角色适配" || vm.BattleMode!="skills" ||
            !vm.ShowChargeTime || !vm.NextRoleHint.Contains("不主动换人") ||
            reloadedFarm.FarmLines[0].Goal.Mode!="adaptive" || reloadedFarm.BattleMode!="skills")
            throw new InvalidOperationException("Adaptive dungeon override lost its hint or changed the default strategy.");
        var menu = RowMenu();
        menu.Measure(new Size(340, 400));
        menu.Arrange(new Rect(menu.DesiredSize));
        menu.UpdateLayout();
        if (menu.FontFamily.Source != ((FontFamily)farmEditor.FindResource("UI")).Source ||
            menu.Items.OfType<MenuItem>().Any(item => item.FontFamily.Source.Contains("Icons")) ||
            menu.Items.OfType<MenuItem>().Select(item => item.Header).ToArray() is not ["副本难度", "战斗策略", "上移", "下移", "撤销手动记录的一局", "移除副本"])
            throw new InvalidOperationException("Wrong menu font or missing Chinese labels.");
        var menuImage = new RenderTargetBitmap((int)Math.Ceiling(menu.ActualWidth), (int)Math.Ceiling(menu.ActualHeight), 96, 96, PixelFormats.Pbgra32);
        menuImage.Render(menu);
        var menuEncoder = new PngBitmapEncoder();
        menuEncoder.Frames.Add(BitmapFrame.Create(menuImage));
        using (var outputFile = File.Create(Path.Combine(output, "farm-menu.png"))) menuEncoder.Save(outputFile);
        Save("task-farm-compact", 874, 523);
        if (((ScrollViewer)farmEditor.FindName("FarmScroll")).ActualHeight < 70)
            throw new InvalidOperationException("Compact plan should have space for two rows.");
        foreach (var stage in vm.FarmStages) vm.AddFarm(stage);
        if (vm.FarmLines.Length != vm.FarmStages.Length || !vm.IsWeeklyStage("告别与焚毁")) throw new InvalidOperationException("Unexpected dungeon list.");
        Save("farm-all");
        ((MenuItem)RowMenu().Items[^1]).RaiseEvent(new RoutedEventArgs(MenuItem.ClickEvent));
        if(vm.FarmLines.Length != vm.FarmStages.Length - 1) throw new InvalidOperationException("Menu removal did not apply immediately.");
        for (int i = 0; i < vm.FarmStages.Length - 1; i++) vm.ChangeFarm(vm.FarmLines[0].Goal, "remove");
        if (vm.HasFarmGoals || vm.CanStartBattle || !vm.FarmEnabled) throw new InvalidOperationException("Removing last goal enabled combat.");
        if (vm.EffectiveBattle(vm.NextBattle)!=null || !vm.CanRunDaily || !vm.FarmSummary.Contains("已暂停"))
            throw new InvalidOperationException("Paused farm must let free dailies run without any battle.");
        Save("farm-paused",874,523);
        if (((CheckBox)farmEditor.FindName("FarmSwitch")).Visibility!=Visibility.Visible ||
            !((CheckBox)farmEditor.FindName("FarmSwitch")).IsEnabled)
            throw new InvalidOperationException("Paused, empty plan needs a usable off switch.");
        vm.FarmEnabled = false;
        vm.BattleTask.Selected = false;
        Named<RadioButton>("HomeNav").IsChecked = true;
        EditTask(vm.BattleTask);
        var originalPractice = vm.Practice;
        var normalQueue = vm.SelectedQueue;
        if (vm.Editing == vm.BattleTask || Named<RadioButton>("PlanNav").IsChecked!=true ||
            ((RadioButton)planner.FindName("ChargeTab")).IsChecked!=true)
            throw new InvalidOperationException("Battle settings should redirect to the charge tab.");
        planner.ShowSingleStage();
        if(!vm.ClaimWarrant || !vm.ClaimLevels || vm.DailyStage!="燃烧实验" || vm.DailyTier!=2 || vm.DailyMode!="party" ||
           vm.SingleBattle is not {Reward:"single",Cap:30, Rounds:1, Refill:false} ||
           vm.DailyBattleQueue is not ["enter","mail","sign","battle"])
            throw new InvalidOperationException("Daily drill defaults or scope incorrect.");
        if(vm.RoamTask.Selected || vm.DailyQueue.Contains("roam") || vm.QueueTasks.Contains("roam") ||
           Named<Warrant>("WarrantPage").FindName("ToggleClaimRoam")!=null)
            throw new InvalidOperationException("Roam must be an independent, opt-in queue item.");
        if(vm.Options.WithoutClaims() is not {ClaimMail:false, ClaimEstate:false, ClaimWarrant:false, ClaimSign:false,ClaimLevels:false}
           || !vm.SingleStageHint.Contains("30 精力"))
            throw new InvalidOperationException("Single-stage options or cost are incorrect.");
        Save("daily-drill");
        Save("daily-drill-compact",874,523);
        if(((Button)planner.FindName("DailyClaimsLink")).ActualWidth<50 ||
           !((Button)planner.FindName("SingleStage")).IsEnabled ||
           ((ComboBox)planner.FindName("DailyStageBox")).ActualWidth<100)
            throw new InvalidOperationException("Single challenge choices are clipped or disabled in compact mode.");
        ((ComboBox)planner.FindName("DailyStageBox")).SelectedItem="实战锻炼";
        ((ComboBox)planner.FindName("DailyTierBox")).SelectedIndex=1;
        ((ComboBox)planner.FindName("DailyModeBox")).SelectedValue="adaptive";
        if(new Workspace() is not {DailyStage:"实战锻炼",DailyTier:1, DailyMode:"adaptive", ClaimWarrant:true} ||
            !DailyProfile.Compatible(vm.DailyStage, vm.SingleBattle) || !vm.DailyRoleHint.Contains("未适配") ||
            vm.Practice!=originalPractice || !vm.SelectedQueue.SequenceEqual(normalQueue))
            throw new InvalidOperationException("Daily settings not restored or modified original queue");
        vm.DailyStage="燃烧实验"; vm.DailyTier=2; vm.DailyMode="party";
        ((Expander)planner.FindName("SingleChallenge")).IsExpanded=false;
        ((Button)planner.FindName("DailyClaimsLink")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if(Named<RadioButton>("HomeNav").IsChecked!=true || !vm.EditingWarrant || Named<RadioButton>("OptionsTab").IsChecked!=true)
            throw new InvalidOperationException("Daily claims link did not open task settings.");
        Save("claim-warrant",874,523);
        var warrantPage=Named<Warrant>("WarrantPage");
        if(warrantPage.FindName("ReadPass")!=null || warrantPage.FindName("TodoPicker")!=null ||
           warrantPage.FindName("StartActivity")!=null || warrantPage.FindName("ResourceList")!=null ||
           warrantPage.FindName("ClaimPass") is not Button { Visibility:Visibility.Visible,ActualWidth:>0 })
            throw new InvalidOperationException("Only claims belong on the Warrant page.");
        vm.ClaimWarrant=false;
        if(vm.Options.ClaimWarrant || !vm.ClaimLevels || vm.Options.WithoutClaims().ClaimLevels ||
           vm.AllWarrantRewards is not {ClaimWarrant:true,ClaimLevels:true,WarrantTabs:["day","week","season"]})
            throw new InvalidOperationException("One-click claims must include all tabs without changing the queue.");
        vm.ClaimWarrant=true;
        EditTask(vm.BattleTask);
        T Charge<T>(string name) where T:DependencyObject => (T)planner.FindName(name);
        Charge<ComboBox>("Charge4").SelectedValue="burst";
        Charge<ComboBox>("Charge1").SelectedValue="double";
        Charge<ComboBox>("CapPicker").SelectedIndex=12;
        Charge<ComboBox>("ReservePicker").SelectedItem=30;
        if(vm.Practice is not { Mode:"burst",Reward:"double",Reserve:30,Rounds:2,Maximum:120 } ||
           vm.EffectiveBattle(vm.NextBattle)!=vm.Practice || vm.Options.WithoutClaims().ClaimEstate)
            throw new InvalidOperationException("Battle or estate settings lost.");
        Save("task-battle");
        if(!Charge<TextBlock>("RoleHintLabel").Text.Contains("侦探"))
            throw new InvalidOperationException("Missing charge instructions.");
        Charge<ComboBox>("Charge4").SelectedValue="party";
        if(!Charge<TextBlock>("RoleHintLabel").Text.Contains("换人"))
            throw new InvalidOperationException("Switching strategy did not refresh the role instructions.");
        Charge<ComboBox>("Charge4").SelectedValue="adaptive";
        if(new Workspace().Practice is not {Mode:"adaptive",Valid:true,Strategy:"角色适配"} || !vm.ShowChargeTime ||
           !Charge<TextBlock>("RoleHintLabel").Text.Contains("仅短按普攻"))
            throw new InvalidOperationException("Adaptive strategy must persist and describe the unrecognized-role fallback.");
        Charge<ComboBox>("Charge4").SelectedValue="burst";
        Save("battle-compact",874,523);
        if(Charge<ComboBox>("Charge1").ActualWidth<100)
            throw new InvalidOperationException("Compact battle choices are clipped.");
        Charge<ComboBox>("Charge0").SelectedIndex=3;
        Charge<ComboBox>("ChargeTime").SelectedItem=1200;
        if(new Workspace().Practice is not { Tier:3, BurstMs:1200, Rounds:2 } ||
           !Equals(((ComboBox)planner.FindName("ChargeTime")).SelectedItem,1200))
            throw new InvalidOperationException("Battle controls must stay in sync after reload.");
        vm.BattleTier=0;
        vm.BurstMs=650;
        vm.BattleMode="skills"; vm.BattleReward="auto"; vm.BattleReserve=0; vm.BattleCapIndex=0;
        if (vm.Tasks.Any(t => t.Id is "practice" or "dungeon") || vm.AllTasks.Length != 12 || vm.WarrantTask.Selected || vm.Tasks.Single(t=>t.Id=="estate").Selected || vm.BattleTask.Selected)
            throw new InvalidOperationException("Practice must be separate from daily tasks.");
        Named<RadioButton>("LogTab").IsChecked = true;
        Named<RadioButton>("HomeNav").IsChecked=true;
        Save("compact", 874, 523);
        if(Named<Border>("LivePanel").Visibility!=Visibility.Collapsed || Named<CheckBox>("MonitorSwitch")!=null ||
           Named<ComboBox>("MonitorDelay")!=null)
            throw new InvalidOperationException("Idle monitoring controls still occupy space.");
        Named<Button>("PaneButton").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Save("collapsed", 874, 523);
        if (!vm.SidebarCollapsed || Named<ColumnDefinition>("SidebarWidth").ActualWidth != 56)
            throw new InvalidOperationException("Sidebar did not collapse.");
        Named<Button>("PaneButton").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));

        var steps = new StepResult[] {
            new("enter", "进入游戏", "已完成", "已确认游戏主界面"),
            new("mail", "邮件奖励", "无需领取", "邮箱中没有待领取附件"),
            new("sign", "活动签到", "需处理", "未能确认签到结果，已停止操作，请在游戏中检查。")
        };
        vm.Records.Add(new("2026-12-15  09:12:03", vm.DeviceName, "需处理", "00:42", steps, [], vm.DeviceAddress));
        vm.Records.Insert(0, new("2026-12-15  09:19:01", vm.DeviceName, "已完成", "00:31", [], [], "other"));
        if (vm.RecentRun != vm.Records[1]) throw new InvalidOperationException("Wrong device history.");
        Named<RadioButton>("ResultTab").IsChecked = true;
        Save("recent");
        vm.Online = false;
        if (vm.RecentRun is not null) throw new InvalidOperationException("Offline history leaked.");
        Save("no-record");
        vm.Online = true;
        Named<RadioButton>("LogTab").IsChecked = true;
        vm.Busy = true;
        vm.Tasks[0].Set("running", "等待资源下载并解压");
        vm.ScreenState = "资源下载并解压";
        vm.LiveTime = "已等待 00:09:32";
        vm.LiveDetail = "55.64%   ·   11.05GB/19.85GB   ·   12.23MB/s";
        vm.LiveProgress = 55.64;
        vm.LiveColor = "#4976AA";
        vm.Phase = "正在等待资源下载";
        vm.Elapsed = "09:32";
        Save("waiting", 874, 523);
        if(Named<Border>("LivePanel").Visibility!=Visibility.Visible)
            throw new InvalidOperationException("Active task progress is hidden.");
        vm.Busy = false;
        vm.LiveProgress = null;
        vm.LiveDetail = "";
        vm.LiveTime = "";
        vm.ScreenState = "活动列表";
        vm.Phase = steps[2].Detail;
        vm.Tasks[0].Set("done", steps[0].Detail);
        vm.Tasks[1].Set("empty", steps[1].Detail);
        vm.Tasks[2].Set("manual", steps[2].Detail);
        if(vm.Tasks[2].Status!="manual" || vm.Tasks[2].State!="需确认")
            throw new InvalidOperationException("A pending result lost its manual review state.");
        vm.Logs.Add(new("09:20:43", steps[2].Detail, "#AD701D"));
        Save("manual");
        if (Named<Border>("LivePanel").Visibility!=Visibility.Collapsed)
            throw new InvalidOperationException("Idle state should give the log all the space.");
        vm.ScreenState = "战斗教程 · 反应釜与奇袭技";
        vm.LiveDetail = "当前角色蓄满反应釜后，切人可触发入场奇袭技";
        vm.LiveTime = "已持续 00:00:36";
        vm.LiveColor = "#BD7E22";
        vm.Phase = "设备就绪  ·  前台运行";
        foreach (var task in vm.Tasks) task.Set("");
        vm.Elapsed = "00:00";
        vm.Logs.Clear();
        vm.Logs.Add(new("09:23:12", "已连接 MuMu 安卓设备 1 · Android 15", "#228465"));
        vm.Logs.Add(new("09:23:14", "战斗教程 · 蓝光攻击", "#667993"));
        vm.Logs.Add(new("09:23:23", "战斗教程 · 红光攻击", "#667993"));
        vm.Logs.Add(new("09:23:38", vm.ScreenState, "#667993"));
        Save("lesson", 874, 523);
        vm.Records.RemoveAt(0);
        var history=Named<ListBox>("RunHistory");
        var historyLog=Named<ItemsControl>("HistoryLog");
        Named<RadioButton>("HistoryNav").IsChecked = true;
        Save("records-no-log",874,523);
        if(history.SelectedIndex!=0 || historyLog.HasItems || vm.RecentRun!.DisplayOutcome!="失败" ||
           vm.RecentRun.Steps[2].DisplayState!="失败" || vm.Tasks[2].Status=="manual")
            throw new InvalidOperationException("Missing log or legacy run state was misrepresented.");
        var previous=vm.Records[0];
        vm.Records.Clear();
        Save("records-empty");
        if(historyLog.HasItems || history.HasItems) throw new InvalidOperationException("Empty history retained stale logs.");
        vm.Records.Add(previous with {Logs=[new("09:12:03","签到页面已变化，已停止操作。","#BF493B")]});
        var logs=new Entry[]{
            new("09:18:30","免费日常 · 进入游戏、邮件奖励、活动签到、地产收益、侦探行令","#667993"),
            new("09:18:31","图像识别 · DirectML 快速模式","#667993"),
            new("09:18:32","进入游戏 · 已进入主界面","#228465"),
            new("09:18:34","正在检查邮件附件","#667993"),
            new("09:18:37","邮件奖励 · 没有待领取附件","#228465"),
            new("09:18:38","正在打开活动列表","#667993"),
            new("09:18:43","活动签到 · 今日已签到","#228465"),
            new("09:18:45","正在进入城市地产","#667993"),
            new("09:18:50","地产收益 · 证券 +3,220 · 古董币 +73","#228465"),
            new("09:18:53","正在检查侦探行令","#667993"),
            new("09:19:00","当日纪事 · 识别 4 项，已领取 4 项","#667993"),
            new("09:19:01","运行结束 · 已完成 · 00:31","#228465")
        };
        foreach(var (title,time) in new[]{("单次挑战","09:13:33"),("定时检查","09:15:00"),("免费日常","09:19:01")})
            vm.Records.Insert(0,new("2026-12-15  "+time,vm.DeviceName,"已完成","00:31",[],
                title=="免费日常" ? logs : [new(time,title,"#667993")],vm.DeviceAddress,Source:title));
        Named<RadioButton>("HomeNav").IsChecked=true;
        Named<RadioButton>("HistoryNav").IsChecked = true;
        Save("records-highlights",874,523);
        if (!historyLog.Items.Cast<Entry>().SequenceEqual(logs.TakeLast(LogView.Limit)) ||
            !OnPage(Named<Button>("HistoryLogMode")))
            throw new InvalidOperationException("The run did not open with its key actions and results.");
        Named<Button>("HistoryLogMode").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Save("records");
        if(history.SelectedIndex!=0 || historyLog.Items.Count!=logs.Length || !Equals(historyLog.Items[0],logs[0]) ||
           history.ActualWidth<=0 || history.TranslatePoint(new Point(history.ActualWidth,0),frame).X>=historyLog.TranslatePoint(new Point(),frame).X)
            throw new InvalidOperationException("The latest run's log must open to the right of the sidebar.");
        history.SelectedIndex=3;
        Save("records-selected",874,523);
        if(historyLog.Items.Count!=1 || !Equals(historyLog.Items[0],vm.Records[3].Logs[0]))
            throw new InvalidOperationException("Switching runs did not isolate the selected log.");
        vm.Records.Clear();
        vm.Records.Add(previous);
        vm.SetCatalogue(new("2026-12-15T09:10:21", vm.DeviceAddress, "196/240", [
            new("日常筹备", "实战锻炼", "阅历提升材料", 30, "前往"),
            new("潜质探索", "燃烧实验", "潜质突破材料 · 燃烧", 30, "前往"),
            new("行装整顿", "狼王的狩猎", "行装材料", null, "待确认"),
            new("手法积累", "英雄的道路", "手法材料", 30, "前往"),
            new("重案回顾", "永恒与瞬息", "瓶中小人胚胎", 60, "前往")
        ]));
        vm.ScreenState = "历练 · 重案回顾";
        vm.LiveDetail = "精力 196/240";
        vm.LiveTime = "已持续 00:00:36";
        vm.ObserveEnergy(vm.LiveDetail);
        if (vm.EnergyNumber != "196" || vm.StageCount != "5") throw new InvalidOperationException("Incorrect overview values.");
        vm.DeviceAddress = "disconnected";
        if (vm.EnergyNumber != "—" || vm.StageCount != vm.FarmStages.Length.ToString() || vm.RecentRun != null)
            throw new InvalidOperationException("Overview leaked another device's values.");
        vm.DeviceAddress = "127.0.0.1:16416";
        Named<RadioButton>("OverviewNav").IsChecked = true;
        var dashboard = Named<Overview>("OverviewPage");
        var plans = (ItemsControl)dashboard.FindName("PlanRows");
        void CheckTodayRows()
        {
            if (!plans.Items.Cast<TaskRow>().SequenceEqual(vm.OrderedTasks) || plans.ActualHeight!=34*vm.OrderedTasks.Length || plans.Items.Cast<TaskRow>().Any(row=>
                ((ContentPresenter)plans.ItemContainerGenerator.ContainerFromItem(row)).ActualHeight!=34))
                throw new InvalidOperationException("Overview should show the ordered queue with fixed row heights.");
        }
        Save("overview");
        CheckTodayRows();
        Save("overview-compact", 874, 523);
        CheckTodayRows();
        Named<Button>("FindButton").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Named<TextBox>("Query").Text = "增强";
        Save("search", 874, 523);
        if (Named<ListBox>("Found").Items.Count != 1)
            throw new InvalidOperationException("Search does not find capture settings.");
        Named<Grid>("Finder").Visibility = Visibility.Collapsed;
        var item = (ContentPresenter)plans.ItemContainerGenerator.ContainerFromIndex(Array.FindIndex(vm.OrderedTasks,t=>t.Id=="battle"));
        var entry = (Button)plans.ItemTemplate.FindName("EditRow", item);
        entry.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if (Named<RadioButton>("PlanNav").IsChecked != true || Charge<RadioButton>("ChargeTab").IsChecked != true)
            throw new InvalidOperationException("Overview did not open selected task settings.");
        Named<RadioButton>("PlanNav").IsChecked = true;
        planner.ShowCatalog("stages");
        Save("stages", 874, 523);
        if (!vm.AddStageToFarm(vm.Stages.First()) || vm.FarmLines.Length != 1)
            throw new InvalidOperationException("Direct stage-to-farm binding failed.");
        vm.ChangeFarm(vm.FarmLines[0].Goal, "remove");
        vm.FarmEnabled = false;
        planner.ShowCharge();
        Save("charge");
        vm.ObserveEnergy("精力 100/240");
        vm.BattleReserve=10;
        Save("charge-compact",874,523);
        if (vm.Projected is not { Runs:2, Spent:90, Left:10, Doubles:1, Singles:1 } ||
            Workspace.Forecast(vm.Practice with {Reserve=0,Refill=true},40) is not { Singles:1,Doubles:1, Restored:60, Left:10 } ||
            Workspace.Forecast(vm.Practice with {Reserve=0,Refill=true,Rounds=1},40) is not { Singles:1, Spent:30, Restored:0 } ||
            Workspace.Forecast(vm.Practice with {Cap=30},120) is not { Runs:1, Spent:30 } ||
            vm.DailyQueue.Contains("battle"))
            throw new InvalidOperationException("Energy forecast, cap or daily-only task scope mismatch.");
        var cap=(ComboBox)planner.FindName("CapPicker");
        cap.SelectedIndex=3;
        vm.BattleReward="double";
        Save("charge-invalid",874,523);
        if(vm.CanStartBattle || !vm.BattleBudget.Contains("60") || !vm.ForecastHint.Contains("双倍"))
            throw new InvalidOperationException("Insufficient cap should explain the minimum cost and block combat.");
        cap.SelectedIndex=0;
        vm.BattleReward="auto";
        ((ComboBox)planner.FindName("Charge0")).SelectedIndex=2;
        if (vm.BattleTier!=2)
            throw new InvalidOperationException("The plan tier editor did not bind.");
        vm.BattleTier=0;
        var refillMode=Charge<ComboBox>("StabilizerModePicker");
        var refillCount=Charge<ComboBox>("StabilizerCountPicker");
        if (refillMode.SelectedIndex!=0 || refillCount.Visibility!=Visibility.Collapsed)
            throw new InvalidOperationException("Stabilizers must default to off.");
        refillMode.SelectedIndex=1;
        refillCount.SelectedItem=3;
        Save("charge-refill",874,523);
        if(refillCount.Visibility!=Visibility.Visible || vm.NextBattle is not {Refill:true,RefillLimit:3,FightIntent:"fight_auto_refill_3"} ||
            vm.Projected is not {Runs:5,Spent:270,Restored:180,Left:10} || !vm.ForecastHint.Contains("3 支") ||
            vm.Practice.Refill || !vm.SingleBattle.Refill || !vm.SaveSettings() || new Workspace().NextBattle is not {Refill:true,RefillLimit:3})
            throw new InvalidOperationException("Refill allowance was lost or did not match the forecast.");
        refillMode.SelectedIndex=2;
        Save("charge-refill-all",874,523);
        if(vm.NextBattle is not {Refill:true,RefillLimit:-1,FightIntent:"fight_auto_refill_all"} ||
           vm.ForecastCount!="按库存" || vm.Projected!=null || refillCount.Visibility!=Visibility.Collapsed)
            throw new InvalidOperationException("All-stock mode assumed an unknown inventory.");
        cap.SelectedIndex=15;
        if(vm.Projected is not {Runs:3,Spent:150,Restored:60,Left:10} || vm.NextBattle.Maximum!=150)
            throw new InvalidOperationException("The spend cap did not stop the refill forecast.");
        cap.SelectedIndex=0;
        refillMode.SelectedIndex=0;
        vm.BattleReserve=0;
        vm.ObserveEnergy("精力 196/240");
        planner.ShowCatalog("budget");
        Save("empty-plan");
        var stages = vm.Stages.ToArray();
        vm.AddStage(stages[0]);
        vm.AddStage(stages[0]);
        vm.AddStage(stages[1]);
        vm.AddStage(stages[1]);
        vm.AddStage(stages[1]);
        vm.AddStage(stages[2]);
        vm.Reserve = 30;
        vm.LimitIndex = 12;
        Save("budget");
        Save("budget-compact", 874, 523);
        if (vm.Estimate is not { Requested: 6, Ready: 4, Spent: 120, Unknown: 1 })
            throw new InvalidOperationException("Wrong plan allocation.");
        if (!vm.ApplyMaterialPlan() || vm.Practice is not { Rounds:4, Reward:"single", Cap:120, Reserve:30 } || vm.BattleTask.Selected ||
            vm.FarmLines is not [{Limit:2},{Limit:3}] || !vm.FarmEnabled)
            throw new InvalidOperationException("Invalid or auto-enabled material goal transfer.");
        vm.FarmEnabled=false;
        vm.BattleReserve=0;
        vm.BattleCapIndex=0;
        vm.BattleReward="auto";
        vm.EditGoal(vm.Estimate.Lines[1].Goal, "up");
        if (vm.Estimate.Lines[0].Funded != 3 || vm.Estimate.Lines[1].Funded != 1)
            throw new InvalidOperationException("Order ignored.");
        var clone = new Workspace { Online = true, DeviceAddress = vm.DeviceAddress };
        if (clone.Estimate.Requested != 6 || clone.Reserve != 30 || clone.LimitIndex != 12 ||
            clone.Estimate.Ready != 0 || clone.Estimate.Unknown != 0)
            throw new InvalidOperationException("Missing stages were funded on reload.");
        clone.DeviceAddress = "other";
        if (clone.Estimate.Requested!=6 || clone.Reserve!=30 || clone.Estimate.Budget != null ||
            clone.Stages.Count() != vm.FarmStages.Length)
            throw new InvalidOperationException("Device changes must keep local goals but clear device observations.");
        vm.EditGoal(vm.Estimate.Lines[0].Goal, "less");
        vm.EditGoal(vm.Estimate.Lines[2].Goal, "remove");
        if (vm.Estimate is not { Requested: 4, Ready: 4, Unknown: 0 }) throw new InvalidOperationException("Edit failed.");
        vm.ObserveEnergy("精力 88/240");
        if (vm.Estimate is not { Ready: 1, Spent: 30, Budget: 58 }) throw new InvalidOperationException("Reserve ignored.");
        var timerPage=Named<Schedule>("TimerPage");
        Named<RadioButton>("TimerNav").IsChecked=true;
        if (planner.FindName("TimerTab")!=null || planner.Visibility!=Visibility.Collapsed ||
            timerPage.Visibility!=Visibility.Visible || Named<TextBlock>("PageTitle").Text!="定时任务")
            throw new InvalidOperationException("Timer should be a top-level destination.");
        Save("timer-off");
        vm.TimerEnabled = true;
        vm.Hour = 8;
        vm.Minute = 30;
        vm.Days[5].Selected = vm.Days[6].Selected = false;
        if (!vm.SaveTimer(DateTime.Now)) throw new InvalidOperationException("Could not save timer.");
        Save("timer");
        Save("timer-compact", 874, 523);
        if (((ScrollViewer)timerPage.FindName("TimerFields")).ScrollableHeight > 0)
            throw new InvalidOperationException("Timer controls exceeded compact window.");
        if(timerPage.FindName("FillDaily")!=null || string.Concat(((ItemsControl)timerPage.FindName("QueuePreview")).Items.Cast<string>())!=vm.TimerQueuePreview)
            throw new InvalidOperationException("Timer should preview the current queue.");
        ((Button)timerPage.FindName("EditQueue")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if(Named<RadioButton>("HomeNav").IsChecked!=true) throw new InvalidOperationException("Missing edit queue shortcut.");
        vm.BattleTask.Selected=true;
        Named<RadioButton>("TimerNav").IsChecked=true;
        Save("timer-battle");
        var previousClaim=vm.ClaimWarrant;
        vm.ClaimWarrant=true;
        var selectQueue=Named<Button>("SelectQueue");
        selectQueue.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        vm.CloseAfterRun=true;
        if (!vm.TimerInfo.Contains("已保存") || !vm.TimerDetails.Contains(vm.Practice.Budget) || !new Workspace().BattleTask.Selected ||
            !vm.OrderedTasks.All(t=>t.Selected) || vm.QueueCount!=11 || !vm.TimerQueuePreview.Contains("赠礼 → 咖啡工坊 → 资源检查 → 关闭游戏") ||
            vm.DailyQueue[^1]!="resources" || vm.DailyBattleQueue[^1]!="resources")
            throw new InvalidOperationException("Timer did not follow all queue choices.");
        Save("timer-daily",874,523);
        if (((ScrollViewer)timerPage.FindName("TimerFields")).ScrollableHeight > 0)
            throw new InvalidOperationException("Daily timer controls exceeded compact window.");
        vm.ClaimWarrant=previousClaim;
        selectQueue.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if (vm.SelectedQueue is not ["enter","exit"] || vm.SaveTimer(DateTime.Now))
            throw new InvalidOperationException("Deselecting tasks changed game launch or accepted an empty timer.");
        vm.CloseAfterRun=false;
        mail.Selected=signTask.Selected=true;
        if (!vm.SaveTimer(DateTime.Now)) throw new InvalidOperationException("Timer fixture reset failed.");
        if (Named<RadioButton>("PreviewNav").Visibility != Visibility.Collapsed)
            throw new InvalidOperationException("Debug tools should be hidden by default.");
        vm.ShowDebugTools = true;
        vm.Changed(nameof(Workspace.ShowDebugTools));
        Named<RadioButton>("PreviewNav").IsChecked = true;
        Save("preview", 874, 523);
        vm.ShowDebugTools = false;
        vm.Changed(nameof(Workspace.ShowDebugTools));
        vm.Android = "Android 15";
        vm.Resolution = "1280 × 720";
        vm.Foreground = "前台运行";
        vm.GameVersion = "1.0.0.0";
        Named<RadioButton>("DeviceNav").IsChecked = true;
        var mainPlayer=new Player("mumu/test/1","MuMu","1","MuMu 安卓设备 1",true,vm.DeviceAddress,@"C:\Program Files\Netease\MuMu\nx_main\MuMuManager.exe");
        var otherPlayer=new Player("ld/test/0","雷电","0","雷电模拟器",false,"",@"D:\LDPlayer\ldconsole.exe");
        vm.SetPlayers([mainPlayer,otherPlayer]);
        if(vm.PlayerChoice!=null || vm.AutoBoot || vm.CanConnectPlayer)
            throw new InvalidOperationException("Multiple instances must require a selection.");
        vm.PickPlayer(mainPlayer);
        vm.PlayerConnected(mainPlayer,vm.DeviceAddress);
        Save("settings", 874, 523);
        if(Named<ComboBox>("PlayerPicker").SelectedItem is not Player { Index:"1" } ||
           !Named<Button>("BootButton").IsEnabled)
            throw new InvalidOperationException("Emulator controls not bound.");
        var initialBoot=vm.Startup;
        var startupReader=new Workspace();
        startupReader.SetPlayers([otherPlayer]);
        if(startupReader.PlayerChoice!=null || startupReader.AutoBoot)
            throw new InvalidOperationException("Missing preferred instance must not fall back.");
        startupReader.SetPlayers([otherPlayer,mainPlayer]);
        if(!startupReader.BoundPlayer(mainPlayer.Serial) || startupReader.BoundPlayer("127.0.0.1:5555") ||
           startupReader.MainButton!="启动并运行")
            throw new InvalidOperationException("Auto-launch binding was lost.");
        startupReader.SaveStartup(initialBoot with {Trigger=2,Timeout=90});
        var manual=new Workspace();
        manual.SetPlayers([mainPlayer]);
        if(manual.BoundPlayer(mainPlayer.Serial) || manual.Startup.Timeout!=90 || manual.AutoBoot)
            throw new InvalidOperationException("Manual mode did not survive restart.");
        var oldPhase=vm.Phase;
        if(Named<Button>("PcLessonButton").Visibility!=Visibility.Collapsed)
            throw new InvalidOperationException("PC lesson visible for an Android device.");
        if(vm.TemplateDirectory!=Path.Combine(Worker.UserFolder,"templates") || !vm.CaptureHint.Contains("模拟器"))
            throw new InvalidOperationException("Android calibration must use the emulator template folder.");
        vm.Online=false;
        vm.SaveStartup(initialBoot with {Platform=1});
        vm.SetPC(@"D:\Program Files\SilverPalaceLauncherCN\Launcher.exe");
        const string pcSerial = "pc-cn-test";
        vm.DeviceAddress=pcSerial;
        if(vm.MatchesDevice(pcSerial)) throw new InvalidOperationException("Offline PC accepts a request.");
        vm.Online=true;
        if(!vm.MatchesDevice(pcSerial) || vm.MatchesDevice(mainPlayer.Serial) || vm.MatchesDevice("pc-cn-other"))
            throw new InvalidOperationException("Connected PC did not keep the selected device.");
        vm.DeviceAddress=mainPlayer.Serial;
        if(vm.MatchesDevice(mainPlayer.Serial)) throw new InvalidOperationException("Stale Android connection on PC.");
        vm.Online=false;
        vm.DeviceAddress="Windows";
        Save("settings-pc",874,523);
        if(!vm.ExitTask.HasSettings || vm.ExitTask.HasControls ||
           !OnPage(Named<ComboBox>("PcStartPicker")) || !OnPage(Named<ComboBox>("PcExitPicker")))
            throw new InvalidOperationException("PC queue must expose display settings without standalone shutdown.");
        if(!vm.GrowthEmpty.Contains("PC 国服") || !vm.ResourceEmpty.Contains("PC 国服"))
            throw new InvalidOperationException("Offline PC guidance must refer to the selected client.");
        if(vm.TemplateDirectory!=Path.Combine(Worker.UserFolder,"templates-pc") ||
           !vm.CaptureHint.Contains("PC") || vm.CaptureHint.Contains("模拟器"))
            throw new InvalidOperationException("PC calibration must use its own folder and capture hint.");
        Named<RadioButton>("AutomationTab").IsChecked=true;
        Named<Expander>("AdvancedTiming").IsExpanded=true;
        Save("settings-pc-advanced",874,523);
        if(Named<Button>("PcLessonButton") is not {Visibility:Visibility.Visible,IsEnabled:false})
            throw new InvalidOperationException("PC practice needs a connected PC.");
        if(Named<Border>("FastCaptureRow").Visibility!=Visibility.Collapsed)
            throw new InvalidOperationException("PC should not offer MuMu capture.");
        Named<Expander>("AdvancedTiming").IsExpanded=false;
        Named<RadioButton>("PlanNav").IsChecked=true;
        planner.ShowCharge();
        var beforePc=vm.Practice;
        vm.BattleMode="party";
        vm.BurstMs=1200;
        Save("charge-pc",1000,597);
        if(!((ComboBox)planner.FindName("ChargeTime")).IsEnabled || vm.CanStartBattle || !vm.CanAddStage ||
           !((Button)farmEditor.FindName("FarmAdd")).IsEnabled ||
           !vm.RoleHint.Contains("左键") || !vm.RoleHint.Contains("换人"))
            throw new InvalidOperationException("Offline PC must allow configuration without permitting a run.");
        vm.BattleMode=beforePc.Mode;
        vm.BurstMs=beforePc.BurstMs;
        Named<RadioButton>("DeviceNav").IsChecked=true;
        Named<RadioButton>("ConnectionTab").IsChecked=true;
        if(vm.AutoBoot || vm.AndroidIdle || Named<ComboBox>("PlatformPicker").SelectedIndex!=1 ||
           OnPage(Named<Button>("BootButton")) || vm.BoundPlayer(mainPlayer.Serial))
            throw new InvalidOperationException("PC selection still targets Android.");
        vm.SaveStartup(initialBoot with {Platform=2});
        if(vm.ExitTask.HasSettings || vm.PcDisplayRequest(true,true)!=null)
            throw new InvalidOperationException("Android must not receive PC display settings.");
        vm.DeviceAddress=mainPlayer.Serial;
        vm.DeviceName=mainPlayer.Name;
        vm.Online=true;
        vm.Phase=oldPhase;
        Named<TextBox>("Address").Text=mainPlayer.Serial;
        Named<ComboBox>("DevicePicker").ItemsSource=new Device[]{new(mainPlayer.Serial,mainPlayer.Name)};
        vm.Busy=true;
        Named<ComboBox>("DevicePicker").SelectedIndex=0;
        vm.Busy=false;
        Save("settings-adb",874,523);
        if(vm.AutoBoot || vm.IsPc || !vm.IsAdb || !vm.MatchesDevice(mainPlayer.Serial) || vm.MatchesDevice(pcSerial))
            throw new InvalidOperationException("Bad manual ADB platform.");
        vm.DeviceAddress=pcSerial;
        if(vm.MatchesDevice(pcSerial)) throw new InvalidOperationException("Stale PC connection on Android.");
        vm.DeviceAddress=mainPlayer.Serial;
        vm.SaveStartup(initialBoot);
        Named<RadioButton>("AutomationTab").IsChecked = true;
        Save("automation", 874, 523);
        if (!vm.AutoCheckUpdates || Named<CheckBox>("UpdateSwitch").IsChecked != true ||
            Named<Button>("ReleaseButton").Visibility != Visibility.Collapsed ||
            Named<Border>("UpdateNotesBox").Visibility != Visibility.Collapsed ||
            Named<Button>("UpdateNoticeButton").Visibility != Visibility.Collapsed)
            throw new InvalidOperationException("Incorrect initial update state.");
        UpdateChecks.Offline(vm.Updates);
        Named<ScrollViewer>("PreferencesScroll").ScrollToTop();
        Save("update-available", 874, 523);
        if (Named<Button>("ReleaseButton").Visibility != Visibility.Visible ||
            Named<Button>("ReleaseButton").Content?.ToString() != "立即更新" ||
            Named<Border>("UpdateNotesBox").Visibility != Visibility.Visible ||
            Named<Button>("UpdateNoticeButton").Visibility != Visibility.Visible ||
            Named<Button>("DirectPackageButton").Visibility != Visibility.Visible ||
            Named<Button>("CopyShaButton").Visibility != Visibility.Visible ||
            !Named<TextBlock>("UpdateStatus").Text.Contains("发现新版") ||
            !Named<TextBlock>("UpdateNotesText").Text.Contains("咖啡工坊"))
            throw new InvalidOperationException("New release details did not appear in preferences.");
        Named<Button>("DismissNoticeButton").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        window.Dispatcher.Invoke(() => { }, DispatcherPriority.ApplicationIdle);
        if (Named<Button>("UpdateNoticeButton").Visibility != Visibility.Collapsed ||
            Named<Border>("UpdateNotesBox").Visibility != Visibility.Visible)
            throw new InvalidOperationException("Dismissing titlebar notice hid settings update details.");
        Named<Button>("DismissNoticeButton").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        vm.AutoCheckUpdates=false;
        if (!vm.SaveSettings() || new Workspace().AutoCheckUpdates)
            throw new InvalidOperationException("Disabling automatic updates did not persist.");
        vm.AutoCheckUpdates=true;
        vm.SaveSettings();
        UpdateChecks.Reset(vm.Updates);
        Named<Expander>("AdvancedTiming").IsExpanded = true;
        Save("automation-advanced", 874, 523);
        var delay = Named<ComboBox>("PageDelay");
        if (!Equals(delay.SelectedItem, 12) || delay.ActualWidth < 100 || Named<Border>("FastCaptureRow").Visibility!=Visibility.Visible)
            throw new InvalidOperationException("Automation controls did not initialize.");
        var undo=Named<Button>("UndoTimingButton");
        var apply=Named<Button>("SaveTimingButton");
        vm.FastCapture=false;
        delay.SelectedItem=20;
        Save("timing-edited",874,523);
        if(!undo.IsEnabled || !apply.IsEnabled) throw new InvalidOperationException("Draft changes were missed.");
        undo.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if(!Equals(delay.SelectedItem,12) || apply.IsEnabled || undo.IsEnabled)
            throw new InvalidOperationException("Discard did not restore the previous timing.");
        delay.SelectedItem = 20;
        Named<ComboBox>("PollDelay").SelectedItem = 1000;
        if (vm.Draft.PageSeconds != 20 || vm.Timing.PageSeconds != 12 || !vm.ApplyTiming())
            throw new InvalidOperationException("Timing edit was not staged and persisted.");
        vm.ResetDraft();
        if (vm.Draft.PageSeconds != 12 || vm.Timing.PageSeconds != 20 || !vm.SaveSettings())
            throw new InvalidOperationException("Unapplied reset changed active settings.");
        var reloaded = new Workspace();
        if (reloaded.Timing.PageSeconds != 20 || reloaded.Draft.PollMs != 1000 || reloaded.FastCapture)
            throw new InvalidOperationException("Saved timing was lost on reload.");
        reloaded.ResetDraft();
        if (!reloaded.ApplyTiming() || new Workspace().FastCapture)
            throw new InvalidOperationException("Restoring timing changed MuMu capture preference.");
        if(window.FindName("ToggleClaimMail")!=null || window.FindName("SignEvents")!=null ||
           window.FindName("ToggleClaimSign")!=null || !vm.Options.ClaimEstate ||
           !vm.Options.ClaimMail || !vm.Options.ClaimSign)
            throw new InvalidOperationException("Free rewards still require a second switch.");
        foreach(var rewardTask in vm.Tasks.Where(t=>t.Id is "sign" or "mail" or "estate"))
        {
            rewardTask.Selected=true;
            if(!vm.QueueTasks.Contains(rewardTask.Id) || !vm.DailyQueue.Contains(rewardTask.Id))
                throw new InvalidOperationException("Selected reward was skipped.");
            rewardTask.Selected=false;
            if(vm.QueueTasks.Contains(rewardTask.Id) || vm.DailyQueue.Contains(rewardTask.Id) || vm.DailyBattleQueue.Contains(rewardTask.Id))
                throw new InvalidOperationException("Unselected reward remained in the queue.");
        }
        mail.Selected=true;
        var restart=Named<CheckBox>("ToggleUpdateRestart");
        if (restart.IsChecked!=true || !vm.RestartAfterUpdate)
            throw new InvalidOperationException("Update restart must default to enabled.");
        restart.IsChecked=false;
        vm.HoldMs = 80;
        vm.IntervalMs = 600;
        vm.Presses = 3;
        vm.AutoLaunch = false;
        vm.TimeoutIndex = 1;
        var saved = new Workspace();
        if (!saved.Options.ClaimMail || !saved.Options.ClaimSign || saved.Options.Events is not ["fortnight","opening"] ||
            saved.TimeoutSeconds != 60 || saved.QueueTasks.Contains("sign") || saved.DailyQueue.Contains("sign") ||
            saved.AutoLaunch || saved.RestartAfterUpdate || restart.IsEnabled ||
            saved.Practice != new PracticeSettings(3, 80, 600, Rounds:8) || saved.Timing.PageSeconds != 20)
            throw new InvalidOperationException("Automatic task preferences save/restore failed.");
        signTask.Selected=true;
        if (!vm.QueueTasks.Contains("sign") || !vm.DailyQueue.Contains("sign"))
            throw new InvalidOperationException("Sign-in did not follow the queue checkbox.");
        Named<RadioButton>("PlanNav").IsChecked = true;
        planner.ShowCatalog("growth");
        var growth = (Growth)planner.FindName("GrowthPage");
        Save("growth-empty");
        var snapshot = new GrowthSnapshot(vm.DeviceAddress, DateTime.Now.ToString("s"), "雾宁", "55/240", [
            new("stage", "资金筹集", "日常筹备", "盎司", 30, ""),
            new("stage", "实战锻炼", "日常筹备", "阅历提升材料", 30, ""),
            new("stage", "重力实验", "潜质探索", "潜质突破材料 · 重力", 30, ""),
            new("world", "采集区", "大世界", "前往采集区获取", null, ""),
            new("world", "狼人", "大世界", "击败「狼人」类敌人", null, ""),
            new("stage", "英雄的道路", "手法积累", "手法钻研材料 · 英雄", 30, ""),
            new("weekly", "告别与焚毁", "每周奖励", "手法钻研核心材料", 60, "3/3")
        ]);
        if (!vm.SetGrowth(snapshot) || vm.Weekly != "3/3" || vm.SetGrowth(snapshot with { Serial = "other" }))
            throw new InvalidOperationException("Goal not associated with its own device.");
        vm.ObserveEnergy("精力 55/240");
        vm.ScreenState = "培养目标 · 雾宁";
        vm.ObserveTarget(vm.ScreenState);
        vm.LiveDetail = "精力 55/240 · 资金筹集、实战锻炼";
        Save("growth");
        Save("growth-compact", 874, 523);
        ((RadioButton)growth.FindName("Stages")).IsChecked = true;
        if (vm.SourceRows.Length != 4) throw new InvalidOperationException("Source filters not applied.");
        Save("growth-filter", 874, 523);
        growth.ResetFilter();
        var requested = vm.Estimate.Requested;
        vm.ObserveTarget("培养目标 · 测试角色");
        vm.AddMaterial(snapshot.Sources[0]);
        if (vm.CanPlanGoal || !vm.GrowthNote.Contains("重新读取")) throw new InvalidOperationException("Old role accepted.");
        vm.ObserveTarget(vm.ScreenState);
        foreach (var source in snapshot.Sources.Skip(3).Where(s => s.Kind != "stage")) vm.AddMaterial(source);
        if (vm.Estimate.Requested != requested) throw new InvalidOperationException("Unexpected route in budget.");
        vm.AddMaterial(snapshot.Sources[2]);
        if (vm.Estimate.Requested != requested + 1 || vm.Estimate.Lines.Last().Price != 30)
            throw new InvalidOperationException("Could not plan a known cultivation source.");
        var readback = new Workspace { Online = true, DeviceAddress = vm.DeviceAddress };
        if (readback.TargetName != "雾宁" || readback.EnergyNumber != "55")
            throw new InvalidOperationException("Lost saved growth data.");
        readback.DeviceAddress = "another";
        if (readback.SourceRows.Length != 0 || readback.EnergyNumber != "—")
            throw new InvalidOperationException("Growth exposed on wrong device.");
        Named<RadioButton>("OverviewNav").IsChecked = true;
        Save("overview-growth");
        if (Environment.GetCommandLineArgs().Contains("--motion"))
            MotionPreview.Run(vm, output);
        EditTask(vm.WarrantTask);
        vm.ClaimWarrant=true;
        vm.ClaimLevels=true;
        if(vm.WarrantAction!="一键领取" || vm.Options.WithoutClaims() is not {ClaimLevels:false,ClaimWarrant:false})
            throw new InvalidOperationException("Inspections cannot collect either track.");
        if (vm.WarrantTask.Selected || vm.Options.WarrantTabs is not ["day","week","season"])
            throw new InvalidOperationException("Unexpected pass defaults.");
        Save("warrant-empty", 874, 523);
        var report = new WarrantSnapshot(vm.DeviceAddress, DateTime.Now.ToString("s"),
            "5", "600/1000", "3600/12000", "63天11小时", true, ["day","week","season"], [
                new("day", "登录游戏1次", "1/1", "已领取"),
                new("day", "消耗任意精力", "1/1", "已领取"),
                new("day", "累计获得2000点盎司", "2000/2000", "已领取"),
                new("day", "任意角色施放技能3次", "3/3", "已领取"),
                new("week", "累计登录游戏4天", "2/4", "进行中"),
                new("week", "赠送任意角色5次礼物", "1/5", "进行中"),
                new("week", "累计消耗200点空闲行程", "40/200", "进行中"),
                new("week", "累计消耗720点精力", "360/720", "进行中"),
                new("week", "累计领取3次房产证券", "3/3", "已领取"),
                new("week", "累计采集10个采集物", "10/10", "已领取"),
                new("season", "完成任务 · 重案追踪第四幕：到暗处去", "0/1", "进行中"),
                new("season", "通关5次咖啡工坊", "4/5", "进行中"),
                new("season", "通关5次红藤秘弈", "1/5", "进行中"),
                new("season", "累计消耗100000点盎司", "100000/100000", "已领取")
            ]);
        if (vm.SetWarrant(report with { Serial="other" }) || vm.SetWarrant(report with { Items=[] }) ||
            !vm.SetWarrant(report) || vm.Warrant?.Items.Count(r=>r.Tab=="day")!=4 || WarrantSnapshot.Ratio(report.Xp)!=60 || WarrantSnapshot.Ratio(report.Weekly)!=30)
            throw new InvalidOperationException("Pass snapshot validation or filtering failed.");
        vm.ScreenState="侦探行令 · 本期纪事";
        vm.LiveDetail="5 级 · 600/1000 · 本周 3600/12000";
        if(vm.DailyMeter!="4 / 4") throw new InvalidOperationException("No day meter.");
        var partialReport=report with {Items=report.Items.Skip(1).ToArray()};
        if(!vm.SetWarrant(partialReport) || vm.DailyMeter!="—" || vm.PassExtra=="已达标" ||
            DailyReceipt.From(partialReport,vm.DeviceAddress,"done")!=null ||
            DailyReceipt.From(report,"other","done")!=null ||
            DailyReceipt.From(report,vm.DeviceAddress,"failed")!=null ||
            DailyReceipt.From(report,vm.DeviceAddress,"satisfied") is not {Claimed:4,Energy:0} ||
            DailyReceipt.From(report,vm.DeviceAddress,"done") is not {Met:4,Claimed:4,Energy:30} ||
            !vm.SetWarrant(report)) throw new InvalidOperationException("Unverified daily receipt or incomplete day.");
        vm.CheckCalendar(DateTime.Now.AddDays(1));
        if(vm.DailyMeter!="—") throw new InvalidOperationException("Stale warrant treated as current.");
        vm.CheckCalendar(DateTime.Now);
        var dailyRecord=new Record(DateTime.Now.ToString("yyyy-MM-dd  HH:mm:ss"),vm.DeviceName,"已完成","02:01",[
            new("enter","进入游戏","已完成","已确认游戏画面","done"),
            new("mail","邮件奖励","无需领取","没有待领取附件","empty"),
            new("sign","活动签到","无需领取","两项活动今天均已领取","empty"),
            new("estate","地产收益","已完成","地产收益已核对 · 证券 +13,140 · 古董币 +438","done"),
            new("warrant","侦探行令","已完成","已检查 14 项纪事","done")],[],vm.DeviceAddress,vm.Options,"免费日常");
        vm.Records.Insert(0,dailyRecord);
        vm.UpdateTodayRows();
        if(vm.TodayCount!="2 / 2" || vm.WarrantTask.PlanState!="已检查" || vm.BattleTask.PlanState!="未启用")
            throw new InvalidOperationException("Today badge tracked a different device or ignored a single task.");
        var skippedRun=dailyRecord with { Steps=[
            dailyRecord.Steps[0], dailyRecord.Steps[1],
            new("sign","活动签到","未执行","奖励尚未开放","skip"),
            new("coffee","咖啡工坊","未执行","行程不足，需预留 20 点","skip"),
            new("exit","关闭游戏","已完成","游戏已关闭","done")
        ]};
        vm.Records.Insert(0,skippedRun);
        vm.UpdateTodayRows();
        if(vm.TodayCount!="1 / 2" || vm.Tasks.Single(t=>t.Id=="sign").PlanState!="已跳过" ||
           skippedRun.DisplayOutcome!="队列结束" || skippedRun.Steps[2].Pending ||
           !vm.ResultHint.Contains("完成 1 项，跳过 2 项") || !vm.ResultHint.Contains("行程不足"))
            throw new InvalidOperationException("Skipped tasks were counted as completed, lost their reason or hid behind an older run.");
        var allSkipped=skippedRun with {Steps=[skippedRun.Steps[0],..skippedRun.Steps[2..]]};
        if(allSkipped.DisplayOutcome!="已跳过" || !allSkipped.StepSummary.Contains("完成 0 项，跳过 2 项"))
            throw new InvalidOperationException("Legacy history hid a fully skipped queue behind successful enter/exit steps.");
        vm.Records[0]=skippedRun with {Steps=[new("sign","活动签到","未执行","","skip")]};
        vm.UpdateTodayRows();
        if(vm.TodayCount!="2 / 2" || !vm.Records[0].Steps[0].Unstarted)
            throw new InvalidOperationException("A step never reached by the runner overwrote a valid earlier result.");
        vm.Records[0]=skippedRun with {Steps=[new("sign","活动签到","需处理","领取结果未确认","manual")]};
        vm.UpdateTodayRows();
        if(vm.TodayCount!="1 / 2" || vm.Tasks.Single(t=>t.Id=="sign").PlanState!="需确认" ||
           vm.SuggestedAction!="查看原因")
            throw new InvalidOperationException("The daily index hid a pending receipt behind an earlier success.");
        vm.Records.RemoveAt(0);
        vm.UpdateTodayRows();
        vm.WarrantTask.Set("empty","暂无等级奖励");
        vm.Records[0]=dailyRecord with {Steps=[.. dailyRecord.Steps[..^1],
            new("warrant","侦探行令",vm.WarrantTask.State,vm.WarrantTask.Detail,vm.WarrantTask.Status)]};
        vm.UpdateTodayRows();
        if(vm.WarrantTask.State!="暂无可领" || vm.WarrantTask.PlanState!="暂无可领" || vm.PassState!="暂无可领")
            throw new InvalidOperationException("A completed collect with no rewards was presented as check only.");
        vm.WarrantTask.Set("clicked","侦探行令 · 已点击纪事一键收取");
        vm.Records[0]=dailyRecord with {Steps=[.. dailyRecord.Steps[..^1],
            new("warrant","侦探行令",vm.WarrantTask.State,vm.WarrantTask.Detail,vm.WarrantTask.Status,vm.WarrantTask.FinishedAt)]};
        vm.UpdateTodayRows();
        if(vm.WarrantTask.State!="已点击" || vm.WarrantTask.PlanState!="已点击" || vm.PassState!="已点击" ||
            vm.BriefClaimed!="—" || vm.PassExtra!="" || vm.Warrant!=report || vm.Records[0].Steps[^1].Pending)
            throw new InvalidOperationException("An aggregate click must not count an old snapshot as a new receipt.");
        vm.WarrantTask.Set("");
        vm.Records[0]=dailyRecord;
        vm.UpdateTodayRows();
        Named<RadioButton>("OverviewNav").IsChecked=true;
        Save("overview-today");
        var dayResult=dailyRecord with {Source="行令日常",Daily=DailyReceipt.From(report,vm.DeviceAddress,"done"),
            Steps=[.. dailyRecord.Steps[..^1], new("battle","自动战斗","已完成","单倍 1 局 · 消耗 30 精力 · 燃烧实验·二阶 · 击败 7/7","done"),
                new("warrant","侦探行令","已领取","当日达标 4/4 · 已领 4 项 · 行录 5 级","claimed")]};
        vm.Records.Insert(0,dayResult);
        vm.Changed();
        if(vm.ResultHint!="当日 4/4 · 已领 4 项 · 消耗 30 精力" ||
            JsonSerializer.Deserialize<Record>(JsonSerializer.Serialize(dayResult))?.Daily!=dayResult.Daily)
            throw new InvalidOperationException("Summary lost the run's own receipt.");
        var overview=Named<Overview>("OverviewPage");
        if(((Button)overview.FindName("DailyRun")).Tag as string!="runDaily" ||
            ((Button)overview.FindName("ReportTile")).Tag as string!="report" ||
            vm.LastHeading!="上次 · 行令日常" || vm.MainButton!="运行队列" ||
            vm.BattleTask.TodayDescription!=dayResult.Steps[^2].Detail)
            throw new InvalidOperationException("Daily shortcut, actual result or queue label missing.");
        vm.Records[0]=dayResult with {Source="日常清体力", Daily=null};
        vm.UpdateTodayRows();
        vm.Changed();
        if (vm.LastHeading!="上次 · 日常清体力" || vm.RecentRun?.Daily!=null)
            throw new InvalidOperationException("A planned daily was labeled as the retired single round.");
        Save("overview-daily",874,523);
        vm.Records.RemoveAt(0);
        vm.Changed();
        var availableRecord=dailyRecord with { Steps=[
            new("mail","邮件奖励","待领取","仅检查 · 发现领取入口，未领取","available"),
            new("sign","活动签到","已完成","仅检查 · 开幕签到可签，未领取","done"),
            new("estate","地产收益","已完成","证券 123 · 古董币 456 · 可领取，仅检查","done")
        ], Source="检查日常" };
        vm.Records.Insert(0,availableRecord);
        vm.UpdateTodayRows();
        vm.Changed();
        if(vm.TodayCount!="2 / 2" || vm.TodayAvailable!="2 项待领" ||
            vm.Tasks.Count(t=>t.PlanState=="待领取")!=3 || !vm.ResultHint.Contains("尚未领取"))
            throw new InvalidOperationException("A check-only run looked like a successful claim or a retry.");
        Save("overview-available",874,523);
        vm.Records.RemoveAt(0);
        vm.UpdateTodayRows();
        vm.Changed();
        if(vm.TodayAvailable!="") throw new InvalidOperationException("Cleared rewards remained due.");
        var stopped=mainPlayer with { Running=false, Serial="" };
        vm.Online=false;
        vm.SetPlayers([stopped,otherPlayer]);
        if(vm.TodayCount!="2 / 2" || vm.RecentRun!=dailyRecord || vm.DailyMeter!="4 / 4" || vm.EnergyNumber!="55" ||
           vm.MainButton!="启动并运行")
            throw new InvalidOperationException("Stopped instance lost history or allowed an unconnected action.");
        vm.SetPlayers([stopped with { Serial="different" }]);
        if(vm.TodayCount!="—" || vm.RecentRun!=null || vm.Warrant!=null || vm.EnergyNumber!="—")
            throw new InvalidOperationException("ADB serial mismatch must hide the cache.");
        vm.SetPlayers([otherPlayer]);
        if(vm.TodayCount!="—" || vm.RecentRun!=null || vm.Warrant!=null || vm.EnergyNumber!="—")
            throw new InvalidOperationException("Unbound instance exposed the cache.");
        vm.Online=true;
        vm.SetPlayers([mainPlayer,otherPlayer]);
        EditTask(vm.WarrantTask);
        Save("warrant");
        Save("warrant-compact",874,523);
        Named<RadioButton>("HomeNav").IsChecked=true;
        if(Named<ItemsControl>("SingleList")!=null || vm.OrderedTasks.Any(t=>!t.CanReorder) ||
           vm.OrderedTasks.Where(t=>t.IsActivity).Select(t=>t.Id).ToArray() is not ["gift","coffee"])
            throw new InvalidOperationException("Tasks must be available directly in the queue.");
        var beforeActivities=vm.SelectedQueue;
        var activities=vm.OrderedTasks.Where(t=>t.IsActivity).ToArray();
        foreach (var task in activities) task.Selected=true;
        vm.RoamTask.Selected=true;
        vm.MoveTask(activities[0],0);
        Save("queue-activities",874,523);
        var loadedQueue=new Workspace();
        if(vm.QueueRows.Length!=11 || !loadedQueue.QueueTasks.SequenceEqual(vm.QueueTasks) ||
           vm.QueueTasks.Where(id=>id is "gift" or "coffee" or "roam").ToArray() is not ["gift","roam","coffee"] ||
           vm.DailyBattleQueue.Intersect(new[]{"gift","coffee","roam"}).Any() ||
           Named<ScrollViewer>("QueueScroll").ScrollableHeight>0)
            throw new InvalidOperationException("Custom order, persisted selection or compact layout is wrong.");
        vm.RoamTask.Selected=false;
        foreach(var task in activities) task.Selected=false;
        vm.RestoreTaskOrder();
        frame.UpdateLayout();
        CheckQueueLayout();
        if(!beforeActivities.SequenceEqual(new Workspace().SelectedQueue))
            throw new InvalidOperationException("Deselection affected other queue entries.");
        EditTask(activities[0]);
        if(!vm.GiftPanel || window.FindName("GiftSlotPicker")!=null || window.FindName("StartActivity")!=null ||
           window.FindName("StagePicker")!=null || window.FindName("Keep")!=null)
            throw new InvalidOperationException("Obsolete activity settings are still visible.");
        Save("activity-gift",874,523);
        var store=Environment.GetEnvironmentVariable("MSA_DATA")!;
        var ledger=Path.Combine(store,"actions.jsonl");
        void AddActivity(string kind, string state, object before, object? after, string? progress, string message)
        {
            var task=report.Items.Single(m=>m.Guide?.Route==kind);
            var e=new ActivityEntry(kind,kind+"123",vm.DeviceAddress,DateTime.Now,state,
                new(task.Tab,task.Name,task.Progress),message,JsonSerializer.SerializeToElement(before),
                JsonSerializer.SerializeToElement(after),progress,null);
            File.AppendAllText(ledger,JsonSerializer.Serialize(e)+Environment.NewLine);
            vm.ApplyActivity(e);
        }
        var gifts=Named<ComboBox>("GiftPicker");
        var priority=Named<ComboBox>("GiftRarityPicker");
        if(priority.Items.Cast<TaskChoice>().Select(c=>(c.Id,c.Label)).ToArray() is not
               [("favorite","喜爱优先"),("purple","紫色优先"),("gold","金色优先")] ||
           priority.SelectedValue is not "purple")
            throw new InvalidOperationException("Gift priorities or their default changed.");
        if(gifts.Items.Count!=20 || Workspace.GiftChoices.Any(c=>c.Id=="灰姑娘") ||
           !new[]{"厄什栗","红蔷薇","法索","尔阁","梭闪","库拉蒂","雷可司","汀思黎","摩戈",""}.All(id=>Workspace.GiftChoices.Count(c=>c.Id==id)==1))
            throw new InvalidOperationException("Gift visitors must be unique characters, including Red Rose.");
        if(vm.GiftRecipient!="厄什栗") throw new InvalidOperationException("Default recipient must be the character.");
        File.WriteAllText(Path.Combine(store,"gift-recipient.json"),JsonSerializer.Serialize(new Dictionary<string,string>
            {["old-device"]="灰姑娘",["rose-device"]="红蔷薇"}));
        var migratedGift=new Workspace { Online=true, DeviceAddress="old-device" };
        if(migratedGift.GiftRecipient!="厄什栗") throw new InvalidOperationException("Legacy skin name not mapped.");
        migratedGift.DeviceAddress="rose-device";
        if(migratedGift.GiftRecipient!="红蔷薇") throw new InvalidOperationException("Lost saved Red Rose recipient.");
        gifts.SelectedIndex=1;
        if(vm.GiftRecipient!="馨西亚二世" ||
           new Workspace {Online=true,DeviceAddress=vm.DeviceAddress}.GiftRecipient!="馨西亚二世")
            throw new InvalidOperationException("Changing recipients retained consent or lost the chosen visitor.");
        vm.DeviceAddress="—";
        vm.Online=false;
        vm.SetPlayers([stopped,otherPlayer]);
        priority.SelectedValue="favorite";
        Save("activity-gift-offline",874,523);
        if(!gifts.IsEnabled || gifts.SelectedIndex!=1 || !priority.IsEnabled || priority.SelectedValue is not "favorite")
            throw new InvalidOperationException("Cannot choose a recipient or gift priority offline.");
        gifts.SelectedIndex=0;
        Named<RadioButton>("CoffeeNav").IsChecked=true;
        Save("coffee-independent",874,523);
        var keep=Named<ComboBox>("CoffeeKeep");
        if(Named<StackPanel>("PeakSettings").Visibility!=Visibility.Collapsed || !Named<Button>("ClearCoffee").IsEnabled ||
           Named<ItemsControl>("OrdinaryStageList").Items.Count!=7 ||
           Named<Grid>("CoffeePage").Visibility!=Visibility.Visible)
            throw new InvalidOperationException("Offline coffee page missing.");
        var coffeeTask=vm.Tasks.Single(t=>t.Id=="coffee");
        EditTask(coffeeTask);
        Save("coffee-peak-settings",874,523);
        if(!coffeeTask.HasSettings || !vm.CoffeePanel || !keep.IsEnabled ||
           Named<StackPanel>("PeakSettings").Visibility!=Visibility.Visible ||
           Named<Grid>("CoffeePage").Visibility!=Visibility.Collapsed || Named<RadioButton>("OptionsTab").IsChecked!=true)
            throw new InvalidOperationException("Peak settings should open offline from the queue gear.");
        keep.SelectedItem=20;
        vm.Busy=true;
        vm.Changed();
        vm.GiftRecipient="";
        vm.CoffeeReserve=10;
        if(gifts.IsEnabled || keep.IsEnabled || vm.GiftRecipient!="厄什栗" || vm.CoffeeReserve!=20)
            throw new InvalidOperationException("Busy options changed.");
        vm.Busy=false;
        vm.Changed();
        var offlineGift=new Workspace();
        offlineGift.SetPlayers([stopped,otherPlayer]);
        if(offlineGift.GiftRecipient!="厄什栗" || offlineGift.GiftRarity!="favorite" || offlineGift.CoffeeReserve!=20)
            throw new InvalidOperationException("Lost offline activity settings.");
        vm.DeviceAddress=mainPlayer.Serial;
        vm.SetPlayers([mainPlayer,otherPlayer]);
        vm.DeviceConnected();
        vm.Changed();
        var giftOptions=JsonSerializer.SerializeToElement(vm.ActivityOptions("gift"));
        var connectedGift=new Workspace {DeviceAddress=mainPlayer.Serial,Online=true};
        var queuedCoffee=JsonSerializer.SerializeToElement(vm.ActivityOptions("coffee"));
        if(giftOptions.GetProperty("count").GetInt32()!=3 || giftOptions.GetProperty("rarity").GetString()!="favorite" ||
           !giftOptions.GetProperty("fillDaily").GetBoolean() ||
           giftOptions.GetProperty("recipient").GetString()!="厄什栗" || connectedGift.GiftRecipient!="厄什栗" || connectedGift.GiftRarity!="favorite" ||
           connectedGift.CoffeeReserve!=20 || queuedCoffee.GetProperty("stage").GetString()!="peak" ||
           !queuedCoffee.GetProperty("autoPeak").GetBoolean() || queuedCoffee.GetProperty("reserve").GetInt32()!=20 ||
           !queuedCoffee.GetProperty("claimReward").GetBoolean())
            throw new InvalidOperationException("Invalid activity request after reconnecting.");
        connectedGift.DeviceAddress="another-device";
        if(connectedGift.CoffeeReserve!=0 || connectedGift.GiftRarity!="purple")
            throw new InvalidOperationException("Shared activity settings across devices.");
        Named<RadioButton>("HomeNav").IsChecked=true;
        AddActivity("gift","complete",new {item="大耳兔奶糖",person="馨西亚二世",today=11,limit=2,trust="0/500",cost=1,have=1},
            new {today=10,limit=1,trust="200/500"},"2/5","赠礼进度已核对");
        AddActivity("coffee","complete",new {item="入门指南",cost=4,have=300},new {have=300},"5/5","营业进度已核对");
        vm.RefreshActivities();
        if(vm.ResourceRows.Length!=7 ||
           vm.ResourceRows.Single(x=>x.Name=="空闲行程").Delta!="0" || vm.ResourceRows.Single(x=>x.Evidence=="推算").After!="0")
            throw new InvalidOperationException("Unexpected resource amount.");
        var baseLedger=File.ReadAllBytes(ledger);
        var pixels=new byte[40*40*3];
        for(int pixel=0;pixel<pixels.Length;pixel+=3)
        {
            pixels[pixel]=(byte)(pixel/120*6);
            pixels[pixel+1]=111;
            pixels[pixel+2]=155;
        }
        var reward=new ActivityEntry("free","item",vm.DeviceAddress,DateTime.Now.AddSeconds(3),"complete",
            new("mail","邮件附件",""),"收到一件物品",JsonSerializer.SerializeToElement(new {item="邮件附件"}),
            JsonSerializer.SerializeToElement(new {confirmed=true}),null,null,
            Drops:[1],Icon:Convert.ToBase64String(pixels));
        void CheckIcon(ActivityEntry value,bool expected)
        {
            File.WriteAllBytes(ledger,baseLedger);
            File.AppendAllText(ledger,JsonSerializer.Serialize(value)+Environment.NewLine);
            vm.RefreshActivities();
            var change=vm.ResourceRows.Single(x=>x.Source=="邮件");
            if(change.Delta!="×1" || (change.Thumbnail is {PixelWidth:40,PixelHeight:40,IsFrozen:true})!=expected)
                throw new InvalidOperationException("Bad reward thumbnail or count.");
        }
        CheckIcon(reward with {Icon=null},false);
        CheckIcon(reward with {Icon="file:///never-read-this"},false);
        CheckIcon(reward with {Icon=new string('%',6400)},false);
        CheckIcon(reward,true);
        vm.ResourcePeriod=1;
        vm.ResourceSource=Array.IndexOf(vm.ResourceSources,"邮件");
        if(vm.VisibleResources is not [{Delta:"×1"}] || vm.DailyLoot?.Contains("邮件 · 收到 1 次")!=true)
            throw new InvalidOperationException("Mail receipt not present in today's totals.");
        vm.CheckCalendar(DateTime.Now.AddDays(1));
        if(vm.VisibleResources.Length>0 || vm.DailyLoot!=null)
            throw new InvalidOperationException("Previous day leaked into current resource summary.");
        vm.ResourcePeriod=2;
        if(vm.VisibleResources.Length!=1) throw new InvalidOperationException("Seven-day filter lost receipt.");
        vm.CheckCalendar(DateTime.Now.AddDays(7));
        if(vm.VisibleResources.Length!=0) throw new InvalidOperationException("Seven-day filter retained expired rows.");
        vm.CheckCalendar(DateTime.Now);
        vm.ResourcePeriod=0;
        vm.ResourceSource=0;
        vm.Changed();
        Save("resource-preview",874,523);
        // One queue can span two dates and other entries may have the same
        // timestamp. Its receipts must be joined only by device and event id.
        var when=DateTime.Now;
        var income=new ActivityEntry("estate","bonds",vm.DeviceAddress,when,"complete",
            new("estate","地产收益",""),"收益已核实",
            JsonSerializer.SerializeToElement(new {item="地产收益",bonds=54800,coins=11290}),
            JsonSerializer.SerializeToElement(new {bonds=58020,coins=11363}),null,null);
        var payout=new ActivityEntry("battle","burn",vm.DeviceAddress,when,"complete",
            new("battle","燃烧实验·二阶",""),"领取单倍，核对余额",
            JsonSerializer.SerializeToElement(new {item="燃烧实验·二阶",have="85/240",cost=30}),
            JsonSerializer.SerializeToElement(new {have="56/240"}),"7/7",null,
            Loot:new(){["潜质突破材料 · 燃烧"]=2,["盎司"]=2300,["声望"]=150},Matched:true,Receipt:true,Claim:"single");
        void WriteEvent(ActivityEntry value)
        {
            File.AppendAllText(ledger,JsonSerializer.Serialize(value)+Environment.NewLine);
            vm.ApplyActivity(value);
        }
        var beforePending=File.ReadAllBytes(ledger);
        var blank=JsonSerializer.SerializeToElement<object?>(null);
        if((payout with {Matched=null}).NeedsReview)
            throw new InvalidOperationException("Legacy receipts without a matched flag cannot be reviewed as explicit mismatches.");
        WriteEvent(payout with {Matched=false,ClaimAt=when});
        WriteEvent(income with {State="pending",After=blank});
        var dueReview=vm.PendingReviews.Single(e=>e.Kind=="estate");
        var battleReview=vm.PendingReviews.Single(e=>e.Kind=="battle");
        vm.Busy=true;
        if(vm.ShowReviews || vm.ReviewRequest(dueReview)!=null || vm.ReviewRequest(battleReview,archive:true)!=null)
            throw new InvalidOperationException("A running worker permitted an overlapping review.");
        vm.Busy=false;
        var checkRequest=JsonSerializer.SerializeToElement(vm.ReviewRequest(dueReview));
        Save("pending-review",874,523);
        if(!OnPage(Named<Button>("ReviewPending")))
            throw new InvalidOperationException("A pending action has no visible recovery control.");
        if(!vm.ShowReviews || vm.PendingReviews.Length!=2 ||
           checkRequest.GetProperty("mode").GetString()!="check" ||
           checkRequest.GetProperty("token").GetString()!="bonds" ||
           checkRequest.GetProperty("serial").GetString()!=vm.DeviceAddress ||
           checkRequest.GetProperty("mission").GetProperty("tab").GetString()!="estate" ||
           vm.ReviewRequest(dueReview with {Serial="other"})!=null ||
           vm.ReviewRequest(dueReview with {Id="old"})!=null)
            throw new InvalidOperationException("A review lost its original device, operation or mission.");
        var archiveRequest=JsonSerializer.SerializeToElement(vm.ReviewRequest(battleReview,archive:true));
        if(!battleReview.CanArchiveUnverified || dueReview.CanArchiveUnverified ||
           JsonSerializer.SerializeToElement(vm.ReviewRequest(battleReview)).GetProperty("mode").GetString()!="check" ||
           archiveRequest.GetProperty("mode").GetString()!="archive" ||
           archiveRequest.GetProperty("serial").GetString()!=vm.DeviceAddress ||
           archiveRequest.GetProperty("token").GetString()!=battleReview.Id ||
           archiveRequest.GetProperty("mission").GetProperty("name").GetString()!=battleReview.Task.Name ||
           vm.ReviewRequest(dueReview,archive:true)!=null ||
           vm.ReviewRequest(battleReview with {Serial="other"},archive:true)!=null ||
           vm.ReviewRequest(battleReview with {Id="outdated"},archive:true)!=null ||
           vm.ReviewRequest(battleReview with {Claim="double"},archive:true)!=null ||
           vm.ReviewRequest(battleReview with {Matched=null},archive:true)!=null ||
           (battleReview with {State="verified",Matched=null}).CanArchiveUnverified)
            throw new InvalidOperationException("Archive must be explicit and bound to a matching unresolved operation.");
        if(warrantPage.FindName("ReviewResource")!=null || warrantPage.FindName("ArchiveResource")!=null ||
           vm.ResourceRows.Any(row=>row.ActionId is "bonds" or "burn"))
            throw new InvalidOperationException("An unfinished action exposed a receipt or a review prompt.");
        WriteEvent(payout with {Matched=false,Settlement="result",After=blank});
        if(vm.PendingReviews.Any(e=>e.Kind=="battle") || vm.ResourceRows.Any(r=>r.ActionId=="burn"))
            throw new InvalidOperationException("Live events should update IDs without reloading disk history.");
        if(vm.ReviewRequest(battleReview,archive:true)!=null)
            throw new InvalidOperationException("A settled battle still allowed archiving from a stale menu.");
        vm.RefreshActivities();
        if(vm.ResourceRows.Single(r=>r.ActionId=="burn" && r.Name.StartsWith("精力")) is not {After:"—",Delta:"-30"} ||
           vm.BriefBattles!="1 局" || vm.BriefSpent!="30 点")
            throw new InvalidOperationException("Result screen should count once without inventing a balance.");
        WriteEvent(dueReview with {State="expired",Message="原记录已过期"});
        vm.RefreshActivities();
        if(vm.ShowReviews || !vm.ReviewResult(dueReview,"manual","过期").Contains("未核实") ||
           vm.ResourceRows.Any(r=>r.ActionId==dueReview.Id))
            throw new InvalidOperationException("Expired actions must be shown as unverified and excluded from income.");
        var levelReview=income with {Kind="level",Id="old-level",State="pending",Task=new("level","行录等级奖励",""),After=blank};
        WriteEvent(levelReview);
        if(!levelReview.CanArchiveUnverified ||
           JsonSerializer.SerializeToElement(vm.ReviewRequest(levelReview)).GetProperty("mode").GetString()!="check" ||
           JsonSerializer.SerializeToElement(vm.ReviewRequest(levelReview,archive:true)).GetProperty("mode").GetString()!="archive" ||
           vm.ReviewRequest(levelReview with {Task=new("level","其他奖励","")},archive:true)!=null)
            throw new InvalidOperationException("A level review was archived by default or lost its mission.");
        WriteEvent(levelReview with {State="expired",Message="手动归档"});
        if(vm.ReviewRequest(levelReview,archive:true)!=null || vm.ShowReviews ||
           !vm.ReviewResult(levelReview,"done","",archive:true).Contains("已归档为未核实") ||
           vm.ResourceRows.Any(r=>r.ActionId==levelReview.Id))
            throw new InvalidOperationException("A manually archived record reported income or remained actionable.");
        var resetAt=Workspace.GameDayStart(DateTime.Now);
        var oldSeason=levelReview with {Kind="warrant",Id="old-season",At=resetAt.AddSeconds(-1),
            Task=new("warrant","本期纪事","1/1"),Before=JsonSerializer.SerializeToElement(new {tab="season",window="season"})};
        WriteEvent(oldSeason);
        if(!oldSeason.CanArchiveUnverified || (oldSeason with {At=resetAt}).CanArchiveUnverified ||
           (oldSeason with {SubmittedAt=resetAt}).CanArchiveUnverified ||
           !(oldSeason with {At=resetAt,SubmittedAt=oldSeason.At}).CanArchiveUnverified ||
           (oldSeason with {State="verified"}).CanArchiveUnverified ||
           (oldSeason with {Before=JsonSerializer.SerializeToElement(new {tab="season"})}).CanArchiveUnverified ||
           (oldSeason with {Before=JsonSerializer.SerializeToElement(new {tab="week"})}).CanArchiveUnverified ||
           (oldSeason with {Before=JsonSerializer.SerializeToElement(new {tab="day"})}).CanArchiveUnverified ||
           (oldSeason with {Before=blank}).CanArchiveUnverified ||
           JsonSerializer.SerializeToElement(vm.ReviewRequest(oldSeason)).GetProperty("mode").GetString()!="check" ||
           JsonSerializer.SerializeToElement(vm.ReviewRequest(oldSeason,archive:true)).GetProperty("mode").GetString()!="archive")
            throw new InvalidOperationException("Only an explicitly selected pending season warrant from an earlier game day can be archived.");
        WriteEvent(oldSeason with {Before=JsonSerializer.SerializeToElement(new {tab="week"})});
        if(vm.ReviewRequest(oldSeason,archive:true)!=null)
            throw new InvalidOperationException("A stale season menu archived a different warrant.");
        File.WriteAllBytes(ledger,beforePending);
        vm.RefreshActivities();
        WriteEvent(payout with {Id="another",Loot=new(){["盎司"]=1600}});
        vm.BeginRecord();
        WriteEvent(income with {State="preview"});
        WriteEvent(income with {State="pending"});
        WriteEvent(income);
        WriteEvent(reward with {Id="unrelated",Serial="other"});
        WriteEvent(payout with {State="preview"});
        WriteEvent(payout with {State="pending"});
        WriteEvent(payout);
        vm.RefreshActivities();
        if(vm.ShowReviews || vm.ReviewRequest(dueReview)!=null)
            throw new InvalidOperationException("A settled action was offered for review.");
        vm.AllTasks.Single(t=>t.Id=="estate").Set("done","地产收益已核对 · 证券 +3,220 · 古董币 +73");
        vm.BattleTask.Set("done","单倍 1 局 · 消耗 30 精力 · 燃烧实验·二阶 · 击败 7/7");
        void SaveRecord(string[] tasks, string source)
        {
            if (!vm.SaveRecordAsync("已完成", tasks, vm.Options, source).GetAwaiter().GetResult())
                throw new InvalidOperationException("Failed to persist run history.");
        }
        SaveRecord(["estate","battle"], "运行队列");
        var savedRun=vm.RecentRun!;
        if(savedRun.ActionIds is not {Length:2} || !savedRun.HasResources ||
           vm.FilterRun(savedRun with { Serial="other" }) || vm.FilterRun(savedRun with { ActionIds=null }))
            throw new InvalidOperationException("Wrong receipt scope or legacy history guessed.");
        Named<RadioButton>("HomeNav").IsChecked=true;
        Named<RadioButton>("ResultTab").IsChecked=true;
        if(window.FindName("RecentResources")!=null || !vm.FilterRun(savedRun))
            throw new InvalidOperationException("Receipt action should be absent, local history preserved.");
        if(!vm.HasRunFilter || vm.ShowResourcePeriod || vm.VisibleResources.Length!=6 ||
           vm.VisibleResources.Any(x=>x.ActionId!="burn" && x.ActionId!="bonds") ||
           vm.ResourceSummary?.Contains("2,300")!=true || !vm.ResourceHint.Contains("30 精力") ||
           vm.VisibleResources.Single(x=>x.Name.StartsWith("精力")).Delta!="-29")
            throw new InvalidOperationException("This run's verified spending or net changes are incorrect.");
        vm.ResourceSource=Array.IndexOf(vm.ResourceSources,"地产");
        vm.CheckCalendar(when.AddDays(1));
        if(vm.VisibleResources.Length!=2 || !vm.ResourceHint.Contains("30 精力") || vm.DailyLoot!=null)
            throw new InvalidOperationException("Scoped receipts changed with the day or type filter.");
        vm.CheckCalendar(when);
        vm.ClearRunFilter();
        if(vm.HasRunFilter || vm.ResourceSource!=0 || vm.VisibleResources.Length!=vm.ResourceRows.Length)
            throw new InvalidOperationException("Could not clear the receipt filter.");
        var stoppedBattle=savedRun with {Source="单次挑战",ActionIds=["burn"],Outcome="需处理",
            Date=when.ToString("s"),Steps=[new("battle","自动战斗","需处理","等待战斗标志","manual",when)]};
        vm.Records.Insert(0,dailyRecord);
        vm.Records.Insert(0,stoppedBattle);
        vm.SetWarrant(report);
        vm.UpdateTodayRows();
        if(vm.BattleTask.PlanState!="需确认" || !vm.ResultHint.Contains("等待战斗标志") ||
           vm.RecentRun!.Steps[0].State!="需处理" || vm.BriefClaimed!="4 项" ||
           vm.BriefBattles!="2 局" || vm.BriefSpent!="60 点" || !vm.BriefTotals.Any(t=>t is {Name:"盎司",Value:"+3,900"}))
            throw new InvalidOperationException($"Incorrect daily report · {vm.BattleTask.PlanState} {vm.ResultHint} {vm.BriefClaimed} {vm.BriefBattles} {vm.BriefSpent} {vm.DailyLoot}");
        SaveBrief(vm,"today-report");
        foreach(var unmatched in new[]{stoppedBattle with {ActionIds=["foreign"]},stoppedBattle with {Source="运行队列"},
            stoppedBattle with {ActionIds=["burn","another"]}, stoppedBattle with {Date=when.AddMinutes(3).ToString("s")}})
        {
            vm.Records[0]=unmatched;
            vm.UpdateTodayRows();
            if(vm.BattleTask.PlanState!="需确认") throw new InvalidOperationException("Unrelated or partial battle cleared an unresolved result.");
        }
        vm.CheckCalendar(when.AddDays(1));
        if(vm.BriefBattles!="0 局" || vm.BriefSpent!="0 点" || vm.BriefClaimed!="—")
            throw new InvalidOperationException("Brief crosses server days.");
        vm.CheckCalendar(when);
        vm.Records.RemoveAt(0);
        vm.Records.RemoveAt(0);
        vm.UpdateTodayRows();
        var readRun=new Workspace { Online=true,DeviceAddress=vm.DeviceAddress };
        if(readRun.RecentRun is not {} reloadedRun || !readRun.FilterRun(reloadedRun) || readRun.VisibleResources.Length!=6)
            throw new InvalidOperationException("Receipt link did not survive restart.");
        vm.BeginRecord();
        vm.ApplyActivity(income);
        vm.ApplyActivity(payout);
        SaveRecord(["enter"], "检查日常");
        if(vm.RecentRun?.HasResources!=false) throw new InvalidOperationException("Previous action ids leaked.");
        vm.BeginRecord();
        vm.ApplyActivity(reward);
        SaveRecord(["mail"], "免费日常");
        if(vm.RecentRun?.ActionIds is not ["item"]) throw new InvalidOperationException("Missing direct item receipt.");
        var roamReceipt=reward with {Id="activity20", Task=new("roam_gift_20","城中漫游",""), Drops=[20,5,5,600],
            Before=JsonSerializer.SerializeToElement(new {item="城中漫游"}), Icon=null};
        File.AppendAllText(ledger,JsonSerializer.Serialize(roamReceipt)+Environment.NewLine);
        vm.BeginRecord();
        vm.ApplyActivity(roamReceipt);
        vm.ApplyActivity(roamReceipt with {Id="old", Task=new("previous","上次奖励","")});
        vm.ApplyActivity(roamReceipt with {Id="other", Serial="other"});
        vm.ApplyActivity(roamReceipt with {Id="unknown", Task=new("roam_gift_999","未知","")});
        SaveRecord(["roam"], "运行队列");
        if(vm.RecentRun is not { ActionIds:["activity20"] } cityRun || !vm.FilterRun(cityRun) ||
           vm.VisibleResources.Length!=4 || vm.VisibleResources.Any(r=>r.Source!="漫游"))
            throw new InvalidOperationException("Stroll rewards must be attached to exactly their own run.");
        vm.ResourceSource=Array.IndexOf(vm.ResourceSources,"漫游");
        if(vm.ResourceSource==0 || vm.VisibleResources.Length!=4)
            throw new InvalidOperationException("Missing city stroll filter.");
        vm.ClearRunFilter();
        File.WriteAllBytes(ledger,baseLedger);
        vm.RefreshActivities();
        var measured = new ActivityEntry("battle","trial",vm.DeviceAddress,DateTime.Now.AddSeconds(2),"complete",
            new("battle","实战锻炼·二阶",""),"核对余额",
            JsonSerializer.SerializeToElement(new {item="实战锻炼·二阶",have="100/240",cost=60}),
            JsonSerializer.SerializeToElement(new {have="40/240"}),null,null);
        File.AppendAllText(ledger,JsonSerializer.Serialize(measured)+Environment.NewLine);
        var restored=new Workspace { DeviceAddress=vm.DeviceAddress, Online=true };
        if(restored.EnergyNumber!="40" || restored.Projected is not { Singles:1,Spent:30,Left:10 })
            throw new InvalidOperationException("Most recent settled balance did not drive the next plan.");
        restored.DeviceAddress="other";
        if(restored.EnergyNumber!="—") throw new InvalidOperationException("Balance leaked to another device.");
        restored.Online=false;
        restored.SetPlayers([stopped]);
        if(restored.EnergyNumber!="40" || restored.ResourceRows.Length==0 || restored.Projected?.Spent!=30)
            throw new InvalidOperationException("Bound instance should retain the last settled balance when offline.");
        restored.SetPlayers([otherPlayer]);
        if(restored.ResourceRows.Length>0 || restored.EnergyNumber!="—")
            throw new InvalidOperationException("Resource changes leaked to unbound emulator.");
        File.WriteAllBytes(ledger,baseLedger);
        // Optional offline replay, with a read-only source and an isolated copy for the test.
        if(Environment.GetEnvironmentVariable("MSA_LAYOUT_REPLAY") is string replay)
        {
            var original=File.ReadAllBytes(ledger);
            var sample=JsonSerializer.Deserialize<Dictionary<string,WarrantSnapshot>>(
                File.ReadAllText(Path.Combine(replay,"warrants.json")),Workspace.JsonOptions)![vm.DeviceAddress];
            File.Copy(Path.Combine(replay,"actions.jsonl"),ledger,true);
            vm.RefreshActivities();
            if (!vm.SetWarrant(sample) || vm.ResourceRows.Length==0)
                throw new InvalidOperationException("Could not read the replay journal.");
            Save("local-ledger",1010,752);
            Console.WriteLine($"Replayed {vm.ResourceRows.Length} resource rows, {vm.ResourceRows.Count(r=>r.Evidence=="推算")} inferred.");
            File.WriteAllBytes(ledger,original);
            vm.SetWarrant(report);
            vm.RefreshActivities();
        }
        vm.ClaimWarrant=false;
        var passReader = new Workspace { Online=true, DeviceAddress=vm.DeviceAddress };
        if (passReader.Options.WarrantTabs is not [] || passReader.Warrant?.Items.Length!=report.Items.Length)
            throw new InvalidOperationException("Pass selections and report must survive a restart.");
        if (passReader.ResourceRows.Length!=7) throw new InvalidOperationException("Lost ledger on restart.");
        passReader.DeviceAddress="other";
        if (passReader.Warrant!=null || passReader.ResourceRows.Length!=0)
            throw new InvalidOperationException("Pass report exposed on wrong device.");
        vm.ClaimWarrant=true;
        PlanningChecks.Run(vm);
        FarmChecks.Run(store);
        PlanningChecks.CheckLegacyPreview();
        var oldDaily = new TimerPlan(Guid.NewGuid(), "device", true, 9, 0, Enum.GetValues<DayOfWeek>(),
            ["enter","mail","sign","estate","battle","warrant"], true,
            Battle:vm.SingleBattle, Version:4, DailyStage:"燃烧实验");
        File.WriteAllText(Path.Combine(store,"schedule.json"),JsonSerializer.Serialize(oldDaily));
        File.WriteAllText(Path.Combine(store,"settings.json"),JsonSerializer.Serialize(
            new Settings(true,2,["enter","mail","estate","warrant"])));
        var freeTimer = new Workspace();
        freeTimer.Online=true;
        freeTimer.DeviceAddress="device";
        var oldRun=freeTimer.TakeDue(oldDaily.MigrateLegacyDaily().After(DateTime.Now)!.Value);
        if (!freeTimer.TimerEnabled || oldRun is not {Battle:null, Plan.UseClaims:true, Tasks:["enter","mail","estate","warrant"]} ||
            !freeTimer.TimerInfo.Contains("移除战斗"))
            throw new InvalidOperationException("Retired one-round timer was not migrated to free tasks only.");
        var legacy = new TimerPlan(Guid.NewGuid(), "device", true, 9, 0,
            Enum.GetValues<DayOfWeek>(), ["enter","sign","dungeon"],false);
        File.WriteAllText(Path.Combine(store,"schedule.json"),JsonSerializer.Serialize(legacy));
        File.WriteAllText(Path.Combine(store,"settings.json"),
            """{"AutoLaunch":true,"Monitor":false,"TimeoutIndex":2,"Selected":["enter","mail","dungeon"],"Options":{"claim_mail":true,"events":["opening"],"groups":["daily"]},"Practice":{"mode":"basic","reward":"double"}}""");
        var migrated = new Workspace();
        if (migrated.ClaimLevels || migrated.ClaimWarrant || !migrated.RestartAfterUpdate || migrated.Tasks.Where(t=>t.Selected).Select(t=>t.Id).ToArray() is not ["enter","mail"] ||
            !migrated.Options.ClaimSign || !migrated.TimerEnabled || !migrated.TimerScope.Contains("无已勾选") || migrated.TimerScope.Contains("邮件奖励") ||
            migrated.Practice is not { Mode:"basic", Reward:"auto", Rounds:8 } || migrated.Options.Events is not ["fortnight","opening"])
            throw new InvalidOperationException("Legacy settings enabled combat or lost unrelated preferences.");
        migrated.Online=true;
        migrated.DeviceAddress="device";
        var signDue=(legacy with {Tasks=["enter","sign"]}).After(DateTime.Now)!.Value;
        if (migrated.TakeDue(signDue) != null ||
            !migrated.TimerResult.Contains("没有已勾选"))
            throw new InvalidOperationException("A disabled legacy sign-only timer still attempted to run.");
        var oldOrder = new Settings(true,2,["enter","gift","mail"],TaskOrder:["gift","mail","mail","unused","sign","estate","battle","warrant"]);
        File.WriteAllText(Path.Combine(store,"settings.json"),JsonSerializer.Serialize(oldOrder));
        var upgradedQueue=new Workspace();
        if (upgradedQueue.TaskOrder is not ["gift","mail","sign","estate","battle","warrant","roam","coffee"] ||
            upgradedQueue.SelectedQueue is not ["enter","gift","mail"])
            throw new InvalidOperationException("Upgrading an existing order lost selections or duplicated tasks.");
        migrated.BattleTask.Selected=true;
        migrated.BattleCapIndex=9;
        if (!migrated.SaveSettings() || new Workspace() is not { BattleTask.Selected: true, Practice.Rounds: 3, BattleReward: "auto" })
            throw new InvalidOperationException("Queue combat settings did not survive a restart.");
        if (Environment.GetEnvironmentVariable("MSA_LAYOUT_REPLAY") is string from)
        {
            foreach (var filename in new[]{"settings.json","history.json","warrants.json","actions.jsonl","dungeons.json","growth.json"})
                if (File.Exists(Path.Combine(from,filename))) File.Copy(Path.Combine(from,filename),Path.Combine(store,filename),true);
            var reading=new Workspace { Online=true, DeviceAddress=vm.DeviceAddress, DeviceName=vm.DeviceName };
            reading.UpdateTodayRows();
            SaveBrief(reading,"local-brief");
            Console.WriteLine($"Brief · {reading.BriefClaimed} · {reading.BriefBattles} · {reading.BriefSpent} · {reading.BattleTask.PlanState}");
            Console.WriteLine($"Local copy · history {reading.Records.Count} · pass {reading.Warrant?.Items.Length} · " +
                $"queue {string.Join(',',reading.SelectedQueue)} · energy {reading.EnergyNumber} · today {reading.TodayCount} · {reading.Practice.Summary}");
            if(reading.NextBattle.Refill!=(reading.StabilizerMode!=0)) throw new InvalidOperationException("Saved stabilizer setting mismatch.");
        }
        DiagnosticsChecks.Run();
        DiagnosticsChecks.RunUi(window, frame, vm, (name, w, h) => Save(name, w, h));
        // The window has no live device. A disabled warrant must finish
        // locally before the normal connection check or any launch attempt.
        vm.SetPlayers([]);
        vm.Online=true;
        vm.DeviceAddress=vm.IsPc ? "pc-cn-0123456789abcdef" : "offline-warrant";
        vm.ClaimWarrant=vm.ClaimLevels=false;
        foreach(var row in vm.QueueRows) row.Selected=row.Id is "enter" or "warrant" or "exit";
        var runInactive=typeof(MainWindow).GetMethod("RunQueue",flags)!.CreateDelegate<Func<Task>>(window);
        SynchronizationContext.SetSynchronizationContext(new DispatcherSynchronizationContext(window.Dispatcher));
        UiLoadChecks.Drain(runInactive());
        if(vm.Records[0] is not {Outcome:"已跳过",Steps:[{Key:"enter",Unstarted:true},
            {Key:"warrant",Skipped:true},{Key:"exit",Unstarted:true}]} ||
            vm.Records[0].Serial!=vm.DeviceAddress || !vm.Phase.Contains("未开启行令领取"))
            throw new InvalidOperationException("An inactive warrant-only queue reached startup or lost its skip receipt.");
        Console.WriteLine("Offline layout, plan, retry and schedule checks passed.");
    }
}
