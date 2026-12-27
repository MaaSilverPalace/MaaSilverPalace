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
  <a href="#核心功能">核心功能</a> ·
  <a href="#平台与功能支持">平台与功能支持</a> ·
  <a href="docs/usage.md"><strong>使用说明</strong></a> ·
  <a href="docs/dungeon-routes.md">副本路线</a> ·
  <a href="docs/combat-roles.md">战斗手法</a> ·
  <a href="docs/reference.md">进阶参考</a>
</p>

**MaaSilverPalace（MSA）** 运行在 Windows x64 上，同时支持《白银之城》国服 **PC 客户端** 与 **安卓模拟器**。可将邮件、活动签到、地产收益、城中漫游、侦探行令、角色赠礼、咖啡工坊与自动刷本编排为一条日常队列，并提供培养目标规划、定时执行、今日简报与本地脱敏诊断。

![MaaSilverPalace 总览界面](docs/preview/overview-today.png)

---

## 快速开始

1. **下载解压**：从 [GitHub Releases](https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest) 下载 `MaaSilverPalace-v版本号-win-x64.zip`，完整解压到可写目录（保留同级 `engine` 文件夹），运行 `MaaSilverPalace.exe`。
2. **连接设备**：先在游戏内完成登录、验证与新手引导并回到主城；随后在助手 **「设置 → 连接与启动」** 中选择 **PC 国服** 或 **安卓模拟器** 完成连接。
3. **启动队列**：在 **「任务中心」** 勾选任务、调整顺序与参数，点击 **「运行队列」** 即可开始。

### 常用运行入口

| 入口位置 | 执行范围 | 适用场景 |
| --- | --- | --- |
| **总览 → 日常清体力** | 自动战斗（未勾选也会安排，无计划时默认刷「实战锻炼」）+ 已勾选的邮件、签到、地产、侦探行令 | 每日快速清体力（不含城中漫游、赠礼与咖啡工坊） |
| **总览 → 更多运行 → 免费日常** | 仅执行已勾选的邮件、签到、地产与侦探行令 | 零精力消耗，快速领取免费奖励 |
| **任务中心 → 运行队列** | 严格按当前勾选与排序执行全部已选任务（含城中漫游、赠礼、咖啡工坊、资源检查） | 完整自定义日常流程 |
| **任务中心 / 副本页单跑** | 单项任务运行、普通本「单次挑战」与「仅运行战斗」 | 临时补刷或单独调试 |

