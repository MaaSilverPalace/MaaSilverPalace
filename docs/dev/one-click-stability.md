# PC 与安卓一键执行验收表

本轮以合并后的 `5796b23` 为基线，随后在重构分支合入本地 `main` 的启动器更新 `a1aea69`。编号沿用[静态审查](one-click-flow-review.md)。[参考项目对照](one-click-stability-comparison.md)中列出了 MaaEnd 和绝区零一条龙的具体代码版本。

## 一次输入怎样结束

1. **找目标。** 普通导航用 `Runner.confirm_control`，赠礼和咖啡用 `jobs.stable`。位置可以小幅抖动。遇到过场或缺帧时清掉旧坐标，等同一控件连续两次出现，再用最新位置操作。明确换页、选中对象改变或价格冲突时停止。
2. **只提交一次。** 操作后的旧画面仍然可见时，等待目标页面或回执。月卡、战斗胜利、余额变化和安全返回是各自独立的结果。对只记录点击的批量免费收取，日志仅描述已发出的动作。
3. **决定是否继续。** 提交前失败且能安全返回时，保留当前任务的「需确认」状态并继续下一项。结果未明时保留原记录，由原设备核对。恢复只处理已确认的客户端异常退出。手动停止、失去焦点和实际崩溃分别处理。

## 事务所回放

PC 快捷栏展开后，右侧可能显示 Esc，Alt 移到左侧。对齐的「互动」「对话」两行、选中行金边和对应 F 键能独立确认互动面板。上排选中时只切换一次，下排确认后按 F。两排键帽同时出现、键帽与 OCR 冲突或金边指向另一行时不按键。

从窗口截图提取 1920 × 1080 客户区，用 `auto`、`fast`、`cpu`、`directml` 四种 OCR 配置和两种缩放路径回放。每种组合检查整图、仅保留两项文案、仅保留「互动」、仅保留「对话」、两行都丢失以及连续帧交替漏字。两行都丢失时，由金色选框和同一行的 F 键触发两个区域的局部补读。事务所使用原图，前往确认框、访客菜单和礼物库存使用模拟帧。48 组均只按一次 F，打开库存后结束。仓库只保存等价序列与合成控件，见 [test_pc_visitors.py](../../tests/test_pc_visitors.py) 和 [test_ui_crosscheck.py](../../tests/test_ui_crosscheck.py)。

另外用同一张图在内存里模拟 720p、1366 × 768、900p、1080p、1440p 和 2160p。快速识别在 900p 下曾因右边框中间像素过暗而漏掉 F 键。现在沿边框取三个点，并保留对字形和空白区的检查。六种尺寸、两种缩放和五种整图文字输入的 60 组检查通过。尺寸模拟只用于复查缩放影响。

## 交叉检查

- [识别短时缺失](../../tests/test_recognition_recovery.py)覆盖邮件奖励、安卓关闭按钮、无关闭图标的邮箱和 PC 历练目录。直连调用与一键流程都应等待目标重新稳定。
- [底层按钮仍可见](../../tests/test_recognition_conflicts.py)覆盖两端赠礼、咖啡和历练。只有当前操作对应的标价有效。遮挡弹窗、额外费用或对象变更时不提交。遗漏一项读数时可等待恢复。
- [安卓精力截图](../../tests/test_energy.py)保留了实际难度页和精力栏。对原尺寸、900p 快速缩放、1080p 两种缩放分别运行四种 OCR，16 组均识别到对应副本、四阶和 `0/240`，定位到同一个补充入口。没有执行兑换。
- [邮件](../../tests/test_pipeline_daily_mail.py)、[签到](../../tests/test_pipeline_daily_sign.py)和[行令](../../tests/test_pipeline_warrant.py)覆盖奖励弹窗晚到、旧页面滞留和展示遮挡。核对领取先后顺序及各按钮触发次数。

## 审查项与回放入口

