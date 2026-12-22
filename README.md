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

**MaaSilverPalace** 运行在 Windows x64 上，支持《白银之城》国服 **PC 客户端**与**安卓模拟器**。可按角色培养目标查找材料来源、将对应副本排入体力计划，并与收邮件、签到、地产收益及侦探行令组成同一条日常队列。

<p align="center"><strong>「日常清体力」默认顺序</strong>　邮件奖励 → 活动签到 → 地产收益 → 自动战斗 → 侦探行令</p>

「日常清体力」按任务中心的排序直接运行这五项，跳过已关闭的签到和行令。未启用副本计划时，自动战斗默认打「实战锻炼」。**只想执行勾选的任务，请点「运行队列」。**

![MaaSilverPalace 总览，显示剩余精力、今日任务、行令进度和上次运行结果](docs/preview/overview-today.png)

## 核心功能

- **任务队列**　九项任务支持全选、单项运行与[拖动排序](docs/usage.md#任务顺序和游戏启停)。全选包含城中漫游、合成、赠礼和咖啡工坊，请先核对[原料、礼物和行程预留](docs/usage.md#合成赠礼和咖啡工坊)。队首「启动游戏」与队尾「关闭游戏」单独勾选。
- **体力计划**　各副本可单独设置难度、战斗策略和次数上限，共用预留精力和消耗上限。普通本按可用预算智能选择单倍或双倍领奖，双倍也计一局。[稳定剂](docs/usage.md#日常清体力)默认不用，仅对下次手动刷普通本生效。
- **自动战斗**　支持实战普攻、技能轮换、角色蓄力与多角色轮换，覆盖侦探、灰姑娘、馨西亚二世的专属手法，详见[角色战斗手法](docs/combat-roles.md)。
- **侦探行令**　分别选择当日、本周、本期纪事与已解锁行录等级奖励，达标后自动收取，不执行购买等级或付费解锁。
- **定时任务**　按星期和本机时间触发，到点读取当前队列和战斗设置。定时战斗不用稳定剂、不领周奖励。要让旧版定时跟随当前队列，请核对勾选后重新点一次[「保存定时」](docs/reference.md#定时任务)。
- **今日简报与记录**　按国服 04:00 换日汇总[已核实的局数、精力消耗和物品收益](docs/usage.md#查看进度与日志)；「运行记录」按次保存最近 40 次日志与中断原因。

<details>
<summary>展开查看界面预览（示例数据）</summary>

| 任务中心 · 勾选、排序与单跑 | 培养目标 · 查看材料来源 |
| :---: | :---: |
| ![任务中心列表与操作](docs/preview/home.png) | ![按角色查看培养材料和对应副本](docs/preview/growth.png) |
| **体力计划 · 预估局数与消耗** | **稳定剂 · 手动刷本补精力** |
| ![按副本安排难度、策略和次数](docs/preview/task-farm.png) | ![设置下次手动刷本的稳定剂上限](docs/preview/charge-refill.png) |
| **侦探行令 · 设置领取范围** | **定时任务 · 按时运行队列** |
| ![选择纪事和等级奖励](docs/preview/warrant.png) | ![设置星期和时间，预览执行队列](docs/preview/timer-daily.png) |
| **今日简报 · 当日结算汇总** | **运行记录 · 分次查看日志** |
| ![当日达标、实领与战斗结算](docs/preview/today-report.png) | ![左侧按次列表与右侧日志](docs/preview/records.png) |

</details>

## 平台支持

运行环境为 **Windows x64**，游戏界面需使用简体中文。

| 项目 | PC 国服 | 安卓模拟器 |
| --- | --- | --- |
| 游戏画面 | 1920 × 1080 窗口模式 | 多种 16:9 横屏分辨率（识别统一到 1280 × 720） |
| 连接方式 | 检测国服启动器与游戏窗口 | 自动检测主流模拟器实例或手动填写 ADB 地址 |
| 操作与急停 | 前台键鼠与默认快捷键（游戏需保持前台），按 `F10` 停止 | ADB 点击、滑动与返回键，在助手窗口按 `Esc` 停止 |
| 战斗实测 | 「实战锻炼」一阶分段完成单倍结算，三阶验证多角色轮换后放弃领奖 | MuMu 上从「燃烧实验」入口附近启动，二阶全程自动完成一局并领取单倍奖励 |

地图只有「前往」和「追踪」时，需手动走到目标沙漏旁或打开难度页。无人干预连刷和周本胜利领奖仍待实机验证，详见[副本路线](docs/dungeon-routes.md)与[实测记录](docs/capability-audit.md)。

## 快速开始

### 运行发布包

1. 将 Windows x64 发布包完整解压到可写目录（保留同级 `engine` 目录），双击 `MaaSilverPalace.exe`。
2. 在游戏内自行完成登录、验证与新手引导后回到主城，在助手的「设置 → 连接与启动」中选择运行平台。
3. 首次使用建议选「总览 → 更多运行 → **仅检查免费日常**」，然后在「任务中心 → 最近结果」核对识别情况。

「仅检查」会切换游戏页面，检查邮件、已开启的活动签到和地产，不领取这三项奖励、不查行令、不进本。**进入游戏时仍会自动领取已识别的月卡每日奖励。** 如需手动确认游戏资源下载，请先关闭[「更新后重启游戏」](docs/reference.md#游戏更新后自动重启)。

详细上手步骤、各入口区别及个人数据迁移请见[使用说明](docs/usage.md)。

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
