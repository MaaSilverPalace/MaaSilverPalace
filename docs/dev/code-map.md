# MSA 项目代码地图（Code Map）

> 用途：供 AI 与开发者把「自然语言需求」一步映射到**具体源码文件、Pipeline 图与对应单测**，配合 `python tools/gen_symbol_map.py <文件或关键词>` 直接获取函数/类实时行号，避免全仓搜索或整篇读取千行大文件。

---

## 1. 架构分层速览

| 层级 | 目录 | 职责与通讯边界 |
| --- | --- | --- |
| Windows 桌面端 | `desktop/` | C# / WPF (.NET 10) 界面、任务勾选、定时计划、更新检查、诊断包导出；通过 `Worker.cs` 子进程标准输入输出（按行 JSON）驱动 Python 执行器。 |
| Python 执行器 | `msa/` | Python 3.12 + MaaFramework / DirectML 状态机、Pipeline 节点处理器、OCR 与模板识别、ADB（安卓）与 Win32 窗口（PC）控制。 |
| Pipeline 图与资源 | `assets/` | `assets/pipeline/*.json` 声明任务状态图；`templates/`（安卓）与 `templates-pc/`（PC）存放匹配图标；顶层 `*.json` 定义关卡、咖啡、行令、赠礼静态规则。 |
| AUTO-MAS 插件桥 | `integrations/auto_mas_adapter/` | 外部调度器适配层，与 `msa/automas.py`、`msa/automas_profile.py` 对接。 |
| 离线基准与工具 | `tools/` | 视觉耗时基准（`benchmark_vision.py`）、PC 缩放对比（`compare_pc_resize.py`）、PC 分辨率检查（`pc_resolution.py`）、符号行号索引（`gen_symbol_map.py`）。 |

---

## 2. 业务场景 → 文件与测试映射表

一键运行跨模块的状态判断、操作回执及中断恢复，见[一键执行验收表](one-click-stability.md)。编号对应重构前的 27 项静态审查。

