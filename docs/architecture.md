# MaaSilverPalace 项目地图

[返回首页](../README.md) · [构建与测试](reference.md#从源码构建) · [AUTO-MAS 适配说明](auto-mas.md)

桌面端负责选择任务、保存设置和展示结果；Python 执行器负责识别画面、操作游戏和记录执行结果。两者通过标准输入输出传递 JSON，不需要在 WPF 中调用 Python 模块。下文的源码路径均相对于仓库根目录，便携包不含源码。

## 跟踪一条邮件任务

1. **选择任务。** [desktop/TaskQueue.cs](../desktop/TaskQueue.cs) 按界面顺序整理队列，[desktop/TaskOptions.cs](../desktop/TaskOptions.cs) 将「领取邮件」开关映射为 `claim_mail`。选中任务 `mail` 和允许实际领取是两个不同的决定。
2. **启动执行器。** [desktop/Worker.cs](../desktop/Worker.cs) 启动发布包内的 `engine/MaaSilverPalace.Engine.exe` 或源码环境中的 `python -m msa`。普通任务由 [msa/__main__.py](../msa/__main__.py) 读取一行请求，解析参数，逐行返回任务状态和结束事件。
3. **连接流程节点。** [msa/pipeline/runtime.py](../msa/pipeline/runtime.py) 加载流程并注册回调。[msa/pipeline/routes.py](../msa/pipeline/routes.py) 的 `compile_request` 将队列中各任务的入口与结束节点串起来。邮件从 `Mail_Start` 开始，到 `Mail_Done` 后转到下一项或 `Run_End`。
4. **识别和操作。** [assets/pipeline/mail.json](../assets/pipeline/mail.json) 分别走 `PC_Mail_Open` 和 `Android_Mail_Open`，再汇入 `Mail_Read`。对应的识别与操作回调在 [msa/pipeline/handlers_daily.py](../msa/pipeline/handlers_daily.py)。关闭领取时，路由只检查附件，不应点击领取。
5. **检查回归。** [tests/test_pipeline_daily.py](../tests/test_pipeline_daily.py) 中的 `test_mail_available_check_only_never_clicks` 验证「有附件但只检查」的行为。修改任务时也要覆盖空结果、识别不确定和两端差异。

## 按问题找代码

| 要改什么 | 从哪里开始 |
| --- | --- |
| 主窗口、日常队列与定时策略 | [desktop/MainWindow.xaml](../desktop/MainWindow.xaml)、[desktop/Daily.cs](../desktop/Daily.cs)、[desktop/TimerPlan.cs](../desktop/TimerPlan.cs)。日常清体力与手动队列的选项并不完全相同。 |
| 任务参数、页面等待与异常恢复 | [msa/flow.py](../msa/flow.py) 中的 `TaskOptions`、`Runner`，以及 [msa/recovery.py](../msa/recovery.py)。 |
| 设备连接、截图与输入 | 安卓从 [msa/adb.py](../msa/adb.py) 看起，PC 从 [msa/pc.py](../msa/pc.py) 和 [msa/pc_window.py](../msa/pc_window.py) 看起。先检查取图和坐标，再调整识别规则。 |
| 图标、文字和页面判断 | [msa/vision.py](../msa/vision.py)、[msa/states.py](../msa/states.py) 与 `assets/` 下的 `rules.json`、`states.json`。安卓模板在 `templates/`，PC 模板在 `templates-pc/`；每份模板包含同名 PNG 和 JSON。 |
| 战斗、刷本和精力 | [msa/pipeline/handlers_battle.py](../msa/pipeline/handlers_battle.py)、[msa/farming.py](../msa/farming.py)、[msa/energy.py](../msa/energy.py)。副本数据见 [assets/dungeons.json](../assets/dungeons.json)，操作记录见 [msa/ledger.py](../msa/ledger.py)。 |
| AUTO-MAS 集成 | [插件说明](../integrations/auto_mas_adapter/README.md) 对应 `integrations/auto_mas_adapter/`，宿主通过 `--automas-bridge` 调用 [msa/automas.py](../msa/automas.py)，不启动 WPF。请求和事件格式见 [适配说明](auto-mas.md)。 |

新增队列任务时，先确定任务 ID 和可用平台，再核对桌面选项、执行器参数、`TASK_ENTRY_NODES` / `TASK_DONE_NODES`、流程 JSON 和回调注册。若只改某个平台的开页方式，优先修改该平台分支，保留后面的共享判断。

## 开发文件与发布边界

- **运行资源**：`assets/` 下的流程、模型、模板和数据由 `build.ps1` 打进执行器。修改后需要重新构建执行器；只发布桌面端不会更新它们。
- **本机数据**：`user/` 或 `MSA_DATA` 指定的目录存放设置、历史和自定义模板，不属于内置资源。参考[本机数据目录](reference.md#本机数据目录)。分发时不要启用 `-IncludeLocalData`。
- **测试**：`tests/test_*.py` 覆盖执行器，`tests/DesktopLayout/` 检查桌面端，插件测试在 `integrations/auto_mas_adapter/tests/` 单独运行。命令见[构建与测试](reference.md#从源码构建)。实机验收另见[日常清单](dev/capability-audit.md)和 [PC 记录](dev/pc-adaptation-audit.md)。
- **文档预览**：布局检查生成的截图留在 `.local/layout/`。只把文档实际引用的成品放进 `docs/preview/`。新增随包文档时，更新 [tools/publish_docs.ps1](../tools/publish_docs.ps1) 的 `$guides` 清单；脚本按这些文档的相对链接复制 PNG 和 MP4，清理 `out/MaaSilverPalace/docs/preview/` 中过期的预览媒体。
