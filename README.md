<p align="center">
  <img src="desktop/Art/AshleyTransparent.png" alt="MaaSilverPalace" width="84">
</p>

<h1 align="center">MaaSilverPalace</h1>

<p align="center">
  基于 MaaFramework 的《白银之城》国服日常与自动战斗助手（Windows x64）
</p>

<p align="center">
  <a href="https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest">
    <img src="https://img.shields.io/github/v/release/MaaSilverPalace/MaaSilverPalace?style=flat-square&label=Release" alt="Latest Release">
  </a>
  <img src="https://img.shields.io/badge/Platform-Windows%20x64-0078D6?style=flat-square" alt="Windows x64">
  <a href="https://github.com/MaaXYZ/MaaFramework">
    <img src="https://img.shields.io/badge/Powered%20by-MaaFramework-2EA44F?style=flat-square" alt="MaaFramework">
  </a>
</p>

<p align="center">
  <a href="https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest"><strong>下载最新版</strong></a> ·
  <a href="docs/usage.md"><strong>使用说明</strong></a> ·
  <a href="docs/dungeon-routes.md">副本路线</a> ·
  <a href="docs/combat-roles.md">战斗手法</a> ·
  <a href="docs/reference.md">进阶参考</a>
</p>

![MaaSilverPalace 总览界面](docs/preview/overview-today.png)

## 快速开始

1. 从 [Releases](https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest) 下载 `win-x64.zip`，完整解压后运行 `MaaSilverPalace.exe`。
2. 游戏内登录并回到主城，在助手 **「设置 → 连接与启动」** 选择 **PC 国服**（16:9 或 21:9，前台按 `F10` 急停）或 **安卓模拟器**（16:9 ADB，按 `Esc` 急停）。
3. 在 **「任务中心」** 勾选任务并点击 **「运行队列」**，或直接使用总览的 **「日常清体力」** / **「免费日常」**。

PC 国服也可在关闭助手后，从程序目录运行 `.\MaaSilverPalace.exe --run-saved-queue`。助手会按任务中心保存的顺序和消耗设置运行一次，结果写入运行记录。请先核对战斗、赠礼和工坊选项。已有助手或执行器在运行、已启用定时、配置不完整或设备检测失败时不会启动队列。直接双击程序仍按原方式打开。

## 主要功能

- **日常自动化**：月卡、邮件、活动签到、地产收益与协助、城中漫游、侦探行令、角色赠礼与资源检查，支持自由排序与自动启停游戏。
- **咖啡工坊**：独立入口一键免费通 7 个普通关；队列支持峰值营业自动兑换古董币。
- **体力规划与自动战斗**：覆盖 5 大类 26 个副本，支持培养目标导入、智能单/双倍倍率、多角色轮换与角色专属手法（稳定剂与周本领奖默认关闭，绝不用晶体）。
- **定时与简报**：按星期定时执行队列，提供今日简报、历史日志和脱敏诊断包。
- **助手更新**：发现新版后点击「立即更新」，自动下载、校验并在原目录安装，重启后保留设置与任务计划。

> 两端均需**简体中文**界面，PC 实测进度见 [PC 适配记录](docs/dev/pc-adaptation-audit.md)。

<details>
<summary>查看更多界面预览</summary>

| 任务中心 | 培养目标 |
| :---: | :---: |
| ![任务中心](docs/preview/home.png) | ![培养目标](docs/preview/growth.png) |
| **体力计划** | **今日简报** |
| ![体力计划](docs/preview/task-farm.png) | ![今日简报](docs/preview/today-report.png) |

</details>

## 文档与开发

- **玩家文档**：[使用说明](docs/usage.md) · [副本路线](docs/dungeon-routes.md) · [自动战斗与角色手法](docs/combat-roles.md) · [灰姑娘与侦探手法](docs/cinderella-detective.md) · [进阶参考](docs/reference.md)
- **开发集成**：[架构地图](docs/architecture.md) · [AUTO-MAS 适配](docs/auto-mas.md) · [希尔伯特旅馆调研](docs/dev/hilbert-hotel.md)
- **源码构建**：需要 .NET 10 SDK 与 `uv`（Python 3.12），根目录执行 `.\build.ps1` 后运行 `.\out\MaaSilverPalace\MaaSilverPalace.exe`（详情见[源码构建](docs/reference.md#从源码构建)）。

## 说明与致谢

- 识别与输入均在本机完成，消耗资源前通过账本防重复提交；登录验证与付费操作需手动完成。
- 基于 .NET 10（WPF）、Python 3.12、[MaaFramework](https://github.com/MaaXYZ/MaaFramework) 与 [PP-OCRv5](https://github.com/MaaXYZ/MaaCommonAssets)；参考了 [MAA](https://github.com/MaaAssistantArknights/MaaAssistantArknights)、[MaaEnd](https://github.com/MaaEnd/MaaEnd)、[March7thAssistant](https://github.com/moesnow/March7thAssistant) 与 [ZenlessZoneZero-OneDragon](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon)。
