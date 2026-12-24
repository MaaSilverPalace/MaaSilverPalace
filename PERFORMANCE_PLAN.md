# MaaSilverPalace 性能优化计划

建议第一轮先补齐 PC 基准，再消除同一帧上的重复识别和重复取图。第二轮用原始截图验证快速缩放和批量识别。日常队列关注页面切换耗时，战斗关注画面从采集到发出指令时已经过去多久，分别验收。

## 当前证据

本次只做离线测量。环境为 Windows、i5-13490F、RTX 5070 Ti、Python 3.12.7、OpenCV 5.1.0 和 DirectML 快速模式。代码基于 `d861b6d` 及本地未提交改动，PC 加载了 5 个模板。以下数值单位为毫秒，P50 是中位数，P95 用于观察较慢的那部分帧。

| 测量范围 | 样本 | P50 | P95 |
| --- | ---: | ---: | ---: |
| PC 战斗画面，完整 `combat.scan` | 18 张 × 3 轮 | 41.93 | 48.45 |
| 其中的 `Vision.read` 全屏识别 | 同上 | 26.23 | 30.63 |
| 同一批目录中标为 missing 的帧，完整 `combat.scan` | 15 张 × 3 轮 | 29.08 | 57.98 |
| 1080p → 720p，默认 Lanczos 缩放 | 2 张 × 30 轮 | 26.19 | 30.52 |
| 相同输入，现有 OpenCV INTER_AREA 路径 | 同上 | 9.52 | 12.50 |

- **战斗识别**。直接构造 `Vision(provider="fast", pc=True)`，预热一轮，逐帧计时。18 张 active 图每轮都返回 HUD（战斗界面信息）。全屏识别占累计扫描时间的 61.8%，每帧另有 9～10 次单行识别请求。15 张 missing 图中每轮有 5 张返回 HUD，文件名不能当作正确答案，须人工复核后再评估误识别。
- **缩放**。用内存中的两张 1920 × 1080 RGB 图模拟取帧，交替执行 `ScreenDevice.screenshot(fast_pc=False/True)`，各预热 3 轮。中位耗时相差约 16.7 毫秒。样本仅覆盖赠礼和角色页，尚未验证战斗小字、模板及数字是否等价。
- **解释范围**。以上两组独立计时，均不含真实取图、前台检查、游戏负载和输入。战斗图已缩放到 720p。不要相加推算帧率。默认操作间隔为 500 毫秒，[战斗循环](msa/combat.py)还受动作恢复时间约束。扫描提速能让决策使用更新的画面，实际出招频率可能不变。

## 实施顺序

### P0 · 先让两端可比较

- [x] 扩展 [benchmark_vision.py](tools/benchmark_vision.py)。当前回放构造 `Vision` 时未传 `pc=True`，即使提供 PC 图片，`--hud` 也会走安卓逻辑。增加平台参数，保留原默认值，分开输出图片加载、缩放、全屏识别、局部识别及总耗时。现有 `--live` 只连接安卓，PC 先做离线回放。
- [x] 增加可关闭的分段计时。按平台、任务、节点、实际截图方式和识别后端汇总，记录截图与前台检查、缩放、识别、主动等待、输入耗时及回退次数。战斗另记每帧全屏识别次数、扫描间隔、输入前帧龄和超过 0.8 秒被放弃的帧数。只输出计数和时间，不记录截图或 OCR 原文。
- [x] 安卓分别测 MuMu 增强截图和 ADB 回退。[已有记录](PLAN.md)中两者的取帧中位数分别为 37 和 374 毫秒，样本仅 20 和 6 帧。当前 [实时基准](tools/benchmark_vision.py)会请求增强截图，需补充强制 ADB 对照并核对实际后端。遇到回退先查取图，避免把取图变慢算到 OCR 上。本轮已在 MuMu 安卓设备-1 实测并核对实际后端，结果见下方“Android 模拟器实测”。

### P1 · 先做可单独验证的小改动

