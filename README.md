<p align="center">
  <img src="desktop/Art/AshleyTransparent.png" alt="MaaSilverPalace" width="88">
</p>

<h1 align="center">MaaSilverPalace</h1>

<p align="center">
  基于 MaaFramework 的《白银之城》国服日常与自动战斗助手
</p>

<p align="center">
  <a href="https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest">
    <img src="https://img.shields.io/github/v/release/MaaSilverPalace/MaaSilverPalace?style=flat-square&label=Release" alt="Latest Release">
  </a>
  <img src="https://img.shields.io/badge/Platform-Windows%20x64-0078D6?style=flat-square" alt="Windows x64">
  <img src="https://img.shields.io/badge/.NET-10-512BD4?style=flat-square" alt=".NET 10">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square" alt="Python 3.12">
  <a href="https://github.com/MaaXYZ/MaaFramework">
    <img src="https://img.shields.io/badge/Powered%20by-MaaFramework-2EA44F?style=flat-square" alt="MaaFramework">
  </a>
</p>

<p align="center">
  <a href="https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest"><strong>下载最新版</strong></a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#功能与平台支持">功能与平台支持</a> ·
  <a href="docs/usage.md"><strong>使用说明</strong></a> ·
  <a href="docs/dungeon-routes.md">副本路线</a> ·
  <a href="docs/combat-roles.md">战斗手法</a> ·
  <a href="docs/reference.md">进阶参考</a>
</p>

**MaaSilverPalace（MSA）** 运行在 Windows x64 上，同时支持《白银之城》国服 **PC 客户端** 与 **安卓模拟器**，可将日常领奖、活动任务、咖啡工坊与自动刷本编排为一条自动化队列，并支持培养规划、定时执行与结果汇总。

![MaaSilverPalace 总览界面](docs/preview/overview-today.png)

<details>
<summary>展开查看更多界面预览（示例数据）</summary>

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

---

## 快速开始

