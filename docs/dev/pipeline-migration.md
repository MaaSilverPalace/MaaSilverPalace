# MaaSilverPalace · MaaFramework Pipeline 整批迁移方案

**状态为设计稿，基于 MaaSilverPalace 0.2.1 和 `maafw==6.0.0`。**

**PC 国服和安卓模拟器在同一个版本切换全部交互任务。** 一次替换 Worker 的任务入口，一套验收清单，两端同时发布。任何必测项未通过，整包暂缓发布。旧执行器只保存在可回退的完整安装包中，界面不加引擎选项。

迁移要解决的具体问题是，修改一个页面入口、等待条件或异常出口时，能直接看出受影响的任务。PC 和模拟器共享任务顺序、成功条件和结果格式，各自维护识别锚点和操作路径。战斗帧率、强化长按和换人成功率需要独立验证，不能从编排切换推断。

## 全部入口如何接入

[Worker](../../desktop/Worker.cs) 继续负责启动、停止和接收 JSONL。[执行器入口](../../msa/__main__.py) 继续解析请求、取得设备控制锁、准备前台和创建运行上下文。在 `track()` 内把下表的分发统一改成 `run_pipeline(runner, data)`。单项、预设和定时任务走相同入口，沿用现有设置和授权范围。

| 请求 | Pipeline 负责的路径 | 必须保留的约束 |
| --- | --- | --- |
| `run / enter` | 启动或接管 → 判断首页、加载页、已打开的目标页 → 进入下一任务 | 保留启动和更新后重启偏好。遇到登录、验证、未知确认框交给用户 |
| `run / mail, sign, estate` | 邮箱、各签到活动、城市地产的打开、检查、按需领取、确认结果、返回 | 检查模式没有领取边。沿用活动选择、免费回执、地产前后余额核对 |
| `run / warrant` | 按配置处理城中漫游、选定纪事页签、纪事经验、已解锁的行录等级奖励、复读进度 | 纪事和等级开关独立，区分达标与已领。保留 `roam` 依赖，不购买等级、不解锁付费奖励 |
| `run / battle` | 日常清体力与常规刷本共用计划，指定单局独立选择目标 | 两种意图各自校验，只有原计划允许的局数、倍率、补充和周奖励可用 |
| `practice` | 练习课 `lesson`、难度页定位 `locate`、补充预览 `refill` | 沿用原支持平台和模式。定位止于目标页，预览不使用稳定剂 |
| `growth`、`locate` | 滚动读取培养来源、从纪事定位指定入口 | 只读或导航，到达后结束，不能自动转入执行 |
| `activity` | 赠礼、咖啡工坊的预览、执行、复核，以及地产、补充、历练、纪事、行录的记录处理 | 按 [jobs.py](../../msa/jobs.py) 限制任务与模式组合。执行复核预览令牌、目标和库存，仅开放原有归档路径，不接入定时队列 |

设备发现、实例管理、显示检测、截图预览、标定、`pc_probe` 和只读监测 `watch` 仍走服务接口。探测允许按原配置启动客户端，到识别首屏为止。迁移不改游戏分辨率、用户模板、定时设置或桌面交互。

## 一次请求如何运行

```text
Worker 请求 → 参数与权限校验 → 选择 PC 或 Android 路径 → 构造本次任务图
         → Tasker.post_task(入口, 本次覆盖参数)
              ├─ 页面节点 → 识别当前帧 → 校验后输入 → 验证目标页
              ├─ 整局动作 → 锁内导航、战斗、结算、核账 → 判断是否还有下一局
              └─ 结果节点 → 记录单项状态 → 下一个已选任务或停止
         → 汇总业务结果 → 释放按键和设备 → Worker 输出 end
```

**队列顺序由 [`flow.plan()`](../../msa/flow.py) 确定。** `run` 固定按 `enter → mail → sign → estate → battle → warrant` 排列，只连接选中项和必需的进入步骤。每个任务有独立的入口、完成出口和异常出口。Python 只在发起请求时编译连接关系，运行中由 Pipeline 根据画面和业务结果选择路径。