| 顺序 | 代码依据与改动 | 验收方法 |
| --- | --- | --- |
| 1. PC 战斗同帧复用 | [pc_hud.scan](msa/pc_hud.py) 已读取全屏。[fight](msa/combat.py) 在 HUD 缺失或帧过旧且达到复查间隔时，可能对同一张图再次调用 `vision.read`。让 PC 扫描同时交回本帧的 `View`，仅供本轮异常分类使用。 | 先统计触发率。构造加载、遮挡、超时、战斗结束和正常战斗序列，断言该路径每帧最多一次全屏读取，原有超时、停止和输入决定一致。正常帧不计入节省。 |
| 2. 安卓导航复用探测帧 | [wait_for_arrival](msa/probes.py) 有时会返回图片。[Runner.until](msa/flow.py) 接收该图，[Pipeline 的 _nav_wait_step](msa/pipeline/handlers_enter.py) 当前未接收。先在增强截图模式下跟踪菜单和行令切换，确认下一节点是否马上重拍。 | 若确有重复，借助 [FrameCache](msa/pipeline/context.py) 将有效原图仅传给紧接的识别周期，仍做完整识别。验证命中分支少取一帧，返回空值、超时、失焦、输入或视口变化后均重新取图。 |
| 3. PC 缩放对照 | [咖啡工坊](msa/pc_orders.py) 已在快速模式使用 [INTER_AREA](msa/viewport.py)。采集原始 1080p 回放，先比较两条路径的识别结果，再按场景启用。 | 覆盖战斗 HP、计时、结算金额、精力、弹窗和模板边界。逐帧核对字段、坐标和是否允许输入。发生未解释的差异时保留该场景原路径。 |

### P2 · 按实际耗时决定是否继续

- [ ] **战斗局部 OCR**。若单行请求仍占较大比例，利用 [BatchOCR](msa/batch_ocr.py) 现有固定批次，将同帧互不依赖的首选区域分组。保留 [PC HUD](msa/pc_hud.py) 的候选顺序、置信度、血量两次一致检查、遮挡检测和回退。对比串行与批量的实际耗时，避免为了填满批次提前计算全部备用区域。
- [ ] **日常等待**。若页面耗时主要来自等待，在菜单、行令等高频切换上统计「目标首次可识别到确认完成」的时间。沿用 [局部探测](msa/probes.py) 提前请求全屏确认。保持原有双帧校验、回执和防重复提交逻辑，保留慢设备的超时余量。
- [ ] **桌面启动与资源占用**。本次 `Vision` 单次初始化约 2.86 秒，不能代表完整启动时间。从 [Worker.Request](desktop/Worker.cs) 到首个有效状态分段测量，区分进程启动、模型加载和首次推理。[执行器](msa/__main__.py) 已在一次任务内复用识别器。只有连续预览反复加载占主导时，再评估短时复用，记录空闲内存、显存和停止耗时。

## 验收与复测

1. **固定样本**。按普通战斗、周本、切页、结算、遮挡分组，人工标注预期字段和可执行动作。保留一组未参与调参的画面。相同机器、版本配置、模板和后台负载下交替跑新旧方案，每端每场景建议回放 30 轮，冷热启动分开统计。
2. **判断收益**。建议目标为优化场景的 P95 降低至少 10%，或可重复证明每次触发少一次全屏识别或取帧。沿用 [Pipeline 验收建议](docs/dev/pipeline-migration.md)，其他关键页面耗时与战斗帧间隔 P95 增幅不超过 10%。另报整条队列耗时、CPU、内存和显存峰值。
3. **安全回归**。不跨帧复用点击依据，不放宽识别阈值或陈旧帧限制。失焦、分辨率变化、F10 或取消后零新操作、无残留按键。结算不重复提交，关键字段和动作序列的每处变化都要核实。各项独立提交，可单独退回原路径。

### 复现本机 PC 扫描基线

以下 PowerShell 片段直接调用现有函数，绕过当前命令行的平台限制。样本来自本机未跟踪目录，其他机器需换用对应的脱敏 PNG。按文件名排序，active 每四张取一张，missing 全取。计时从图片加载完成后开始。

```powershell
@'
from pathlib import Path
from time import perf_counter
from tools.benchmark_vision import Vision, combat, load, stats

root = Path(".local/pc-fit/t03")
v = Vision(provider="fast", pc=True)
original = v.read
def measured(image):
    start = perf_counter()
    result = original(image)
    reads.append((perf_counter() - start) * 1000)
    return result

v.read = measured
for label, stride in [("active", 4), ("missing", 1)]:
    frames = [load(p) for p in sorted(root.glob(f"*-{label}.png"))[::stride]]
    assert frames, "No replay frames"
    for turn in range(4):
        if turn in (0, 1):
            totals, reads, hits = [], [], 0
        for frame in frames:
            start = perf_counter()
            hud = combat.scan(v, frame)
            totals.append((perf_counter() - start) * 1000)
            hits += int(hud is not None)
    assert v.backend == "fast", v.fallback
    print(label, "scan", stats(totals), "read", stats(reads), "HUD", hits)
'@ | .\.venv\Scripts\python.exe -B -X utf8 -
```

本轮已通过 356 项相关离线测试，覆盖 `test_vision_speedup`、`test_local_probes`、`test_pc_adaptation`、`test_pc_rotation`、`test_pipeline_enter`、`test_pipeline_runtime` 和 `test_combat`。尚未运行游戏或验证端到端耗时。

## 本轮实施记录（2026-12-23）