1. 从 [GitHub Releases](https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest) 下载 `MaaSilverPalace-v版本号-win-x64.zip`，完整解压到可写目录（保留同级 `engine` 文件夹），运行 `MaaSilverPalace.exe`。
2. 在游戏内完成登录并回到主城；在助手 **「设置 → 连接与启动」** 选择 **PC 国服** 或 **安卓模拟器** 完成连接。
3. 在 **「任务中心」** 勾选任务与顺序，点击 **「运行队列」** 即可开始（也可在总览一键使用 **「日常清体力」** 或 **「免费日常」**，详见[使用说明](docs/usage.md#怎么运行任务)）。

---

## 功能与平台支持

### 核心亮点
- **自由队列与自动启停**：支持拖动排序、单项运行，以及自动启动/关闭游戏与资源回满检查。
- **培养规划与自动战斗**：覆盖 **5 大类 26 个副本**，支持离线材料目录、智能单/双倍倍率、5 种战斗策略与角色专属适配（[详情](docs/combat-roles.md)）。
- **定时执行与本地简报**：按星期和本机时间自动跑队列，提供今日简报、历史日志与脱敏诊断包导出；启动自动检查新版并提供 `SHA-256` 校验。

### 运行环境（需简体中文界面）

| 平台 | 画面要求 | 连接与输入 | 紧急停止 |
| --- | --- | --- | --- |
| **PC 国服** | `1920 × 1080`（窗口或全屏，可在启动项中配置） | 前台键鼠，需保持默认快捷键且权限一致 | 游戏前台按 `F10` |
| **安卓模拟器** | 16:9 横屏，推荐 `1280 × 720`（推荐 MuMu） | 本地 ADB 调试，后台触控 | 助手窗口按 `Esc` |

### 功能支持矩阵

图例：✅ 已支持 ｜ 🟡 部分场景待实测 ｜ 🧪 实验性（PC 阶段性实测进度见 [PC 适配记录](docs/dev/pc-adaptation-audit.md)）

| 功能 | PC 国服 | 安卓模拟器 | 说明 |
| --- | :---: | :---: | --- |
| 月卡每日奖励 | ✅ | 🧪 | 进游戏自动领取 |
| 邮件 / 活动签到 | 🟡 | ✅ | 仅领免费附件与当日签到，不删信、不补签 |
| 地产收益与协助 | ✅ | ✅ | 收取证券与古董币，支持一键协助 |
| 城中漫游 / 侦探行令 | ✅ | ✅ | 领活跃度免费奖励；行令纪事与等级奖励独立开关 |
| 角色赠礼 | ✅ | ✅ | 可选收礼人、数量与喜爱/紫/金优先策略，遇剧情锁跳过 |
| 咖啡工坊（普通关 / 峰值营业） | ✅ | ✅ | 独立入口免费通 7 个普通关；队列跑峰值营业换古董币 |
| 自动战斗（普通本） | ✅ | ✅ | 智能倍率、稳定剂上限保护（绝不用晶体）与角色专属手法 |
| 重案回顾（周本） | 🟡 | 🟡 | 默认不自动领奖，开启后需消耗精力与周奖励次数 |
| 资源检查 / 侦探普攻测试 | ✅ | ✅ | 读取精力与行程回满预估；独立入口支持侦探短按训练测试 |

> [!IMPORTANT]
> - **消耗项核对**：周本领奖与稳定剂默认关闭；赠礼默认紫色优先，峰值营业「预留行程」默认为 `0`，首次运行前请点齿轮核对参数。
> - **图标识别校准**：发布包已内置双端模板；若因画质或滤镜漏识别，可在「设置 → 偏好与高级」开启识别调试工具覆盖，见[校准方法](docs/usage.md#常见问题与升级)。

---

## 文档导航

| 文档 | 说明 |
| --- | --- |
| [使用说明](docs/usage.md) | 首次连接、运行入口区别、日常清体力、赠礼 / 咖啡工坊与常见问题 |
| [副本路线](docs/dungeon-routes.md) | 26 个副本入口方式、周本与寻路说明 |
| [自动战斗与角色手法](docs/combat-roles.md) | 5 种战斗策略，以及侦探、灰姑娘、馨西亚二世的自动适配逻辑 |
| [灰姑娘与侦探实战手法](docs/cinderella-detective.md) | 公测版手动连招、资源计算与受击恢复参考 |
| [进阶参考](docs/reference.md) | 多分辨率与 PC 权限、精力规则、数据目录、定时机制与源码构建 |
| [开发与集成](docs/architecture.md) | 架构说明；另见 [AUTO-MAS 适配](docs/auto-mas.md) 与 [希尔伯特旅馆调研](docs/dev/hilbert-hotel.md) |

---

## 源码构建

需要 **Windows x64**、**.NET 10 SDK** 与 **`uv`**（Python 3.12）：

```powershell
.\build.ps1
.\out\MaaSilverPalace\MaaSilverPalace.exe
```

<details>
<summary>展开查看目录结构与快捷脚本</summary>

| 目录 / 脚本 | 说明 |
| --- | --- |
| `desktop/` | Windows 桌面端（C# / WPF，.NET 10） |
| `msa/` | Python 3.12 执行器（MaaFramework + PP-OCRv5 + DirectML），与桌面端按行 JSON 通信 |
| `assets/` | Pipeline 状态图、双端内置模板与关卡 / 行令 / 赠礼静态规则 |
| `integrations/auto_mas_adapter/` | AUTO-MAS 专项适配插件包 |
| `tools/` | 视觉耗时基准、PC 分辨率脚本与实测探针 |
| `Start-Fast.cmd` / `Start-Device.cmd` | 快速启动打包程序（仅更新桌面端可用 `.\build.ps1 -SkipEngine`） |
| `Start-AUTO-MAS-Dev.cmd` | 启动外部 AUTO-MAS 开发环境（MSA 根目录指向 `out\MaaSilverPalace` 即可复用配置） |

</details>

---

## 安全边界与致谢

- **本机运行**：画面识别与输入均在本机完成，资源消耗前通过操作账本防重复提交；登录验证、协议确认与付费操作需手动完成，异常中断时请先核对游戏内余额。
- **技术栈与致谢**：基于 .NET 10（WPF）、Python 3.12、[MaaFramework](https://github.com/MaaXYZ/MaaFramework) 与 [PP-OCRv5](https://github.com/MaaXYZ/MaaCommonAssets)；设计与交互参考了 [MAA](https://github.com/MaaAssistantArknights/MaaAssistantArknights)、[MaaEnd](https://github.com/MaaEnd/MaaEnd)、[March7thAssistant](https://github.com/moesnow/March7thAssistant) 与 [ZenlessZoneZero-OneDragon](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon)。
