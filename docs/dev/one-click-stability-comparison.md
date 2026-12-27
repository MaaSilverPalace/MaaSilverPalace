# 一键执行为什么会卡住，PC 与安卓该怎样统一判断

> 本文保留调研时的代码路径。重构后的处理方式和验证范围见[一键执行验收表](one-click-stability.md)。

**同一局战斗结束后，下一项任务不同，程序对同一张胜利页的处理也会不同。** 部分连续刷本路线可以等，战后读资源也可以等，换成接邮件却可能停在手动处理。另一个相反的例子是城中漫游，第四次领取后原页未变，程序仍可把这项写成完成。

这两类问题需要分开修。证据暂时不够时先停手，等新画面。已发出操作却没有结果时保留待核记录。只有页面、目标、授权和可操作状态均能确认，才允许下一步。这样可以减少无故中断，也能避免把没执行成功的动作计入完成。

**范围**　延续[首轮 27 项审查](one-click-flow-review.md)。静态追踪原工作区 `perf/directml-ocr-batches` 在 `931f9b4` 上的未提交代码，包括补查期间新增的 `msa/pc_events.py`。覆盖桌面按钮和队列、设备输入、截图、识别、跑图、战斗、日常、账本、异常恢复和定时摘要。路径以原工作区为准，行号可能随并行改动变化，请同时参考函数名。未执行项目、测试和设备回放。下文举例为代码允许的输入序列，无法据此判断线上频率。

## 一、三个能区分根因的场景

### A. 副本出口仍在播放动画，下一项是邮件

假设两端使用普通本，奖励已经核实，退出点过一次。下一次读屏仍显示胜利页，随后出现黑帧，最后落在难度页。

| 去向 | 当前逻辑 | 可能后果 |
| --- | --- | --- |
| 接下一局的部分路线 | `msa/combat_nav.py:540–547,612–613,685` 的 `_after_exit` 把残留胜利页列为允许等待的过渡页 | 只等目标页，可以继续 |
| 队尾检查精力 | `msa/energy_clock.py:59–76` 的 `wait_page` 同样接受残留胜利页 | 可以等动画结束 |
| 安卓接邮件 | `msa/rewards.py:363–364,425–438` 上报胜利、点击退出、等待 1.2 秒。`msa/combat.py:864–873` 按回执完成。`msa/pipeline/handlers_battle.py:267–268,357–375` 清了缓存，仍依据上一次上报的状态判断是否需要退出难度页 | 一旦看到的还是旧状态，就漏掉关闭动作。接手的邮件调用返程时可能遇到手动状态 |
| PC 战后核账 | `msa/combat_settlement.py:138–143` 等待余额页时没有把残留胜利页传给 `msa/combat_nav.py:45–62` 的 `transient` | 即使等待时限是 55 秒，第一张残留胜利页也可能立即报错 |

调用链还包括 `msa/pipeline/daily_common.py:21–33`、`msa/pipeline/nav_common.py:73–78,199–201` 和 `msa/states.py:74–79,168–175`。如果直接进入正确首页，问题可以完全不出现，这解释了同一路线有时能跑通。

**建议**　让战斗任务自己负责交接。在同一笔胜利回执、已发出一次退出的上下文中等待新页面。落到难度页先核实同一副本和阶数。需要再刷时保留，需要返程时关闭。PC 保留实际扣费核账。未确认领奖的胜利页不能套用这条例外。

### B. 入口看见过一次，随后短暂消失

| 输入序列 | PC 传送后 | 安卓传送后 |
| --- | --- | --- |
| 识别到局部入口 → 两帧只有正常主城，均无其他目标 → 入口重新出现 | `msa/route.py:77–120` 的 `in_range` 记住已接近，原地等待稳定的 F 交互 | `msa/route.py:156–190` 看到局部文字时仅清计数。若仍处于初始落地阶段，后续两帧没看到地标或门光，可再次向前走 440 毫秒 |
| 完整入口 → 一帧缺失 → 入口恢复 | `_pc_arrival` 用 `stable_pair` 重新配对 | `seek_gate` 进入 `msa/combat_nav.py:65–112` 的 `stable_tap`，没有匹配的安卓等待分支时，第二帧缺字就中止 |
| 过场卡片或黑帧 | `msa/vision.py:425–441` 提前构造的 `View` 丢掉 `pc`，默认值见 `msa/vision_view.py:35–48`。`msa/route.py:87–92` 先判平台变化，无法走到空帧等待 | 默认平台值恰好符合安卓，通常进入空帧等待 |