### 已落地

- **P0.1 基准扩展**。[benchmark_vision.py](tools/benchmark_vision.py) 新增 `--platform {android,pc}`（默认 `android`）和 `--capture {auto,adb}`（仅 Android 实时）。回放 JSON 的 `stages` 分开输出 `load`、`normalize`、`full_read`、`partial_read`、`total`；`full_read` 内的 ROI 单行请求计入全屏识别，只有两次全屏之间的 `recognize` 才计入 `partial_read`。实时输出 `requested_capture` 与按实际后端统计的 `capture_sources`。
- **P0.2 分段计时**。新增 [profiling.py](msa/profiling.py)，默认关闭；`MSA_PROFILE=1` 启用，`MSA_PROFILE_OUT=<json>` 在进程退出时写出汇总，也可用 `configure(enabled=True, output=...)`。维度含 `platform`、`task`、`node`、`capture`（实际截图后端/缩放方式）、`backend`、`action`。阶段：`capture.raw`（含前台检查的原始取图）、`capture.normalize`、`recognize.full`、`recognize.partial`、`wait.idle`、`input`；计数：`recognize.fallback`、`combat.recheck_branch`、`combat.full_read_reused`、`combat.abandoned_frames`、`combat.frames`；战斗数值分布：`combat.full_reads_per_frame`、`combat.scan_interval_ms`、`combat.input_frame_age_ms`。只保存计数与耗时，不保存截图和 OCR 文本。
- **P1.1 PC 战斗同帧复用**。[pc_hud.scan](msa/pc_hud.py) 通过 `view_out` 交回本帧 `View`，[combat.scan](msa/combat.py) 透传，[fight](msa/combat.py) 在异常分类分支直接复用；未拿到 `View`（非 PC 或被替换的扫描函数）时仍走原读取。输入、超时、停止、回退判定未改。
- **P1.2 管线导航探测帧复用**。[handlers_enter._nav_wait_step](msa/pipeline/handlers_enter.py) 在 `wait_for_arrival` 返回图片时把它连同当前视口存入 `FrameCache` 并 `preserve_once()`，紧随的识别周期复用该原图并仍做完整识别；返回空值、主动输入、下一帧重拍都会使缓存失效。`Runner.until` 原本已把图片传给 `observe`，无需改动。
- **P1.3 缩放对照工具**。新增 [compare_pc_resize.py](tools/compare_pc_resize.py)：对原始 1920×1080 图分别走 `Viewport.image`（Lanczos）与现有 `INTER_AREA` 路径，同一 `Vision(pc=True, provider="fast")` 读取两次，逐帧比较状态、场景、guard、可点击控件、OCR 文本/坐标/分数。

### 本轮离线实测

**PC 扫描分段**（`.local/pc-fit/t03`，active 每四张取一张共 18 张、missing 15 张，各 3 轮；当前工作树含其他未提交改动，与上文基线数值不可直接比较）：

| 样本 | 总耗时 P50/P95 | `full_read` P50/P95 | `partial_read` P50/P95 | 图片加载 P50 | 缩放 P50 |
| --- | ---: | ---: | ---: | ---: | ---: |
| active | 58.32 / 69.25 | 36.77 / 43.53 | 20.43 / 26.09 | 49.73 | 0.03 |
| missing | 43.09 / 92.20 | 29.81 / 74.41 | 12.16 / 25.13 | 26.23 | 0.02 |

单位毫秒。JSON 原始输出在 `.local/pc-scan-baseline.json`。active 54 帧全部返回 HUD；missing 45 帧中 15 帧返回 HUD（文件名仍不可作为正确答案，未评估误识别）。

**1080p → 720p 缩放对照**（`.local` 顶层 63 张、`.local/navigation-1222` 2 张、`.local/pc-inspect-1245` 1 张，共 66 张原始 1080p 图；其余非 1080p 图跳过）：

- 缩放耗时（单次交替测量）：Lanczos P50 40.82 / P95 60.59，INTER_AREA P50 10.87 / P95 21.66；随后的 `vision.read` P50 46.71 对 46.97，整体识别耗时没有明显下降，目前收益主要在缩放本身。
- 识别结果：仅 1/66 帧完全一致；65 帧 `hits` 不同，其中 **61 帧 OCR 文本或检测框发生变化**，4 帧仅置信度变化（最大差 0.086）。66 帧的 `identify` 状态/模式、场景、guard 以及 11 个关键控件的存在性全部一致。
- 结论：现有样本以侧写/背包/角色/菜单页面为主，未覆盖战斗 HP、计时、结算金额、精力、弹窗和模板边界；61 帧的文本/坐标差异尚未归因。按计划“发生未解释的差异时保留该场景原路径”，**本轮不对战斗或结算启用快速缩放**。完整结果在 `.local/pc-resize-compare.json`。

