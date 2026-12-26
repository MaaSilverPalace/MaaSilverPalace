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

| 业务关键词 / 功能场景 | Python 核心实现 (`msa/`) | Pipeline 状态图 (`assets/pipeline/`) | 桌面端对应 (`desktop/`) | 优先运行的测试 (`tests/`) |
| --- | --- | --- | --- | --- |
| **进程入口 / JSON IPC / 急停 (F10)** | `__main__.py` (`handle`, `watch_pc_stop`, `main`)、`jobs.py` | `core.json` | `Worker.cs`、`Activity.cs`、`Workspace.cs` | `test_startup.py`、`test_audit_fixes.py` |
| **Pipeline 引擎 / 帧缓存 / 节点调度** | `pipeline/runtime.py`、`pipeline/context.py` (`FrameCache`)、`pipeline/routes.py`、`pipeline/actions.py`、`pipeline/recognition.py` | 全部 `*.json` | — | `test_pipeline_runtime.py` |
| **启动游戏 / 标题页 / 主界面导航 / 返回** | `startup.py`、`entry.py` (`unwind`)、`pipeline/handlers_enter.py` (`open_page`, `return_home`)、`probes.py` (`wait_for_arrival`) | `enter.json`、`nav_android.json`、`nav_pc.json` | `Startup.cs`、`Launch.cs` | `test_pipeline_enter.py`、`test_pc_launcher.py`、`test_local_probes.py` |
| **安卓设备 / ADB / MuMu 增强截图** | `adb.py` (`Android`, `discover`)、`capture.py` (`connect_mumu`)、`players.py` | — | `Workspace.cs` | `test_startup.py`、`test_activities.py` |
| **PC 窗口 / 键鼠输入 / 分辨率 / 权限** | `pc.py` (`PCDevice`, `scan`)、`pc_window.py` (`Window`, `Channel`)、`capabilities.py` | `nav_pc.json` | `Workspace.cs` | `test_pc_device.py`、`test_pc_resolution.py`、`test_pc_layout.py` |
| **视觉识别 / OCR / DirectML / 场景判定** | `vision.py` (`Vision`, `View`)、`batch_ocr.py` (`BatchOCR`)、`screens.py`、`states.py`、`pc_ui.py`、`viewport.py` (`ScreenDevice`) | `assets/states.json`、`assets/rules.json` | — | `test_vision_speedup.py`、`test_msa.py`、`test_pc_adaptation.py` |
| **邮件 / 活动签到 / 免费奖励弹窗** | `pipeline/handlers_daily.py`、`free_rewards.py`、`flow.py` (`Runner`) | `mail.json`、`sign.json` | `Daily.cs`、`TaskQueue.cs` | `test_pipeline_daily.py`、`test_free_rewards.py`、`test_daily_cycle.py` |
| **庄园 / 资产收取与协助** | `estate.py`、`pc_ui.py` (`estate_fields`)、`pipeline/handlers_daily.py` | `estate.json` | `TaskOptions.cs` | `test_pipeline_daily.py` |
| **侦探行令（纪事 / 行录 / 等级奖励）** | `warrant.py`、`warrant_claim.py`、`warrant_rewards.py`、`warrant_items.py`、`pc_warrant.py`、`pipeline/handlers_warrant.py` | `warrant.json`、`assets/warrant_guides.json` | `Warrant.cs`、`Warrant.xaml` | `test_pipeline_warrant.py`、`test_chronicle.py`、`test_level_rewards.py` |
| **自动战斗 / 角色轮换 / HUD 血量技能** | `combat.py` (`Hud`, `scan`, `fight`)、`combat_hud.py`、`pc_hud.py`、`rotation.py` (`Rotation`)、`party.py` | `battle.json` | `BattlePlan.cs`、`BattleQuotas.cs` | `test_combat.py`、`test_rotation.py`、`test_pc_rotation.py`、`test_pipeline_battle.py` |
| **刷本寻路 / 传送门 / 关卡目录 / 周本** | `combat_nav.py`、`route.py`、`dungeons.py`、`farming.py`、`pc_weekly.py` | `locate.json`、`battle.json`、`assets/dungeons.json` | `FarmPlanner.xaml*`、`Planning.cs`、`Plans.xaml*` | `test_farming.py`、`test_pc_weekly.py`、`test_pipeline_battle.py` |
| **体力（精力）计算 / 恢复剂 / 战后结算** | `energy.py`、`energy_clock.py`、`rewards.py`、`recovery.py`、`daily.py` | `battle.json` | `Today.cs`、`TodayReport.xaml*` | `test_energy.py`、`test_pc_settlement.py`、`test_recovery.py`、`test_daily.py` |
| **资源检查 / 回满时间 / 关闭游戏** | `pipeline/runtime.py`、`energy_clock.py`、`leisure.py` | 队列成功后按 `reportSchedule`、`closeAfterRun` 顺序执行 | `TaskQueue.cs`、`MainWindow.Runner.cs` | `test_leisure.py`、`test_pipeline_runtime.py`、`DesktopLayout/Program.cs` |
| **咖啡工坊 / 峰值营业 / 配单火候 / 行程** | `coffee.py`、`orders.py`、`pc_coffee.py`、`pc_orders.py`、`mission.py`、`leisure.py`、`pipeline/handlers_activity.py` | `activity.json`、`assets/coffee_stages.json` | `TaskOptions.cs` | `test_coffee.py`、`test_pc_cafe.py`、`test_leisure.py`、`test_queue_options.py` |
| **角色赠礼 / 访客对话 / 同谋侧写** | `gifting.py`、`gift_profile.py`、`pc_gift.py`、`pipeline/handlers_activity.py` | `activity.json`、`assets/gift_portraits.json` | `TaskOptions.cs` | `test_gift_profile.py`、`test_pc_visitors.py`、`test_queue_options.py` |
| **战斗课程 / 普攻练习 / 漫游宝箱 / 养成** | `practice.py`、`roam.py`、`growth.py`、`pipeline/handlers_tools.py` | `practice_lesson.json`、`roam.json`、`growth.json` | `Growth.cs`、`Growth.xaml*`、`MissionGuide.cs` | `test_pipeline_tools_activity.py` |
| **账本防重领 / 诊断日志脱敏 / 性能计时** | `ledger.py` (`Ledger`)、`diagnostics.py`、`profiling.py` | — | `Diagnostics.cs`、`DiagnosticBundle.cs` | `test_diagnostics.py`、`test_performance_profiling.py` |
| **桌面主窗口 / 定时调度 / 在线更新** | — | — | `MainWindow.xaml*`、`Overview.xaml*`、`TimerPlan.cs`、`Schedule.xaml*`、`UpdateChecker.cs`、`UpdatePackage.cs` | `tests/DesktopLayout/*.cs`（用 `dotnet run --project tests/DesktopLayout` 验证） |
| **AUTO-MAS 桥接** | `automas.py`、`automas_profile.py` | — | — | `test_automas_bridge.py`、`test_automas_profile.py`、`integrations/auto_mas_adapter/tests/` |

---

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