这里要保留「曾经看见入口」这个事实，同时丢掉旧位置。看到入口后先停步，确认相同交互两帧后使用最新位置。未见过目标和刚丢失目标应分开处理。出现对话、其他可交互对象、坐标系变化时禁止沿用前进动作。

`tests/test_pc_gate_arrival.py:85–109` 已测试 PC 提示恢复，但手工构造的转场视图带有 PC 标记，不能覆盖真实 `Vision.read` 提前返回的缺陷。安卓可复用同样的事件顺序，独立提供安卓布局。

### C. 按钮已点，画面没变

| 任务 | 当前何时认为成功 | 对同一种延迟的反应 |
| --- | --- | --- |
| 邮件，两端 | `msa/pipeline/handlers_daily_mail.py:162–193,221–234,252–269` 重新确认邮箱无待领。没看到物品明细时另有等待与不同文案 | 结果不明时不重发 |
| 签到，两端 | `msa/pipeline/handlers_daily_sign.py:325–344,380–388,431–449` 核对原活动，存在待领卡时还要对应位置的已领取证据 | 允许奖励展示后回原卡核实 |
| 月卡 | `msa/pipeline/handlers_enter.py:451–479,671–674` 点击就写已领取标记。PC 看到重复领取页会拦，安卓仍可点到四次上限 | 同一延迟在 PC 可能直接停止，在安卓可能再次输入。`tests/test_pipeline_enter.py:1206–1214` 固定了安卓四次点击的预期 |
| 城中漫游，两端 | `msa/pipeline/handlers_warrant.py:209–224,238–245,264–287,304–312` 看见原 `guide` 页也接受为返回。第四次后直接结束，读取的是最后一次点击前的 `roam.last_view` | 前三次如仍出现相同目标，`msa/roam.py:95–118` 会拦重复。第四次绕过这一步，可能无变化也写完成 |

漫游两端都汇入 `assets/pipeline/roam.json:44–69,88–129`。验证用例为前三行成功，第四次宝箱点击无响应。**保留四次输入上限，达到上限后再做只读核实。** 同一目标仍存在时记录未确认，不发第五次输入。新目标仍可领时报告剩余项。只有看到回执或原目标状态已变化，才记本次领取成功。

## 二、其余环节哪里不一致

### 1. 识别可信度

- **数值冲突。** PC 精力补读 `msa/vision_helpers.py:164–201` 使用两个范围并保留冲突约束。安卓难度页 `msa/vision.py:711–718` 却用尾数匹配重写标价。整行 `消耗：130` 得分 0.91，局部识别成 `30` 时，原本能触发 `msa/combat.py:635–655` 的冲突可能被删掉。安卓峰值咖啡 `msa/coffee_view.py:133–159,333–356` 会交叉检查价格，却只采纳局部余额。`msa/coffee.py:491–555` 可据此放大领取份数。应在同一字段范围内比较完整数字、单位、归属及预算。不能用重复两次的局部误读抵消整页冲突。
- **目标身份。** PC 邮件 `msa/pc_ui.py:369–378` 核实标题、删除按钮和领取按钮行。安卓 `msa/vision_view.py:68–75,121–124` 与 `msa/flow.py:465–478` 主要靠文字唯一、纵坐标和可选关闭标记。正文同名词有机会被选中。最近增加的 PC 签到 `msa/pc_events.py:69–87,112–143` 已将完整列表、具体行、完成标记分开，`msa/flow_rewards.py:274–339` 还会核实多帧。安卓在两个活动全部下线时缺独立列表证据。可移植判断方法，坐标需独立标定。
- **抖动和缺帧。** `msa/flow.py:308–344,401–443` 的菜单等路径可以等同一按钮恢复，邮件全领、领取签到仍只隔约 0.22 秒复核一次。`msa/entry.py:108–138` 要求返回坐标相等，却允许某些不同子页共用同一坐标。`msa/gifting_view.py:590–619` 把坐标放进赠礼计划，`msa/jobs.py:67–80` 先整份比较，原点 123 → 125 即可能被误判为库存变化。应将业务身份和位置分开，先核对身份，再用 `near` 检查几何位置。
- **战斗信号。** `msa/combat.py:202–227,348–355,493–514` 对大幅跳数有复核，但满数路径提前返回。安卓 `msa/combat_read.py:371–390` 先判断满数，PC 快速路径虽拒绝满数，完整路径 `msa/pc_hud.py:345–381,395–410` 可接受计时、血量仍存在的满数。`0/7 → 7/7 → 0/7` 可提前转寻奖。后续领奖还有独立校验。应暂时停止攻击，保留战斗上下文，依据下一帧或独立结束画面决定去向。游戏需要走到奖励点才出现结算，不能强制等待最终结算页才开始寻奖。