Python 文件位于 `msa/`，测试位于 `tests/`。桌面端验证使用 `tests/DesktopLayout` 的临时数据目录。

| 编号 | 需要观察的结果 | 主要实现 | 关联回放 |
| --- | --- | --- | --- |
| 01、03、13 | 模拟器重连先确认实例再写草稿。旧定时保留纪事范围。计划读取失败与配额完成分开显示 | `desktop/Activity.cs`、`Startup.cs`、`TimerPlan.cs`、`BattleQuotas.cs` | `PlanningChecks.cs`、`FarmChecks.cs`、`test_pipeline_warrant.py` |
| 02 | 新请求保留旧回执。桌面核对原设备、任务和记录。切换到全选纪事也不能绕过旧单 | `__main__.py`、`ledger.py`、`jobs.py`、`pipeline/handlers_warrant.py` | `test_request_continuity.py`、`test_ledger.py` |
| 04、15 | 保留有冲突的价格证据。普通本与周本都按实际选项、可用精力及次数决定能否领取 | `vision_fields.py`、`combat_stage.py`、`screens_base.py`、`rewards.py` | `test_battle_continuity.py`、`test_pc_weekly.py` |
| 05、11、23 | 分开识别胜利、掉落、退出和余额。进场前才允许从已确认的难度页安全退出并交接 | `combat_nav.py`、`combat_settlement.py`、`flow_rewards.py` | `test_balance_continuity.py`、`test_navigation_continuity.py`、`test_pc_settlement.py` |
| 06、08、09 | 冷启动共用超时，标题入口须在正确区域。月卡滞留不连点，缺回执不关游戏 | `flow_enter.py`、`pc.py`、`pipeline/handlers_enter.py` | `test_pipeline_enter.py`、`test_pc_launcher.py` |
| 07、12、14 | 漫游从可接手页面返回，最后一次也等结果。资源读数与能否安全返回分开判断 | `entry.py`、`roam.py`、`energy_clock.py`、`leisure.py` | `test_daily_e2e.py`、`test_navigation_continuity.py`、`test_leisure.py` |
| 10、20 | 地产协助报告优先于底层收益页。离开时容忍短时缺帧 | `estate.py`、`pipeline/handlers_daily_estate.py` | `test_pipeline_daily_estate.py` |
| 16、17、26 | 余额与位置分别比较。赠礼使用最新选中卡片和双限额。峰值营业按选中份数和经过时间核对预留 | `coffee_settlement.py`、`coffee_view.py`、`gifting.py`、`gifting_view.py`、`recovery.py` | `test_queue_options.py`、`test_pc_visitors.py`、`test_pc_cafe.py` |
| 18、19、24 | 只点匹配卡片和邮件底栏。中央付费弹窗阻止免费操作。签到活动下线需要完整页面证据 | `vision_view.py`、`flow.py`、`flow_rewards.py`、`warrant.py` | `test_free_claim_continuity.py`、`test_pipeline_daily_mail.py`、`test_pipeline_daily_sign.py`、`test_ui_crosscheck.py` |
| 21、27 | 黑帧仍保留平台。超宽文字走常规识别路径。过期帧禁止输入 | `vision.py`、`batch_ocr.py`、`viewport.py`、`pc_window.py` | `test_vision_speedup.py`、`test_pc_device.py` |
| 22、25 | 单帧满击败数不会终止战斗。普攻轻微偏移可以重新确认 | `combat.py`、`combat_progress.py`、`combat_read.py`、`route.py` | `test_battle_continuity.py`、`test_combat.py` |

## 验证范围

上述验证使用本地图片、连续帧、模拟设备、临时账本及 WPF 离线回放。实机优先核实安卓标题侧栏和两个签到活动都下线时的页面特征、不同模拟器的冷启动地址变化、PC 快捷栏切换及战后加载时间。确认这些情况时应保留脱敏关键帧和动作序列，避免提交含账号信息的整图。
