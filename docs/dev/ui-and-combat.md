# MaaSilverPalace 界面和战斗设计笔记

2026-12-16 · Windows WPF / MuMu 安卓国服

这里记录界面和战斗方案的设计过程。当前可执行的日常、实机结果和使用限制见[日常验收清单](capability-audit.md)。

## 总览和任务

[总览](../preview/overview-today.png) · [任务中心](../preview/home.png) · [体力计划](../preview/charge.png) · [赠礼设置](../preview/activity-gift.png) · [自动战斗](../preview/task-battle.png) · [PC 战斗设置](../preview/charge-pc.png) · [最近结果](../preview/recent.png) · [战斗教程](../preview/lesson.png)

总览展示执行范围、精力、今日执行数、行令进度、当前设备、上次结果与快捷入口。「更多运行」可选免费日常或单项任务。任务中心左栏用勾选框和运行按钮区分选择与立即执行，右侧可以切换日志、设置与结果。运行期间显示游戏进度。

| 参考 | 观察 | MaaSilverPalace 的选择 |
| --- | --- | --- |
| [MAA 的 WPF 任务队列](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/dev-v2/src/MaaWpfGui/Views/UI/TaskQueueView.xaml) | 任务可排序、单独运行，执行状态会改变行样式 | 左栏统一列出九项任务，支持全选、单项运行和拖动排序。定时跟随勾选和排序 |
| [MaaEnd](https://github.com/MaaEnd/MaaEnd) 使用的 [MXU](https://github.com/MaaXYZ/MXU) | 任务列表、任务配置和运行日志各有职责 | 每项任务通过齿轮打开右侧设置，识别调试和设备连接放在侧栏底部 |
| [三月七小助手的总览与运行记录](https://github.com/moesnow/March7thAssistant/blob/main/assets/docs/Reference.md) | 开始前可看计划，完成后可看结果、步骤和失败原因 | 运行记录左侧按次列出任务和时间，右侧显示该次日志 |
| [绝区零一条龙的任务页](https://one-dragon.com/zzz/zh/feat/feat_one_dragon/onedragon.html)和[战斗状态显示](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/e637675144b19398d38911453e51c533e3114a76/src/zzz_od/gui/view/battle_assistant/battle_state_display.py#L55-L89) | 日常运行、体力计划、按触发时间查看战斗状态分开 | 首页保留简短反馈，时长与进度变化进入时间线。以后调试战斗时再展示逐帧状态、决策和时间差 |

## 从进本到结算

MaaEnd 的[协议空间流程](https://github.com/MaaEnd/MaaEnd/blob/713b7cf8520f1f2825917d3ab94d7d3f115949b8/assets/resource/pipeline/ProtocolSpace/InSpace.json#L341-L381)负责进出关卡和后续[处理奖励](https://github.com/MaaEnd/MaaEnd/blob/713b7cf8520f1f2825917d3ab94d7d3f115949b8/assets/resource/pipeline/ProtocolSpace/InSpace.json#L500-L644)。[AutoFight](https://github.com/MaaEnd/MaaEnd/blob/713b7cf8520f1f2825917d3ab94d7d3f115949b8/docs/zh_cn/developers/components/auto-fight.md)单独判断是否处于战斗，以及何时暂停或把控制权交还外层。绝区零一条龙的[体力计划](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/e637675144b19398d38911453e51c533e3114a76/src/zzz_od/application/charge_plan/charge_plan_app.py#L235-L385)先选目标、检查资源，再分派具体关卡。MaaSilverPalace 可以按以下顺序组织后续工作。

1. 「体力计划 → 刷本与体力」按副本设置上限、顺序和计数周期。22 个副本按名称执行。「试跑」表示全程仍待验证。见[副本路线](../dungeon-routes.md)。作战范式是教学关卡，教程百科是阅读页面。
2. 进本前重新读目标、难度、当前精力和次数。目录快照可能过期。仅在手动启用一次性稳定剂时检查道具。付费、费用不明、档位不明的弹窗会中断操作。
3. 加载、过场、战斗和结算各自识别。只有已进入预期关卡，且战斗界面证据稳定时才允许战斗模块接管。实战界面可使用本机模板，或联合核对退出、防御、闪避、攻击、生命值和倒计时。
4. 暂时看不到可操作界面时暂停，丢弃过期操作。胜利、失败、撤退、奖励待确认分开记录。只有明确结算证据才能计完成次数，画面消失或超时均不算胜利。

## 两个战斗模块中值得复用的思路

| 问题 | 源码依据 | 给 MaaSilverPalace 的建议 |
| --- | --- | --- |
| 进入战斗时旧画面干扰判断 | [MaaEnd 入口识别](https://github.com/MaaEnd/MaaEnd/blob/713b7cf8520f1f2825917d3ab94d7d3f115949b8/agent/go-service/autofight/autofight.go#L276-L315)在最新帧出现征兆时补充采样，[识别器](https://github.com/MaaEnd/MaaEnd/blob/713b7cf8520f1f2825917d3ab94d7d3f115949b8/agent/go-service/autofight/screenanalyzer.go#L176-L245)维护多帧结果和已使用标记 | 持续状态用多帧确认。短暂闪光单独按事件处理，记录截图时间，避免同一提示重复响应 |
| 过场结束后误执行上一轮动作 | [MaaEnd 的动作队列、暂停与退出](https://github.com/MaaEnd/MaaEnd/blob/713b7cf8520f1f2825917d3ab94d7d3f115949b8/agent/go-service/autofight/autofight.go#L485-L574)在新一轮清空旧队列，暂停期间也检查退出节点 | 每次进入、暂停、取消或失去焦点时，撤销未执行操作。重新确认画面后再决策 |
| 禁用按钮、闪光、角色状态同时出现 | [一条龙的战斗感知](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/e637675144b19398d38911453e51c533e3114a76/src/zzz_od/auto_battle/auto_battle_context.py#L549-L623)区分按钮不可用和离开战斗，独立检查闪光、角色、目标与支援 | 按钮灰掉时停止依赖它的动作，继续观察局面。菜单 OCR 和瞬时提示采用不同采样频率 |
| 普通动作需要让位给即时反应 | [一条龙触发条件](https://one-dragon.com/zzz/zh/auto_battle_guide/basic/basic_03_triggers.html)及[调度代码](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/e637675144b19398d38911453e51c533e3114a76/src/one_dragon/base/conditional_operation/operator.py#L188-L247)对匹配的场景比较优先级 | 退出和停止优先。紧急反应可抢占普通循环。每个动作都要核对触发依据、是否过期和执行后的反馈 |

## 《白银之城》客户端直接确认的规则

来源为国服安卓游戏菜单第二页的「教程百科 → 战斗」。下表来自已解锁的游戏内图文说明。后续另在侦探定制训练中试过普攻，见[实测记录](automation.md)。

| 词条 | 游戏机制 | 仍需用实战画面验证 |
| --- | --- | --- |
| 蓝光攻击 | 更强的攻击可以打断对方 | 各角色可用的打断动作及命中时机 |
| 红光攻击、闪避反击 | 红光不能化解，临近命中可消耗体力闪避。成功后有反击机会 | 提示出现与实际命中的时间差、闪避成功反馈 |
| 黄光攻击、化解反击 | 临近命中可消耗体力化解。成功后可接普攻反击 | 化解成功如何显示、何时允许接普攻 |
| 绝技 | 持续攻击会累积绝技进度 | 图标就绪、禁用和演出状态的区别 |
| 晕眩状态、易伤效果、处决时刻 | 晕眩积累到上限后出现处决机会，易伤倍率影响伤害 | 处决提示和有效时间 |
| 反应釜与奇袭技 | 当前角色反应釜满后，换人可触发入场角色的奇袭技 | 充能归属、可换人状态和切换结果 |

战斗中的体力和关卡消耗的精力需要分开记录。蓝光、红光、黄光描述了不同的应对方式，看到闪光的第一帧不能直接等同于需要操作的时刻。

## 当前代码范围

- [词条白名单与简短提示](../../assets/combat_lessons.json)只存已核对的机制。识别时同时检查左上角两个标题，再从右侧详情区取当前词条，排除左边目录和演示视频。未知词条只记录分类。
- [状态识别](../../msa/states.py)给出教程状态、说明和持续时间。任务执行器遇到该状态会停下，不把教程当作可操作战斗。[普攻练习](../../msa/practice.py)独立运行，只对侦探定制训练中的普攻教学发出短按。
- [实战锻炼](automation.md#12-月-16-日验收)由任务队列的「自动战斗」执行，也可单独运行。多角色轮换、技能轮换、实战普攻和[角色蓄力](../combat-roles.md)共享目标识别与奖励处理，各次输入前重新检查场内标志。早期版本一阶已实测通关。二阶已验证选阶和进入，修正角色图标识别后尚未再次挑战。
- 「燃烧实验」二阶的两局结算和中断恢复见[副本路线](../dungeon-routes.md)。每个副本的难度和策略可在「刷本计划」行末菜单里分别指定。
- [离线界面测试](../../tests/DesktopLayout/Program.cs)使用示例数据渲染 WPF 界面，包含 MaaSilverPalace 弹窗的标题栏和操作按钮。示例数值不代表真实账号。

在项目根目录运行 `dotnet run --project tests/DesktopLayout/DesktopLayout.csproj` 可离线检查和生成预览，输出目录为 `.local/layout`。设置环境变量 `MSA_DIALOG_TEST=1` 后运行同一命令，会在独立空窗口中[检查弹窗焦点、回车、Esc、关闭和确认操作](../../tests/DesktopLayout/DialogChecks.cs)。两种测试都不调用识别执行器。