| 业务关键词 / 功能场景 | Python 核心实现 (`msa/`) | Pipeline 状态图 (`assets/pipeline/`) | 桌面端对应 (`desktop/`) | 优先运行的测试 (`tests/`) |
| --- | --- | --- | --- | --- |
| **进程入口 / JSON IPC / 急停 (F10)** | `__main__.py` (`handle`, `watch_pc_stop`, `main`)、`jobs.py` | `core.json` | `Worker.cs`、`Activity.cs`、`Workspace.cs` | `test_startup.py`、`test_audit_fixes.py` |
| **Pipeline 引擎 / 帧缓存 / 节点调度** | `pipeline/runtime.py`、`pipeline/context.py` (`FrameCache`)、`pipeline/routes.py`、`pipeline/actions.py`、`pipeline/recognition.py` | 全部 `*.json` | — | `test_pipeline_runtime.py` |
| **启动游戏 / 标题页 / 主界面导航 / 返回** | `startup.py`、`entry.py` (`unwind`)、`android_navigation.py` (`close_page`)、`pipeline/handlers_enter.py` (`open_page`, `return_home`)、`probes.py` (`wait_for_arrival`) | `enter.json`、`nav_android.json`、`nav_pc.json` | `Startup.cs`、`Launch.cs` | `test_pipeline_enter.py`、`test_pc_launcher.py`、`test_local_probes.py`、`test_recognition_recovery.py` |
| **安卓设备 / ADB / MuMu 增强截图** | `adb.py` (`Android`, `discover`)、`capture.py` (`connect_mumu`)、`players.py` | — | `Workspace.cs` | `test_startup.py`、`test_activities.py` |
| **PC 窗口 / 键鼠输入 / 分辨率 / 权限** | `pc.py` (`PCDevice`, `scan`)、`pc_window.py` (`Window`, `Channel`)、`capabilities.py` | `nav_pc.json` | `Workspace.cs` | `test_pc_device.py`、`test_pc_resolution.py`、`test_pc_layout.py` |
| **视觉识别 / OCR / DirectML / 场景判定** | `vision.py` (`Vision`, `View`)、`batch_ocr.py` (`BatchOCR`)、`screens.py`、`states.py`、`pc_ui.py`、`viewport.py` (`ScreenDevice`) | `assets/states.json`、`assets/rules.json` | — | `test_vision_speedup.py`、`test_msa.py`、`test_pc_adaptation.py` |
| **邮件 / 活动签到 / 免费奖励弹窗** | `pipeline/handlers_daily.py`、`free_rewards.py`、`flow.py` (`Runner`) | `mail.json`、`sign.json` | `Daily.cs`、`TaskQueue.cs` | `test_pipeline_daily.py`、`test_free_rewards.py`、`test_daily_cycle.py` |
| **庄园 / 资产收取与协助** | `estate.py`、`pc_ui.py` (`estate_fields`)、`pipeline/handlers_daily.py` | `estate.json` | `TaskOptions.cs` | `test_pipeline_daily.py` |
| **侦探行令（纪事 / 行录 / 等级奖励）** | `warrant.py`、`warrant_claim.py`、`warrant_rewards.py`、`warrant_items.py`、`pc_warrant.py`、`pipeline/handlers_warrant.py` | `warrant.json`、`assets/warrant_guides.json` | `Warrant.cs`、`Warrant.xaml` | `test_pipeline_warrant.py`、`test_chronicle.py`、`test_level_rewards.py` |
| **自动战斗 / 角色适配 / 角色轮换 / HUD 血量技能** | `combat.py` (`Hud`, `scan`, `fight`)、`combat_modes.py`、`roles.py` (`tactics_for`)、`rotation.py` (`Rotation`)、`combat_hud.py`、`pc_hud.py`、`party.py` | `battle.json` | `TaskOptions.cs`、`BattlePlan.cs`、`BattleQuotas.cs` | `test_combat.py`、`test_rotation.py`、`test_pc_rotation.py`、`test_detective_pc_combo.py`、`test_pipeline_battle.py` |
| **PC 侦探连招与弹量复核** | `roles.py` (`AdaptiveDetective`, `AmmoFeedback`)、`viewport.py` (`PCFrame`)、`combat_hud.py` (`pc_controls`)、`pc_hud.py`、`combat.py` (`fight`) | `battle.json` | 同上 | `test_pc_detective_feedback.py`、`test_pc_detective_hud.py`、`test_pc_detective_empty.py`、`test_pc_hud_crops.py` |
| **刷本寻路 / 传送门 / 关卡目录 / 周本** | `combat_nav.py`、`route.py`、`dungeons.py`、`farming.py`、`pc_weekly.py` | `locate.json`、`battle.json`、`assets/dungeons.json` | `FarmPlanner.xaml*`、`Planning.cs`、`Plans.xaml*` | `test_farming.py`、`test_pc_weekly.py`、`test_pipeline_battle.py` |
| **体力（精力）计算 / 恢复剂 / 战后结算** | `energy.py`、`energy_clock.py`、`rewards.py`、`recovery.py`、`daily.py` | `battle.json` | `Today.cs`、`TodayReport.xaml*` | `test_energy.py`、`test_pc_settlement.py`、`test_recovery.py`、`test_daily.py` |
| **资源检查 / 回满时间 / 关闭游戏** | `pipeline/runtime.py`、`energy_clock.py`、`leisure.py` | 队列成功后按 `reportSchedule`、`closeAfterRun` 顺序执行 | `TaskQueue.cs`、`MainWindow.Runner.cs` | `test_leisure.py`、`test_pipeline_runtime.py`、`DesktopLayout/Program.cs` |
| **咖啡工坊 / 峰值营业 / 配单火候 / 行程** | `coffee.py`、`orders.py`、`pc_coffee.py`、`pc_orders.py`、`mission.py`、`leisure.py`、`pipeline/handlers_activity.py` | `activity.json`、`assets/coffee_stages.json` | `TaskOptions.cs` | `test_coffee.py`、`test_pc_cafe.py`、`test_leisure.py`、`test_queue_options.py` |
| **角色赠礼 / 访客对话 / 同谋侧写** | `gifting.py`、`gift_profile.py`、`pc_gift.py`、`pipeline/handlers_activity.py` | `activity.json`、`assets/gift_portraits.json` | `TaskOptions.cs` | `test_gift_profile.py`、`test_pc_visitors.py`、`test_queue_options.py` |
| **战斗课程 / 普攻练习 / 漫游宝箱 / 养成** | `practice.py`、`roam.py`、`growth.py`、`pipeline/handlers_tools.py` | `practice_lesson.json`、`roam.json`、`growth.json` | `Growth.cs`、`Growth.xaml*`、`MissionGuide.cs` | `test_pipeline_tools_activity.py` |
| **账本防重领 / 诊断日志脱敏 / 性能计时** | `ledger.py` (`Ledger`)、`diagnostics.py`、`profiling.py` | — | `Diagnostics.cs`、`DiagnosticBundle.cs` | `test_diagnostics.py`、`test_performance_profiling.py` |
| **桌面主窗口 / 定时调度 / 在线更新** | — | — | `MainWindow.xaml*`、`Overview.xaml*`、`TimerPlan.cs`、`Schedule.xaml*`、`UpdateChecker.cs`、`UpdatePackage.cs` | `tests/DesktopLayout/*.cs`（用 `dotnet run --project tests/DesktopLayout` 验证） |
| **启动器界面性能 / 日志摘要与滚动 / 账本刷新** | — | — | `MainWindow.xaml*`、`Workspace.cs`、`LogView.cs`、`Activity.cs`、`Today.cs`、`Diagnostics.cs`、`Motion.cs` | `tests/DesktopLayout/UiLoadChecks.cs`（用 `dotnet run -c Release --project tests/DesktopLayout -- --ui-load` 离线验证长日志、连续更新和动效） |
| **AUTO-MAS 桥接** | `automas.py`、`automas_profile.py` | — | — | `test_automas_bridge.py`、`test_automas_profile.py`、`integrations/auto_mas_adapter/tests/` |