### 2. 设备与输入

| 平台和位置 | 代码允许的情况 | 建议 |
| --- | --- | --- |
| PC `msa/pc_window.py:308–311,376–387,454–478`，`msa/pc.py:623–659` | 按下动作检查返回值，释放只等待并忽略异常。若抬键失败，Esc、F、战斗按键或鼠标可能处于未知状态，业务仍继续 | 无论先前是否失败都尝试释放全部已按键。记录每次释放失败，保留原始急停或失焦原因，状态未明时禁止后续操作 |
| 安卓 `msa/adb.py:458–469,510–565`，`msa/viewport.py:183–233` | MuMu 增强截图会对照输入分辨率，普通 ADB 返回图片不做同一检查。若从第一帧起截图和输入空间稳定地不一致，单靠与首帧比较检测不到 | 统一核验横屏方向、可见区域和输入映射。尺寸不一致时先重新确认，无法映射就停。此为条件风险，尚无设备样本证明其频率 |
| 两端战斗，安卓更明显 | `msa/combat.py:585–604` 在调用设备前检查帧龄不超过 0.8 秒。`msa/adb.py:398–414,446–448,567–582` 随后还要查询前台。若进入检查前为 0.70 秒、查询耗时 0.60 秒，发送时已达 1.30 秒 | 保留焦点查询，将动作时限传至设备层，在真正发送前再检查。过期重采，不能记为已经出招。PC 同样检查按下前的时效 |
| 两端识别缓存 | `msa/pipeline/context.py:54–75,129–173` 的同一帧允许多个识别节点复用。`msa/pipeline/runtime.py:96–108` 启动新的识别周期 | 缓存可以保留。连续帧应按采集序号去重，复用一次不能算第二次证据。此项是保障建议，未认定缓存导致了现有故障 |

### 3. 入口、恢复、汇总

