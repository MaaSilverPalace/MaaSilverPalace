using System.Reflection;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using MSA;

// Replay the same JSON events as the worker, without starting it or discovering devices.
internal static class LogChecks
{
    internal static Entry[] Run(MainWindow window, Workspace vm, ItemsControl live, Action layout, Action<string> toggle)
    {
        var handle = typeof(MainWindow).GetMethod("Handle", BindingFlags.Instance | BindingFlags.NonPublic)!
            .CreateDelegate<Action<JsonElement>>(window);
        void Send(object message) => handle(JsonSerializer.SerializeToElement(message));
        void Observe(string kind, string progress) => Send(new
        {
            @event = "observation",
            item = new { @event = kind, key = "world_loading", label = "加载世界", progress,
                source = "日常任务", seconds = 8, reason = "转到主界面" }
        });
        void Expect(params string[] messages)
        {
            layout();
            if (!live.Items.Cast<Entry>().Select(e => e.Text).SequenceEqual(messages))
                throw new InvalidOperationException("Key operations were lost, reordered or mixed with diagnostic output.");
        }

        vm.Logs.Clear();
        Observe("进度", "50%");
        Expect();
        toggle("LiveLogMode");
        Expect("加载世界 · 50%");
        toggle("LiveLogMode");

        vm.Logs.Clear();
        const string start = "正在执行进入游戏";
        const string launch = "正在启动安卓国服，等待游戏进入前台，限时 60 秒";
        const string click = "已点击进入游戏";
        Send(new { @event = "task", task = "enter", status = "running", message = start });
        Send(new { @event = "log", message = "图像识别 · DirectML 快速模式" });
        Send(new { @event = "log", message = launch });
        Send(new { @event = "log", message = click });
        Observe("进入", "0%");
        for (int i = 1; i <= 100; i++) Observe("进度", $"{i}%");
        Observe("结束", "100%");
        Send(new { @event = "task", task = "enter", status = "done", message = "已进入主界面" });
        Expect(start, launch, click, "开始加载游戏场景", "进入游戏 · 已进入主界面");
        var first = (FrameworkElement)live.ItemContainerGenerator.ContainerFromIndex(0);
        var second = (FrameworkElement)live.ItemContainerGenerator.ContainerFromIndex(1);
        if (second.TranslatePoint(new Point(), live).Y <= first.TranslatePoint(new Point(), live).Y)
            throw new InvalidOperationException("Distinct operations must occupy separate rows.");

        // Saving the run must preserve both its visible actions and its hidden progress events.
        var copy = JsonSerializer.Deserialize<Entry[]>(JsonSerializer.Serialize(vm.Logs))!;
        if (copy.Length != 107 || !copy.SequenceEqual(vm.Logs) || copy[4].Text != "加载世界 · 0%")
            throw new InvalidOperationException("Detailed events did not survive a history round trip.");
        for (int i = 0; i < 240; i++)
            Send(new { @event = "log", message = $"奖励标记 ({i}, 230) · 视角横移 25 像素" });
        Expect(start, launch, click, "开始加载游戏场景", "进入游戏 · 已进入主界面");
        toggle("LiveLogMode");
        if (live.Items.Count != 200 || !live.Items.Cast<Entry>().SequenceEqual(vm.Logs))
            throw new InvalidOperationException("Detail buffer must still show the last 200 messages.");
        toggle("LiveLogMode");

        vm.Logs.Clear();
        const string take = "已点击领取全部邮件附件";
        const string claim = "邮件领取已提交，等待物品结果";
        foreach (var line in new[] { "已点击菜单", take, claim, "已点击关闭奖励提示", "已按 Esc 返回上一级" })
            Send(new { @event = "log", message = line });
        Expect(take, claim);
        vm.Log("已点击菜单", "warning");
        Expect(take, claim, "已点击菜单");

        vm.Logs.Clear();
        const string energy = "精力 12/240 · 预计 12-28 13:45:00 回满";
        const string threshold = "预计恢复至 30 点 12-27 12:45:00";
        const string schedule = "空闲行程 10/10 · 已回满";
        Send(new { @event = "energy_clock", message = energy + "\n" + threshold });
        Send(new { @event = "schedule", message = schedule });
        Send(new { @event = "task", task = "resources", status = "done", message = "已核实精力和空闲行程" });
        Expect(energy, threshold, schedule, "资源检查 · 已核实精力和空闲行程");
        vm.Logs.Clear();
        return copy;
    }
}
