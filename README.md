<p align="center">
  <img src="desktop/Art/AshleyTransparent.png" alt="MaaSilverPalace" width="88">
</p>

<h1 align="center">MaaSilverPalace</h1>

<p align="center">
  基于 MaaFramework 的《白银之城》国服日常与自动战斗助手
</p>

<p align="center">
  <a href="https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest"><strong>下载最新版</strong></a> ·
  <a href="#功能适配对照">功能适配对照</a> ·
  <a href="docs/usage.md"><strong>使用说明</strong></a> ·
  <a href="docs/reference.md">功能参考</a> ·
  <a href="docs/dungeon-routes.md">副本路线</a> ·
  <a href="docs/combat-roles.md">角色战斗手法</a> ·
  <a href="docs/capability-audit.md">实测记录</a>
</p>

**MaaSilverPalace** 运行在 Windows x64 上，支持《白银之城》国服 **PC 客户端**与**安卓模拟器**。可按角色培养目标查找材料来源、将对应副本排入体力计划，并与收邮件、签到、地产收益及侦探行令组成同一条日常队列。

<p align="center"><strong>「日常清体力」执行顺序（未勾选的奖励会跳过）</strong>　邮件奖励 → 活动签到 → 地产收益 → 自动战斗 → 侦探行令</p>

「日常清体力」按任务中心的排序直接运行这五项，跳过已关闭的签到和行令。未启用副本计划时，自动战斗默认打「实战锻炼」。**只想执行勾选的任务，请点「运行队列」。**

![MaaSilverPalace 总览，显示剩余精力、今日任务、行令进度和上次运行结果](docs/preview/overview-today.png)

## 核心功能

