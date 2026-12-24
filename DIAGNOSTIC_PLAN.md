# MaaSilverPalace 故障日志留存与一键诊断包上报计划

本文档规划桌面端（WPF）与执行器（Python）的底层故障日志落盘、隐私脱敏规则，以及「一键导出诊断包 + 跳转反馈」的实现方案。

---

## 一、 现状与痛点

目前 `user/` 目录下已持久化三类业务数据：
- `history.json`：最近 40 次任务运行的步骤结果与运行期界面日志；
- `actions.jsonl`：体力、周本、稳定剂、赠礼与咖啡工坊的核销账本；
- `observations.jsonl`：脱敏的页面状态切换与耗时记录。

但在实际排查疑难问题时，仍存在 **4 个盲区**：
1. **Python 未捕获异常无堆栈**：`msa/__main__.py` 捕获未知异常时仅向界面返回 `执行器异常 · <异常名>`，未记录报错文件名、行号与 `Traceback`。
2. **非任务期间的报错不落盘**：未点击「运行任务」前（如模拟器连接失败、PC 分辨率检测异常、DirectML 回退、截图预览报错）的日志仅保存在内存 `vm.Logs` 中，关闭窗口即丢失。
3. **桌面端无全局崩溃钩子**：`App.xaml.cs` 未挂载未处理异常钩子，若界面层发生异常闪退，本机无从追溯。
4. **缺少安全的一键打包**：玩家在「运行记录」页无法一键导出或复制单次日志；若直接让玩家发送整个 `user/` 目录，容易暴露本机系统用户名路径，或泄露未来接入的 Mirror酱 `CDK` 等个人凭据。

---

## 二、 设计原则与安全边界

1. **纯本地打包，零静默上传**：绝不在后台自动向任何服务器上传日志或遥测数据。打包文件保存在用户指定位置，是否发送完全由用户决定。
2. **默认强制脱敏**：
   - 自动抹除本机 Windows 用户名与用户目录前缀（如 `C:\Users\Alice\...` → `<USER>\...`）、机器名及安装盘符个人路径；
   - 配置文件采用**字段白名单**导出，显式剔除任何 `cdk`、`token`、`key`、`secret` 等凭据字段（为后续接入 Mirror酱做好隔离）；
   - **绝不打包**任何 `.png` / `.jpg` 游戏截图、校准模板原图或未过滤的原始 OCR 文本。
3. **固定配额与非阻塞写入**：
   - 日志文件采用固定大小滚动（单文件上限 `1 MiB`，每端最多保留当前文件 + `1` 份 `.1` 历史文件，总磁盘占用不超过 `4 MiB`）；
   - 日志写入或滚动遇到文件占用/权限异常时静默降级，**绝不中断正在执行的日常队列或战斗输入**。

---

## 三、 落盘日志分层设计（`user/logs/`）

在 `user/`（或 `MSA_DATA`）下新增 `logs/` 子目录：

```text
user/
  logs/
    desktop.log         WPF 桌面端启动、设备连接、权限/分辨率检测、任务启停与未捕获异常堆栈（≤ 1 MiB）
    desktop.log.1       桌面端上一轮滚动日志
    engine.log          Python 执行器请求边界、DirectML/Maa 回退、ADB/窗口异常与完整 Traceback（≤ 1 MiB）
    engine.log.1        执行器上一轮滚动日志
```

### 1. Python 执行器侧（新增 `msa/diagnostics.py`，接入 `msa/__main__.py`）
- **请求与异常记录**：
  - 每次 worker 启动记录单行请求头（时间戳、版本号、`op`、平台 `pc/android`）；
  - 在 `main()` 的 `except` 边界捕获完整 `traceback.format_exc()`，经路径脱敏后写入 `user/logs/engine.log`，同时向桌面端保留简洁可读的中文错误提示；
  - 记录 DirectML 快速识别初始化失败回退原因、ADB 命令非零退出 `stderr` 摘要及账本锁冲突原因。
- **并发与滚动保护**：
  - 单条日志格式化后以 UTF-8 追加写入并 `flush`；写入前若文件 `>= 1 MiB`，尝试将 `engine.log` 原子替换为 `engine.log.1`（若另一子进程正占用句柄导致 `OSError`，直接继续追加，下次空闲再滚动）。

### 2. WPF 桌面端侧（新增 `desktop/Diagnostics.cs`，接入 `App.xaml.cs` 与 `Workspace.cs`）
- **全局异常捕获**：
  - 在 `App.xaml.cs` 注册 `DispatcherUnhandledException`、`AppDomain.CurrentDomain.UnhandledException` 与 `TaskScheduler.UnobservedTaskException`，将完整 `Exception.ToString()` 脱敏后同步刷入 `user/logs/desktop.log`。
- **全生命周期日志落盘**：
  - `Workspace.Log(text, type)` 在向界面 `Logs` 集合追加的同时，通过后台串行队列写入 `desktop.log`，确保设备扫描、PC 探测、更新检查等非任务期信息也能留痕。

---

## 四、 一键诊断包结构（`MaaSilverPalace-诊断包-yyyyMMdd-HHmmss.zip`）

点击导出时，在内存中流式构建 `.zip`（不修改 `user/` 下的原始文件，单个源文件最多截取尾部 `1 MiB`，最终压缩包通常 `< 300 KB`）：

