<p align="center">
  <img src="desktop/Art/AshleyTransparent.png" alt="MaaSilverPalace" width="88">
</p>

<h1 align="center">MaaSilverPalace</h1>

<p align="center">
  基于 MaaFramework 的《白银之城》国服日常与自动战斗助手
</p>

<p align="center">
  <a href="docs/usage.md"><strong>使用说明</strong></a> ·
  <a href="docs/reference.md">功能参考</a> ·
  <a href="docs/dungeon-routes.md">副本路线</a> ·
  <a href="docs/combat-roles.md">角色战斗手法</a> ·
  <a href="docs/capability-audit.md">实测记录</a>
</p>

**MaaSilverPalace** 在 Windows 上运行，支持 PC 客户端和安卓模拟器。你可以按角色培养目标查找材料来源，把对应的副本加入体力计划，再和免费日常一起运行。

<p align="center"><strong>默认日常顺序</strong>　邮件 → 活动签到 → 地产收益 → 按计划刷本 → 侦探行令</p>

![MaaSilverPalace 总览，显示剩余精力、今日任务、行令进度和上次运行结果](docs/preview/overview-today.png)

## 核心功能

- **任务队列**　直接[拖动日常任务排序](docs/preview/queue-sort.png)，在队首和队尾勾选启动或关闭游戏。支持单独运行、组合执行和按周定时。免费日常支持只检查或自动领取。
- **体力计划**　每个副本可单独指定难度、策略和次数。智能倍率会扣除预留精力，按可用预算选择单倍或双倍奖励。精力纪事达标后仍按计划刷本。
- **自动战斗**　支持技能轮换、角色蓄力和多角色轮换。侦探在重力势能充满时长按技能，灰姑娘和馨西亚二世则根据各自的战斗状态长按普攻。
- **侦探行令**　选择当日、本周和本期纪事，领取达标的纪事和已解锁的等级奖励。
- **单次任务**　在[任务中心](docs/preview/home.png)左下方选择合成、赠礼或咖啡工坊，也可以按住任务名拖到上方队列，松手后自动勾选，按排列顺序各执行一次。点击减号移回下方。这三项不随日常全选或定时任务执行。
- **今日简报**　查看[已结算的局数、精力消耗和物品收益](docs/preview/today-report.png)。[运行记录](docs/preview/records.png)左侧按次列出任务，右侧显示选中那次的日志。

<details>
<summary>展开查看培养目标、体力计划、侦探行令和定时任务（示例数据）</summary>

| 培养目标 · 查看材料来源 | 体力计划 · 预估局数与消耗 |
| :---: | :---: |
| ![按角色查看培养材料和对应副本](docs/preview/growth.png) | ![按副本安排难度、策略和次数](docs/preview/task-farm.png) |
| **侦探行令 · 设置领取范围** | **定时任务 · 安排每周日常** |
| ![选择纪事和等级奖励](docs/preview/warrant.png) | ![按星期、时间和任务设置定时计划](docs/preview/timer-daily.png) |

</details>

## 平台支持

运行环境为 **Windows x64**，游戏界面需使用简体中文。

| 项目 | PC 国服 | 安卓模拟器 |
| --- | --- | --- |
| 游戏画面 | 1920 × 1080 窗口模式 | 支持多种 16:9 横屏分辨率 |
| 连接方式 | 检测国服启动器和游戏窗口 | 选择模拟器实例或手动连接 ADB |
| 操作方式 | 键鼠和游戏快捷键，游戏需保持在前台 | 通过 ADB 点击、滑动和发送返回键 |
| 战斗实测 | 「实战锻炼」一阶分段完成单倍结算，三阶验证了多角色轮换 | MuMu 上「燃烧实验」二阶自动完成单局战斗和单倍结算 |

部分副本连刷时仍需人工接手。各关卡的入口、通关和结算情况见[副本路线](docs/dungeon-routes.md)与[实测记录](docs/capability-audit.md)。

## 技术实现

- **[桌面界面](desktop/MainWindow.xaml)**　使用 C#、WPF 和 .NET 10 构建任务中心、体力计划、定时任务与运行记录页面。
- **[任务编排](msa/pipeline/runtime.py)**　MaaFramework 6 Pipeline 定义任务顺序和页面跳转，Python 3.12 负责执行操作与处理异常。
- **[画面识别](msa/vision.py)**　PP-OCRv5 读取文字和数值，模板匹配定位图标。可选用 [ONNX Runtime 与 DirectML](msa/batch_ocr.py) 加速批量识别。
- **[战斗控制](msa/combat.py)**　根据实时画面判断技能和换人时机，分别通过 PC 键鼠与安卓触控执行。
- **[本地记录](msa/ledger.py)**　设置、模板和运行日志保存在本机。提交前记录操作编号，避免同一次运行重复提交。
