<p align="center">
  <img src="desktop/Art/AshleyTransparent.png" alt="MaaSilverPalace" width="88">
</p>

<h1 align="center">MaaSilverPalace</h1>

<p align="center">
  基于 MaaFramework 的《白银之城》国服日常与自动战斗助手
</p>

<p align="center">
  <a href="https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest"><strong>下载最新版</strong></a> ·
  <a href="#平台与功能支持">功能支持</a> ·
  <a href="docs/usage.md"><strong>使用说明</strong></a> ·
  <a href="docs/dungeon-routes.md">副本路线</a> ·
  <a href="docs/combat-roles.md">战斗手法</a> ·
  <a href="docs/reference.md">进阶参考</a>
</p>

**MaaSilverPalace** 运行在 Windows x64 上，同时支持《白银之城》国服 **PC 客户端** 与 **安卓模拟器**。可将收邮件、签到、地产、赠礼、咖啡工坊、自动刷本与侦探行令编排成一条日常队列，并支持按培养目标规划体力与定时执行。

![MaaSilverPalace 总览界面](docs/preview/overview-today.png)

## 核心功能

- **日常队列与排序**　支持自由勾选、单项运行和[拖动排序](docs/usage.md#任务排序与游戏启停)。可选队首自动启动、队尾检查精力与空闲行程、最后关闭游戏。
- **体力计划与自动战斗**　按角色培养目标或材料目录安排刷本顺序，支持为每个副本单独设置难度、战斗策略与次数上限；普通本支持智能单/双倍领奖，稳定剂默认关闭并可设支数上限。
- **角色专属手法**　可选实战普攻、技能轮换、角色蓄力、多角色轮换和[角色适配](docs/combat-roles.md)。「角色适配」按场上角色选择连招，不主动换人。PC 国服支持侦探回弹连招和灰姑娘满热蓄力。
- **侦探行令与城中漫游**　队列可分别设置领取纪事经验和已解锁等级奖励。单独运行行令或点「一键领取」会处理两页，每页最多点一次「一键收取」，不逐项核实到账。城中漫游可单独勾选。
- **赠礼与咖啡工坊**　可指定收礼人、数量和优先品质。咖啡工坊支持一键通关普通关卡，以及在日常队列中自动执行峰值营业（可设预留行程）。
- **定时任务与今日简报**　按星期和本机时间执行当前队列，需保持电脑唤醒、助手开启。今日简报按北京时间 04:00 换日，汇总任务进度、精力消耗和已记录收益。运行记录保留最近 40 次。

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

## 未来计划

- 优化战斗逻辑，支持更多角色
- 实现「希尔伯特旅馆」战斗，见[视频调研与脚本方案](docs/dev/hilbert-hotel.md)

## 平台与功能支持

两端共用同一个 Windows x64 发布包，游戏界面语言需为**简体中文**。在「设置 → 连接与启动」切换平台后，助手会自动切换输入方式与识别模板。

| 使用条件 | PC 国服 | 安卓模拟器（推荐 MuMu） |
| --- | --- | --- |
| 游戏画面 | `1920 × 1080`（窗口或全屏，可在「启动游戏」里设置） | 16:9 横屏，推荐 `1280 × 720`，其他尺寸会缩放识别 |
| 连接与输入 | 前台键鼠操作，需保持默认快捷键 | 开启本地 ADB 调试，自动检测模拟器或手动填地址，后台触控 |
| 紧急停止 | 游戏前台按 `F10` | 助手窗口按 `Esc` |

> ✅ 已支持　🟡 部分场景待实机验证　🧪 实验性。PC 已在换日后定时启动游戏、运行日常队列、结算重力实验并关闭游戏。跨副本连续结算待验证，详见 [PC 实测范围](docs/dev/pc-adaptation-audit.md)。

| 功能 | PC 国服 | 安卓模拟器 | 说明 |
| --- | :---: | :---: | --- |
| 月卡每日奖励 | ✅ | 🧪 | 进入游戏时自动领取 |
| 邮件奖励 | 🟡 | ✅ | 领取免费附件，不删除邮件。PC 已验证空邮箱，待验证有附件时的领取 |
| 活动签到 | 🟡 | ✅ | 只领当日奖励，不补签。PC 已实领「十四日推演」，「开幕签到」仅验证已领状态 |
| 地产收益与协助 | ✅ | ✅ | 收取证券与古董币，两端均可在识别到协助报告后发起一键协助 |
| 城中漫游 | ✅ | ✅ | 领取活跃度免费奖励 |
| 侦探行令（纪事 / 等级奖励） | ✅ | ✅ | 记录「一键收取」点击结果，不统计实际到账数量 |
| 赠礼 | ✅ | ✅ | 可指定收礼人，安卓批量赠送，PC 逐件赠送 |
| 咖啡工坊（普通关 / 峰值营业） | ✅ | ✅ | 左侧入口通关普通关卡，任务队列只跑峰值营业。PC 新账号首通和连续多局兑换待实测 |
| 自动战斗（普通本单/双倍） | ✅ | ✅ | 支持智能倍率、多角色轮换与专属手法 |
| 侦探普攻测试 | ✅ | ✅ | 在侦探定制训练的短按教学中单独运行，切到蓄力时停止。见[操作说明](docs/reference.md) |
| 重案回顾（周本） | 🟡 | 🟡 | PC「永恒与瞬息」一阶已实领并分段核实扣次。「告别与焚毁」已打到领奖页，扣次待验证 |
| 稳定剂补充精力 | ✅ | 🧪 | 默认关闭，可设支数上限，不使用晶体 |

**使用前留意**

- **PC 端分辨率**　在队列「启动游戏」齿轮里可选 1080p 窗口或全屏。「关闭游戏」齿轮可指定退出后的分辨率，或恢复启动前设置。两项默认保持游戏设置。
- **内置默认模板（免校准开箱即用）**　发布包已内置 PC 端与安卓 16:9 模拟器的标准图标模板（含主城菜单、邮箱及战斗退出/普攻/奖励标记），标准分辨率下无需手动校准。若自定义画质或滤镜导致个别图标无法识别，可在「识别调试」中框选覆盖，见[校准方法](docs/usage.md#常见问题与升级)。
- **周奖励默认关闭**　开启「手动和定时可领周奖励」后，每次成功领取消耗 **60 精力和 1 次周奖励**。只想检查入口时用「仅定位难度页」。
- **赠礼和咖啡工坊**　赠礼默认优先紫色，紫色不足时可能选用金色，同一角色每天最多 3 件。峰值营业会连续消耗行程兑换古董币，「预留行程」默认为 0。运行前请点齿轮核对收礼人、数量、优先品质和预留值。

## 快速开始

1. 从 [GitHub Releases](https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest) 下载 `MaaSilverPalace-v版本号-win-x64.zip`，完整解压到可写目录（保留同级 `engine` 文件夹），运行 `MaaSilverPalace.exe`。
2. 在游戏内自行完成登录、验证和新手引导后回到主城；在助手「设置 → 连接与启动」选择 PC 国服或安卓模拟器并连接。
3. 在「任务中心」勾选任务，核对顺序和消耗后点击「运行队列」。

总览的 **「日常清体力」会安排自动战斗，即使任务中心未勾选战斗**，另按排序执行已勾选的邮件、签到、地产和侦探行令。它不含城中漫游、赠礼和咖啡工坊。只想领上述四项免费奖励时，选「更多运行 → 免费日常」。

> 助手默认在启动时检查 [GitHub 最新正式版](https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest)。发现新版后，点击标题栏提醒可前往下载页。助手不会自动下载或覆盖文件。

## 文档导航

| 文档 | 适合什么时候看 |
| --- | --- |
| [使用说明](docs/usage.md) | 首次连接、各运行入口区别、日常清体力、赠礼/咖啡工坊与常见问题 |
| [副本路线](docs/dungeon-routes.md) | 查看 26 个副本的入口、地图直传与周本说明 |
| [PC 国服适配与验证记录](docs/dev/pc-adaptation-audit.md) | 查看实机跑通的流程、领奖扣减、分段验证和待核实项目 |
| [战斗手法](docs/combat-roles.md) | 了解 5 种战斗策略，以及侦探、灰姑娘、馨西亚二世的自动操作逻辑 |
| [进阶参考](docs/reference.md) | 精力/稳定剂计算规则、定时机制、本机数据目录、识别调试与从源码构建 |

**开发与集成**　[项目地图](docs/architecture.md) 从一条邮件任务讲解桌面端、执行器与识别流程；[AUTO-MAS 适配说明](docs/auto-mas.md) 介绍插件兼容性、配置复用和桥接协议。

## 从源码构建

需要 Windows x64、.NET 10 SDK 与 `uv`（Python 3.12），在项目根目录运行：

```powershell
.\build.ps1
.\out\MaaSilverPalace\MaaSilverPalace.exe
```

完整构建后，日常使用双击项目根目录的 **`Start-Fast.cmd`**，启动 `out\MaaSilverPalace\MaaSilverPalace.exe`。修改源码后请重新构建，启动脚本不会自动编译。

- `Start-Device.cmd` 优先启动同一份打包程序。缺少打包程序或执行器时，才尝试使用本地 Release 构建与 Python 虚拟环境。
- `Start-AUTO-MAS-Dev.cmd` 用于启动外部 AUTO-MAS 开发环境，需要另行安装宿主和开发后端。使用适配插件时，把 MSA 根目录设为 `out\MaaSilverPalace`，即可沿用打包程序的设置。

默认打包包含 DirectML 快速识别；仅重新发布桌面端可执行 `.\build.ps1 -SkipEngine`。详细构建与测试命令见[进阶参考 · 从源码构建](docs/reference.md#从源码构建)。

## 安全边界与致谢

- **本地运行与安全边界**　画面识别与输入在本机完成，默认不保存全屏截图和原始 OCR 全文。登录验证、协议确认和付费操作需手动处理。画面不明确时，助手可能等待、重试识别或停止任务。若在提交后中断，请先核对游戏内余额和领取状态，再决定是否重跑。
- **技术栈与致谢**　桌面端基于 C# / WPF（.NET 10），执行器基于 Python 3.12、[MaaFramework](https://github.com/MaaXYZ/MaaFramework) 与 [PP-OCRv5](https://github.com/MaaXYZ/MaaCommonAssets)。界面与任务设计参考了 [MAA](https://github.com/MaaAssistantArknights/MaaAssistantArknights)、[MaaEnd](https://github.com/MaaEnd/MaaEnd)、[March7thAssistant](https://github.com/moesnow/March7thAssistant) 与 [ZenlessZoneZero-OneDragon](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon)。
