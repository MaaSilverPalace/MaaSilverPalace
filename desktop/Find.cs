using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;

namespace MSA;

public partial class MainWindow
{
    private sealed record Destination(string Name, string Section, string Symbol, string Aliases, Action Open);

    private IEnumerable<Destination> Destinations()
    {
        foreach (var task in vm.DailyTasks)
            yield return new(task.Label, "任务设置", task.Symbol, task.Id switch
            {
                "mail" => "邮箱 附件 领取",
                "sign" => "十四日推演 开幕 每日 自动领取",
                "warrant" => "大月卡 战令 纪事 只检查 自动领取 领等级奖励 行录",
                "estate" => "城市地产 收取 收益 证券 古董币 冷却",
                "battle" => "刷本计划 副本规划 刷本上限 次数 进度 打本 战斗 实战锻炼 一阶 普攻 技能 间隔 精力补充 预览 快速移动 双倍 多角色轮换 切人 换人 角色蓄力 侦探 灰姑娘 馨西亚二世 周本 " + string.Join(" ", vm.FarmStages.Select(stage => stage.Name)),
                _ => ""
            }, () => OnOverview("configure", task));
        yield return new("行令日常", "任务设置", "\uE73A", "每日 代办 托管 单倍 精力 自动战斗 按需 燃烧实验 日常设置 单次挑战 打一局", () => OnOverview("daily", null));
        yield return new("今日简报", "总览", "\uE9D5", "每日 日常 今日执行 结果 收支 汇总 消耗 掉落 核实", () => OnOverview("report", null));
        yield return new("刷本与体力", "体力计划", "\uE945", "刷本计划 副本规划 难度 自动 智能 预留 预约 稳定剂", OpenCharge);
        yield return new("材料目录", "体力计划", "\uE8A9", "历练 材料 精力 副本", () => { PlanNav.IsChecked = true; PlansPage.ShowCatalog("stages"); });
        yield return new("培养目标", "体力计划", "\uE77B", "角色 周奖励 来源 采集区 大世界 材料", () => { PlanNav.IsChecked = true; PlansPage.ShowCatalog("growth"); });
        yield return new("材料估算", "体力计划", "\uE945", "精力 预算 次数 排序 预留 上限 核对", () => OpenPlans(false));
        yield return new("定时任务", "体力计划", "\uE823", "计划 时间 自动 星期 每日", () => OpenPlans(true));
        yield return new("侦探行令", "行令", "\uE8D7", "大月卡 战令 通行证 行录 等级奖励 一键收取 领取行令 经验 本周 当日 本期 纪事 进度", () => WarrantNav.IsChecked = true);
        yield return new("行令待办", "行令", "\uE8D7", "未完成 剩余 合成 赠礼 送礼 灰姑娘 馨西亚二世 角色侧写 进度 周常 每日 行程 咖啡", () => OnOverview("todo", null));
        yield return new("咖啡工坊", "行令", "\uE8D7", "日常营业 配单 选关 首通 咖啡豆 杯型 牛奶 糖浆 雪顶 火候", () =>
        {
            WarrantNav.IsChecked = true;
            vm.OpenCoffee();
        });
        yield return new("资源记录", "行令", "\uE81C", "合成 赠礼 咖啡工坊 空闲行程 库存 扣除 物品变化 核对", () =>
        {
            WarrantNav.IsChecked = true;
            WarrantPage.ShowFirst("resources");
        });
        yield return new("连接与启动", "设置", "\uE7F4", "进入游戏 登录 启动 超时 更新重启 MuMu ADB 模拟器 地址 运行平台 PC 国服 雷电 LDPlayer 夜神 逍遥 蓝叠 BlueStacks", ShowConnection);
        yield return new("偏好与高级", "设置", "\uE713", "截图 增强 等待 监测 间隔 超时 动效 调试 侦探教学", () =>
        {
            DeviceNav.IsChecked = true;
            AutomationTab.IsChecked = true;
        });
        yield return new("识别调试", "工具", "\uE722", "图标 模板 截图 OCR 校准", () =>
        {
            if (!vm.ShowDebugTools)
            {
                vm.ShowDebugTools = true;
                vm.Changed(nameof(Workspace.ShowDebugTools));
            }
            PreviewNav.IsChecked = true;
        });
        yield return new("运行日志", "任务", "\uE9D5", "记录 进度", () =>
        {
            HomeNav.IsChecked = true;
            LogTab.IsChecked = true;
        });
        yield return new("任务记录", "运行记录", "\uE81C", "历史 结果", () => OpenRecords(RunsTab));
        yield return new("状态时间线", "运行记录", "\uE81C", "等待 进度", () => OpenRecords(TimelineTab));
        yield return new("总览", "首页", "\uE80F", "计划 快捷启动", () => OverviewNav.IsChecked = true);
    }

    private void OpenFinder(object sender, RoutedEventArgs e)
    {
        Finder.Visibility = Visibility.Visible;
        Query.Clear();
        Filter();
        Query.Focus();
    }
    private void DismissFind(object sender, MouseButtonEventArgs e) => CloseFind(sender, e);
    private void CloseFind(object sender, RoutedEventArgs e)
    {
        Finder.Visibility = Visibility.Collapsed;
        FindButton.Focus();
    }
    private void FindMatches(object sender, TextChangedEventArgs e)
    {
        if (IsInitialized) Filter();
    }
    private void Filter()
    {
        var key = Query.Text.Trim();
        Found.ItemsSource = Destinations()
            .Where(d => (d.Name + " " + d.Section + " " + d.Aliases).Contains(key, StringComparison.OrdinalIgnoreCase))
            .OrderByDescending(d => d.Name.Contains(key, StringComparison.OrdinalIgnoreCase)).ToList();
        Found.SelectedIndex = Found.Items.Count > 0 ? 0 : -1;
        if (Found.SelectedItem != null) Found.ScrollIntoView(Found.SelectedItem);
        FinderTitle.Text = Found.Items.Count == 0 ? "没有匹配的任务或设置" : "搜索任务和设置";
    }
    private void PickResult(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { DataContext: Destination destination })
        {
            CloseFind(sender, e);
            destination.Open();
        }
    }
    private void FilterKey(KeyEventArgs e)
    {
        if (e.Key == Key.Escape) CloseFind(this, e);
        else if (e.Key == Key.Enter && Found.SelectedItem is Destination destination)
        {
            CloseFind(this, e);
            destination.Open();
        }
        else if (e.Key is Key.Up or Key.Down && Found.Items.Count > 0)
        {
            Found.SelectedIndex = Math.Clamp(Found.SelectedIndex + (e.Key == Key.Up ? -1 : 1), 0, Found.Items.Count - 1);
            Found.ScrollIntoView(Found.SelectedItem);
        }
        else return;
        e.Handled = true;
    }
}
