# MSA 代码审核报告（2026-12-17）

审核范围：2026-12-17 09:00–10:20 期间的新增与改动，主要包括：

- 侦探行令（大月卡）行录等级奖励一键收取与双卡道具详情核对（`msa/warrant_rewards.py`、`msa/warrant_items.py`、`msa/warrant.py`、`msa/warrant_claim.py`、`msa/flow.py`、`msa/jobs.py`、`msa/vision.py`、`msa/ledger.py`、`msa/free_rewards.py`）
- 角色侧写选人与剧情锁处理（`msa/gift_profile.py`、`msa/gifting.py`、`msa/mission.py`、`assets/warrant_guides.json`）
- 桌面端配置、确认页、资源记录与定时任务兼容（`desktop/TaskOptions.cs`、`desktop/TimerPlan.cs`、`desktop/Daily.cs`、`desktop/DailyReview.xaml(.cs)`、`desktop/Warrant.cs`、`desktop/Warrant.xaml(.cs)`、`desktop/Activity.cs`、`desktop/Today.cs`、`desktop/Workspace.cs`、`desktop/MainWindow.xaml(.cs)`、`desktop/MissionGuide.cs`）
- 对应单元测试与桌面端离线回归（`tests/test_level_rewards.py`、`tests/test_gift_profile.py`、`tests/test_chronicle.py`、`tests/test_daily_cycle.py`、`tests/test_activities.py`、`tests/DesktopLayout/*`）

## 验证基线

| 检查项 | 命令 | 结果 |
| --- | --- | --- |
| Python Lint | `.\.venv\Scripts\python.exe -m ruff check msa tests` | 通过（0 错误） |
| Python 单元测试 | `.\.venv\Scripts\python.exe -m pytest -q` | 612 passed |
| 桌面端编译 | `.\.local\dotnet\dotnet.exe build desktop\MSA.csproj --no-restore` | 通过（0 警告，0 错误） |
| 桌面端测试编译 | `.\.local\dotnet\dotnet.exe build tests\DesktopLayout\DesktopLayout.csproj --no-restore` | 通过（0 警告，0 错误） |
| 桌面端离线回归 | `.\tests\DesktopLayout\bin\Debug\net10.0-windows\DesktopLayout.exe` | 通过 |

---

## 问题清单

### 1. [高] 「反应釜晶体」道具详情与 `coffee_item` 场景冲突，阻断行录双卡奖励详情核对与恢复

**涉及文件**

- `msa/vision.py`（L330–L368、L1007–L1010）
- `msa/mission.py`（L113–L119）
- `msa/warrant_items.py`（L12–L19、L150–L152）
- `msa/warrant_rewards.py`（L346–L355）
- `msa/flow.py`（L428–L429、L453）

**原因分析**

1. `vision.py` 的 `View.scene` 在 L330 先执行 `mission.scene(self)`，再在 L365 判断通用 `item_detail`。
2. `mission.scene()`（L113–L119）只要看到 `道具详情`、`当前拥有数量`、`反应釜晶体`、`货币`，就直接返回 `"coffee_item"`。
3. 但行录奖励详情的相关链路全部硬编码为只接受 `"item_detail"`：
   - `vision.py` L1007：`elif result.scene == "item_detail": warrant_items.enrich(result, screen)`
   - `warrant_items.py` L14：`view.scene == "item_detail"`
   - `warrant_items.py` L151：`runner.until({"item_detail", "reward", "warrant_book"}, ...)`
   - `warrant_rewards.py` L346：`if now.scene in ("reward", "item_detail"):`
   - `flow.py` L429、L453：`valid.update(("reward", "item_detail"))`、`if screen.scene in ("reward", "item_detail"):`

**触发后果**

若行录双卡等级奖励中包含「反应釜晶体」：

