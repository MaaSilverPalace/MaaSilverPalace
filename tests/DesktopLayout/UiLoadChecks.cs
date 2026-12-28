using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Threading;
using MSA;

// Offline workloads in Program's isolated MSA_DATA directory. Report timings,
// but check behavior and work counts rather than machine-specific time budgets.
internal static class UiLoadChecks
{
    internal static void Drain(Task pending)
    {
        var task = pending.WaitAsync(TimeSpan.FromSeconds(15));
        var pump = new DispatcherFrame();
        task.GetAwaiter().OnCompleted(() => pump.Continue = false);
        Dispatcher.PushFrame(pump);
        task.GetAwaiter().GetResult();
    }

    public static void Run(MainWindow window, Workspace vm)
    {
        var frame = (Grid)window.Content;
        SynchronizationContext.SetSynchronizationContext(new DispatcherSynchronizationContext(window.Dispatcher));
        T Named<T>(string name) => (T)window.FindName(name);
        void Layout()
        {
            frame.Measure(new Size(1000, 597));
            frame.Arrange(new Rect(0, 0, 1000, 597));
            frame.UpdateLayout();
            window.Dispatcher.Invoke(() => { }, DispatcherPriority.ApplicationIdle);
        }
        static void Measure(string label, Action action)
        {
            long bytes = GC.GetAllocatedBytesForCurrentThread();
            long start = Stopwatch.GetTimestamp();
            action();
            var ms = Stopwatch.GetElapsedTime(start).TotalMilliseconds;
            Console.WriteLine($"{label}: {ms:F1} ms, {GC.GetAllocatedBytesForCurrentThread()-bytes:N0} UI bytes");
        }

        var now = DateTime.Now;
        var logs = Enumerable.Range(0, 2000).Select(i => new Entry("12:00:00",
            $"日志 {i} · " + (i%5 == 0 ? new string('长', 96) : "任务进度"),
            i == 0 ? "#BF493B" : i == 1 ? "#AD701D" : i%7 == 0 ? "#228465" : "#667993")).ToArray();
        var record = new Record(now.ToString("s"), "Test", "已完成", "00:30",
            [new("mail", "邮件", "已完成", "已领取", "done")], logs, vm.DeviceAddress);
        vm.Records.Add(record);
        for (int i = 1; i < 40; i++)
            vm.Records.Add(record with {Date = now.AddDays(-i).ToString("s"), Logs = []});
        vm.UpdateTodayRows();
        Measure("100 daily summaries (40 runs)", () =>
        {
            for (int i = 0; i < 100; i++)
            {
                vm.UpdateTodayRows();
                _ = vm.TodayCount;
                _ = vm.TodayPercent;
                _ = vm.TodayHint;
                _ = vm.TodayAvailable;
            }
        });
        if (!vm.TodayHint.Contains("已领取")) throw new InvalidOperationException("Missing today's result.");
        vm.Records[0] = record with {Steps = [new("mail", "邮件", "失败", "重试", "failed")]};
        if (!vm.TodayHint.Contains("重试")) throw new InvalidOperationException("Replaced result was cached.");
        vm.DeviceAddress = "other";
        if (vm.TodayHint.Contains("重试")) throw new InvalidOperationException("Result from another device.");
        vm.DeviceAddress = record.Serial;
        vm.Records[0] = record;
        var categories = vm.Categories;
        var stages = vm.Stages;
        int fullRefreshes = 0;
        vm.PropertyChanged += (_, e) => { if (string.IsNullOrEmpty(e.PropertyName)) fullRefreshes++; };
        vm.Editing = vm.WarrantTask;
        vm.Editing = vm.Tasks.Single(t => t.Id == "coffee");
        if (!vm.CoffeePanel || fullRefreshes != 0 || vm.Stages != stages || vm.Categories != categories)
            throw new InvalidOperationException("Switching task settings rebuilt unrelated pages.");
        vm.Search = "no-match";
        if (vm.Stages.Any()) throw new InvalidOperationException("Catalog search retained stale entries.");
        vm.Search = "";
        if (!vm.Stages.Any()) throw new InvalidOperationException("Catalog did not recover after search.");
        vm.TimeoutIndex = 0;
        vm.TimeoutIndex = 1;
        var reopened = new Workspace();
        Layout();
        if (reopened.TimeoutIndex != 1 || vm.OptionFeedback != "已保存")
            throw new InvalidOperationException("Rapid option edits did not save the latest value.");
        // A coalesced save must report the actual write result, even when a
        // later queue edit supersedes the options snapshot.
        using (File.Open(Path.Combine(Worker.UserFolder, "settings.json"), FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            vm.TimeoutIndex = 2;
            vm.EnterTask.Selected = false;
            if (vm.SaveSettings()) throw new InvalidOperationException("Replaced a locked settings file.");
            Layout();
            if (!vm.OptionFeedback.Contains("保存失败")) throw new InvalidOperationException("False save confirmation.");
        }
        vm.EnterTask.Selected = true;
        vm.TimeoutIndex = 1;
        if (!vm.SaveSettings()) throw new InvalidOperationException("Settings did not recover after unlock.");
        Layout();

        ItemsControl CheckList(string name, int count)
        {
            var list = Named<ItemsControl>(name);
            int realized = Enumerable.Range(0, list.Items.Count)
                .Count(i => list.ItemContainerGenerator.ContainerFromIndex(i) != null);
            Console.WriteLine($"{name} containers: {realized}/{list.Items.Count}");
            if (list.Items.Count != count || realized is <= 0 or >= 100)
                throw new InvalidOperationException($"Unexpected {name} realization.");
            return list;
        }
        static ScrollViewer Viewer(ItemsControl list) => (ScrollViewer)list.Template.FindName("LogViewer", list);
        void CheckEnd(ItemsControl list)
        {
            var viewer = Viewer(list);
            viewer.ScrollToBottom();
            Layout();
            Layout();
            if (viewer.ScrollableHeight <= 0 || Math.Abs(viewer.ScrollableHeight-viewer.VerticalOffset) > 1 ||
                list.ItemContainerGenerator.ContainerFromIndex(list.Items.Count-1) == null)
                throw new InvalidOperationException("Cannot scroll to the final log line.");
        }
        void Toggle(string name)
        {
            var button = Named<Button>(name);
            if (button.Visibility != Visibility.Visible) throw new InvalidOperationException($"Missing {name}.");
            button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            Layout();
        }
        void CheckHighlights(ItemsControl list, int last)
        {
            var rows = list.Items.Cast<Entry>().ToArray();
            var expected = logs.Take(2)
                .Concat(logs.Take(last-2).Where(e => e.Color == "#228465").TakeLast(5))
                .Concat(logs.Skip(last-2).Take(3));
            if (!rows.Select(e => e.Text).SequenceEqual(expected.Select(e => e.Text)))
                throw new InvalidOperationException("Expected alerts, results and distinct recent actions in order.");
        }
        static void CheckMessage(ItemsControl list, bool expanded)
        {
            var container = (ContentPresenter)list.ItemContainerGenerator.ContainerFromIndex(0);
            var message = (TextBlock)list.ItemTemplate.FindName("Message", container);
            if (expanded ? message.TextWrapping != TextWrapping.Wrap || message.ActualHeight <= 21
                         : message.ActualHeight > 22 || message.TextTrimming != TextTrimming.CharacterEllipsis ||
                           !Equals(message.ToolTip, message.Text))
                throw new InvalidOperationException("Long messages must fit one row in highlights and wrap in full.");
        }
        vm.Logs.Clear();
        Measure("200 live log lines", () =>
        {
            for (int i = 0; i < 200; i++)
                vm.Log(logs[i].Text, i == 0 ? "error" : i == 1 ? "warning" : i%7 == 0 ? "ok" : "info");
            Layout();
        });
        CheckHighlights(Named<ItemsControl>("LiveLog"), 199);
        CheckMessage(Named<ItemsControl>("LiveLog"), false);
        Toggle("LiveLogMode");
        var live = CheckList("LiveLog", 200);
        CheckEnd(live);
        vm.Logs.Clear();
        Layout();
        if (live.HasItems) throw new InvalidOperationException("Old live entries retained.");
        vm.Log("重置");
        vm.Log("重置");
        Layout();
        if (live.Items.Count != 1 || vm.Logs.Count != 2) throw new InvalidOperationException("Duplicate progress was not folded.");
        var restoredLog = LogChecks.Run(window, vm, live, Layout, Toggle);
        Measure("Open 2000-line history", () =>
        {
            Named<RadioButton>("HistoryNav").IsChecked = true;
            Layout();
        });
        CheckHighlights(Named<ItemsControl>("HistoryLog"), logs.Length-1);
        CheckMessage(Named<ItemsControl>("HistoryLog"), false);
        var format = Task.Run(() => DiagnosticBundle.FormatRunLog(record));
        Drain(format);
        if (!format.Result.Contains(logs[2].Text) || !format.Result.Contains(logs[^1].Text) ||
            format.Result.Count(c => c == '\n') != logs.Length + 2)
            throw new InvalidOperationException("Copying a summary lost lines from the complete log.");
        Measure("Expand complete history", () => Toggle("HistoryLogMode"));
        var history = CheckList("HistoryLog", logs.Length);
        CheckMessage(history, true);
        CheckEnd(history);
        vm.Records[1] = vm.Records[1] with {Logs = logs[..300]};
        Named<ListBox>("RunHistory").SelectedIndex = 1;
        Layout();
        Layout();
        CheckHighlights(history, 299);
        if (Viewer(history).VerticalOffset > 1 ||
            history.ItemContainerGenerator.ContainerFromIndex(0) == null)
            throw new InvalidOperationException("Changed history did not start at the first line.");
        Toggle("HistoryLogMode");
        if (history.Items.Count != 300) throw new InvalidOperationException("Lost full history after selection.");
        Toggle("HistoryLogMode");
        CheckHighlights(history, 299);
        vm.Records[2] = vm.Records[2] with {Logs = restoredLog};
        Named<ListBox>("RunHistory").SelectedIndex = 2;
        Layout();
        string[] actions = [restoredLog[0].Text, restoredLog[2].Text, restoredLog[3].Text,
            "开始加载游戏场景", restoredLog[^1].Text];
        if (!history.Items.Cast<Entry>().Select(e => e.Text).SequenceEqual(actions))
            throw new InvalidOperationException("Saved progress replaced a key action.");
        Toggle("HistoryLogMode");
        if (!history.Items.Cast<Entry>().SequenceEqual(restoredLog))
            throw new InvalidOperationException("Incomplete history after toggling details.");

        var ledger = Path.Combine(Worker.UserFolder, "actions.jsonl");
        Directory.CreateDirectory(Worker.UserFolder);
        var reward = new ActivityEntry("free", "test", vm.DeviceAddress, now, "complete",
            new("mail", "邮件", ""), "已领取", JsonSerializer.SerializeToElement(new {item = "奖励"}),
            JsonSerializer.SerializeToElement(new {}), null, null, Drops: [1], Icon: Convert.ToBase64String(new byte[4800]));
        File.WriteAllLines(ledger, Enumerable.Range(0, 200).Select(i =>
            JsonSerializer.Serialize(reward with {Id = $"reward{i}"})));
        vm.RefreshActivities();
        vm.Busy = true;
        vm.Log("上次任务的错误", "error");
        Toggle("LiveLogMode");
        vm.BeginRecord();
        vm.Log("开始新任务");
        Layout();
        if (live.Items.Count != 1 || ((Entry)live.Items[0]).Text != "开始新任务")
            throw new InvalidOperationException("A new run inherited old highlights or expansion.");
        int updates = 0;
        vm.PropertyChanged += (_, e) =>
        {
            if (!window.Dispatcher.CheckAccess()) throw new InvalidOperationException("Cross-thread notification.");
            if (string.IsNullOrEmpty(e.PropertyName)) updates++;
        };
        Measure("5 activity callbacks (200 receipts)", () =>
        {
            for (int i = 0; i < 5; i++)
            {
                var next = reward with {Id = $"new{i}"};
                File.AppendAllText(ledger, JsonSerializer.Serialize(next) + Environment.NewLine);
                vm.ApplyActivity(next);
            }
        });
        if (updates != 0 || vm.PendingActivities.IsCompleted)
            throw new InvalidOperationException("A receipt blocked the dispatcher.");
        Drain(vm.PendingActivities);
        if (updates != 1 || vm.ResourceRows.Length != 205 || vm.ResourceRows[0].Thumbnail is not {IsFrozen:true})
            throw new InvalidOperationException("Expected one complete, thread-safe receipt update.");
        var saved = vm.SaveRecordAsync("已完成", ["mail"], vm.Options, "离线回放");
        Drain(saved);
        if (!saved.Result) throw new InvalidOperationException("History write failed.");
        if (vm.Records[0].ActionIds?.Length != 5) throw new InvalidOperationException("Lost action IDs.");
        // The real Loaded handler also starts device discovery. Exercise only
        // its deferred restore, with an additional refresh queued immediately.
        var startup = new MainWindow();
        var restored = (Workspace)startup.DataContext;
        restored.Online = true;
        restored.DeviceAddress = vm.DeviceAddress;
        if (restored.Records.Count != 0 || restored.ResourceRows.Length != 0)
            throw new InvalidOperationException("Startup read history before first layout.");
        var request = typeof(Workspace).GetMethod("RequestActivityRefresh",
            System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic)!
            .CreateDelegate<Action<bool>>(restored);
        request(true);
        request(false);
        Drain(restored.PendingActivities);
        if (startup.IsLoaded || restored.Records.Count != 40 || restored.Records[1].Logs.Length != logs.Length ||
            restored.Records[0].ActionIds?.Length != 5 || restored.ResourceRows.Length != 205)
            throw new InvalidOperationException("Startup did not restore both history and receipts.");
        request(false);
        var stage = restored.FarmStages.First(s => !restored.IsWeeklyStage(s.Name));
        var edit = window.Dispatcher.InvokeAsync(() => restored.AddFarm(stage));
        Drain(edit.Task);
        Drain(restored.PendingActivities);
        if (restored.FarmLines.FirstOrDefault()?.Goal.Name != stage.Name)
            throw new InvalidOperationException("An older report read replaced an edited plan.");
        startup.Close();
        var broken = reward with {Id = "bad-coffee", Kind = "coffee", Receipts = [null!]};
        foreach (var invalid in new[] { "{invalid", JsonSerializer.Serialize(broken) })
        {
            vm.Busy = true;
            vm.ApplyActivity(reward);
            // A bad historical line must not discard the good rows or imply zero spending.
            File.WriteAllLines(ledger, [JsonSerializer.Serialize(reward), invalid,
                JsonSerializer.Serialize(reward with {Id = "after-damage"})]);
            Drain(vm.PendingActivities);
            vm.Busy = false;
            if (!vm.FarmEditable || !vm.BriefEmpty.Contains("统计可能不完整") || vm.BriefSpent != "—" ||
                !vm.ResourceRows.Select(r=>r.ActionId).Order().SequenceEqual(["after-damage", reward.Id]))
                throw new InvalidOperationException("A bad receipt hid valid history, lost the warning or changed the plan.");
        }
        File.WriteAllText(ledger, JsonSerializer.Serialize(reward));
        vm.RefreshActivities();
        if (!vm.FarmEditable || vm.ResourceRows.Length != 1 || vm.BriefSpent == "—")
            throw new InvalidOperationException("Ledger recovery failed.");

        // Attach only the content to a hidden presentation source, as in
        // MotionPreview. Loading MainWindow itself would start device discovery.
        var home = Named<RadioButton>("HomeNav");
        var page = Named<Grid>("HomePage");
        var historyNav = Named<RadioButton>("HistoryNav");
        var logTab = Named<RadioButton>("LogTab");
        var optionsTab = Named<RadioButton>("OptionsTab");
        window.Content = null;
        frame.DataContext = vm;
        frame.Width = 1000;
        frame.Height = 597;
        using var surface = new HwndSource(new HwndSourceParameters("Offline log test", 1000, 597) {WindowStyle = 0});
        surface.RootVisual = frame;
        home.IsChecked = true;
        logTab.IsChecked = true;
        var tab = (Grid)VisualTreeHelper.GetParent(live);
        if (SystemParameters.ClientAreaAnimation && (!page.HasAnimatedProperties || tab.HasAnimatedProperties))
            throw new InvalidOperationException($"Unexpected nested animation: page={page.HasAnimatedProperties}, tab={tab.HasAnimatedProperties}.");
        Layout();
        if (window.IsLoaded || !live.IsVisible) throw new InvalidOperationException("Unexpected preview state.");
        void CheckFollow(int last)
        {
            Layout();
            Layout();
            var viewer = Viewer(live);
            if (vm.Logs.Count != 200 || vm.Logs[^1].Text != logs[last].Text ||
                Math.Abs(viewer.ScrollableHeight-viewer.VerticalOffset) > 1 ||
                live.ItemContainerGenerator.ContainerFromIndex(vm.Logs.Count-1) == null)
                throw new InvalidOperationException("Visible log did not follow the latest line.");
        }
        vm.Logs.Clear();
        foreach (var entry in logs.Take(200)) vm.Log(entry.Text);
        if (!live.Items.Cast<Entry>().SequenceEqual(vm.Logs.TakeLast(10)))
            throw new InvalidOperationException("Expected the ten latest distinct operations.");
        Toggle("LiveLogMode");
        CheckFollow(199);
        Viewer(live).ScrollToTop();
        Layout();
        vm.Log(logs[200].Text);
        Layout();
        Layout();
        if (Viewer(live).VerticalOffset > 1)
            throw new InvalidOperationException("New live output interrupted reading earlier lines.");
        CheckEnd(live);
        vm.Log(logs[201].Text);
        CheckFollow(201);
        optionsTab.IsChecked = true;
        Layout();
        for (int i = 202; i < 280; i++) vm.Log(logs[i].Text);
        logTab.IsChecked = true;
        historyNav.IsChecked = true;
        home.IsChecked = true;
        if (tab.HasAnimatedProperties) throw new InvalidOperationException("Nested animation survived a quick return.");
        CheckFollow(279);
        var meter = new ProgressBar {Style = (Style)window.FindResource("RoundedMeter")};
        frame.Children.Add(meter);
        Layout();
        Motion.SetPercent(meter, 35);
        Motion.SetPercent(meter, 80);
        var fill = (Decorator)meter.Template.FindName("PART_Indicator", meter);
        if (meter.Value != 80 || meter.HasAnimatedProperties ||
            SystemParameters.ClientAreaAnimation && fill.RenderTransform is not ScaleTransform {HasAnimatedProperties:true})
            throw new InvalidOperationException("Meter should animate its fill only.");
        vm.Animations = false;
        Motion.SetPercent(meter, 15);
        if (meter.Value != 15 || fill.RenderTransform.Value.M11 != 1)
            throw new InvalidOperationException("Disabled animation left the meter scaled.");
    }
}