### 待实测/条件项

- **P0.3 Android 双后端对照**：已在 MuMu 安卓设备-1 完成增强截图与强制 ADB 的同画面交替对照，实际后端分别为 30/30 和 30/30；见下方“Android 模拟器实测”。未人为触发回退，回退排查逻辑本轮未改动。
- **P1.2 真机跟踪**：离线单测覆盖了命中分支少取一帧，以及空值、失焦、输入后重新取图；尚未在增强截图模式下实跑菜单/行令切换，未取得真机触发率。
- **P1.1 触发率与决策一致性**：离线单测走真实 `combat.fight` + `pc_hud.scan` 路径，确认每张截图至多一次全屏读取，且 450 项相关回归测试通过；真实对局中的触发率与端到端耗时要开启 `MSA_PROFILE=1` 后采集。
- **P2**：战斗局部 OCR 批处理、日常等待、桌面启动分段均未改代码，等 P0/P1 真机数据决定是否继续。

本轮新增测试：[test_performance_profiling.py](tests/test_performance_profiling.py)（6 项）。相关回归集合（含 `test_vision_speedup`、`test_local_probes`、`test_pc_adaptation`、`test_pc_rotation`、`test_pipeline_enter`、`test_pipeline_runtime`、`test_combat`、`test_pc_device`、`test_pc_layout`、`test_audit_fixes` 与本轮新增文件）共 **450 passed**。以上离线回归不涉及游戏；模拟器实测见下一节。

### Android 模拟器实测（2026-12-23）

环境：MuMu 安卓设备-1，Android 15，1920×1080，`Vision(provider="fast")` 正常启用（`fallback` 为空）。由 `MuMuManager` 启动实例并启动游戏，画面停在标题页（版本 1.0.0.36）；只做取帧与识别，**未发送任何点击或游戏输入**，未进入对局、任务或结算页面。原始输出在 `.local/perf-live/`。

**同一进程内交替 30 轮**（ADB/MuMu 顺序每轮交换，先各预热 3 轮；两边各 30 帧，状态均为 `title`）：

| 后端 | 实际截图方式 | 取帧（含前台检查与缩放）P50/P95 | 识别 P50/P95 | 端到端 P50/P95 |
| --- | --- | ---: | ---: | ---: |
| 强制 ADB | ADB 30/30 | 890.05 / 1308.11 | 44.39 / 59.77 | 934.01 / 1390.76 |
| MuMu 增强 | MuMu 增强截图 30/30 | 113.43 / 176.26 | 43.32 / 65.87 | 154.57 / 238.57 |

单位毫秒。增强截图的取帧 P50 约为 ADB 的 1/7.8，端到端 P50 约为 1/6.0；两边识别耗时基本一致（约 43～44 毫秒），差异在取图而不是 OCR。

**单次 CLI 基准**（各 20 帧，彼此不同时，仅作参考）：

- `--capture auto`：`capture_sources={"MuMu 增强截图": 20}`；画面 `verify` 时取帧 P50 105.07，识别 P50 28.19，端到端 P50 135.99；另一轮画面 `title` 时取帧 P50 160.17，识别 P50 52.42，端到端 P50 211.60。
- `--capture adb`：`capture_sources={"ADB": 20}`；取帧 P50 706.30 / P95 939.73，识别 P50 41.61 / P95 59.27，端到端 P50 760.02 / P95 988.95。运行期间部分帧为 `title`/`unknown`，与增强轮次的 `verify` 画面不同。

**真实分段计时**（`MSA_PROFILE=1`，各 10 轮加 3 轮预热，共 13 帧）：

| 实际截图方式 | `capture.raw` P50/P95 | `capture.normalize` P50/P95 | `recognize.full` P50/P95 |
| --- | ---: | ---: | ---: |
| MuMu 增强截图 | 48.37 / 507.52 | 37.18 / 43.45 | 36.06 / 71.12 |
| ADB | 592.04 / 1111.29 | 40.86 / 50.84 | 40.83 / 80.36 |

汇总维度实际输出为 `platform=Android`、`capture=MuMu 增强截图/ADB`、`resample=LANCZOS`、`backend=fast`；检查 JSON 后确认只含计数和耗时，没有截图或 OCR 文本。原始 JSON 为 `.local/perf-live/interleaved-summary.json`、`.local/perf-live/profile-auto.json`、`.local/perf-live/profile-adb.json`、`.local/perf-live/bench-auto2.json`、`.local/perf-live/bench-adb.json`。

本轮模拟器测试只覆盖标题/验证页的取帧与全屏识别；战斗、任务、切页、结算、回退次数及输入路径尚未在模拟器中运行。