- **同一自动启动选项有两条执行路径。** `desktop/MainWindow.Settings.cs:90–105` 从「通关全部普通关卡」传入进入和咖啡，`desktop/MainWindow.Runner.cs:117–130` 却提前改走 `op=activity`。PC 的 `msa/__main__.py:157–164` 只给运行队列或启动探测传入自动启动，无窗口时 `msa/pc.py:475–481` 报错。安卓 `msa/pipeline/handlers_activity.py:189–208,349–358` 在调用 `runner.enter` 前就要求游戏在前台，拦住 `msa/flow_enter.py:59–71` 的启动路径。建议只让明确启用自动启动的通关动作复用队列入口，保留其他操作原有权限。
- **崩溃恢复边界不同。** `msa/pipeline/routes.py:272–277` 在安卓按整条队列决定是否可恢复，后续带普通战斗即可影响当前登录。PC 的 `msa/pipeline/runtime.py:415–448` 再按任务和提交状态检查。安卓有检查崩溃和返回桌面的保护，这是应保留的策略。`tests/test_msa.py:1124–1130` 明确约束了带战斗的队列。若改进，应先裁定当前是否只在启动或导航、是否有未决操作，再决定是否允许一次恢复。
- **安卓月卡恢复还有相反的风险。** 在允许恢复的免费队列里，月卡点击写入 `sent`，没有设置 `claim_started`。PC 恢复检查会看月卡发送记录，安卓 `msa/pipeline/runtime.py:451–475` 只检查领取中标记。若点击后确认闪退并重进，`msa/pipeline/handlers_enter.py:171–172,209–210,455–476` 重新初始化计数，安卓也没有 PC 的已发送拦截，原领取页重现时可能再次点。应让所有入口共享同一笔月卡提交记录，回执不明时仅允许只读核实。
- **底层禁止重发，业务层可能提前解除保护。** `msa/adb.py:225–230,254–278` 对指令发出后回执丢失有明确保护。但 `msa/__main__.py:68–90` 和 `msa/pipeline/handlers_activity.py:373–396` 在请求边界调用 `msa/ledger.py:134–160`，除特定胜利回执外可把待核记录改为失败。先区分未发出、已发待核、已证实成功、已证实未生效。只有后两者可以解除该笔操作的保护。
- **队列结束与用户目标达成容易混淆。** `tests/test_pipeline_tools_activity.py:1058–1066` 已明确覆盖行程不足时咖啡零点击、分项跳过、队列完成。`msa/pipeline/actions.py:240–249` 与 `msa/pipeline/runtime.py:285–292` 允许这种结果按设置关游戏。`desktop/TimerPlan.cs:286–291` 的定时摘要不优先展示跳过项。正常预留不足应保留跳过语义，摘要同时列出实际完成数、跳过数和原因。读取错误、结果待核、无法安全返回时应禁止自动关闭。

## 三、MaaEnd 和绝区零一条龙怎样处理

以下是两个公开仓库中特定调用路径的实现，链接固定到读取的提交。没有实测这两个项目的成功率，不能据此给项目排稳定性名次。

### MaaEnd · 把过场、定位与平台布局拆开