按 [MaaFramework 6.0.0 任务流水线协议](https://github.com/MaaXYZ/MaaFramework/blob/v6.0.0/docs/zh_cn/3.1-任务流水线协议.md)，`next` 按顺序寻找匹配分支。把整条任务队列放进同一个 `next` 会跳过未命中的任务。例如只勾选邮件和行令，生成 `Enter_Done → Mail_Start`、`Mail_Done → Warrant_Start`、`Warrant_Done → Run_End` 三条连接。邮件页内才用多个候选节点区分阻断、空邮箱和可领取。

- **图生成**只允许从固定入口和节点白名单构造 `pipeline_override`。用户输入只进入经过验证的业务参数，并将每次请求的 `Timing`（`page_seconds` / `poll_ms`）和 `Runner.timeout` 注入节点覆盖。检查模式从入口遍历时，所有提交节点都必须不可达。
- **页面等待**按阻断弹窗、明确结果、可操作目标的顺序判断。复用 `Timing`、页面时限、加载进度延寿（下载进度前进时重置等待时限）、过渡宽限和 `probes.*` 轻量快探针，只轮询识别。输入后进入等待目标页的节点，超时走明确的 `on_error`，禁止回到提交节点。
- **运行上下文**每次请求独立，由 `PipelineSession` 承载同一个 `Runner` 及队列状态（`queue`、`in_warrant`、`can_recover`、`checking_daily`、已发输入、领取状态、上次画面、恢复次数、换日窗口、计划版本、局数和预算）。识别回调只读，同一帧多分支判定共享会话级 `FrameCache` 并去重 `state`/`observation` 上报；动作回调在输入前检查取消标记、前台、目标和新鲜画面。

## PC 与模拟器各自走哪条路

根据设备序列号和实际控制器类型选择路径。两者不一致就停止。已在目标页时直接验页，避免再按一次切换键。以打开侦探行令为例，两端在 `Warrant_Ready` 汇合，共用纪事读取和领取判定。

| 环节 | PC 国服 | 安卓模拟器 |
| --- | --- | --- |
| 截图与模板 | 复用 [PCDevice](../../msa/pc.py) 和 `templates-pc`，保留 PC 专用 HUD 与页面识别 | 复用 [Android](../../msa/adb.py) 和 `templates`，沿用 MuMu 快速截图及 ADB 回退 |
| 主城入口 | 识别稳定主城后，F1 打开活动、F2 打开待办、L 打开行令。邮件和地产通过 Esc 菜单定位 | 检查菜单状态，按安卓图标和页签定位，使用触控和返回键 |
| 输入与恢复 | 启动时沿用前台准备，执行中失焦立即停发输入。快捷键按一次后等目标页，禁止套用安卓坐标 | 仅按现有恢复条件处理已确认的闪退。确认回到安卓桌面、允许自动启动、尚无提交且处于可恢复步骤时，每轮最多恢复一次 |

[ScreenDevice](../../msa/viewport.py) 统一产出 1280 × 720 画面，输入时按当前有效视口映射一次。保留原图尺寸等元数据，禁止二次缩放。视口变化即作废旧坐标，重新确认前不操作。两端已有实测范围见[功能验收清单](capability-audit.md)。

## 战斗与结算的边界

**Pipeline 决定前往哪里、是否还能开下一局。Python 在同一把资源锁内完成一局。** 将 [`combat.run_battles`](../../msa/combat.py) 的循环拆成 `Battle_Plan → Battle_Round → Battle_Check`。计划节点生成本次目标序列，检查节点根据本局回执、实际消耗、剩余预算、预留精力和目标上限选择下一局或结束。

| 意图 | 进入战斗的条件 |
| --- | --- |
| 单次挑战 `stage_single` | 只接受进入游戏和战斗两项，独立核对指定副本上限。无需检查精力纪事，限普通本单倍一局、30 精力，禁止补充和周本 |
| 日常清体力与计划刷本 `fight_*` | 校验 `farmRevision`、`farmTargets`、策略和顺序。保留 30 / 60 精力标价、倍率、预留、预算及稳定剂使用限制。周本另验 `allowWeekly` 和剩余次数 |

`Battle_Round` 调用自定义动作 `MSA_BattleRound`，由 [`combat.once`](../../msa/combat.py) 持有 [`exclusive(root)`](../../msa/ledger.py)。子流程共用本局上下文，不能再次申请同一把锁。锁覆盖以下完整过程。

- **准入和导航**　锁内重读未结记录、计划、当局目标及权限。将选目录、选关、快速移动、沙漏交互和难度页验证交给同步子图。连续核对入场位置和余额，补充后重验。保留原有自然恢复判定。
- **进场和战斗**　沿用 `Ledger.preview` 和 `boundary`，先将 `pending` 持久化，再发送一次入场输入。`fight` 独占实时控制，保留 HUD、技能策略、普攻和 E 长按、1–3 换人及 0.8 秒旧帧保护。此时外层图等待返回，禁止并发截图或按键。
- **结算和退出**　击败目标后写入 `verified`。按关卡类型定位奖励，沿用 `rewards.submit/finish`、余额复读和 `reconcile`。战败按原逻辑退出并核账，终止后续战斗。奖励标记消失、消耗不符或回执缺失时转人工复核，禁止重进或重领。

`needs_review` 还要识别带有领取记录且 `matched=false` 的历史 `complete`。关掉程序、换引擎或切换版本都不能清除待复核状态。免费领取沿用 `sent`、`claim_started` 和 [免费回执](../../msa/free_rewards.py)，地产、行令和资源操作各自保留原有提交与核账规则。

## 代码改动落点

| 拟改位置 | 实施内容 |
| --- | --- |
| `assets/pipeline/` | 按入口、邮件、签到、地产、行令、历练、练习、培养、纪事和资源操作拆分 JSON。共用节点与 `PC_`、`Android_` 节点命名唯一，所有入口随同一包加载 |
| `msa/pipeline/context.py`、`runtime.py`、`routes.py` | 新建会话与 `FrameCache`、编排专用 `Resource`、`Tasker`（关闭原始/绘制缓存防内存累积）和只读 `CaptureController`（开启 `set_screenshot_use_raw_size(True)`，保留原始 `PIL.Image` 及 `msa_content_height`/`msa_bgr` 元数据，向框架返回 C 连续 BGR 帧）。统一捕获 `screencap/analyze/run` 全部异常，通过加锁的 `post_stop()` 桥接取消线程，外层驱动处理安卓单次闪退恢复与 `_daily_handoff` |
| `msa/pipeline/recognition.py`、`actions.py`、`handlers_*.py` | 按业务域拆分 `register()` 回调并由 `msa/pipeline` 静态导入，复用 `msa.vision.ASSETS` 保证打包路径一致。`ScreenDevice` 每次重新截图或输入立即失效 `FrameCache`。所有输入经原有设备保护和业务校验，资源文件禁用直接点击、按键、内置 OCR/模板节点和外部命令 |
| [vision.py](../../msa/vision.py) | 现有 `ReadOnly` 控制器要求传入图片，保留其独立的 `post_recognition`、OCR 模型和 DirectML 回退。编排实例只加载任务图，避免重复加载模型 |
| [flow.py](../../msa/flow.py)、[combat_nav.py](../../msa/combat_nav.py)、各业务模块 | 移出任务分发、页面分支和等待循环，复用观察、输入复核、业务计算和记账函数。移除 `Runner.run/practice` 旧调度路径，禁止将整个旧流程包进一个回调 |
| [build.ps1](../../build.ps1) 和测试目录 | 沿用现有 `assets` 打包规则，静态导入回调模块。对打包后的引擎验证资源路径、回调解析、两端入口和停止行为 |

在动作回调内需要调用子图时，使用当前 `Context.run_task()` 同步执行，检查子任务状态和业务终态（子图命中 `on_error` 仍会返回成功，必须以会话终态为准）。禁止在同一执行器的回调里排队等待另一个顶层 `post_task()`，也禁止在持有非重入文件锁 `exclusive(root)` 期间再次申请该锁或发出会触发 `notify()` 抢锁的 `free_receipt`/`warrant` 事件。每个回调捕获异常并写入本次上下文，保留原始失败原因，避免异常穿过原生回调边界。

## 失败、停止与桌面结果

- **单项状态和整次结果分开记录。** 保留 `task` 的 `running`、`available`、`empty`、`claimed`、`satisfied`、`limited`、`quota` 等状态和现有汇总规则。例如单次挑战遇到限额时提示人工处理。超时分支即使运行成功也保留原业务错误，缺少业务终态按失败处理。`activity`/`growth`/`locate` 遇 `Manual` 仍发送 `error` 事件，`run`/`practice` 发送 `task(status="manual")`，保持桌面协议与 `Journal` 结束原因一致。
- **允许继续的条件沿用原规则。** 邮件、签到、地产发生可处理的页面异常时，只有尚未开始领取、两帧锚点稳定且确认安全返回，才允许按 `_daily_handoff` 继续下一项，整次保留需人工处理的结果。失焦、未知提交结果和不可核实的资源变化禁止重放操作。
- **取消优先于新输入。** 桌面停止、父进程断开或 PC 按 F10 时，设置取消事件，由独立线程加锁请求 `post_stop()`（F10 统一映射为 `stopped`）。所有输入前执行 `wait(0)`，长按期间可中断，退出时在 `finally` 释放按键和鼠标。清理期间只允许释放操作。
- **保持桌面协议。** 保留 `state/log/action/observation/growth/warrant/pc_focus` 等事件。正常退出只由 `main()` 发送一次 `end`，取值为 `done/manual/failed/stopped`。若 Worker 在现有 2.2 秒等待后强制结束进程，桌面标记中断，下次启动按账本复核，禁止补发成功结果。

## 可复验的节点示例

以下片段展示邮箱只检查的分支约定。进入 `Mail_Read` 时已经确认邮箱页。`MailState` 通过 `node_name` 选择判定条件，`RecordMailResult` 分别记录 `manual`、`empty`、`available` 或超时待处理。示例各分支到此结束，完整任务图还需连接结果出口。

```json
{
  "Mail_Read": {
    "next": ["Mail_Blocked", "Mail_Empty", "Mail_Available"],
    "rate_limit": 650, "timeout": 12000, "on_error": ["Mail_Timeout"]
  },
  "Mail_Blocked": {
    "recognition": {"type": "Custom", "param": {"custom_recognition": "MailState"}},
    "action": {"type": "Custom", "param": {"custom_action": "RecordMailResult"}},
    "pre_delay": 0, "post_delay": 0
  },
  "Mail_Empty": {
    "recognition": {"type": "Custom", "param": {"custom_recognition": "MailState"}},
    "action": {"type": "Custom", "param": {"custom_action": "RecordMailResult"}},
    "pre_delay": 0, "post_delay": 0
  },
  "Mail_Available": {
    "recognition": {"type": "Custom", "param": {"custom_recognition": "MailState"}},
    "action": {"type": "Custom", "param": {"custom_action": "RecordMailResult"}},
    "pre_delay": 0, "post_delay": 0
  },
  "Mail_Timeout": {
    "action": {"type": "Custom", "param": {"custom_action": "RecordMailResult"}},
    "pre_delay": 0, "post_delay": 0
  }
}
```

本机使用 `maafw==6.0.0`、模拟画面和模拟回调验证了阻断优先、空邮箱、可领取、无匹配超时，以及在动作内同步调用此子图。超时用例临时覆盖为 150 毫秒，`Mail_Timeout` 运行后框架任务仍返回成功。这项验证只覆盖框架调度，实际页面识别和游戏输入需按下表验收。

## 整包验收与回退

验收使用同一份候选包。将当前稳定版的构建产物、文件哈希、配置格式和脱敏回放结果保存为基线。旧版与候选版分别运行相同离线样本，对比节点路径、实际输入意图、任务状态、资源账本和桌面结果。同一台实机只运行一个执行器，不为对照测试重复提交。

| 必测项 | 通过标准 |
| --- | --- |
| 全图与打包 | 逐个校验入口、回调、目标、平台隔离、超时出口及循环上限。缺文件、缺回调、错平台或非法参数在任何游戏输入前失败。打包版离开源码目录可独立运行 |
| 功能等价 | 现有自动化测试全绿。新增两端回放覆盖上表每个入口、单项、组合、定时、空结果及手动中断。仅检查、定位、预览中提交次数为零，未选任务触发次数为零 |
| 战斗和资源 | 覆盖精力已达标、跨日、目标变更、限额、周本、补充、战败、奖励标记消失、核账不符。分别在入场和领奖写盘前后中断并重启，重复提交、错关、超预算均为零 |
| PC 与模拟器实机 | PC 用 1920 × 1080 窗口检查快捷键、失焦、F10、长按普攻、E 和换人。模拟器检查触控、返回、截图回退及闪退恢复。两端验证进本至退出并核实余额，放弃奖励与实际领奖分开记录。仅在有效授权内消耗资源，缺实测的项目标为待验 |
| 性能与停止 | 建议同机同配置每端回放 30 次，按相同节点比较页面耗时和战斗帧间隔的 P95，增幅均不超过 10%。停止后零新输入、无残留按键。验证正常取消及强制终止两条路径 |

**发布**要求一并交付任务图、Python 回调、桌面兼容验证、完整测试报告和可回退安装包。PC 与模拟器同时启用，禁止执行到一半切换引擎。

**整包回退**适用于误操作、重复提交、错误成功、无法停止或任一端关键流程失效。暂停定时触发，停止 Worker，保留现场日志和最新用户目录，替换为已核对哈希的完整稳定包。保留 `actions.jsonl`、计划进度、`schedule.json`、模板与设置，禁止用旧快照覆盖新账本。复核未决记录、确认定时任务未重复触发后恢复调度，已中断任务由用户重新发起。
