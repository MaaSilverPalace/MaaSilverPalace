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
        var app = new App();
        Application.LoadComponent(app, new Uri("/MSA;component/App.xaml", UriKind.Relative));
        if (app.StartupUri != null) throw new InvalidOperationException("Unexpected startup window.");
        if(Environment.GetEnvironmentVariable("MSA_DIALOG_TEST")=="1")
        {
            DialogChecks.CheckModal();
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
            if(route!="resources") throw new InvalidOperationException("Brief details went to a different view.");
        }

        vm.DeviceName = "MuMu 安卓设备 1";
        vm.DeviceAddress = "127.0.0.1:16416";
        vm.Online = true;
        vm.Phase = "设备就绪  ·  前台运行";
        vm.ScreenState = "历练 · 重案回顾";
        vm.LiveTime = "已持续 00:02:38";
        vm.LiveDetail = "精力 204/240";
        vm.LiveColor = "#21906E";
        vm.Logs.Add(new("09:20:01", "MSA 已启动，正在检测安卓设备", "#667993"));
        vm.Logs.Add(new("09:20:02", "已连接 MuMu 安卓设备 1 · Android 15", "#228465"));
        vm.Logs.Add(new("09:20:02", "检测到《白银之城》国服 v1.0.0.0", "#228465"));
        vm.Logs.Add(new("09:20:03", "游戏前台运行，可开始运行", "#667993"));
        vm.Logs.Add(new("09:20:05", "历练 · 重案回顾 · 精力 204/240", "#667993"));
        vm.Foreground = "前台运行";
        vm.ObserveEnergy("精力 204/240");
        Save("overview-new");
        Named<RadioButton>("HomeNav").IsChecked = true;
        Save("home");
        Save("home-large", scale: 1.5);
        Save("wide", 1184, 680);
        if (window.Width != 1016 || window.Height != 636 ||
            Named<ColumnDefinition>("SidebarWidth").ActualWidth != 136 ||
            Named<ColumnDefinition>("QueueWidth").ActualWidth != 276)
            throw new InvalidOperationException("Unexpected window or left column sizes.");
        var taskList = Named<ItemsControl>("TaskList");
        var container = (ContentPresenter)taskList.ItemContainerGenerator.ContainerFromIndex(0);
        var gear = (Button)taskList.ItemTemplate.FindName("TaskGear", container);
        gear.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if (Named<RadioButton>("OptionsTab").IsChecked != true || vm.Editing.Id != "mail")
            throw new InvalidOperationException("Gear did not open its own options.");
        var picker = Named<ComboBox>("TaskPicker");
        foreach (var task in vm.ConfigurableTasks)
        {
            picker.SelectedItem = task;
            Save("task-" + task.Id);
            if (vm.Editing != task || Named<ScrollViewer>("TaskOptionsPanel").ScrollableHeight > 0)
                throw new InvalidOperationException($"Cannot display {task.Id} settings.");
        }
        var planner = Named<Plans>("PlansPage");
        Named<RadioButton>("PlanNav").IsChecked = true;
        planner.ShowCharge();
        Save("farm-empty");
        var farmEditor = (FarmPlanner)planner.FindName("FarmEditor");
        if (farmEditor.ActualHeight < 120)
            throw new InvalidOperationException("Missing farm planner in unified stamina plan.");
        vm.BattleTask.Selected = true;
        vm.BattleRounds = 8;
        vm.AddFarm(vm.FarmStages.Single(s => s.Name == "实战锻炼"), 4);
        vm.AddFarm(vm.FarmStages.Single(s => s.Name == "动机分析"), 2);
        vm.AddFarm(vm.FarmStages.Single(s => s.Name == "资金筹集"), 1);
        vm.ChangeFarm(vm.FarmLines[2].Goal, "mark");
        Save("farm-first");
        var farmItems = (ItemsControl)farmEditor.FindName("FarmRows");
        T FirstFarm<T>(string name) where T : DependencyObject =>
            (T)farmItems.ItemTemplate.FindName(name, (ContentPresenter)farmItems.ItemContainerGenerator.ContainerFromIndex(0));
        FirstFarm<ComboBox>("FarmLimit").SelectedItem = 3;
        Save("farm-edited");
        FirstFarm<Button>("Mark").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Save("task-farm");
        if (vm.FarmLines is not [{ Limit: 3, Done: 1, Left: 2 }, { Left: 2 }, { Left: 0 }] || !vm.FarmEnabled ||
            vm.EffectiveBattle(vm.NextBattle) is not { Rounds: 4, Maximum: 240 } || vm.Projected?.Runs != 3)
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
        DialogChecks.Run(vm, output);
        if (FirstFarm<TextBlock>("Rules").Text != "二阶 · 多角色轮换" || vm.FarmLines[0].Done != 1)
            throw new InvalidOperationException("Failed to configure a single dungeon.");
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
        if (vm.FarmLines.Length != 21) throw new InvalidOperationException("Unexpected dungeon list.");
        for (int i = 0; i < 21; i++) vm.ChangeFarm(vm.FarmLines[0].Goal, "remove");
        if (vm.HasFarmGoals || vm.CanStartBattle || !vm.FarmEnabled) throw new InvalidOperationException("Removing last goal enabled combat.");
        vm.FarmEnabled = false;
        vm.BattleTask.Selected = false;
        Named<RadioButton>("HomeNav").IsChecked = true;
        picker.SelectedItem = vm.BattleTask;
        var originalPractice = vm.Practice;
        var normalQueue = vm.SelectedQueue;
        Named<RadioButton>("DailyBattleTab").IsChecked=true;
        if(!vm.ClaimWarrant || !vm.ClaimLevels || vm.DailyStage!="燃烧实验" || vm.DailyTier!=2 || vm.DailyMode!="party" ||
           vm.DailyBattle is not {Reward:"single",Cap:30, Rounds:1, Refill:false} ||
           vm.DailyBattleQueue is not ["enter","mail","sign","estate","battle","warrant"])
            throw new InvalidOperationException("Daily drill defaults or scope incorrect.");
        var dailyReview=new DailyReview(vm,vm.Options,vm.DailyBattle,vm.DailyStage);
        if(!dailyReview.Selection.ClaimWarrant || !dailyReview.Selection.ClaimLevels || dailyReview.Target!="燃烧实验 · 二阶" ||
           dailyReview.Selection.ClaimSign!=vm.ClaimSign || !dailyReview.WarrantCaption.Contains("当日纪事"))
            throw new InvalidOperationException("Incorrect manual daily review.");
        ((CheckBox)dailyReview.FindName("Warrant")).IsChecked=false;
        if(dailyReview.Selection.ClaimWarrant || !vm.ClaimWarrant || !dailyReview.Selection.ClaimLevels ||
           !dailyReview.Selection.WarrantTabs!.SequenceEqual(vm.Options.WarrantTabs!))
            throw new InvalidOperationException("One-run claims altered the stored profile or broadened its tabs.");
        ((CheckBox)dailyReview.FindName("Levels")).IsChecked=false;
        if(dailyReview.Selection.ClaimLevels || !vm.ClaimLevels)
            throw new InvalidOperationException("Level allowance leaked outside the review.");
        ((CheckBox)dailyReview.FindName("Warrant")).IsChecked=true;
        ((CheckBox)dailyReview.FindName("Levels")).IsChecked=true;
        var preview=(Grid)dailyReview.Content;
        dailyReview.Dispatcher.Invoke(() => { }, DispatcherPriority.ApplicationIdle);
        preview.Measure(new Size(482,700));
        preview.Arrange(new Rect(0,0,482,preview.DesiredSize.Height));
        preview.UpdateLayout();
        if(preview.ActualHeight>495 || ((Button)dailyReview.FindName("CancelRun")).IsCancel!=true)
            throw new InvalidOperationException("Confirmation cannot fit the minimum window or be cancelled.");
        DialogChecks.Save(dailyReview,output,"daily-review");
        dailyReview.Close();
        var trial=new DailyReview(vm,vm.Options with {ClaimWarrant=true},vm.DailyBattle,vm.DailyStage,true);
        ((CheckBox)trial.FindName("Warrant")).IsChecked=true;
        ((CheckBox)trial.FindName("Levels")).IsChecked=true;
        if(trial.ShowClaims || trial.Selection is not {ClaimMail:false, ClaimEstate:false, ClaimWarrant:false, ClaimSign:false,ClaimLevels:false}
           || trial.StartCaption!="挑战一局" || !trial.RewardNotice.Contains("消耗 30 精力"))
            throw new InvalidOperationException("Single-stage confirmation broadened scope or missed the cost.");
        var trialPanel=(Grid)trial.Content;
        trial.Dispatcher.Invoke(() => { }, DispatcherPriority.ApplicationIdle);
        trialPanel.Measure(new Size(482,700));
        trialPanel.Arrange(new Rect(0,0,482,trialPanel.DesiredSize.Height));
        trialPanel.UpdateLayout();
        if(trialPanel.ActualHeight>350 || ((Button)trial.FindName("StartDaily")).Content as string!="挑战一局")
            throw new InvalidOperationException($"Single-stage confirmation is not usable ({trialPanel.ActualHeight}, {((Button)trial.FindName("StartDaily")).Content}).");
        DialogChecks.Save(trial,output,"single-stage");
        trial.Close();
        vm.ClaimWarrant=true;
        Save("daily-drill");
        Save("daily-drill-compact",874,523);
        var dailyClaims=Named<StackPanel>("DailyClaimsPanel");
        if(dailyClaims.Children.Cast<CheckBox>().Sum(c=>c.DesiredSize.Width)>dailyClaims.ActualWidth+1)
            throw new InvalidOperationException("Daily reward choices clipped horizontally.");
        if(Named<ScrollViewer>("TaskOptionsPanel").ScrollableHeight>0 || !Named<Button>("RunDaily").IsEnabled ||
           !Named<Button>("SingleStage").IsEnabled)
            throw new InvalidOperationException("Daily action clipped or disabled in compact mode.");
        Named<ComboBox>("DailyStageBox").SelectedItem="实战锻炼";
        Named<ComboBox>("DailyTierBox").SelectedIndex=1;
        if(new Workspace() is not {DailyStage:"实战锻炼",DailyTier:1, ClaimWarrant:true} ||
            vm.Practice!=originalPractice || !vm.SelectedQueue.SequenceEqual(normalQueue))
            throw new InvalidOperationException("Daily settings not restored or modified original queue");
        vm.DailyStage="燃烧实验"; vm.DailyTier=2;
        vm.Editing=vm.WarrantTask;
        Save("claim-warrant",874,523);
        if(Named<ScrollViewer>("TaskOptionsPanel").ScrollableHeight>0)
            throw new InvalidOperationException("Warrant controls clipped in compact mode.");
        vm.WarrantChoices[0].Selected=false;
        if(vm.CanRunDaily || !vm.CanRunStage) throw new InvalidOperationException("Mixed daily & independent battle scopes.");
        vm.WarrantChoices[1].Selected=false;
        vm.WarrantChoices[2].Selected=false;
        if(vm.Options.ClaimWarrant || Named<CheckBox>("ToggleClaimWarrant").IsEnabled || !vm.ClaimLevels ||
           !Named<CheckBox>("ToggleClaimLevels").IsEnabled || vm.Options.ChecksOnly().ClaimLevels)
            throw new InvalidOperationException("No tabs must revoke Chronicle claims");
        foreach(var choice in vm.WarrantChoices) choice.Selected=true;
        vm.Editing=vm.BattleTask;
        Named<RadioButton>("CombatOptionsTab").IsChecked=true;
        Named<ComboBox>("StrategyPicker").SelectedValue="burst";
        Named<ComboBox>("RewardPicker").SelectedValue="double";
        vm.BattleRounds=2;
        vm.BattleReserve=30;
        if(vm.Practice is not { Mode:"burst",Reward:"double",Reserve:30,Rounds:2,Maximum:120 } || !vm.EditingBattle ||
           vm.Options.ChecksOnly().ClaimEstate) throw new InvalidOperationException("Battle or estate settings lost.");
        Save("task-battle");
        if(!Named<TextBlock>("RoleHintLabel").Text.Contains("侦探"))
            throw new InvalidOperationException("Missing charge instructions.");
        Named<ComboBox>("StrategyPicker").SelectedValue="party";
        if(!Named<TextBlock>("RoleHintLabel").Text.Contains("换人"))
            throw new InvalidOperationException("Switching strategy did not refresh the role instructions.");
        Named<ComboBox>("StrategyPicker").SelectedValue="burst";
        Save("battle-compact",874,523);
        vm.BattleMode="skills"; vm.BattleReward="auto"; vm.BattleReserve=0; vm.BattleRounds=1;
        if (vm.Tasks.Any(t => t.Id is "practice" or "dungeon") || vm.AllTasks.Length != 7 || vm.WarrantTask.Selected || vm.Tasks.Single(t=>t.Id=="estate").Selected || vm.BattleTask.Selected)
            throw new InvalidOperationException("Practice must be separate from daily tasks.");
        Named<RadioButton>("LogTab").IsChecked = true;
        Save("compact", 874, 523);
        var statusHeight = Named<Border>("LivePanel").ActualHeight;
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
        vm.Busy = false;
        vm.LiveProgress = null;
        vm.LiveDetail = "";
        vm.LiveTime = "";
        vm.ScreenState = "活动列表";
        vm.Phase = steps[2].Detail;
        vm.Tasks[0].Set("done", steps[0].Detail);
        vm.Tasks[1].Set("empty", steps[1].Detail);
        vm.Tasks[2].Set("manual", steps[2].Detail);
        vm.Logs.Add(new("09:20:43", steps[2].Detail, "#AD701D"));
        Save("manual");
        if (Named<Border>("LivePanel").ActualHeight != statusHeight)
            throw new InvalidOperationException("Missing progress displaced the log.");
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
        Named<RadioButton>("RunsTab").IsChecked = true;
        Named<RadioButton>("HistoryNav").IsChecked = true;
        Save("records");
        if (Named<Grid>("RunHistory").Visibility != Visibility.Visible)
            throw new InvalidOperationException("History pane was not displayed.");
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
        if (vm.EnergyNumber != "—" || vm.StageCount != "21" || vm.RecentRun != null)
            throw new InvalidOperationException("Overview leaked another device's values.");
        vm.DeviceAddress = "127.0.0.1:16416";
        Named<RadioButton>("OverviewNav").IsChecked = true;
        Save("overview");
        Save("overview-compact", 874, 523);
        Named<Button>("FindButton").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Named<TextBox>("Query").Text = "增强";
        Save("search", 874, 523);
        if (Named<ListBox>("Found").Items.Count != 1)
            throw new InvalidOperationException("Search does not find capture settings.");
        Named<Grid>("Finder").Visibility = Visibility.Collapsed;
        var dashboard = Named<Overview>("OverviewPage");
        var plans = (ItemsControl)dashboard.FindName("PlanRows");
        var item = (ContentPresenter)plans.ItemContainerGenerator.ContainerFromIndex(Array.FindIndex(vm.DailyTasks,t=>t.Id=="battle"));
        var entry = (Button)plans.ItemTemplate.FindName("EditRow", item);
        entry.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if (vm.Editing.Id != "battle" || Named<RadioButton>("HomeNav").IsChecked != true ||
            Named<RadioButton>("OptionsTab").IsChecked != true)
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
        vm.BattleRounds=3;
        vm.BattleReserve=10;
        Save("charge-compact",874,523);
        if (vm.Projected is not { Runs:2, Spent:90, Left:10, Doubles:1, Singles:1 } ||
            Workspace.Forecast(vm.Practice with {Reserve=0,Refill=true},40) is not { Singles:1,Doubles:1, Restored:60, Left:10 } ||
            Workspace.Forecast(vm.Practice with {Reserve=0,Refill=true,Rounds=1},40) is not { Singles:1, Spent:30, Restored:0 } ||
            Workspace.Forecast(vm.Practice with {Cap=30},120) is not { Runs:1, Spent:30 } ||
            vm.DailyQueue.Contains("battle"))
            throw new InvalidOperationException("Energy forecast, cap or daily-only task scope mismatch.");
        ((ComboBox)planner.FindName("Charge0")).SelectedIndex=2;
        if (vm.BattleTier!=2)
            throw new InvalidOperationException("The plan tier editor did not bind.");
        vm.BattleTier=0;
        vm.UseOneStabilizer=true;
        if(!vm.NextBattle.Refill || vm.Practice.Refill || !vm.SaveSettings() || new Workspace().NextBattle.Refill)
            throw new InvalidOperationException("One-shot consent incorrectly persisted.");
        vm.UseOneStabilizer=false;
        vm.BattleReserve=0;
        vm.BattleRounds=1;
        vm.ObserveEnergy("精力 196/240");
        planner.ShowTab(false);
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
        if (!vm.ApplyMaterialPlan() || vm.Practice is not { Rounds:5, Reward:"single", Cap:120, Reserve:30 } || vm.BattleTask.Selected ||
            vm.FarmLines is not [{Limit:2},{Limit:3}] || !vm.FarmEnabled)
            throw new InvalidOperationException("Invalid or auto-enabled material goal transfer.");
        vm.FarmEnabled=false;
        vm.BattleRounds=1;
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
        if (clone.HasGoals || clone.Estimate.Budget != null || clone.Stages.Count() != 21)
            throw new InvalidOperationException("Another device received a plan.");
        vm.EditGoal(vm.Estimate.Lines[0].Goal, "less");
        vm.EditGoal(vm.Estimate.Lines[2].Goal, "remove");
        if (vm.Estimate is not { Requested: 4, Ready: 4, Unknown: 0 }) throw new InvalidOperationException("Edit failed.");
        vm.ObserveEnergy("精力 88/240");
        if (vm.Estimate is not { Ready: 1, Spent: 30, Budget: 58 }) throw new InvalidOperationException("Reserve ignored.");
        planner.ShowTab(true);
        Save("timer-off");
        vm.TimerEnabled = true;
        vm.Hour = 8;
        vm.Minute = 30;
        vm.Days[5].Selected = vm.Days[6].Selected = false;
        if (!vm.SaveTimer(DateTime.Now)) throw new InvalidOperationException("Could not save timer.");
        Save("timer");
        Save("timer-compact", 874, 523);
        if (((ScrollViewer)planner.FindName("TimerFields")).ScrollableHeight > 0)
            throw new InvalidOperationException("Timer controls exceeded compact window.");
        var combatOption = vm.TimedTasks.Single(t=>t.Id=="battle");
        combatOption.Selected = true;
        Save("timer-battle");
        var previousClaim=vm.ClaimWarrant;
        vm.ClaimWarrant=true;
        vm.FillDailyTimer();
        if (!vm.SaveTimer(DateTime.Now) || !vm.TimerScope.Contains("最多 30 精力"))
            throw new InvalidOperationException("The saved daily timer must show its own limit.");
        Save("timer-daily",874,523);
        if (((ScrollViewer)planner.FindName("TimerFields")).ScrollableHeight > 0)
            throw new InvalidOperationException("Daily timer controls exceeded compact window.");
        vm.ClaimWarrant=previousClaim;
        vm.TimedTasks.Single(t=>t.Id=="warrant").Selected=false;
        vm.TimedTasks.Single(t=>t.Id=="estate").Selected=false;
        vm.TimerClaims=false;
        vm.TimerDaily=false;
        combatOption.Selected = false;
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
        vm.Online=false;
        vm.SaveStartup(initialBoot with {Platform=1});
        vm.SetPC(@"D:\Program Files\SilverPalaceLauncherCN\Launcher.exe");
        Save("settings-pc",874,523);
        if(vm.AutoBoot || vm.AndroidIdle || Named<ComboBox>("PlatformPicker").SelectedIndex!=1 ||
           Named<Button>("BootButton").IsVisible || vm.BoundPlayer(mainPlayer.Serial))
            throw new InvalidOperationException("PC selection still targets Android.");
        vm.SaveStartup(initialBoot with {Platform=2});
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
        if(vm.AutoBoot || vm.IsPc || !vm.IsAdb) throw new InvalidOperationException("Bad manual ADB platform.");
        vm.SaveStartup(initialBoot);
        Named<RadioButton>("AutomationTab").IsChecked = true;
        Save("automation", 874, 523);
        Named<Expander>("AdvancedTiming").IsExpanded = true;
        Save("automation-advanced", 874, 523);
        var delay = Named<ComboBox>("PageDelay");
        if (!Equals(delay.SelectedItem, 12) || delay.ActualWidth < 100)
            throw new InvalidOperationException("Automation controls did not initialize.");
        delay.SelectedItem = 20;
        Named<ComboBox>("MonitorDelay").SelectedItem = 5;
        if (vm.Draft.PageSeconds != 20 || vm.Timing.PageSeconds != 12 || !vm.ApplyTiming())
            throw new InvalidOperationException("Timing edit was not staged and persisted.");
        vm.ResetDraft();
        if (vm.Draft.PageSeconds != 12 || vm.Timing.PageSeconds != 20 || !vm.SaveSettings())
            throw new InvalidOperationException("Unapplied reset changed active settings.");
        var reloaded = new Workspace();
        if (reloaded.Timing.PageSeconds != 20 || reloaded.Draft.MonitorSeconds != 5)
            throw new InvalidOperationException("Saved timing was lost on reload.");
        Named<CheckBox>("ToggleClaimMail").IsChecked = false;
        Named<CheckBox>("ToggleClaimSign").IsChecked = false;
        var restart=Named<CheckBox>("ToggleUpdateRestart");
        if (restart.IsChecked!=true || !vm.RestartAfterUpdate)
            throw new InvalidOperationException("Update restart must default to enabled.");
        restart.IsChecked=false;
        vm.Events[1].Selected = false;
        vm.Events[0].Selected = false;
        vm.HoldMs = 80;
        vm.IntervalMs = 600;
        vm.Presses = 3;
        vm.AutoLaunch = false;
        vm.TimeoutIndex = 1;
        var saved = new Workspace();
        if (saved.Options.ClaimMail || saved.Options.ClaimSign || saved.Options.Events is not ["fortnight"] ||
            saved.TimeoutSeconds != 60 ||
            saved.AutoLaunch || saved.RestartAfterUpdate || restart.IsEnabled ||
            saved.Practice != new PracticeSettings(3, 80, 600) || saved.Timing.PageSeconds != 20)
            throw new InvalidOperationException("Automatic task preferences save/restore failed.");
        if (new Record("", "", "", "", [new("practice", "", "", "")], []).CanReplay)
            throw new InvalidOperationException("Practice cannot be triggered from history.");
        var interrupted = new Record("", "", "", "", [new("enter","","已完成",""), new("mail","","无需领取","", "empty"),
            new("sign","","需处理","", "manual"), new("battle","","未执行","", "skip"), new("warrant","","未执行","", "skip")], []);
        if (!interrupted.CanResume || interrupted.CanReplay || interrupted.ReplayTasks(false).Length!=0 ||
            interrupted.ReplayTasks(true) is not ["enter", "sign","warrant"] ||
            (interrupted with { Steps=[new("battle", "", "失败", "")] }).CanResume)
            throw new InvalidOperationException("Resume must skip previously completed work and all spending.");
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
            MotionPreview.Run(window, frame, vm, output);
        Named<RadioButton>("WarrantNav").IsChecked = true;
        var warrantPage = Named<Warrant>("WarrantPage");
        vm.ClaimWarrant=true;
        vm.ClaimLevels=true;
        if(vm.WarrantAction!="领取行令" || vm.Options.ChecksOnly() is not {ClaimLevels:false,ClaimWarrant:false})
            throw new InvalidOperationException("Inspections cannot collect either track.");
        if (vm.TimedTasks.Single(t=>t.Id=="warrant").Selected || vm.Options.WarrantTabs is not ["day","week","season"])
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
                new("week", "累计合成5次道具", "0/5", "进行中"),
                new("week", "累计领取3次房产证券", "3/3", "已领取"),
                new("week", "累计采集10个采集物", "10/10", "已领取"),
                new("season", "完成任务 · 重案追踪第四幕：到暗处去", "0/1", "进行中"),
                new("season", "通关5次咖啡工坊", "4/5", "进行中"),
                new("season", "通关5次红藤秘弈", "1/5", "进行中"),
                new("season", "累计消耗100000点盎司", "100000/100000", "已领取")
            ]);
        if (vm.SetWarrant(report with { Serial="other" }) || vm.SetWarrant(report with { Items=[] }) ||
            !vm.SetWarrant(report) || vm.WarrantRows.Length!=4 || vm.WarrantLevelPercent!=60 || vm.WarrantWeekPercent!=30)
            throw new InvalidOperationException("Pass snapshot validation or filtering failed.");
        vm.ScreenState="侦探行令 · 本期纪事";
        vm.LiveDetail="5 级 · 600/1000 · 本周 3600/12000";
        if(vm.DailyMeter!="4 / 4") throw new InvalidOperationException("No day meter.");
        var partialReport=report with {Items=report.Items.Skip(1).ToArray()};
        if(!vm.SetWarrant(partialReport) || vm.DailyMeter!="待核对" || vm.PassExtra=="已达标" ||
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
            new("warrant","侦探行令","已完成","已检查 15 项纪事","done")],[],vm.DeviceAddress,vm.Options,"免费日常");
        vm.Records.Insert(0,dailyRecord);
        vm.UpdateTodayRows();
        if(vm.TodayCount!="2 / 2" || vm.WarrantTask.PlanState!="已检查" || vm.BattleTask.PlanState!="未启用")
            throw new InvalidOperationException("Today badge tracked a different device or ignored a single task.");
        vm.WarrantTask.Set("empty","暂无等级奖励");
        vm.Records[0]=dailyRecord with {Steps=[.. dailyRecord.Steps[..^1],
            new("warrant","侦探行令",vm.WarrantTask.State,vm.WarrantTask.Detail,vm.WarrantTask.Status)]};
        vm.UpdateTodayRows();
        if(vm.WarrantTask.State!="暂无可领" || vm.WarrantTask.PlanState!="暂无可领")
            throw new InvalidOperationException("A completed collect with no rewards was presented as check only.");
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
        Save("overview-daily",874,523);
        var overview=Named<Overview>("OverviewPage");
        if(((Button)overview.FindName("DailyRun")).Tag as string!="runDaily" ||
            ((Button)overview.FindName("ReportTile")).Tag as string!="report" ||
            vm.LastHeading!="上次 · 行令日常" || vm.MainButton!="运行队列" ||
            vm.BattleTask.TodayDescription!=dayResult.Steps[^2].Detail)
            throw new InvalidOperationException("Daily shortcut, actual result or queue label missing.");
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
            vm.Tasks.Count(t=>t.PlanState=="待领取")!=3 || !vm.ResultHint.Contains("尚未领取") ||
            availableRecord.CanResume)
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
           vm.CanReadWarrant || vm.CanPreview || vm.CurrentActivity!=null || vm.MainButton!="启动并运行")
            throw new InvalidOperationException("Stopped instance lost history or allowed an unconnected action.");
        vm.SetPlayers([stopped with { Serial="different" }]);
        if(vm.TodayCount!="—" || vm.RecentRun!=null || vm.Warrant!=null || vm.EnergyNumber!="—")
            throw new InvalidOperationException("ADB serial mismatch must hide the cache.");
        vm.SetPlayers([otherPlayer]);
        if(vm.TodayCount!="—" || vm.RecentRun!=null || vm.Warrant!=null || vm.EnergyNumber!="—")
            throw new InvalidOperationException("Unbound instance exposed the cache.");
        vm.Online=true;
        vm.SetPlayers([mainPlayer,otherPlayer]);
        Named<RadioButton>("WarrantNav").IsChecked=true;
        Save("warrant");
        warrantPage.ShowFirst("week");
        if (vm.WarrantRows.Length!=7 || vm.WarrantRows.Any(r=>r.Tab!="week"))
            throw new InvalidOperationException("Incorrect weekly pass filter.");
        Save("warrant-week");
        warrantPage.ShowFirst("season");
        Save("warrant-compact",874,523);
        warrantPage.ShowFirst("todo");
        if (vm.WarrantRows.Length!=8 || vm.WarrantRows.Count(m=>m.CanLocate)!=6 ||
            report.Items.Any(m=>m.Guide==null) || vm.WarrantRows.Count(m=>m.Tab=="week")!=5)
            throw new InvalidOperationException("Missing guide or incorrect todo list.");
        Save("warrant-todo");
        Save("warrant-todo-compact",874,523);
        var filter=(ComboBox)warrantPage.FindName("TodoPicker");
        for(int i=1;i<vm.TodoFilters.Length;i++)
        {
            filter.SelectedIndex=i;
            if(vm.WarrantRows.Length!=new[]{0,3,1,2,0,2}[i] ||
                vm.WarrantRows.Any(m=>m.Handling!=vm.TodoFilters[i]))
                throw new InvalidOperationException("Wrong todo classification for "+vm.TodoFilters[i]);
        }
        if(new WarrantMission("week","累计合成5次道具","5/5","可领取") is not {Handling:"待领取",HasShortcut:false})
            throw new InvalidOperationException("Completed goals should not trigger spending.");
        filter.SelectedIndex=0;
        if(vm.WarrantRows.Count(r=>r.HasShortcut)!=4 || report.Items.Any(m=>m.Status=="已领取" && m.HasShortcut))
            throw new InvalidOperationException("Unsafe editor shortcut.");
        warrantPage.OpenEditor(vm.WarrantRows.Single(m=>m.Editor=="gift"));
        if(vm.ActivityKind!="gift" || !vm.GiftPanel || vm.CanCommit || vm.GiftRecipient!="灰姑娘")
            throw new InvalidOperationException("Gift shortcut must open an unconfirmed editor.");
        vm.ShowMission(null);
        var go=(Button)warrantPage.FindName("GoToTask");
        var detail=(ScrollViewer)warrantPage.FindName("GuideScroll");
        foreach (var row in vm.WarrantRows)
        {
            vm.ShowMission(row);
            var name=row.Guide!.Route ?? row.Tab;
            Save("guide-"+name,874,523);
            if (detail.ScrollableHeight>0 || (go.Visibility==Visibility.Visible)!=row.CanLocate)
                throw new InvalidOperationException("Unexpected guide layout or action for "+name);
            if (name=="coffee") Save("warrant-how");
            if (vm.ShowActivity!=(name is "craft" or "coffee" or "gift"))
                throw new InvalidOperationException("Activity entry on unexpected task.");
            if(vm.ShowActivity)
            {
                vm.ShowActivitySettings(true);
                Save("activity-"+name,874,523);
                if(!vm.CanPreview || vm.CanCommit || ((ScrollViewer)warrantPage.FindName("SettingsScroll")).ScrollableHeight>0)
                    throw new InvalidOperationException("Execution should require a preview.");
                vm.ShowActivitySettings(false);
            }
        }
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
        warrantPage.OpenEditor(vm.WarrantRows.Single(m=>m.Editor=="gift"));
        var gifts=(ComboBox)warrantPage.FindName("GiftPicker");
        if(gifts.Items.Count!=3) throw new InvalidOperationException("Gift visitor options missing.");
        AddActivity("gift","preview",new {person="馨西亚二世",item="大耳兔奶糖",have=3,cost=1},null,null,"访客不符");
        if(vm.CanCommit) throw new InvalidOperationException("A preview for another visitor allowed gifting.");
        AddActivity("gift","preview",new {person="灰姑娘",item="示例礼物",have=3,cost=1},null,null,"灰姑娘 · 预览");
        if(!vm.CanCommit) throw new InvalidOperationException("Recipient was not confirmed.");
        gifts.SelectedIndex=1;
        if(vm.CanCommit || vm.GiftRecipient!="馨西亚二世" ||
           new Workspace {Online=true,DeviceAddress=vm.DeviceAddress}.GiftRecipient!="馨西亚二世")
            throw new InvalidOperationException("Changing recipients retained consent or lost the chosen visitor.");
        gifts.SelectedIndex=0;
        if(vm.CanCommit) throw new InvalidOperationException("Old preview revived after changing visitors twice.");
        vm.ShowActivitySettings(false);
        vm.OpenCoffee();
        var stagePicker=(ComboBox)warrantPage.FindName("StagePicker");
        Save("coffee-independent",874,523);
        if(!vm.CanPreview || !vm.CoffeePanel || vm.AllowFirst || stagePicker.Items.Count!=6)
            throw new InvalidOperationException("Cannot open independent café practice.");
        stagePicker.SelectedIndex=4;
        vm.AllowFirst=true;
        var initial=new ActivityEntry("coffee","firstTry",vm.DeviceAddress,DateTime.Now,"preview",
            new("coffee","咖啡工坊",""),"大胆的新尝试 · 首次挑战 · 行程 300/300 · 跳过 15 点奖励",
            JsonSerializer.SerializeToElement(new {item="大胆的新尝试",have=300,cost=15}),
            JsonSerializer.SerializeToElement<object?>(null),null,null,true);
        File.AppendAllText(ledger,JsonSerializer.Serialize(initial)+Environment.NewLine);
        vm.ApplyActivity(initial);
        Save("coffee-first",874,523);
        if(!vm.CanCommit || !vm.AllowFirst || vm.ChosenStage.Id!="bold" ||
           ((ScrollViewer)warrantPage.FindName("SettingsScroll")).ScrollableHeight>0)
            throw new InvalidOperationException("First clear preview is not bound to its stage.");
        stagePicker.SelectedIndex=5;
        if(vm.CanCommit || vm.AllowFirst || vm.ChosenStage.Id!="challenge")
            throw new InvalidOperationException("Changing stages retained first clear approval.");
        var stageReader=new Workspace {DeviceAddress=vm.DeviceAddress,Online=true};
        stageReader.OpenCoffee();
        if(stageReader.ChosenStage.Id!="challenge" || stageReader.AllowFirst || stageReader.CanCommit)
            throw new InvalidOperationException("Replay stage or consent incorrectly restored.");
        vm.ShowActivitySettings(false);
        vm.ShowMission(vm.WarrantRows.Single(m=>m.Guide?.Route=="craft"));
        vm.ShowActivitySettings(true);
        vm.ActivityReserve=3;
        var stock=new {item="英雄的心得",have=6,cost=3,owned=0,money=882170};
        AddActivity("craft","preview",stock,null,null,"英雄的心得 × 1 · 原料 6 → 3 · 预留 3");
        if(!vm.CanCommit || vm.ResourceRows.Length!=0 || vm.ActivityReserve!=3) throw new InvalidOperationException("Bad preview.");
        Save("activity-preview",874,523);
        vm.ActivityReserve=1;
        if(vm.CanCommit) throw new InvalidOperationException("Reserve change did not invalidate preview.");
        AddActivity("craft","pending",stock,null,null,"等待核对合成");
        if(!vm.NeedsCheck || vm.CanPreview || vm.CanCommit || vm.ResourceRows.Any(x=>x.Evidence!="待核对"))
            throw new InvalidOperationException("Unconfirmed spend shown as verified.");
        vm.ResourcePeriod=3;
        if(vm.VisibleResources.Length==0 || vm.VisibleResources.Any(x=>!x.NeedsReview))
            throw new InvalidOperationException("Review filter lost an unconfirmed resource change.");
        AddActivity("craft","complete",stock,new {have=3,owned=1,money=882170},"1/5","合成进度已核对");
        if(vm.VisibleResources.Length!=0 || vm.ResourceEmpty.Length==0)
            throw new InvalidOperationException("A resolved entry is still pending.");
        vm.ResourcePeriod=0;
        AddActivity("gift","complete",new {item="大耳兔奶糖",person="馨西亚二世",today=11,limit=2,trust="0/500",cost=1,have=1},
            new {today=10,limit=1,trust="200/500"},"2/5","赠礼进度已核对");
        AddActivity("coffee","complete",new {item="入门指南",cost=4,have=300},new {have=300},"5/5","营业进度已核对");
        warrantPage.ShowFirst("resources");
        if(vm.ResourceRows.Length!=11 || !vm.ResourceRows.Any(x=>x.Delta=="-3") ||
           vm.ResourceRows.Single(x=>x.Name=="空闲行程").Delta!="0" || vm.ResourceRows.Single(x=>x.Evidence=="推算").After!="0")
            throw new InvalidOperationException("Unexpected resource amount.");
        Save("resource-changes");
        Save("resource-compact",874,523);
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
        if(vm.VisibleResources is not [{Delta:"×1"}] || vm.DailyLoot?.Contains("邮件 · 核对 1 次")!=true)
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
        // The review target must be a visible row, even when another resource
        // has a newer pending record, or the user opened a particular run.
        var reviewButton=(Button)warrantPage.FindName("ReviewResource");
        var beforePending=File.ReadAllBytes(ledger);
        var blank=JsonSerializer.SerializeToElement<object?>(null);
        var oldPayout=payout with {Matched=false,ClaimAt=when,After=JsonSerializer.SerializeToElement(new {have="83/240"})};
        WriteEvent(oldPayout);
        if(vm.PendingEntry?.Id!="burn" || !vm.ShowResourceArchive || !vm.HasPending)
            throw new InvalidOperationException("Legacy unmatched payment lost its review entry.");
        WriteEvent(oldPayout with {State="expired"});
        if(vm.HasPending || vm.ShowResourceArchive || vm.ResourceRows.Any(r=>r.ActionId=="burn" && r.Evidence!="未核实"))
            throw new InvalidOperationException("Archived payment was counted as confirmed.");
        var rail=new ActivityEntry("level","rail",vm.DeviceAddress,when,"verified",
            new("level","行录等级奖励",""),"已有物品回执",JsonSerializer.SerializeToElement(new {item="行录等级奖励"}),
            blank,null,null,Drops:[1,6],Receipt:true);
        WriteEvent(rail);
        if(!vm.ShowResourceArchive || vm.PendingEntry?.Id!="rail")
            throw new InvalidOperationException("Missing explicit level archive.");
        Save("resource-archive",874,523);
        vm.ResourceSource=Array.IndexOf(vm.ResourceSources,"邮件");
        if(vm.ShowResourceArchive) throw new InvalidOperationException("Filtered archive still available.");
        vm.ResourceSource=0;
        WriteEvent(rail with {State="expired"});
        if(vm.ResourceRows.Any(r=>r.ActionId=="rail" && r.Evidence!="未核实"))
            throw new InvalidOperationException("Archived level credited an unverified reward.");
        File.WriteAllBytes(ledger,beforePending);
        vm.RefreshActivities();
        WriteEvent(payout with {State="verified",Matched=false,After=blank});
        WriteEvent(income with {State="pending",At=when.AddSeconds(1),After=blank});
        if(vm.PendingEntry?.Id!="bonds" || !vm.HasPending || !vm.ShowResourceReview)
            throw new InvalidOperationException("Missing latest resource review.");
        vm.ResourceSource=Array.IndexOf(vm.ResourceSources,"实战");
        vm.ResourcePeriod=3;
        Save("resource-recheck",874,523);
        if(vm.PendingEntry?.Id!="burn" || !vm.ResourceHint.Contains("燃烧实验") ||
           reviewButton.Visibility!=Visibility.Visible ||
           reviewButton.ToolTip is not string explanation || !explanation.Contains("核对掉落"))
            throw new InvalidOperationException("Review ignored the chosen source.");
        vm.ResourceSource=Array.IndexOf(vm.ResourceSources,"邮件");
        if(!vm.HasPending || vm.PendingEntry!=null || vm.ShowResourceReview)
            throw new InvalidOperationException("Filtered-out operation is actionable.");
        vm.ResourceSource=0;
        vm.ResourcePeriod=1;
        vm.CheckCalendar(when.AddDays(1));
        if(!vm.HasPending || vm.ShowResourceReview)
            throw new InvalidOperationException("Review ignored the date filter.");
        vm.CheckCalendar(when);
        if(!vm.FilterRun(dailyRecord with {Serial=vm.DeviceAddress,ActionIds=["burn"]}) ||
           vm.PendingEntry?.Id!="burn" || !vm.ShowResourceReview)
            throw new InvalidOperationException("Review targeted a different run.");
        vm.ClearRunFilter();
        File.WriteAllBytes(ledger,beforePending);
        vm.RefreshActivities();
        if(vm.HasPending || vm.PendingEntry!=null || vm.ShowResourceReview)
            throw new InvalidOperationException("Removed review retained a target.");
        WriteEvent(payout with {Id="another",Loot=new(){["盎司"]=1600}});
        vm.BeginRecord();
        WriteEvent(income with {State="preview"});
        WriteEvent(income with {State="pending"});
        WriteEvent(income);
        WriteEvent(reward with {Id="unrelated",Serial="other"});
        WriteEvent(payout with {State="preview"});
        WriteEvent(payout with {State="pending"});
        WriteEvent(payout);
        vm.AllTasks.Single(t=>t.Id=="estate").Set("done","地产收益已核对 · 证券 +3,220 · 古董币 +73");
        vm.BattleTask.Set("done","单倍 1 局 · 消耗 30 精力 · 燃烧实验·二阶 · 击败 7/7");
        vm.SaveRecord("已完成",["estate","battle"],vm.Options,"运行队列");
        var savedRun=vm.RecentRun!;
        if(savedRun.ActionIds is not {Length:2} || !savedRun.HasResources ||
           vm.FilterRun(savedRun with { Serial="other" }) || vm.FilterRun(savedRun with { ActionIds=null }))
            throw new InvalidOperationException("Wrong receipt scope or legacy history guessed.");
        Named<RadioButton>("HomeNav").IsChecked=true;
        Named<RadioButton>("ResultTab").IsChecked=true;
        Save("recent-resources",874,523);
        var receiptsButton=Named<Button>("RecentResources");
        if(receiptsButton.Visibility!=Visibility.Visible) throw new InvalidOperationException("No receipt action.");
        receiptsButton.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Save("resource-run",874,523);
        if(!vm.ResourceTab || !vm.HasRunFilter || vm.ShowResourcePeriod || vm.VisibleResources.Length!=6 ||
           vm.VisibleResources.Any(x=>x.ActionId!="burn" && x.ActionId!="bonds") ||
           vm.ResourceSummary?.Contains("2,300")!=true || !vm.ResourceHint.Contains("30 精力") ||
           vm.VisibleResources.Single(x=>x.Name.StartsWith("精力")).Delta!="-29")
            throw new InvalidOperationException("This run's verified spending or net changes are incorrect.");
        vm.ResourceSource=Array.IndexOf(vm.ResourceSources,"地产");
        vm.CheckCalendar(when.AddDays(1));
        if(vm.VisibleResources.Length!=2 || !vm.ResourceHint.Contains("30 精力") || vm.DailyLoot!=null)
            throw new InvalidOperationException("Scoped receipts changed with the day or type filter.");
        vm.CheckCalendar(when);
        ((Button)warrantPage.FindName("ClearRunFilter")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if(vm.HasRunFilter || vm.ResourceSource!=0 || vm.VisibleResources.Length!=vm.ResourceRows.Length)
            throw new InvalidOperationException("Could not clear the receipt filter.");
        var stoppedBattle=savedRun with {Source="单次挑战",ActionIds=["burn"],Outcome="需处理",
            Date=when.ToString("s"),Steps=[new("battle","自动战斗","需处理","等待战斗标志","manual",when)]};
        vm.Records.Insert(0,dailyRecord);
        vm.Records.Insert(0,stoppedBattle);
        vm.SetWarrant(report);
        vm.UpdateTodayRows();
        if(vm.BattleTask.PlanState!="已核实" || !vm.ResultHint.Contains("中断后已核实") ||
           vm.RecentRun!.Steps[0].State!="需处理" || vm.BriefClaimed!="4 项" ||
           vm.BriefBattles!="2 局" || vm.BriefSpent!="60 点" || !vm.BriefTotals.Any(t=>t is {Name:"盎司",Value:"+3,900"}))
            throw new InvalidOperationException($"Incorrect daily report · {vm.BattleTask.PlanState} {vm.ResultHint} {vm.BriefClaimed} {vm.BriefBattles} {vm.BriefSpent} {vm.DailyLoot}");
        SaveBrief(vm,"today-report");
        foreach(var unmatched in new[]{stoppedBattle with {ActionIds=["foreign"]},stoppedBattle with {Source="运行队列"},
            stoppedBattle with {ActionIds=["burn","another"]}, stoppedBattle with {Date=when.AddMinutes(3).ToString("s")}})
        {
            vm.Records[0]=unmatched;
            vm.UpdateTodayRows();
            if(vm.BattleTask.PlanState!="需处理") throw new InvalidOperationException("Unrelated or partial battle cleared a failure.");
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
        vm.SaveRecord("已完成",["enter"],vm.Options,"检查日常");
        if(vm.RecentRun?.HasResources!=false) throw new InvalidOperationException("Previous action ids leaked.");
        vm.BeginRecord();
        vm.ApplyActivity(reward);
        vm.SaveRecord("已完成",["mail"],vm.Options,"免费日常");
        if(vm.RecentRun?.ActionIds is not ["item"]) throw new InvalidOperationException("Missing direct item receipt.");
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
            Console.WriteLine($"Replayed {vm.ResourceRows.Length} resource rows, {vm.ResourceRows.Count(r=>r.Evidence=="推算")} inferred, {vm.ResourceRows.Count(r=>r.Evidence=="待核对")} pending.");
            File.WriteAllBytes(ledger,original);
            vm.SetWarrant(report);
            vm.RefreshActivities();
        }
        warrantPage.ShowFirst("todo");
        var stale=new WarrantMission("season","通关5次咖啡工坊","4/8","进行中");
        if (stale.CanLocate || stale.Remaining!="待核对" || stale.Guide!=null ||
            (stale with {Progress="5/5"}).CanLocate || (stale with {Progress="4/5", Status="可领取"}).CanLocate)
            throw new InvalidOperationException("Invalid task allowed navigation.");
        vm.ShowMission(null);
        foreach (var choice in vm.WarrantChoices) choice.Selected = false;
        var passReader = new Workspace { Online=true, DeviceAddress=vm.DeviceAddress };
        if (passReader.Options.WarrantTabs is not [] || passReader.Warrant?.Items.Length!=15)
            throw new InvalidOperationException("Pass selections and report must survive a restart.");
        if (passReader.ResourceRows.Length!=11) throw new InvalidOperationException("Lost ledger on restart.");
        passReader.DeviceAddress="other";
        if (passReader.Warrant!=null || passReader.WarrantRows.Length!=0 || passReader.ResourceRows.Length!=0)
            throw new InvalidOperationException("Pass report exposed on wrong device.");
        foreach (var choice in vm.WarrantChoices) choice.Selected = true;
        PlanningChecks.Run(vm);
        FarmChecks.Run(store);
        var legacy = new TimerPlan(Guid.NewGuid(), "device", true, 9, 0,
            Enum.GetValues<DayOfWeek>(), ["enter","sign","dungeon"],false);
        File.WriteAllText(Path.Combine(store,"schedule.json"),JsonSerializer.Serialize(legacy));
        File.WriteAllText(Path.Combine(store,"settings.json"),
            """{"AutoLaunch":true,"Monitor":false,"TimeoutIndex":2,"Selected":["enter","mail","dungeon"],"Options":{"claim_mail":true,"events":["opening"],"groups":["daily"]},"Practice":{"mode":"basic","reward":"double"}}""");
        var migrated = new Workspace();
        if (migrated.ClaimLevels || migrated.ClaimWarrant || !migrated.RestartAfterUpdate || migrated.Tasks.Where(t=>t.Selected).Select(t=>t.Id).ToArray() is not ["enter","mail"] ||
            !migrated.TimerEnabled || migrated.TimedTasks.Where(t=>t.Selected).Select(t=>t.Id).ToArray() is not ["sign"] ||
            migrated.Practice is not { Mode:"basic", Reward:"auto", Rounds:1 } || migrated.Options.Events is not ["opening"])
            throw new InvalidOperationException("Legacy settings enabled combat or lost unrelated preferences.");
        migrated.BattleTask.Selected=true;
        migrated.BattleRounds=3;
        if (!migrated.SaveSettings() || new Workspace() is not { BattleTask.Selected: true, BattleRounds: 3, BattleReward: "auto" })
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
            if(reading.NextBattle.Refill) throw new InvalidOperationException("One-shot consent restored from disk.");
        }
        Console.WriteLine("Offline layout, plan, retry and schedule checks passed.");
    }
}
