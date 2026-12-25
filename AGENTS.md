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

## 上下文与 Token 节流规范

- **先查地图再定位**：用户未直接指定文件或函数时，先读 [docs/dev/code-map.md](docs/dev/code-map.md) 按业务场景定位目标文件、Pipeline 图与单测；需要查看某文件内的函数/类精确行号时，优先运行 `python tools/gen_symbol_map.py <路径或关键词>`，避免盲目翻阅。
- **禁止无过滤全仓扫描**：代码搜索优先用 `git grep -n`（天然排除未跟踪目录与 Worktree）。严禁对仓库根目录直接运行无排除条件的 `Get-ChildItem -Recurse` 或 `Select-String`；确需遍历文件系统时，必须排除 `.agents`、`.claude`、`.local`、`.venv`、`out`、`outputs`、`debug`、`user`、`bin`、`obj`。
- **大文件切片读取**：超过 400 行的文件（如 `msa/vision.py`、`msa/flow.py`、`msa/combat.py`、`msa/coffee.py`、`msa/pipeline/handlers_*.py`、`desktop/MainWindow.xaml*`、`tests/test_*.py`、`tests/DesktopLayout/Program.cs`）禁止整篇读取；先用 `gen_symbol_map.py` 或 `git grep -n` 拿到行号，再用 `StartLine`/`EndLine` 每次只读相关区间。
- **精简测试与文档读取**：运行 `pytest` 时只跑关联测试文件并用 `-q --tb=short`（必要时加 `-k`），不跑全量刷屏测试。非用户点名时，不主动通读 `/*PLAN*.md` 与 `docs/dev/` 下的历史设计笔记；查看截图概览优先使用 `low` / `medium` 分辨率。