---

## PC 国服实测

后续 PC 测试优先用同一个入口 `tools/pc_probe.ps1`。在仓库根目录运行。先用 `status` 检查客户端和工具权限。游戏以管理员运行时，实测命令在脚本名后加 `-Admin`，按 Windows 提示授权。测试时保持游戏在前台，按 F10 停止。不要同时启动桌面任务。

```powershell
.\tools\pc_probe.ps1 status
.\tools\pc_probe.ps1 observe --frames 2
.\tools\pc_probe.ps1 replay .\pause.png .\confirm.png .\score.png
```

`replay` 只读本地截图，多张图共用一次 OCR 初始化。实测时用 `--data` 指定正在使用的助手的 user 目录，让设备锁和账本与桌面端一致。省略时沿用 `MSA_DATA` 或项目自己的 user 目录。以下示例使用桌面 PC 安装版。

```powershell
$data = Join-Path $env:LOCALAPPDATA 'Programs\MaaSilverPalace-PC\user'
.\tools\pc_probe.ps1 -Admin --data $data trial --stage 狼王的狩猎
```

- `trial` 沿用当前队伍，默认打 1 局最高已解锁难度。上例选择「行装整顿」首个副本。进本前仍需核实至少 30 精力和计划余量。战后核对奖励页，放弃奖励并退出，不领奖、不补充精力。
- 默认读取 `settings.json` 的战斗模式、时限、按键间隔和长短按时长。当前设备已启用的计划若单独指定该关卡模式，以关卡设置为准。两者都未设置时默认「技能轮换」。单局不支持「实战普攻」。末尾加 `--mode adaptive` 可仅本次使用「角色适配」，不改保存的设置。实测与正式流程共用角色手法，见 `tools/pc_probe_battle.py`、`tests/test_pc_probe_battle.py`。
- `.\tools\pc_probe.ps1 -Admin --data $data peak --points 500` 从「峰值营业」开始制作页开一局。首次达到或超过目标后核实营收，依次点暂停、退出经营、确认和评分页。客户端确认框可能写「日常营业关卡」。到领奖页停下，失败时只退出，不重开。要按单数测试，把 `--points 500` 换成 `--orders 1`。
- 已经停在暂停、结束经营、评分或结算页时，可用 `peak-exit --revenue 600 --orders 5` 接续退出。只填写本局真实读数。这个命令不会开新局，评分或订单不符时会停止。
- 使用 `request .\task.json` 预览现有执行器请求，支持 `run`、`practice`、`growth`、`locate`、`activity`。预览只核对操作类型、设备绑定和启动选项。明确授权后加 `--execute` 才会执行任务，执行可能消耗游戏资源。不要包含自动启动、关闭或分辨率修改指令。
- `-Admin` 的日志保存在 `.local/pc-probe/`。普通模式输出到终端，子命令前可以传 `--log` 指定新的日志文件。没有 PowerShell 时可在项目虚拟环境里使用 `python -m tools.pc_probe --help`。