> [!NOTE]
> 助手默认在启动时检查 [GitHub 最新正式版](https://github.com/MaaSilverPalace/MaaSilverPalace/releases/latest)。发现新版后可在应用内查看更新说明与本地包 `SHA-256` 校验信息并前往下载，不会静默下载或覆盖运行中的文件。

---

## 核心功能

### 日常队列与灵活调度
- **自由编排**：支持任务勾选、单项运行与[拖动排序](docs/usage.md#任务排序与游戏启停)（也支持键盘 `Alt + ↑/↓`）。
- **游戏启停与资源检查**：队首可选自动「启动游戏」（支持更新后自动重启）；队尾可选「资源检查」（读取精力与空闲行程余额及预计回满时间，亦可单独运行）与「关闭游戏」（队列正常结束后退出）。

### 体力规划与自动战斗
- **培养目标与材料目录**：可读取游戏内角色培养目标，或离线浏览覆盖日常筹备、潜质探索、行装整顿、手法积累、重案回顾共 **5 大类 26 个副本** 的材料目录，估算所需局数并一键导入刷本计划（离线计划支持本机跨设备共享）。
- **精细化控制**：每个副本可独立配置难度、战斗策略与每日/累计次数上限；首次试跑可用「仅定位难度页」零消耗验证路线。
- **智能倍率与资源保护**：普通本自动切换倍率（可用精力 ≥ 60 双倍，30–59 单倍），支持预留精力与单次消耗上限；稳定剂默认关闭，可设支数上限且**绝不使用晶体**；重案回顾（周本）默认不自动领奖。
- **5 种战斗策略与角色适配**：提供「实战普攻」「技能轮换」「角色蓄力」「多角色轮换」与「角色适配」，详见[自动战斗与角色手法](docs/combat-roles.md)。
  - **角色适配**（按场上角色与实时资源反馈出招，不主动换人）：PC 国服已适配**侦探**（`EEAE` 弹量核对回弹、满势能长按 `E`、空弹普攻补弹与受击复核）与**灰姑娘**（常态复仇之火扫射、满热能强化蓄力、12 秒淬火保护与烈焰灰烟强化扫射）；**馨西亚二世**与安卓端沿用既有适配手法。

### 日常活动与专项任务
- **免费日常**：进游戏自动领取月卡每日奖励；队列涵盖邮件（仅领免费附件、不删信）、活动签到（仅当日、不补签）、地产收益与一键协助、城中漫游，以及侦探行令（纪事经验与等级奖励独立开关，支持一键领取）。
- **角色赠礼**：可指定收礼人或使用「当前角色」，设置数量并选择**喜爱优先 / 紫色优先 / 金色优先**；安卓批量赠送，PC 逐件核对，遇剧情锁自动跳过。
- **咖啡工坊**：左侧独立入口可一键通关全部 7 个普通关卡（**不消耗行程**）；日常队列负责「峰值营业」，按得分与「预留行程」自动兑换古董币。

### 定时任务、简报与本地诊断
- **定时执行**：按星期和本机时间自动执行最新队列配置（需保持电脑唤醒、助手开启），内置设备锁避免多窗口并发冲突。
- **今日简报与运行记录**：按北京时间 `04:00` 换日，汇总当日达标进度、实领奖励与战斗结算；保留最近 40 次运行日志与资源回满预估。
- **快捷检索与脱敏诊断**：支持 `Ctrl + K` 全局搜索、一键复制日志，以及导出**脱敏诊断包**（不含截图、模板图像与原始 OCR 全文）。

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

---

## 平台与功能支持

两端共用同一个 Windows x64 发布包，游戏界面语言需为**简体中文**。在「设置 → 连接与启动」切换平台后，助手会自动切换输入方式与识别模板。

### 运行环境要求

| 使用条件 | PC 国服 | 安卓模拟器（推荐 MuMu） |
| --- | --- | --- |
| 游戏画面 | `1920 × 1080`（窗口或全屏，可在「启动游戏」齿轮中配置） | 16:9 横屏，推荐 `1280 × 720`（其他 16:9 尺寸自动缩放识别） |
| 连接与输入 | 前台键鼠操作，需保持默认快捷键，助手与游戏权限一致 | 开启本地 ADB 调试，支持 MuMu / 雷电 / 夜神 / 逍遥 / 蓝叠自动检测或手动填写地址，后台触控 |
| 紧急停止 | 游戏前台按 `F10` | 助手窗口按 `Esc` |

### 功能支持矩阵

状态图例：✅ 已支持 ｜ 🟡 部分场景待实机验证 ｜ 🧪 实验性

> PC 已在换日后完成定时启动游戏、运行日常队列、结算重力实验并关闭游戏；跨副本连续结算待验证，详见 [PC 实测记录](docs/dev/pc-adaptation-audit.md)。

| 功能 | PC 国服 | 安卓模拟器 | 说明 |
| --- | :---: | :---: | --- |
| 月卡每日奖励 | ✅ | 🧪 | 进入游戏时自动领取 |
| 邮件奖励 | 🟡 | ✅ | 领取免费附件，不删除邮件；PC 已验证空邮箱，有附件领取待实测 |
| 活动签到 | 🟡 | ✅ | 仅领当日奖励，不补签；PC 已实领「十四日推演」，「开幕签到」仅验证已领状态 |
| 地产收益与协助 | ✅ | ✅ | 收取证券与古董币，两端均可在识别到协助报告后发起一键协助 |
| 城中漫游 | ✅ | ✅ | 领取活跃度免费奖励 |
| 侦探行令（纪事 / 等级奖励） | ✅ | ✅ | 全选纪事时可一键收取，限页计划只处理指定页；等级奖励单独控制 |
| 角色赠礼 | ✅ | ✅ | 支持收礼人、数量与偏好策略；安卓批量赠送，PC 逐件核对 |
| 咖啡工坊（普通关 / 峰值营业） | ✅ | ✅ | 独立入口通关普通关，队列仅跑峰值营业；PC 新账号首通与连续多局兑换待实测 |
| 自动战斗（普通本单 / 双倍） | ✅ | ✅ | 支持智能倍率、多角色轮换与角色专属手法 |
| 侦探普攻测试 | ✅ | ✅ | 独立入口，在侦探定制训练短按教学中运行，切到蓄力时停止，见[进阶参考](docs/reference.md#识别调试与模板) |
| 重案回顾（周本） | 🟡 | 🟡 | PC「永恒与瞬息」一阶已实领并分段核实扣次；「告别与焚毁」已打到领奖页，扣次待验证 |
| 稳定剂补充精力 | ✅ | 🧪 | 默认关闭，可设支数上限，绝不使用晶体 |
| 资源检查（精力 / 空闲行程） | ✅ | ✅ | 读取当前余额与预计回满时间，可随队列执行或单独运行 |

> [!IMPORTANT]
> **使用前留意**
> - **PC 分辨率与启停**：队列「启动游戏」齿轮可选启动前切为 1080p 窗口或全屏，「关闭游戏」齿轮可恢复启动前设置或指定退出后分辨率（默认均保持游戏原设置）。
> - **内置模板与校准**：发布包已内置 PC 与安卓 16:9 标准图标模板。若因画质、滤镜或亮度差异导致个别图标漏识别，可在「设置 → 偏好与高级」开启「识别调试工具」框选覆盖，见[校准方法](docs/usage.md#常见问题与升级)。
> - **周奖励消耗**：默认关闭；开启「手动和定时可领周奖励」后，每次成功领取消耗 **60 精力 + 1 次周奖励**。
> - **赠礼与峰值营业消耗**：赠礼默认紫色优先（不足时可能选用金色），同角色每日最多 3 件、全账号每日最多 12 件；峰值营业会连续消耗空闲行程兑换古董币且「预留行程」默认为 `0`，首次运行前请点齿轮核对参数。

---

## 文档导航

| 文档 | 内容与阅读时机 |
| --- | --- |
| [使用说明](docs/usage.md) | 首次连接、运行入口区别、日常清体力、赠礼 / 咖啡工坊、诊断包与常见问题 |
| [副本路线](docs/dungeon-routes.md) | 26 个副本的入口方式（地图直传 / 手动靠近 / 目录直达）、周本与寻路说明 |
| [自动战斗与角色手法](docs/combat-roles.md) | 5 种战斗策略，以及侦探、灰姑娘、馨西亚二世的自动操作与异常保护逻辑 |
| [灰姑娘与侦探实战手法](docs/cinderella-detective.md) | 公测版手动连招、资源计算、受击恢复与本性差异参考 |
| [进阶参考](docs/reference.md) | 多分辨率与 PC 权限细则、精力 / 工坊规则、定时与安全机制、数据目录与源码构建 |
| [PC 国服适配与验证记录](docs/dev/pc-adaptation-audit.md) | PC 实机跑通流程、领奖扣减、分段验证与待核实项目 |

- **开发与集成**：阅读[项目地图](docs/architecture.md)了解桌面端、执行器与识别流程的协作；阅读[AUTO-MAS 适配说明](docs/auto-mas.md)了解无界面桥接协议（`--automas-bridge`）与专项插件配置复用。

---

## 项目结构与源码构建

桌面端负责界面编排、配置持久化与定时调度，Python 执行器负责图像识别、状态机驱动与游戏输入，两者通过标准输入输出的按行 JSON 协议通信：

| 目录 | 说明 |
| --- | --- |
| `desktop/` | Windows 桌面端（C# / WPF，.NET 10），包含任务队列、体力规划、定时任务、更新校验与诊断包导出 |
| `msa/` | Python 3.12 执行器（MaaFramework + PP-OCRv5 + DirectML），包含 Pipeline 运行时、双端设备驱动与各业务模块 |
| `assets/` | `pipeline/*.json` 任务状态图、`templates/` 与 `templates-pc/` 内置模板、关卡 / 行令 / 赠礼静态规则 |
| `integrations/auto_mas_adapter/` | AUTO-MAS 专项适配插件包（`auto-mas-msa-adapter`） |
| `tools/` | 视觉耗时基准、PC 分辨率 / 窗口模式脚本（`tools/pc-resolution/`）、PC 实测探针与文档发布脚本 |

### 构建与启动

环境要求：**Windows x64**、**.NET 10 SDK** 与 **`uv`**（Python 3.12）。在项目根目录运行：

```powershell
# 完整构建（含 DirectML 快速识别引擎）
.\build.ps1

# 启动打包后的桌面端
.\out\MaaSilverPalace\MaaSilverPalace.exe
```

常用开发与启动方式：
- **仅重新发布桌面端**：输出目录已有 `engine` 时可执行 `.\build.ps1 -SkipEngine`；详细构建与测试命令见[进阶参考 · 从源码构建](docs/reference.md#从源码构建)。
- **`Start-Fast.cmd`**：日常双击快速启动 `out\MaaSilverPalace\MaaSilverPalace.exe`（修改源码后需重新构建，脚本不会自动编译）。
- **`Start-Device.cmd`**：优先启动打包程序；缺少打包产物时自动回退到本地 Release 构建与 Python 虚拟环境。
- **`Start-AUTO-MAS-Dev.cmd`**：启动外部 AUTO-MAS 开发环境（需另行安装宿主）；使用适配插件时，将 MSA 根目录设为 `out\MaaSilverPalace` 即可复用打包程序设置。

---

## 未来计划

- 持续优化战斗逻辑，适配更多角色专属手法
- 实现「希尔伯特旅馆」自动战斗，见[视频调研与脚本方案](docs/dev/hilbert-hotel.md)

---

## 安全边界与致谢

- **本机执行与防误操作**：画面识别与输入全部在本机完成，资源消耗前通过操作账本防止重复提交。登录验证、协议确认与付费操作需手动处理；若在提交后意外中断，请先核对游戏内余额与领取状态再决定是否重跑。
- **失败留证**：任务失败或需人工确认时，助手会将最近的关键帧与识别日志保存至数据目录的 `failures/`（最多保留 20 组），详见[使用说明](docs/usage.md)。
- **技术栈与致谢**：桌面端基于 C# / WPF（.NET 10），执行器基于 Python 3.12、[MaaFramework](https://github.com/MaaXYZ/MaaFramework) 与 [PP-OCRv5](https://github.com/MaaXYZ/MaaCommonAssets)。界面与任务设计参考了 [MAA](https://github.com/MaaAssistantArknights/MaaAssistantArknights)、[MaaEnd](https://github.com/MaaEnd/MaaEnd)、[March7thAssistant](https://github.com/moesnow/March7thAssistant) 与 [ZenlessZoneZero-OneDragon](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon)。
