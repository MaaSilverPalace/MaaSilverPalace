using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;

namespace MSA;

public partial class MainWindow
{
    private sealed record Destination(string Name, string Section, string Symbol, string Aliases, Action Open);

    private IEnumerable<Destination> Destinations()
    {
        foreach (var task in vm.OrderedTasks.Where(t => t.HasSettings && t != vm.BattleTask))
            yield return new(task.Label, "任务设置", task.Symbol, task.Id switch
            {
                "warrant" => "大月卡 战令 通行证 行录 等级奖励 一键收取 领取行令 纪事 领取设置",
                "coffee" => "峰值营业 行程 预留行程 古董币",
                "gift" => "赠送 礼物 送礼 灰姑娘 馨西亚二世 角色侧写",
                _ => ""
            }, () => OnOverview("configure", task));
        yield return new("咖啡工坊 · 普通关卡", "通关", "\uEC32", "日常营业 通关 普通关卡", () => CoffeeNav.IsChecked=true);
        yield return new("单次挑战", "体力计划", "\uE73A", "指定副本 单倍 一局 打一局 燃烧实验", OpenSingleStage);
        yield return new("今日简报", "总览", "\uE9D5", "每日 日常 今日执行 结果 收支 汇总 消耗 掉落 核实", () => OnOverview("report", null));
        yield return new("刷本与体力", "体力计划", "\uE945", "自动战斗 常规战斗 日常清体力 一阶 普攻 技能 单倍 双倍 切人 换人 连招 侦探 灰姑娘 馨西亚二世 刷本计划 副本规划 难度 自动 智能 预留 预约 稳定剂 用药 补充精力 局数 消耗上限 精力上限 倍率 战斗策略 长按 蓄力时长 刷本上限 次数 进度 打本 快速移动 周本 " +
            string.Join(" ",PracticeSettings.Modes.Select(mode => mode.Label)) + " " +
            string.Join(" ",vm.FarmStages.Select(stage => stage.Name)), OpenCharge);
        yield return new("战斗时限、按键与测试", "体力计划", "\uE7FC", "每局时限 普攻间隔 短按时长 仅定位难度页 精力补充 补充预览", () =>
        {
            PlanNav.IsChecked=true;
            PlansPage.ShowCharge(expandAdvanced:true);
        });
        yield return new("材料目录", "体力计划", "\uE8A9", "历练 材料 精力 副本", () => { PlanNav.IsChecked = true; PlansPage.ShowCatalog("stages"); });
        yield return new("培养目标", "体力计划", "\uE77B", "角色 周奖励 来源 采集区 大世界 材料", () => { PlanNav.IsChecked = true; PlansPage.ShowCatalog("growth"); });
        yield return new("材料估算", "体力计划", "\uE945", "精力 预算 次数 排序 预留 上限 核对", OpenBudget);
        yield return new("定时任务", "自动化", "\uE823", "计划 时间 自动 星期 每日", OpenTimer);
        yield return new("检查更新", "设置", "\uE72C", "助手更新 版本 GitHub Mirror酱 下载 新版 自动检查更新 立即更新 原目录安装 更新说明 校验 SHA256 数据目录 升级 迁移", ShowUpdates);
        yield return new("连接与启动", "设置", "\uE7F4", "进入游戏 登录 启动 超时 更新重启 MuMu ADB 模拟器 地址 运行平台 PC 国服 雷电 LDPlayer 夜神 逍遥 蓝叠 BlueStacks", ShowConnection);
        yield return new("偏好与高级", "设置", "\uE713", "动效 调试" + (vm.IsAndroid ? " MuMu 增强截图" : ""), () =>
        {
            DeviceNav.IsChecked = true;
            AutomationTab.IsChecked = true;
        });
        yield return new("本地诊断与反馈", "设置", "\uE713", "诊断包 导出日志 复制本次日志 问题反馈 上报 报错 崩溃 脱敏 支持", () =>
        {
            DeviceNav.IsChecked = true;
            AutomationTab.IsChecked = true;
            PreferencesScroll.ScrollToTop();
        });
        yield return new("识别与响应时间", "设置", "\uE713", "等待 间隔 超时 调优 侦探教学 " + (vm.IsPc ? "启动并探测 PC 普攻测试" : "安卓普攻测试"), () =>
        {
            DeviceNav.IsChecked = true;
            AutomationTab.IsChecked = true;
            AdvancedTiming.IsExpanded = true;
            AdvancedTiming.BringIntoView();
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
        yield return new("运行记录", "历史", "\uE81C", "任务记录 日志", () => OpenRecords());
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