对照 [MaaEnd 的 v2 源码快照](https://github.com/MaaEnd/MaaEnd/tree/34b1d25928012d329b1233b3413a0e64b1282807)。

1. **启动时允许直接接手。** 已在大世界等可接受页面时走独立分支。登录入口用指定区域文字和公告图标共同确认。发出启动命令后有 90 秒等待节点和异常分支，避免加载时反复拉起客户端。安卓任务允许配置公告命中上限。参见 [入口分流](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/assets/resource/pipeline/OpenGame.json#L2-L34)、[复合证据](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/assets/resource/pipeline/OpenGame.json#L134-L200)、[启动后等待](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/assets/resource/pipeline/OpenGame.json#L226-L246) 和 [安卓参数](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/assets/tasks/AndroidOpenGame.json#L192-L210)。MSA 可让普通队列和咖啡通关共享启动逻辑，采用白银之城自己的标题锚点。
2. **同一业务节点复用，平台调整局部区域。** 行动手册进入成功节点在基础资源里检查标题和页签区稳定，ADB 同名节点调整检测范围及选中标签区域。参见 [基础菜单](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/assets/resource/pipeline/SceneManager/SceneMenu.json#L1765-L1796)、[ADB 菜单覆盖](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/assets/resource_adb/pipeline/SceneManager/SceneMenu.json#L2-L36)。MSA 可以共享「已完整读到活动列表」「选中的是哪行」的判据，PC 和安卓各自给出证据，允许两端的布局和动效不一样。
3. **接近目标时先停步。** 其 3D 寻路 `FIND` 路径在走动中检查停止条件，发现候选后停步再做正式识别。曾经看见目标时，前两次漏检原地等，第三次转入搜索。未见过时搜索逻辑不同。参见 [行走中检测](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/agent/cpp-algo/source/MapNavigator/semantic/find_action.cpp#L195-L226)、[短暂丢失处理](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/agent/cpp-algo/source/MapNavigator/semantic/find_action.cpp#L252-L265)、[配置常量](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/agent/cpp-algo/source/MapNavigator/navi_config.h#L479-L489)。这里预筛与正式检查可使用同一张图，不能当成两次独立采样。MSA 的交互仍应从停步后的新画面确认，帧数按本项目实测确定。
4. **只在需要的局部判断稳定。** 进入大世界后核对世界身份，并单独等待一小块区域稳定，带超时。文档明确建议先确认切换生效，避免用固定延迟代替跳转证据。参见 [回到大世界](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/assets/resource/pipeline/SceneManager/SceneWorld.json#L152-L174)、[切页和稳定等待规范](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/docs/zh_cn/developers/coding-standards.md#L89-L129)。可应用到战斗退出后的残留结算页和背景始终在动的 3D 主城。
5. **把资源不足做成明确分支。** 基质刷取先等不足弹窗消失，再根据配置选择后续动作，包含取消领取和停止的分支。参见 [资源不足分流](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/assets/resource/pipeline/AutoEssence/CommonNodes/AutoEssence.json#L1482-L1526)、[取消与停止](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/assets/resource/pipeline/AutoEssence/CommonNodes/AutoEssence.json#L1554-L1606)。MSA 只应执行用户已授权的档位或降档规则，未授权时直接停止该项。
6. **同一用例分平台验证。** 测试可让 Win32 与 ADB 各使用对应截图和目标框，并明确哪些相似画面不应命中。参见 [多控制器用例](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/docs/zh_cn/developers/node-testing.md#L35-L70)、[负例与真实易错画面](https://github.com/MaaEnd/MaaEnd/blob/34b1d25928012d329b1233b3413a0e64b1282807/docs/zh_cn/developers/node-testing.md#L187-L211)。MSA 应进一步回放连续帧并检查最后发出的输入。

### 绝区零一条龙 · 把这一轮观察的结果交给调度器

对照 [ZenlessZoneZero-OneDragon 的 main 源码快照](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/tree/36038f0b82f5c6af9d043adc07e6bd3bc86518a2)。这里借鉴操作调度和战斗判定，没有假设其具有与 MSA 相同的安卓控制器。

1. **正常等待和异常重试分开。** `WAIT` 继续观察并重置重试计数，`RETRY` 才累计次数。支持节点与整体超时，成功和失败还可根据具体原因走不同的边。参见 [总体时限](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/one_dragon/base/operation/operation.py#L424-L438)、[轮次结果](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/one_dragon/base/operation/operation.py#L474-L499)、[节点时限](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/one_dragon/base/operation/operation.py#L523-L538)、[按具体状态分流](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/one_dragon/base/operation/operation.py#L565-L586)。MSA 应保留总时限，避免等待和重试交替时无限运行。
2. **每轮从当前页面决定下一跳。** 从区域跳转关系建立页面图。当前页已到目标立即结束，否则执行路径上的第一步并继续观察。部分入口启用切换防抖，源页暂时滞留时先等。参见 [页面关系](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/one_dragon/base/screen/screen_loader.py#L344-L379)、[页面导航](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/one_dragon/base/operation/operation.py#L1423-L1485)、[实际启用防抖的入口](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/zzz_od/application/hollow_zero/lost_void/lost_void_app.py#L203-L213)。其防抖参数默认关闭，不能推断每个切页都有保护。MSA 可先把现有 `TASK_PAGES` 可接手集合与真实切页动作对齐。
3. **攻击许可、战斗结束、战后动作分别判。** 普攻不可用会清除就绪记录，结束检测再识别完成或撤退区域。实战模拟室区分持续作战、超时退出和撤退，下一步另行决定再来一次或完成。参见 [攻击状态](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/zzz_od/auto_battle/auto_battle_context.py#L590-L602)、[结果识别](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/zzz_od/auto_battle/auto_battle_context.py#L1021-L1033)、[实战模拟室](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/zzz_od/operation/compendium/combat_simulation.py#L286-L334)、[战后分支](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/zzz_od/operation/challenge_mission/check_next_after_battle.py#L31-L50)。MSA 普通本需要走到领奖点，应独立确认击败、到达、领奖和退出。
4. **子任务失败后有明确的下一步。** 体力计划记录本轮失败的计划，避免反复选择同一项，按原因和设置判断继续或结束。下一轮回到大世界再进手册。参见 [返回并重新进入](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/zzz_od/application/charge_plan/charge_plan_app.py#L76-L87)、[计划跳过和结束](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/zzz_od/application/charge_plan/charge_plan_app.py#L349-L399)。MSA 可对未提交、能够安全返回的失败采用这个思路，涉及消耗的未决项不能自动绕过。

**不宜直接照搬的三点。** 绝区零一条龙的[通用返程](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/zzz_od/operation/back_to_normal_world.py#L146-L166)有固定位置的兜底点击，[通用点击方法](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/one_dragon/base/operation/operation.py#L934-L983)在配置等待条件后可能再次执行点击，[计划电量解析](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/36038f0b82f5c6af9d043adc07e6bd3bc86518a2/src/zzz_od/application/charge_plan/charge_plan_app.py#L90-L124)对缺失字段可补零。MSA 在未知弹窗、领取、赠礼、兑换场景应坚持核实后操作、授权内只提交一次，缺失值保留为未知。

## 四、面向 MSA 的统一规则

先复用 `msa/ui_stability.py:11–46`、`Runner.confirm_control`、`jobs.stable` 和现有任务图。不同平台可以使用不同模板、位置容差和输入方式。统一以下决定即可，无需把所有控件改成相同分数、相同等待时间。

| 当前证据 | 允许做什么 | 必须禁止什么 |
| --- | --- | --- |
| 同一页面，目标缺失一帧、轻微移动或动画未完 | 清掉旧坐标，在期限内取两个独立的新帧。目标身份和数值一致后用最近位置 | 立刻把缺失当作没有奖励，用旧点点击 |
| 已发出导航，源页仍在或正加载 | 在本次切换允许的场景集合中等待目的页。进度确有更新才延长，仍有总时限 | 把等待次数当成再次点击次数 |
| 看见其他收礼人、价格、授权或无法解释的余额变化 | 停止该笔操作并记录冲突。自然恢复先重算再确认 | 按更宽松数值继续。用容差掩盖业务变化 |
| 已提交领取或消耗 | 在同一笔记录上查原控件、回执、物品及余额。回执缺失时保留待核 | 因超时、崩溃、重启或换任务自动重发 |
| 业务完成，尚未落到下一项可接手的页面 | 只做已知的安全返程，落点稳定后才交给下一项 | 让下一任务处理上一任务的未知弹窗，或直接关游戏 |
| 未提交且失败原因可隔离 | 保留失败原因，安全返回后可继续独立项 | 把失败包装成已完成。因手动切走而抢回焦点 |
| 已确认崩溃，未提交且无待核 | 核对原设备、窗口或桌面，授权范围内最多恢复一次 | 从战斗或消费中途无条件重开 |

### 建议实施和验收顺序

| 顺序 | 修改重点 | 两端必须回放的情形 | 验收结果 |
| --- | --- | --- | --- |
| 1 | 提交与待核 | 月卡停留、漫游第四次原页未变、兑换断开后再次启动、余额冲突 | 同笔最多提交一次，冲突零输入。缺回执不报成功，未决不关游戏 |
| 2 | 战后交接 | 同一段胜利页 → 黑帧 → 难度页，分别接下一局、精力检查、邮件 | 退出只有一次。按去向保留或关闭难度页。PC 保留扣费核账 |
| 3 | 3D 与输入 | 门口缺字后恢复、假满数、长动画后按钮移动 1 像素、前台查询慢、按键释放失败 | 不走过头，不提前计胜。过期帧零输入。未释放时阻止后续动作 |
| 4 | 识别与导航 | 邮件正文同名、签到空列表及不完整列表、赠礼原点偏移、短暂缺字、持续移动、换页同点 | 只点最新确认位置。持续不稳、换目标和换价时零误点 |
| 5 | 桌面与恢复 | 通关咖啡冷启动、同实例换地址、免费导航崩溃、主动切走、整个业务队列全部跳过 | 入口一致、授权不扩大。只在确认崩溃且已获授权时恢复。摘要区分完成与跳过 |

**如何判断改动是否真的更稳。** 每组先做等价序列和脱敏截图回放，再做 PC 与安卓实机验证，分别记录。保留每个异常前后的少量关键帧和结构化记录，包括平台、截图来源、采集序号、发送时帧龄、来源页、目标页、目标身份、读数来源、动作次数、回执和结束原因。分别统计误点、重复提交、错误完成、无故中断、自动恢复成功率、任务交接耗时中位数与第 95 百分位。没有这些数据前，不把静态风险的排序当成实际发生率。