```mermaid
flowchart LR
    A["用户点击「导出诊断包」"] --> B["收集环境摘要与 user/ 日志"]
    B --> C["内存脱敏器（抹除用户名路径 / 过滤凭据与图片）"]
    C --> D["输出 MaaSilverPalace-诊断包-*.zip"]
    D --> E["资源管理器高亮选中 ZIP + 可选打开预填 GitHub Issue"]
```

| 诊断包内文件 | 内容说明 | 脱敏与裁剪规则 |
| --- | --- | --- |
| `summary.json` | 助手版本、OS 版本、.NET 版本、当前平台、分辨率、DirectML 状态、最近一次错误摘要、模板状态清单（各图标使用的是 `builtin` 还是 `user` 覆盖及其尺寸） | 脱敏所有路径，**不包含任何 `.png` 图像字节** |
| `logs/desktop.log`（及 `.1`） | 桌面端运行日志与异常堆栈 | 替换用户目录、安装根目录前缀与敏感键值 |
| `logs/engine.log`（及 `.1`） | Python 执行器诊断日志与 Traceback | 同上 |
| `recent-history.json` | `history.json` 中最近 10 次运行记录（含当前选中的那次记录） | 脱敏 `Instance` 等字段中的本机路径 |
| `recent-actions.jsonl` | `actions.jsonl` 尾部最近 100 条核销记录 | 仅保留时间、任务类型、状态与数值变化 |
| `recent-observations.jsonl` | `observations.jsonl` 尾部最近 200 条页面状态流 | 二次校验并脱敏设备/路径字符串 |
| `settings-sanitized.json` | 队列顺序、自动化等待时间、刷本与工坊预留等开关快照 | **严格白名单导出**：模拟器/启动器路径仅保留文件名或脱敏路径，彻底排除任何 `cdk` / `token` 字段 |

---

## 五、 界面入口与上报交互

不增加复杂弹窗或新一级页面，融入现有两处高频排查位置：

1. **「运行记录」页（`MainWindow.xaml` → `HistoryPage` 右侧日志面板顶部）**
   - 增加轻量操作栏：显示当前选中记录的标题/结果状态，右侧提供 **「复制本次日志」** 与 **「导出诊断包」** 按钮（玩家任务失败后点进运行记录即可一键打包）。
2. **「设置 → 偏好与高级」页**
   - 在辅助工具栏增加 **「导出诊断包」** 与 **「问题反馈」**（打开 GitHub Issues）入口。
3. **`Ctrl + K` 全局搜索（`Find.cs`）**
   - 新增/扩展关键词：`诊断包`、`导出日志`、`问题反馈`、`上报`、`报错`、`崩溃`，一键直达。
4. **一键跳转 GitHub Issue 预填模板**
   - 导出成功后自动调用资源管理器选中生成的 `.zip`，并提供打开预填好环境信息（版本号、PC/模拟器平台、分辨率、最近错误摘要，以及*「请将刚生成的诊断包 .zip 拖入此输入框」*提示）的 GitHub New Issue 链接。

---

## 六、 分步实施清单与验收标准

### 实施步骤
1. **步骤 1 · Python 执行器诊断日志**：新增 `msa/diagnostics.py`（路径脱敏 + `1 MiB` 滚动写入），在 `msa/__main__.py`、`msa/vision.py`（DirectML 回退）与 `msa/adb.py` 接入关键异常与 Traceback 落盘。
2. **步骤 2 · WPF 桌面端日志与崩溃钩子**：新增 `desktop/Diagnostics.cs`，接入 `App.xaml.cs` 三类全局异常事件与 `Workspace.Log` 异步落盘队列。
3. **步骤 3 · 脱敏诊断包打包器**：新增 `desktop/DiagnosticBundle.cs`，实现白名单配置提取、正则路径/凭据脱敏、尾部截断与内存 `ZipArchive` 导出。
4. **步骤 4 · 界面按钮与反馈联动**：更新 `MainWindow.xaml`（运行记录页顶栏 + 设置页入口）、`MainWindow.xaml.cs` 与 `Find.cs`，同步更新 `docs/usage.md` 与 `docs/reference.md`。
5. **步骤 5 · 自动化测试验收**：补充 `pytest` 与 `DesktopLayout` 回归测试。

### 验收测试要求
- **异常留痕测试**：在 `pytest` 中模拟执行器抛出未预期 `RuntimeError` / `AttributeError`，确认 `user/logs/engine.log` 完整记录了 Traceback 行号，且真实用户目录被替换为 `<USER>`，进程仍正常输出 `{"event": "end", "status": "failed"}`。
- **滚动配额测试**：写入超过 `1 MiB` 日志时自动滚动生成 `.log.1`，且旧 `.log.1` 被正常覆盖，总文件数不超过 2 个。
- **隐私零泄露测试**：在测试 `MSA_DATA` 目录放入包含 `C:\Users\TestUserName\` 路径的配置、模拟 `cdk: "secret-123456"` 字段以及 `templates/*.png` 图像，导出诊断包后逐项解压断言：**全包任意字节均不包含 `TestUserName`、`secret-123456`，且包内无任何 `.png` 文件**。
- **界面布局回归**：运行 `DesktopLayout` 检查 `874 × 523` 与 `1000 × 597` 分辨率下「运行记录」页和「设置 → 偏好与高级」无遮挡或溢出。