- 第 1 格为反应釜晶体时：点击左卡 `(580, 297)` 后打开的弹窗会被判为 `coffee_item`，`inspect_pair` 等待 `item_detail` 8 秒超时并报错中止，弹窗留在屏幕上。
- 第 2 格为反应釜晶体时：切到右卡后 `page.scene == "coffee_item"`，`warrant_items.enrich` 未执行（没有 `item_x`、`item_focus`、`detail_icons`），`close_button(page)` 返回 `None`，直接抛出 `Manual("请手动关闭道具详情，再核对行录")`。
- 中断后无论走「核对上次结果」（`warrant_rewards.review`）还是重跑日常恢复（`flow.enter`），均无法识别 `coffee_item`，无法自动恢复。

**修复建议**

- 在 `warrant_items.detail_header(view)` 中同时允许 `view.scene in ("item_detail", "coffee_item")`（或通过底部双缩略图 / `item_focus` 区分行录多卡道具详情与咖啡工坊单卡首通详情），并在 `vision.py`、`warrant_items.py`、`warrant_rewards.py`、`flow.py` 的对应位置保持一致。
- 在 `tests/test_level_rewards.py` 中补充一例「双卡奖励包含反应釜晶体」的回归测试，验证读取、关闭与中断恢复均不误判。

---

### 2. [中] 从「资源记录 → 核对上次结果」复核行录等级奖励时，绕过了 `Runner.press` 的行令点击白名单

**涉及文件**

- `msa/jobs.py`（L230–L237）
- `msa/warrant_rewards.py`（L331–L364）
- `msa/warrant_claim.py`（L132）
- `msa/flow.py`（L159、L288–L305）

**原因分析**

- `Runner` 初始化时 `self.task = ""`（`flow.py` L159）。
- `Runner.press()` 仅在 `self.task in {"warrant", "locate"}` 时启用行令页面切换白名单（`flow.py` L288–L305）。
- 从桌面端「资源记录 → 核对上次结果」发起 `op="activity", mode="check"` 时：
  - 复核纪事领取走 `warrant_claim.review()`，其 L132 显式设置了 `runner.task = "warrant"`；
  - 复核行录等级奖励走 `jobs.py` L230–L231 → `warrant_rewards.review()`，两处均**未设置** `runner.task = "warrant"`。
- 当游戏位于主界面或纪事页时，`warrant_rewards.review()` L364 调用 `warrant.open_warrant(runner, [], scope="核对上次行录")`，期间 `Runner.press()` 完全绕过了行令白名单护栏。

**修复建议**

- 在 `warrant_rewards.review()` 入口处（或在 `jobs.py` 调用前）设置 `runner.task = "warrant"`（如需要保持原有上下文，可在 `finally` 中恢复），与 `warrant_claim.review()` 保持一致。
- 补充测试验证通过 `jobs.run(..., mode="check")` 从 `home` / `warrant_log` 复核 `level` 记录时，`runner.task == "warrant"` 且受白名单约束。

---

### 3. [中] `warrant_items.inspect_pair()` 轮询包含源场景 `"reward"`，且关闭详情前缺少稳定等待与就绪态检查

**涉及文件**

- `msa/warrant_items.py`（L148–L180，对照 `resume_detail` L110–L116）

**原因分析**

1. **源场景在 `until()` 目标集合中（L148–L154）**：
   ```python
   runner.device.tap(580, 297)
   runner.wait(1)
   page = runner.until(
       {"item_detail", "reward", "warrant_book"}, 8, "请关闭道具详情后核对行录"
   )
   if page.scene != "item_detail":
       return page.scene == "reward"
   ```
   点击左卡之前当前页面本身就是 `"reward"`。只要模拟器响应稍慢（超过 1 秒尚未弹出 `item_detail`），`runner.until` 会在第一帧立刻命中 `"reward"` 返回，使 8 秒等待失效：
   - 轻则跳过两张卡片的名称和持有量读取；
   - 重则 `item_detail` 恰好在 `until` 返回后弹出，紧接着 `warrant_rewards.finish(..., popup=True)` 观察到 `item_detail` 而非 `reward`，触发 `Manual("物品弹窗已变化，未操作")` 中断任务。
