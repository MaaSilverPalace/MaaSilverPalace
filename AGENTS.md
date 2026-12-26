# 仓库协作规范

## 分支与工作区

- 开始独立任务时，先查看当前分支、未提交改动和已有 Git worktree。按任务目标自行命名并创建或切换分支，无需用户另行提醒。用户指定的分支、基线或目录优先。
- 同一任务的调研、实现、测试和后续修改沿用同一分支。独立任务默认从本地 `main` 创建分支。有明确依赖时从对应分支创建，并说明基线。
- 分支格式为 `<type>/<short-description>`。使用小写英文和必要的数字，描述中的单词用连字符连接，写明具体功能或问题。避免使用工具名、个人名、日期或随机串作前缀。

| 任务目标 | 前缀 | 示例 |
| --- | --- | --- |
| 新功能及配套调研 | `feature/` | `feature/hilbert-hotel` |
| 修复缺陷 | `fix/` | `fix/gift-name-recognition` |
| 独立文档维护 | `docs/` | `docs/dungeon-routes` |
| 重构 | `refactor/` | `refactor/combat-rotation` |
| 性能优化 | `perf/` | `perf/ocr-cache` |
| 补充测试 | `test/` | `test/reward-verification` |
| 构建、依赖及维护 | `chore/` | `chore/windows-packaging` |

- 当前工作区干净且可切换时可直接使用。需要并行工作或切换会混入已有改动时，另建 worktree，默认目录为 `.agents/worktrees/<type>-<short-description>`，例如 `.agents/worktrees/feature-hilbert-hotel`。工具允许命名工作区时沿用此目录名。
- 同名分支或目录已存在时先核对用途。同一任务复用已有工作区，不同任务补充具体范围区分。保留用户的未提交改动，不强制切换、覆盖或清理其他工作区。

## 实现与验收

- 优先复用已有识别和操作流程。针对实测差异调整局部识别区域和动态定位，避免按机型、角色或物品名称逐个写分支，避免无依据的重试与等待。保留送礼、领奖等消耗资源前的核对。
- 区分离线回放和模拟器实测。定位问题时先看关键帧和摘要，按需截取相关字段，避免把整段日志、截图编码或账本传入上下文。

## 游戏界面识别与操作容错

- 通用的连续帧复核与位置容差优先用 `msa/ui_stability.py` 的 `stable_pair` 和 `near`。普通导航复用 `Runner.confirm_control`，咖啡、赠礼等任务复用 `jobs.stable`。业务代码负责识别目标和核对资源，观察函数内不得点击或提交。
- 安卓和 PC 的新增、修改流程都要考虑动画、缩放、OCR 坐标抖动和短暂漏识别。先核实页面和控件身份，在归一化画面内按控件大小和实测偏差设置容差。禁止要求相邻帧的按钮中心、识别框或包含坐标的整个对象完全相等。复用已有的稳定性检查，操作时取最新核实帧的位置。
- 同一页面出现单帧空白、文字缺失、控件移动或过渡动画时，暂停输入，丢弃旧坐标，在有限时间或帧数内重新观察。待连续两帧确认同一目标后再操作。不能因相邻两帧不同就直接判失败，也不能沿用变化前的坐标盲点。预期的跳转只等待目标页面，不重复点击已提交的按钮。
- 位置容差只适用于同一控件。副本、角色、道具、选中项、数量、价格、余额和授权范围要独立核实。明确换页、出现其他消耗项或读数冲突时停止提交。自然恢复等可解释的变化要重新核对并计算是否还需消耗。日志区分控件抖动、识别缺失和实际资源变化。
- 验收要包含连续帧回放，至少覆盖小幅偏移、短暂缺失后恢复、动画结束、持续不稳定、目标或消耗变化。验证使用最新位置、只提交一次、遇到风险零误点。实机漏测应补充去除账号信息的截图或等价识别序列，不能只测坐标完全一致的静态样例。

## 上下文与 Token 节流规范

- **先查地图再定位**：用户未直接指定文件或函数时，先读 [docs/dev/code-map.md](docs/dev/code-map.md) 按业务场景定位目标文件、Pipeline 图与单测；需要查看某文件内的函数/类精确行号时，优先运行 `python tools/gen_symbol_map.py <路径或关键词>`，避免盲目翻阅。
- **限制索引输出**　关键词较宽时用 `python tools/gen_symbol_map.py combat --files` 只列路径，已知符号时用 `python tools/gen_symbol_map.py msa/orders.py --symbol serve`。
- **禁止无过滤全仓扫描**：代码搜索优先用 `git grep -n`（天然排除未跟踪目录与 Worktree）。严禁对仓库根目录直接运行无排除条件的 `Get-ChildItem -Recurse` 或 `Select-String`；确需遍历文件系统时，必须排除 `.agents`、`.claude`、`.local`、`.venv`、`out`、`outputs`、`debug`、`user`、`bin`、`obj`。
- **大文件切片读取**：超过 400 行的文件（如 `msa/vision.py`、`msa/flow.py`、`msa/combat.py`、`msa/coffee.py`、`msa/pipeline/handlers_*.py`、`desktop/MainWindow.xaml*`、`tests/test_*.py`、`tests/DesktopLayout/Program.cs`）禁止整篇读取；先用 `gen_symbol_map.py` 或 `git grep -n` 拿到行号，再用 `StartLine`/`EndLine` 每次只读相关区间。
- **精简测试与文档读取**：运行 `pytest` 时只跑关联测试文件并用 `-q --tb=short`（必要时加 `-k`），不跑全量刷屏测试。非用户点名时，不主动通读 `/*PLAN*.md` 与 `docs/dev/` 下的历史设计笔记；查看截图概览优先使用 `low` / `medium` 分辨率。
