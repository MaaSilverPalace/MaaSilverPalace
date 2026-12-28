# AUTO-MAS 适配说明

## 当前结论

- **可以直接复用的是 MSA 执行内核的无界面协议**：`msa` 本来就是“标准输入一行 JSON 请求、标准输出逐行 JSON 事件”的独立工作进程，不依赖 WPF 界面。
- **已选择「可安装的专项 adapter 插件」路线**：在 `integrations/auto_mas_adapter` 下新增 `auto-mas-msa-adapter` 包，插件 ID 为 `msa_adapter`，脚本类型键为 `MSA`。安装启用后，AUTO-MAS 的「专项适配」中会出现独立的 MSA 脚本类型，并由宿主按声明式配置自动生成编辑页。
- **宿主兼容性**见[插件说明](../integrations/auto_mas_adapter/README.md#兼容宿主)。插件 `0.3.1` 已通过 AUTO-MAS `v5.10.0-beta.4`（SDK `5.10.0b4`，插件协议 6）的离线验证，仅注册 `AutoProxy` 模式。
- **执行后端仍是 MSA 的 `--automas-bridge`**：插件只做配置映射、子进程管理、日志与结果回传；画面识别、输入、游戏启动、账本和数据目录都沿用 MSA 原实现。
- **MFW 入口仍可作为备选**：MSA 虽然是 MaaFramework 项目，但当前没有 `interface.json`，`assets/pipeline` 引用了 99 个 `MSA_*` 自定义回调，Tasker/Resource/Controller 由 MSA 自己创建，直接填进 MFW 会停在缺少项目接口这一步。若以后改成 PI v2 外壳，可复用同一个 bridge。

## 分层

```text
AUTO-MAS 插件宿主（带插件中心的开发版）
  │ 启用 auto-mas-msa-adapter，注册 MSA 脚本类型
  ▼
msa_adapter 插件（MsaExpander / MsaWorker）
  │ 声明式配置 → 生成请求 JSON；管理子进程、日志与结果
  ▼
MaaSilverPalace.Engine.exe --automas-bridge --request REQUEST.json --data USER_DIR
  │ 或源码环境：python -m msa.automas --request REQUEST.json --data USER_DIR
  │ 校验、补默认值、解析 PC serial，然后启动普通 msa 工作进程
  ▼
msa worker（原有 op=run 管线）
  │ 识别、截图、输入、启动游戏、写账本与日志全部沿用原实现
  ▼
逐行 JSON 事件原样返回 AUTO-MAS
```

AUTO-MAS 只负责编排、启动、收集日志和取消；画面识别与输入始终在 MSA 内。不要让 AUTO-MAS 的设备/游戏管理与 MSA 同时对同一模拟器执行启停或切号，否则会出现双重启动和输入抢占。PC 端仍要求游戏客户区 1920×1080、前台键鼠可用；安卓端要求目标模拟器已运行且 ADB 地址可连接。

## 请求字段

桥接请求是一个 JSON 对象，未知字段直接报错，避免配置拼写错误被静默忽略。

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `platform` | 否 | `android` 或 `pc`；省略时按 `serial` 是否以 `pc-cn-` 开头推断 |
| `serial` | 安卓必填 | 模拟器 ADB serial，例如 `127.0.0.1:16416`。PC 可省略，桥接会按本机国服安装目录计算 `pc-cn-…`；显式提供时必须是本机可验证的 PC serial |
| `tasks` | 是 | 非空任务列表，取值：`enter`、`mail`、`sign`、`warrant`、`estate`、`battle`、`gift`、`coffee`、`roam`。顺序保留，执行器会自动在最前补 `enter` |
| `options` | 否 | 对应 `msa.flow.TaskOptions`：`claim_mail`、`claim_sign`、`check_sign`、`claim_estate`、`claim_warrant`、`claim_levels`、`events`、`warrant_tabs` |
| `timing` | 否 | 页面超时与节奏：`page_seconds` 8–30、`poll_ms` 350–1500、`post_tap_ms` 500–1500、`monitor_seconds` 2–10 |
| `battle` | 含 `battle` 任务时必填 | 对应 `msa.practice.Practice`。`presses`/`hold_ms`/`interval_ms` 必填。`mode` 选 `adaptive`（角色适配）或 `party`（多角色轮换）。旧值 `skills`、`burst` 转为 `adaptive`，旧值 `basic` 保持仅普攻。`reward` 取 `single`、`double`、`auto`，另有 `rounds`、`cap`、`reserve`、`tier`、`refill`、`refill_limit`、`seconds`、`burst_ms` |
| `activities` | 否 | `gift`、`coffee` 的活动配置对象，默认 `{}` |
| `singleStage` | 否 | 单次挑战的副本名；与 `battle` 同用时未给 `intent` 会设为 `stage_single` |
| `farmRevision`、`farmTargets` | 否 | 刷本计划版本与本次确认的副本序列；普通自动战斗与 MSA 本机刷本计划绑定，需要和当前计划一致 |
| `allowWeekly` | 否 | 默认 `false`，是否允许周本奖励 |
| `reportSchedule` | 否 | 默认 `false`。设为 `true` 后，队列成功时在关闭游戏前检查精力和空闲行程。只做资源检查时传 `tasks: ["enter"]`。使用桌面配置时跟随「资源检查」勾选状态 |
| `closeAfterRun` | 否 | 默认 `false`，完成后是否关闭游戏 |
| `autoLaunch` | 否 | 默认 `true`，由 MSA 决定是否启动游戏；安卓不会替调用方启动模拟器 |
| `restartAfterUpdate` | 否 | 默认 `true`，仅 `autoLaunch` 为真时生效 |
| `timeout` | 否 | 正整数秒，默认 `90` |
| `intent` | 否 | 常规任务默认 `lesson`；含 `battle` 时默认取 `battle.fight_intent`；显式传入时以传入值为准 |
| `fastCapture` | 否 | 默认 `true`，安卓优先使用 MuMu 增强截图 |

几个容易踩的默认值：

- `options` 不传时，执行器默认 `claim_mail=true`、`claim_sign=true`，而 `claim_estate`、`claim_warrant`、`claim_levels` 都是 `false`。只写 `tasks: ["estate"]` 不会真正领取地产，免费日常需要显式打开对应开关。
- `claim_warrant=true` 时必须同时给非空的 `warrant_tabs`，合法值是 `day`、`week`、`season`。
- 含 `battle` 时不仅需要完整 `battle` 设置，还要让 `farmTargets`（以及需要时的 `farmRevision`）与 `--data` 目录下 MSA 已保存的刷本计划一致，否则执行器会按原安全逻辑拒绝开打。桥接层目前不读取或改写刷本计划，这件事留给 AUTO-MAS 插件或用户预配置。

## 调用示例

源码环境，免费日常（邮件、签到、地产、侦探行令、等级奖励）：

```powershell
@'
{
  "platform": "android",
  "serial": "127.0.0.1:16416",
  "tasks": ["mail", "sign", "estate", "warrant"],
  "options": {
    "claim_mail": true,
    "claim_sign": true,
    "claim_estate": true,
    "claim_warrant": true,
    "claim_levels": true,
    "warrant_tabs": ["day", "week", "season"]
  },
  "closeAfterRun": false
}
'@ | .\.venv\Scripts\python.exe -m msa.automas --request - --data .\user
```

发布包内使用冻结的引擎：

```powershell
.\engine\MaaSilverPalace.Engine.exe --automas-bridge --request .\request.json --data .\user
```

只检查规范化后的内部请求、不启动游戏：

```powershell
.\engine\MaaSilverPalace.Engine.exe --automas-bridge --request .\request.json --print-request
```

调试时桥接也可以由 `python -m msa --automas-bridge --request …` 进入，与冻结入口走同一段分派。

## 输出与退出码

标准输出保持执行器原有的逐行 JSON 事件，桥接不改写、不合并：常见 `event` 有 `log`、`task`、`state`、`notice`、`observation`、`error`、`end`。最后一行 `end` 的 `status` 是最终结果；桥接自身和子进程的异常说明写标准错误。

| 退出码 | 含义 |
| ---: | --- |
| 0 | `done`，完整成功 |
| 2 | `failed`、请求无效、执行器无法启动或未返回 `end` |
| 3 | `partial`，其余任务完成但自动战斗按原逻辑跳过 |
| 4 | `skip`，任务开始前已判定跳过 |
| 5 | `stopped`，收到中断或下游关闭输出 |

带 `--watch-stdin` 启动时，调用方关闭 bridge 标准输入（或写入换行/NUL）会让 bridge 关闭 MSA worker 的标准输入，由现有 `MSA_PIPE` 路径收尾并写账本。插件取消时先关闭子进程标准输入，等待 20 秒；仍未退出才调用宿主的进程管理终止，再等 5 秒。

## 环境与数据目录

- `--data DIR` 映射为 `MSA_DATA`；不传时沿用 MSA 默认数据目录（源码为仓库下 `user`，发布包为程序同级 `user`）。AUTO-MAS 多账号/多配置时应为每个托管实例映射独立的可写数据目录，或明确共享同一份 MSA 配置。
- `MSA_ADB`、`MSA_ADB_DIRECT`、`MSA_VISION_EP` 等原有环境变量原样继承。PC 自动启动需要可用的 `MSA_PC_LAUNCHER`（或本机卸载信息能找到的国服启动器）。
- 桥接不主动做设备探测或模拟器启动，也不新建账号、不改 MAA/AUTO-MAS 的配置；设备可用性与游戏前台状态需由调用方在运行前保证。

## 专项 adapter 包

包目录：`integrations/auto_mas_adapter`。

- 包名 `auto-mas-msa-adapter`，导入名与插件 ID `msa_adapter`，类型键 `MSA`。
- 配置模型：`MsaConfig` 只保留 **MSA 根目录**；任务、领取、平台、ADB serial、自动战斗、刷本计划、赠礼/咖啡参数全部沿用 MSA 自己的 `user` 配置。`MsaUserConfig` 只保留宿主通用账号字段，对应数据目录为 `user/<账号 ID>`。
- 配置复用：bridge 读取 `settings.json`、`startup.json`、`battle-plans.json`、`gift-recipient.json`、`activity-settings.json`，生成请求前执行类型校验；自动战斗通过 `acceptSavedPlan` 让 MSA 执行器按已保存的刷本计划核对进度，无需重填 `farmTargets`。
- 图标：包内提供 `auto_mas_icon.png`（来自 MSA 的 Ashley 图标），宿主发现后替换脚本卡片图标。
- 执行器：`MsaExpander` 的 `build_worker` 返回 `MsaWorker`；Worker 由宿主 `ProcessManager` 启动 MSA bridge，逐行处理 JSON 事件并写入账号日志。
- 安装路径支持发布包 `engine/MaaSilverPalace.Engine.exe` 和源码 `.venv + msa/automas.py` 两种布局；数据目录按 `default` 共享、其他账号按 ID 隔离。
- 结果映射：`done` → 完成；`partial` / `failed` / 无结束状态 → 异常；`skip` → 跳过；宿主的取消状态保持不变。

## 仍需完成

1. 在 AUTO-MAS 中更新本地源码插件或安装 `dist/auto_mas_msa_adapter-0.3.1-py3-none-any.whl`，验证图标、仅保留 MSA 根目录的表单，以及读取 MSA 自身配置的运行效果。
2. 以真实 MSA 发布包或源码目录完成单账号安卓/PC 实机联调；当前未在游戏画面中验证。
3. 验证自动战斗、赠礼、咖啡工坊能否沿用 MSA 配置，重点检查 `acceptSavedPlan` 与已保存刷本计划的联动。
4. 输出更细的任务进度与失败原因；补齐实机取消、多账号、定时队列、通知和配置备份验收。
5. 若后续需要走 MFW 备选路线，再补 PI v2 外壳 `interface.json` 与 agent；当前不作为交付物。

离线测试覆盖桥接请求校验、事件透传、环境变量、退出码映射、watch-stdin 优雅停止、插件声明和配置映射。已用 beta.4 的宿主加载器分别加载源码包与 wheel，并通过模拟 bridge 子进程验证任务完成状态和日志回传。尚未在 AUTO-MAS 界面和真实游戏中联调。