2. **关闭前缺少等待间隔和就绪态校验（L175–L178）**：
   ```python
   first_close = close_button(page)
   other_close = close_button(runner.observe())
   if not first_close or not other_close or first_close.point != other_close.point:
       raise Manual("请手动关闭道具详情，再核对行录")
   ```
   与 `resume_detail`（L110–L116：`wait(0.3)` + 检查 `runner.last_state.mode == "ready"`）相比，此处两次观测间没有 `wait`，且未检查 `runner.last_state.mode == "ready"`。
3. **切换第 2 格缺少短暂轮询（L163–L168）**：
   点击 `SLOTS[1]` 后仅固定 `wait(0.85)` 观测一次，若切格动画略慢于 0.85 秒就会立即 `break` 放弃读取第 2 格明细。

**修复建议**

- 点击左卡 `(580, 297)` 后，等待 `{"item_detail", "warrant_book"}`（或限时等待 `item_detail` 出现，超时仍停留在稳定 `reward` 再回退返回 `True`），避免首帧立即命中源场景 `"reward"`。
- 关闭详情前增加短间隔（如 `runner.wait(0.25)`）并校验 `runner.last_state.mode == "ready"`。
- 点击右卡 `SLOTS[1]` 后允许在短窗口（如 2–3 次轮询）内等待 `item_focus` 切换到 `SLOTS[1]`。

---

### 4. [中] 从主界面/行令发起赠礼预览时，若侧写默认停在未解锁角色，会阻断切换到已解锁目标

**涉及文件**

- `msa/jobs.py`（L331–L340）
- `msa/mission.py`（L346–L352）
- `msa/gift_profile.py`（L71–L79、L132–L157、L160–L221）

**原因分析**

1. **预览前置定位过早中止**：
   - `jobs.py` L331–L333 在 `mode == "preview"` 且位于 `home` / `warrant` 时，会先调用 `mission.locate(runner, task)`。
   - 若游戏记住上次侧写停留在未解锁角色（例如灰姑娘），点击纪事行「前往」后会直接进入 `gift_locked`。
   - `mission.locate()` L351–L352 看到 `arrived.scene == "gift_locked"` 就会直接调用 `gift_profile.stop_locked(runner, arrived, leave=True)` 关闭返回并抛出 `Manual`，根本不会进入 `gifting.run()` → `gift_profile.choose()`。
   - 结果：即使用户在 UI 中选择了已解锁的「馨西亚二世」，只要默认侧写页是未解锁角色，就无法从主界面或行令页发起预览。
   - 同时，`gift_profile.enrich()` 在 L71–L79 遇到 `locked(view)` 时提前 `return`，没有识别右下角角色列表图标（`profile_grid`），因此即使放行到 `choose()` 也无法从 `gift_locked` 切去角色列表。
2. **`stop_locked` 缺少就绪态与取消点校验（`gift_profile.py` L140–L155）**：
   - 在点击 `close.point` 前没有校验 `runner.last_state.mode == "ready"`，也没有像 `warrant_rewards` / `warrant_items` 那样调用 `runner.wait(0)` 检查取消信号。

**修复建议**

- 明确产品预期：
  - 若游戏在 `gift_locked` 页同样提供右下角角色列表入口，可在 `gift_profile.enrich` 中识别 `profile_grid`，并让 `jobs.py` 预览赠礼且指定了 `target` 时允许先由 `gift_profile.choose()` 切换至目标角色，仅在目标角色本身未解锁（或 `target == ""` 表示当前角色）时执行 `stop_locked(..., leave=True)`。
  - 若 `gift_locked` 页不提供切换入口，则应在文案和文档中明确说明「若默认侧写停在未解锁角色，需先在游戏内切到目标角色再预览」，避免误报为“目标角色未解锁”。
