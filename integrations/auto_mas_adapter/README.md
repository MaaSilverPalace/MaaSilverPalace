<!-- auto-mas:i18n
{
  "display_name_i18n": {
    "zh_CN": "白银之城专项",
    "en": "Silver Palace Adapter"
  },
  "description_i18n": {
    "zh_CN": "通过 MSA 执行《白银之城》国服日常任务",
    "en": "Run Silver Palace daily tasks through MSA"
  },
  "tags_i18n": {
    "zh_CN": ["专项适配", "白银之城"],
    "en": ["Script adapter", "Silver Palace"]
  }
}
-->

# AUTO-MAS MSA Adapter

把 **MaaSilverPalace（MSA）** 接入 AUTO-MAS 的专项适配插件。安装启用后，新建脚本时可在「专项适配」中选择 **MSA 脚本**，使用宿主生成的声明式配置页、队列、重试、历史与通知。

发行包名为 `auto-mas-msa-adapter`，Python 导入名与插件 ID 为 `msa_adapter`，脚本类型键为 `MSA`。

## 兼容宿主

插件 `0.3.1` 已在 AUTO-MAS `v5.10.0-beta.4` 的 SDK `auto-mas-core 5.10.0b4`（插件协议 6）上验证。依赖范围为 `auto-mas-core>=5.10.0b1,<5.11`，SDK 随宿主更新。本插件只声明 `AUTO_PROXY` 运行模式，使用宿主生成的声明式表单。

若已通过源码安装，请关闭 AUTO-MAS 后更新工作目录下的 `plugins/msa_adapter/`，重启后在插件中心确认版本为 `0.3.1`。同 ID 的本地源码优先于发行包，单独更新 wheel 不会替换旧源码。

## 沿用 MSA 自身配置

托管配置只保留 **MSA 根目录** 一项。其他设置不再在 AUTO-MAS 重复配置，运行时由 bridge 直接读取 MSA 的 `user` 配置目录：

- `settings.json`：任务勾选与顺序（`Selected` / `TaskOrder`）、领取选项、自动战斗 `Practice`、识别节奏、自动启动、结束后关闭、快速截图、超时档位。
- `startup.json`：平台（安卓 / PC）与上次连接的安卓 ADB serial。
- `battle-plans.json`：按设备读取刷本计划 Revision、启用的计划目标与周奖励开关；bridge 通过 `acceptSavedPlan` 让 MSA 执行器按该计划自行核对进度，不再要求 AUTO-MAS 重填刷本目标。
- `gift-recipient.json` / `activity-settings.json`：赠礼收礼人与咖啡工坊预留行程。

默认账号使用 `<MSA 根目录>/user`；其他账号使用 `<MSA 根目录>/user/<账号 ID>`，需要各自先用 MSA 助手（或设置 `MSA_DATA`）准备好配置。若配置缺失、任务队列为空或安卓 serial 尚未保存，运行前会给出可读的错误提示。

## 前置条件

- MSA 必须包含 `--automas-bridge` 入口：源码需要本分支的 `msa/automas.py`；发布目录需要包含新入口的 `engine/MaaSilverPalace.Engine.exe`。
- 设置先在 MSA 助手中完成并保存（平台、任务队列、领取、战斗与刷本计划等）；确保目标模拟器已启动、ADB 可连接，PC 端保持游戏客户区 1920×1080。PC 自动启动需要 MSA 能自动找到国服启动器，或在内核环境变量中提供 `MSA_PC_LAUNCHER`；ADB 路径可用 `MSA_ADB` 覆盖。
- MSA 画面识别、输入、游戏启动、账本与脱敏日志仍由 MSA 执行；本插件只负责配置映射、启动、日志与结果回传。当前版本由 MSA 自管设备，建议不要在同一脚本上再绑定 AUTO-MAS 模拟器管理器，避免重复启停。

## 运行与状态

Worker 启动 `MaaSilverPalace.Engine.exe --automas-bridge …` 或源码环境下的 `msa --automas-bridge …`，并把逐行 JSON 事件转成账号日志。数据目录按账号隔离：`default` 使用 MSA 根目录下的 `user`，其他账号使用 `user/<账号 ID>`。取消时关闭 bridge 标准输入，由 bridge 请 MSA worker 优雅收尾；20 秒未结束才调用宿主的进程管理终止。

结果映射：`done` → 完成；`partial` / `failed` / 非正常结束 → 异常；开始前 `skip` → 跳过；手动取消由 AUTO-MAS 记为已取消。`partial` 不按完整成功计入。

## 本地开发与验证

构建 wheel：

```powershell
uv build integrations/auto_mas_adapter --wheel --out-dir dist
```

离线测试使用与目标宿主一致的 `auto_mas_core` 和 Python 3.12 运行：`integrations/auto_mas_adapter/tests/`。实机联调需在带插件中心的 AUTO-MAS 宿主中安装 wheel、启用 `msa_adapter` 并创建 `MSA` 脚本。