## 3. 超长文件清单（>800 行，严禁整篇 `read_file`）

读取以下文件前，**必须**先执行 `python tools/gen_symbol_map.py <文件名>` 或 `git grep -n "<符号>" <文件名>` 获取精确行号，再按 `StartLine` / `EndLine` 局部读取：

- **Python 核心**：`msa/combat_nav.py` (~950L)、`msa/combat.py` (~830L)、`msa/vision.py` (~785L)、`msa/warrant.py` (~740L)
- **WPF 桌面端**：`desktop/MainWindow.xaml` (~990L)
- **大型测试集**：`tests/test_combat.py` (~2060L)、`tests/test_msa.py` (~1910L)、`tests/DesktopLayout/Program.cs` (~1430L)、`tests/test_pipeline_daily.py` (~1345L)、`tests/test_pipeline_enter.py` (~1180L)、`tests/test_pipeline_battle.py` (~1165L)、`tests/test_pipeline_warrant.py` (~1075L)、`tests/test_pipeline_tools_activity.py` (~1065L)

### 拆分后的模块协作（保持原导入路径兼容）

- **视觉**：`vision.py`（`Vision` 引擎与 `save_icon`）聚合 `vision_data.py`（规则/场景常量）、`vision_view.py`（`Hit`/`View`）、`vision_helpers.py`（无状态识别辅助）、`vision_engine.py`（Maa 引擎构造）。
- **流程**：`flow.py`（`Runner` 核心）继承 `flow_enter.py`（进入/重启）与 `flow_rewards.py`（邮件/签到/日常），配置类型在 `flow_types.py`；`msa.flow.uniform` 仍用于延迟抖动。
- **战斗**：`combat.py`（战斗主循环与结算编排）聚合 `combat_read.py`（HUD 读取解析）与 `combat_settlement.py`（账本核对/领奖复核）；`combat_nav.py` 提供阶段定位原语，`pipeline/handlers_battle_nav.py` 仅做节点路由。
- **面板**：`screens.py` 为门面，实现在 `screens_base.py` 与 `screens_battle.py`。
- **咖啡/赠礼**：`coffee.py` + `coffee_view.py`、`gifting.py` + `gifting_view.py`，读取逻辑与流程逻辑分离。
- **赠礼头像**　`gift_profile.py` 读取 `assets/templates/gift/` 下的角色及外观模板。[模板更新与截图复核](gift-avatar-prototype.md)对应 `tests/test_gift_avatars.py`。
- **安卓峰值营业录像回放**　安装 `requirements-fast.txt` 后用 `python tools/replay_coffee.py --help` 查看参数。回放使用录像帧和临时账本，模拟输入不会传给设备。用 `--expect` 核对片段单数，录到领奖后余额时可加 `--receipt`。跳过停顿的结果应单列。
- **Pipeline 处理器**：`handlers_enter.py` 聚合 `nav_common.py` / `nav_pc.py` / `nav_android.py`；`handlers_daily.py` 聚合 `daily_common.py`、`handlers_daily_mail.py`、`handlers_daily_sign.py`、`handlers_daily_estate.py`。
- **桌面端**：`MainWindow.xaml.cs` 拆为多个 `partial class` 文件（`MainWindow.Updates.cs`、`MainWindow.Settings.cs`、`MainWindow.Runner.cs`、`MainWindow.Diagnostics.cs`、`MainWindow.Capture.cs`）。