- 在 `gift_profile.stop_locked()` 点击关闭前补上 `runner.last_state.mode == "ready"` 与 `runner.wait(0)` 检查。

---

### 5. [低] 状态时间线完成原因遗漏 `"level"`

**涉及文件**

- `msa/__main__.py`（L169–L179）
- 对照：`desktop/MainWindow.xaml.cs`（L667）

**原因分析**

桌面端 `MainWindow.xaml.cs` L667 已将 `"level"` 加入资源记录核对分支：

```csharp
task.Tab is "battle" or "estate" or "refill" or "warrant" or "level"
    ? "已核对资源记录"
    : "已核对纪事记录"
```

但 Python 引擎 `msa/__main__.py` L174–L175 遗漏了 `"level"`：

```python
else "资源记录已核对"
if data.get("mission", {}).get("tab")
in ("estate", "battle", "refill", "warrant")
```

导致在资源记录中核对行录等级奖励后，状态时间线记录的结束原因落入兜底文案 `"操作结束，进度以纪事为准"`。

**修复建议**

在 `msa/__main__.py` L175 的元组中补充 `"level"`。

---

### 6. [低] `warrant_items.matching_slot()` 未捕获损坏的 Base64 异常

**涉及文件**

- `msa/warrant_items.py`（L78–L80）
- 对照：`msa/warrant_rewards.py`（L273–L279）

**原因分析**

`warrant_rewards.matches_receipt()` 对 `base64.b64decode(icon, validate=True)` 包裹了 `try ... except (ValueError, TypeError): return False`，而 `warrant_items.matching_slot()` L80 直接调用 `base64.b64decode(ref, validate=True)` 未捕获异常。若 `actions.jsonl` 中的 `icons` 字段异常或非字符串，会抛出 `binascii.Error` / `TypeError` 而非安全降级返回 `None`。

**修复建议**

在 `warrant_items.matching_slot()` 中用 `try ... except (ValueError, TypeError): return None` 包裹 `base64.b64decode`，与 `matches_receipt()` 保持一致。

---

### 7. [低] `Workspace.GiftRecipient` 的 setter 守卫弱于同页其他活动设置

**涉及文件**

- `desktop/Activity.cs`（L173–L187，对照 `ChosenStage` L203、`AllowFirst` L220）

**原因分析**

`ChosenStage` 与 `AllowFirst` 的 setter 均通过 `!CanPreview` 统一守卫（校验在线、空闲、游戏已安装、活动面板已打开、无待核对记录、账本无错误），而 `GiftRecipient` 的 setter 仅检查 `!GiftPanel || Busy || NeedsCheck`，未检查 `Online` / `CanPreview`。虽然 XAML 控件绑定了 `IsEnabled="{Binding CanPreview}"`，但若在离线状态下通过代码或测试写入 `GiftRecipient`，会将值持久化到 `recipients[""]`（空设备键）。

**修复建议**

将 `GiftRecipient` setter 的守卫统一为 `!GiftPanel || !CanPreview || value == GiftRecipient || !GiftChoices.Any(...)`。

---

## 整体设计评价（无须改动的部分）

- **账本与幂等边界**：`warrant_rewards.submit()` 与 `Ledger.boundary()` 延续了先 `fsync` 落盘 `pending` 再发送单次点击的原则；`warrant.open_warrant(..., scope="核对上次行录")` 合理隔离了 `Runner.press` 的同页防重键。
- **权限隔离与升级兼容**：`TimerPlan` 升级至 `Version = 4`，旧定时任务与失败重试路径经 `RestrictWarrant(..., ClaimLevels)` 不会在升级后自动扩大领取范围；`DailyReview` 弹窗的勾选仅对单次生效，不回写已保存配置；`Record.ActionIds` 仅绑定由当次运行发起的 `preview → pending` 记录，后续核对不会重复归账到新运行。