- **任务队列**　八项任务支持全选、单项运行与[拖动排序](docs/usage.md#任务顺序和游戏启停)。邮件、签到和地产勾选就领取。全选包括[赠礼和咖啡工坊](docs/usage.md#赠礼和咖啡工坊)。队首「启动游戏」与队尾「关闭游戏」单独勾选。
- **体力计划**　各副本可单独设置难度、战斗策略和次数上限，共用预留精力和消耗上限。普通本按可用预算智能选择单倍或双倍领奖，双倍也计一局。[稳定剂](docs/usage.md#日常清体力)默认不用，可保存支数上限或选「按需用完库存」。
- **自动战斗**　支持实战普攻、技能轮换、角色蓄力与多角色轮换，覆盖侦探、灰姑娘、馨西亚二世的专属手法，详见[角色战斗手法](docs/combat-roles.md)。
- **侦探行令**　一键领取当日、本周、本期纪事与已解锁行录等级奖励，不执行购买等级或付费解锁。
- **定时任务**　按星期和本机时间触发，到点读取当前队列和战斗设置。定时战斗沿用已保存的稳定剂与周奖励设置。要让旧版定时跟随当前队列，请核对勾选后重新点一次[「保存定时」](docs/reference.md#定时任务)。
- **今日简报与记录**　按国服 04:00 换日汇总[已核实的局数、精力消耗和物品收益](docs/usage.md#查看进度与日志)；「运行记录」按次保存最近 40 次日志与中断原因。

<details>
<summary>展开查看界面预览（示例数据）</summary>

| 任务中心 · 勾选、排序与单跑 | 培养目标 · 查看材料来源 |
| :---: | :---: |
| ![任务中心列表与操作](docs/preview/home.png) | ![按角色查看培养材料和对应副本](docs/preview/growth.png) |
| **体力计划 · 预估局数与消耗** | **稳定剂 · 按需补精力** |
| ![按副本安排难度、策略和次数](docs/preview/task-farm.png) | ![设置每次运行的稳定剂上限](docs/preview/charge-refill.png) |
| **侦探行令 · 设置领取范围** | **定时任务 · 按时运行队列** |
| ![选择纪事和等级奖励](docs/preview/warrant.png) | ![设置星期和时间，预览执行队列](docs/preview/timer-daily.png) |
| **今日简报 · 当日结算汇总** | **运行记录 · 分次查看日志** |
| ![当日达标、实领与战斗结算](docs/preview/today-report.png) | ![左侧按次列表与右侧日志](docs/preview/records.png) |

</details>

## 功能适配对照

**v0.2.2 · 2026 年 12 月 23 日**　两端共用一个 Windows x64 安装包，游戏语言选简体中文。在「设置 → 连接与启动」选择设备后，助手会切换操作方式、识别逻辑和模板目录。

| 使用条件 | PC 国服 | 安卓模拟器（以 MuMu 实测为主） |
| --- | --- | --- |
| 游戏画面 | 1920 × 1080 窗口或同尺寸全屏 | 多档 16:9 横屏，按 1280 × 720 识别 |
| 连接与输入 | 检测官方启动器和游戏窗口，保持前台并使用默认键鼠设置 | 自动检测模拟器实例或手动填写 ADB 地址，使用触控和返回键 |
| 停止任务 | 游戏前台按 `F10` | 助手窗口按 `Esc` |

✅ 已实测到表中所写的结果　🟡 仅验证部分步骤　🧪 已实现，待实机验证　❌ 实测未跑通　— 此平台不提供

| 功能 | PC 国服 | 安卓模拟器 |
| --- | --- | --- |
| 月卡每日奖励 | ✅ 已领取 | 🧪 待验证领取 |
| 邮件奖励 | 🟡 已确认空邮箱，有附件时待验证 | ✅ 已领取附件 |
| 活动签到 | 🟡 十四日推演已领取，开幕签到仅核对已领状态 | ✅ 十四日推演、开幕签到均有领取记录 |
| 地产收益 | ✅ 已收取并核对余额 | ✅ 已收取并核对余额 |
| 地产协助 | ✅ 已收取协助报告并发起一键协助 | 🧪 待验证完整流程 |
| 城中漫游 | ✅ 已领取并核对活跃奖励 | ✅ 已领取活跃奖励 |
| 侦探行令 · 纪事 | ✅ 已核对当日、本周、本期，实领 3 项 | ✅ 已领取当日、本周奖励 |
| 侦探行令 · 等级奖励 | 🟡 已识别无可领奖励 | ✅ 已领取等级奖励 |
| 赠礼 | 🟡 已识别角色列表，指定角色缺席，未送出 | ✅ 已送出并核对次数 |
| 咖啡工坊 · 普通关卡 | 🟡 已进入营业菜单，未验证通关 | ✅ 已通关 7 关 |
| 咖啡工坊 · 峰值营业 | ❌ 进入后未完成配单，未兑换 | ✅ 已完成配单和行程兑换 |
| 自动战斗 · 单倍 | ✅ 实战锻炼一阶分段结算 | ✅ 燃烧实验二阶自动完成一局 |
| 自动战斗 · 双倍 | ✅ 凶手的执意四阶分段结算 2 局 | ✅ 凶手的执意三阶已结算 |
| 跨副本及无人干预连刷 | 🧪 待连续验证 | 🧪 待连续验证 |
| 重案回顾（周本） | 🟡 已识别入口，未验证领奖 | 🟡 已到难度页并核对次数，未验证领奖 |
| 稳定剂补充精力 | 🟡 已识别库存，未使用 | 🧪 待验证实际补充 |
| 安卓普攻测试 | — | ✅ 已实测 |

任务排序、培养目标、体力计划、定时、今日简报和更新检查共用桌面界面。定时按所选设备执行，离线检查通过仍需在本机核对队列和消耗上限。

**PC 首次使用**建议先取消勾选「咖啡工坊」，确认名单里有指定角色后再启用赠礼。普通战斗需要本机校准「历练 · 奖励标记」。缺少该模板时，队列会跳过战斗。地图只有「前往」和「追踪」时，请手动走到目标沙漏旁或打开难度页。

查看 [PC 实测与分辨率处理](docs/pc-adaptation-audit.md) · [模拟器实测](docs/automation.md) · [各副本路线](docs/dungeon-routes.md) · [历次验收记录](docs/capability-audit.md)

## 快速开始

### 运行发布包

1. 从 [GitHub Releases](https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest) 下载 `MaaSilverPalace-v版本号-win-x64.zip`，完整解压到可写目录，保留同级 `engine` 目录，双击 `MaaSilverPalace.exe`。
2. 在游戏内自行完成登录、验证与新手引导后回到主城，在助手的「设置 → 连接与启动」中选择运行平台。
3. 在任务中心勾选需要的任务，点「运行队列」。运行后在「最近结果」查看每项结果。

**进入游戏时会自动领取已识别的月卡每日奖励。** 如需手动确认游戏资源下载，请先关闭[「更新后重启游戏」](docs/reference.md#游戏更新后自动重启)。

详细上手步骤、各入口区别及个人数据迁移请见[使用说明](docs/usage.md)。

### 检查助手更新

助手默认在每次启动时检查一次 [GitHub 正式版](https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest)。在[设置 → 偏好与高级](docs/preview/automation.png)可关闭自动检查或手动检查更新。标题栏出现「发现新版」时，点击查看版本，再选择「前往 GitHub 下载」。助手不会自动下载或安装。

已发布的 `v0.2.1` 不含检查功能，需要先[手动升级](docs/usage.md#本机数据与升级)到包含此功能的版本。

### 从源码构建

需要 Windows x64、.NET 10 SDK 与 `uv`（执行器使用 Python 3.12），在项目根目录运行：

```powershell
.\build.ps1
.\out\MaaSilverPalace\MaaSilverPalace.exe
```

默认打包包含 DirectML 快速识别。输出目录已有完整执行器时，可用 `.\build.ps1 -SkipEngine` 只重新发布桌面端。测试命令与环境变量说明见[使用说明 · 从源码构建](docs/usage.md#附录--从源码构建)与[功能参考](docs/reference.md#从源码构建)。

## 文档导航

| 文档 | 内容 |
| --- | --- |
| [使用说明](docs/usage.md) | 首次连接、任务入口速查、任务排序、日常清体力与升级迁移 |
| [PC 国服适配与实测](docs/pc-adaptation-audit.md) | 三轮实测、分辨率变化、操作权限与待验证项目 |
| [功能参考](docs/reference.md) | 各模块完整规则、PC/模拟器分辨率细节、本机数据文件表与调优参数 |
| [角色战斗手法](docs/combat-roles.md) | 侦探、灰姑娘、馨西亚二世的技能/蓄力/换人触发条件与实测记录 |
| [副本路线](docs/dungeon-routes.md) | 22 个副本的地图入口类型、自动执行边界与结算证据 |
| [实测记录](docs/capability-audit.md) | PC 与安卓国服的历次实机验收清单及需人工处理场景 |
| [安卓自动化实测](docs/automation.md) | 识别架构、多分辨率适配、咖啡工坊与离线验证记录 |
| [界面和战斗设计笔记](docs/ui-and-combat.md) | 桌面交互取舍、战斗规则笔记与离线 UI 测试说明 |

## 技术实现

- **[桌面界面](desktop/MainWindow.xaml)**　C#、WPF 与 .NET 10 构建总览、任务中心、体力计划、定时任务与运行记录页面。
- **[任务编排](msa/pipeline/runtime.py)**　MaaFramework 6 Pipeline 定义流程与跳转，Python 3.12 负责执行动作、超时控制与异常恢复。
- **[画面识别](msa/vision.py)**　PP-OCRv5 读取文字与数值，本机模板匹配定位图标；可选用 [ONNX Runtime 与 DirectML](msa/batch_ocr.py) 加速批量识别。
- **[战斗控制](msa/combat.py)**　基于实时画面判断技能、蓄力与换人时机，分别通过 PC 键鼠和安卓触控执行。
- **[本地记录](msa/ledger.py)**　设置、模板与操作账本默认保存在本机 `user` 目录，可用 `MSA_DATA` 指定其他目录。涉及资源消耗的操作在提交前登记编号，避免同一次运行重复提交。

## 使用说明与致谢

- **本地运行与安全边界**　助手在本机识别画面和模拟输入，默认不保存全屏截图和原始 OCR 全文。遇到登录验证、协议确认、无法识别的弹窗或付费提示时停止自动输入，需手动处理。助手不删除邮件、不补签、不购买等级或消耗晶体。
- **技术与参考致谢**：感谢 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 与 [PP-OCRv5](https://github.com/MaaXYZ/MaaCommonAssets) 提供识别与流程基础；界面与任务设计参考了 [MAA](https://github.com/MaaAssistantArknights/MaaAssistantArknights)、[MaaEnd](https://github.com/MaaEnd/MaaEnd)、[March7thAssistant](https://github.com/moesnow/March7thAssistant) 与 [ZenlessZoneZero-OneDragon](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon)。
