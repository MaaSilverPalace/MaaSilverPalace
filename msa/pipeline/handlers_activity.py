"""MaaFramework pipeline handlers for `activity` (gift, coffee, ledger review/archive)."""

from __future__ import annotations

from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from .. import coffee, gift_profile, gifting, jobs, mission, warrant, warrant_rewards
from ..flow import ActivityLocked, Manual
from ..ledger import Ledger, exclusive, needs_review
from ..screens import ESTATE, REFILL, is_battle
from .actions import CallbackRegistry, begin_task, finish_task
from .context import PipelineSession

# A list item can run on the current game page without a Warrant scan.
_STANDALONE = {
    "gift": {"tab": "gift", "name": "赠礼", "progress": ""},
    "coffee": coffee.REPLAY,
}

_REVIEW_NODES = {
    "estate": "Activity_Review_Estate",
    "refill": "Activity_Review_Refill",
    "battle": "Activity_Review_Battle",
    "level": "Activity_Review_Level",
    "warrant": "Activity_Review_Warrant",
}

_ACTIVITY_NODES = {
    ("gift", "preview"): "Activity_Gift_Preview",
    ("gift", "execute"): "Activity_Gift_Execute",
    ("gift", "check"): "Activity_Gift_Check",
    ("coffee", "preview"): "Activity_Coffee_Preview",
    ("coffee", "execute"): "Activity_Coffee_Execute",
    ("coffee", "check"): "Activity_Coffee_Check",
}


def _serial(session: PipelineSession) -> str:
    if "serial" in session.request:
        return session.request["serial"]
    return session.runner.serial


def _require_check_row(
    book: Ledger, kind: str, task: dict[str, Any], token: str | None
) -> dict[str, Any]:
    row = book.latest(kind)
    if (
        not row
        or row["state"] not in ("pending", "verified")
        or row["task"] != task
        or (token and token != row["id"])
    ):
        raise Manual("没有需要复核的记录")
    return row


# ---------------------------------------------------------------------------
# Ledger Review & Archive (Activity_Review_Start)
# ---------------------------------------------------------------------------


def _activity_review_validate(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    session.clear_scratch("activity.")
    data = session.request
    runner = session.runner
    task = data.get("mission")
    mode = data.get("mode")

    if task == ESTATE:
        kind = "estate"
    elif task == REFILL:
        kind = "refill"
    elif task == warrant_rewards.TASK:
        kind = "level"
    elif is_battle(task):
        kind = "battle"
    elif isinstance(task, dict) and task.get("tab") == "warrant":
        kind = "warrant"
    else:
        raise ValueError("不支持的任务或操作")

    if mode not in ("check", "archive") or not runner.device.foreground():
        raise Manual("仅可在游戏前台核对这条记录")

    session.scratch["activity.review_kind"] = kind
    session.scratch["activity.mode"] = mode
    session.scratch["activity.task"] = task
    if not context.override_next(argv.node_name, [_REVIEW_NODES[kind]]):
        raise RuntimeError(f"无法路由到记录核对节点：{_REVIEW_NODES[kind]}")
    return True


def _activity_review_run(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    data = session.request
    runner = session.runner
    task = session.scratch["activity.task"]
    archive = data.get("mode") == "archive"
    kind = params["kind"]

    session.cache.invalidate()
    with exclusive(session.root):
        book = Ledger(_serial(session), runner.emit, session.root)
        row = book.latest(task["tab"])
        if (
            not row
            or not needs_review(row)
            or not row.get("id")
            or row.get("task") != task
            or (
                (archive or data.get("token") or row["state"] == "complete")
                and data.get("token") != row["id"]
            )
        ):
            raise Manual("没有需要复核的记录")
        if (archive or kind == "battle") and (
            not runner.serial or runner.serial != book.serial
        ):
            raise Manual("未匹配原设备，未更新记录")
        if archive:
            if kind == "level":
                warrant_rewards.archive(runner, book, row)
            elif kind == "battle":
                from .. import combat

                combat.archive(book, row)
            else:
                raise Manual("请先核对上次结果，未归档")
        elif kind in ("level", "warrant"):
            from .. import warrant_claim

            previous = runner.task
            try:
                runner.task = "warrant"
                if kind == "warrant":
                    warrant_claim.review(runner, book, row)
                else:
                    warrant_rewards.review(runner, book, row)
            finally:
                runner.task = previous
        elif kind == "estate":
            from ..estate import reconcile

            reconcile(runner, book, row)
        elif kind == "refill":
            from ..energy import reconcile

            reconcile(runner, book, row)
        elif kind == "battle":
            from .. import combat

            combat.review(runner, book, row, data.get("token"))
        else:
            raise ValueError("不支持的任务或操作")
    session.cache.invalidate()
    return True


# ---------------------------------------------------------------------------
# Gift / Coffee Activities (Activity_Start)
# ---------------------------------------------------------------------------


def _activity_validate(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    session.clear_scratch("activity.")
    data = session.request
    runner = session.runner
    task = data.get("mission")
    mode = data.get("mode")

    if mode == "run" and task in _STANDALONE.values():
        kind = task["tab"]
    else:
        goal = "coffee_map" if task == coffee.REPLAY else mission.resolve(task)[1]
        kind = {
            "profile_gift": "gift",
            "coffee_map": "coffee",
        }.get(goal)
    if not kind or mode not in ("run", "preview", "execute", "check"):
        raise ValueError("不支持的任务或操作")

    runner.task = "activity"
    if not runner.device.foreground():
        raise Manual("请先将游戏置于前台")

    session.scratch["activity.kind"] = kind
    session.scratch["activity.mode"] = mode
    session.scratch["activity.task"] = task
    target = "Activity_Run" if mode == "run" else _ACTIVITY_NODES[(kind, mode)]
    if not context.override_next(argv.node_name, [target]):
        raise RuntimeError(f"无法路由到活动节点：{target}")
    return True


def validate_queue_options(queue, options):
    expected = set(queue).intersection(_STANDALONE)
    if not isinstance(options, dict) or set(options) != expected:
        raise ValueError("任务设置与队列不匹配")
    for kind, values in options.items():
        if not isinstance(values, dict) or "reserve" not in values:
            raise ValueError("缺少任务预留设置")
        if kind == "gift":
            if "recipient" not in values:
                raise ValueError("缺少收礼人设置")
            gifting.config(values)
        elif kind == "coffee":
            coffee.config(values)


def _leave_activity(runner, kind):
    if kind == "coffee":
        if runner.observe().scene in ("coffee_menu", "coffee_peak"):
            coffee.exit_menu(runner)
        return
    if kind == "gift":
        runner.return_home()
        return


def _run_selection(session, kind, task, options):
    """A new input is allowed only after the previous receipt has been closed."""
    runner = session.runner
    if kind == "coffee" and session.op == "activity" and session.request.get("clearCoffee") is True:
        cleared = 0
        for stage in coffee.STAGES.values():
            if stage.id == "peak":
                continue
            runner.wait(0)
            runner.log(f"通关检查 · {stage.name}")
            try:
                _execute_once(session, kind, task, {
                    "stage": stage.id, "allowFirst": True, "claimReward": False,
                    "reserve": 0, "clearOnly": True,
                })
            except coffee.AlreadyCleared as exc:
                runner.log(str(exc))
                continue
            cleared += 1
        message = f"普通关卡已通关 · 本次完成 {cleared} 关"
        runner.log(message)
        return message

    fill = kind == "gift" and options.get("fillDaily") is True
    drain = kind == "coffee" and options.get("autoPeak") is True and session.op == "run"
    if not fill and not drain:
        return _execute_once(session, kind, task, options)

    count = spent = 0
    limit = gifting.gift_count(options) if fill else 150  # 300 行程，每份至少 2 点
    while count < limit:
        runner.wait(0)
        session.scratch.pop("activity.receipt", None)
        message = _execute_once(session, kind, task, options)
        receipt = session.scratch.pop("activity.receipt", None)
        if not receipt:
            return message
        count += receipt["before"].get("cost", 1) if fill else 1
        after = receipt["after"]
        runner.log(message)
        if fill:
            person = receipt["before"]["person"]
            message = f"{person} · 已送 {count} 件，今日全账号还可送 {after['today']} 件，角色还可收 {after['limit']} 件"
            limit = min(limit, count + after["today"], count + after["limit"])
            if receipt["before"]["have"] - 1 <= options.get("reserve", 0) and options.get("reserve", 0):
                return message + " · 已达礼物预留"
            options = {**options, "recipient": person}
        else:
            if not receipt.get("rewardClaimed") or after["rewardCost"] < 2:
                raise Manual("上一局未核实扣减，未开始下一局")
            spent += after["rewardCost"]
            message = f"峰值营业 {count} 局 · 古董币 +{spent * 1000:,} · 消耗 {spent} 行程，剩余 {after['have']}"
            if after["have"] - options.get("reserve", 0) < 2:
                return message
    return message


def _queue_activity(session, _context, _argv, params):
    kind = params["kind"]
    begin_task(session, kind)
    runner = session.runner
    if not runner.device.foreground():
        raise Manual("请先将游戏置于前台")
    session.cache.invalidate()
    if session.current_index > 1:
        runner.return_home()
        session.cache.invalidate()
    runner.task = "activity"
    status = "done"
    try:
        message = _run_selection(session, kind, _STANDALONE[kind], session.request["activities"][kind])
    except ActivityLocked as exc:
        status, message = "failed", str(exc)
        runner.emit("notice", message=message)
    except Manual as exc:
        from .context import is_stopped

        runner.task = kind
        if (is_stopped(exc) or runner.claim_started
                or session.current_index + 1 >= len(session.queue)):
            session.scratch[f"{kind}.handoff_failed"] = True
            raise
        if not runner._daily_handoff():
            session.scratch[f"{kind}.handoff_failed"] = True
            raise
        runner.log(f"{_STANDALONE[kind]['name']} · {exc}，已安全返回，继续下一项")
        session.in_warrant = False
        session.cache.invalidate()
        finish_task(session, kind, "failed", str(exc))
        return True
    if session.scratch.pop("activity.skipped", False) or session.scratch.pop("coffee.skipped", False):
        status = "skip"
    if session.current_index + 1 < len(session.queue):
        _leave_activity(runner, kind)
        session.cache.invalidate()
    runner.task = kind
    finish_task(session, kind, status, message)
    return True


def _activity_run(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    kind = session.scratch["activity.kind"]
    task = session.scratch["activity.task"]
    options = session.request.get("activityOptions", {})
    if not isinstance(options, dict) or "token" in session.request:
        raise ValueError("任务参数无效")
    if task == _STANDALONE[kind]:
        {"gift": gifting.config, "coffee": coffee.config}[kind](options)
        runner = session.runner
        runner.task = "enter"
        try:
            runner.enter(kind)
        finally:
            runner.task = "activity"
            session.cache.invalidate()
    _run_selection(session, kind, task, options)
    return True


def _execute_once(session, kind, task, options):
    runner = session.runner
    if not runner.serial or runner.serial != _serial(session):
        raise Manual("设备已变化，已停止")
    if kind == "gift":
        gifting.config(options)
    elif kind == "coffee":
        coffee.config(options)

    execute = {"gift": gifting.run, "coffee": coffee.run}[kind]
    session.cache.invalidate()
    with exclusive(session.root):
        book = Ledger(runner.serial, runner.emit, session.root)
        book.end_interrupted({kind})
        try:
            if kind != "gift" and task != _STANDALONE[kind] and runner.observe().scene in {"home", *warrant.PAGES}:
                mission.locate(runner, task)
                runner.task = "activity"
            execute(runner, book, task, "run", options, None)
            row = book.latest(kind)
            if not row or row["task"] != task or row["state"] != "verified":
                raise Manual("未识别到操作结果，已停止")
            session.scratch["activity.receipt"] = book.save(row, "complete", row["message"])
            return row["message"]
        except (gifting.NoGiftsLeft, gift_profile.NoCompanion) as exc:
            session.scratch["activity.skipped"] = str(exc)
            runner.log(str(exc))
            return str(exc)
        except coffee.ScheduleTooLow as exc:
            session.scratch["coffee.skipped"] = str(exc)
            runner.log(str(exc))
            return str(exc)
        finally:
            book.end_interrupted({kind})
            session.cache.invalidate()


def _activity_gift_preview(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    data = session.request
    task = session.scratch["activity.task"]
    options = data.get("activityOptions", {})
    session.cache.invalidate()
    with exclusive(session.root):
        book = Ledger(_serial(session), runner.emit, session.root)
        previous = book.latest("gift")
        if previous and previous["state"] in ("pending", "verified"):
            raise Manual("上次操作须先核对，不会重复执行")
        gifting.config(options)
        gifting.run(runner, book, task, "preview", options, None)
    session.cache.invalidate()
    return True


def _activity_gift_execute(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    data = session.request
    task = session.scratch["activity.task"]
    session.cache.invalidate()
    with exclusive(session.root):
        book = Ledger(_serial(session), runner.emit, session.root)
        row = book.authorize("gift", task, data.get("token"))
        options = row["options"]
        if data.get("activityOptions", options) != options:
            raise Manual("收礼人或预留数量已变更，请重新预览")
        gifting.run(runner, book, task, "execute", options, row)
        jobs.review(runner, book, "gift", task)
    session.cache.invalidate()
    return True


def _activity_gift_check(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    data = session.request
    task = session.scratch["activity.task"]
    session.cache.invalidate()
    with exclusive(session.root):
        book = Ledger(_serial(session), runner.emit, session.root)
        row = _require_check_row(book, "gift", task, data.get("token"))
        now = runner.observe()
        if now.scene in {"home", *warrant.PAGES}:
            jobs.review(runner, book, "gift", task)
        else:
            if row["state"] == "pending":
                gifting.verify(runner, book, row)
            jobs.review(runner, book, "gift", task)
    session.cache.invalidate()
    return True


def _activity_coffee_preview(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    data = session.request
    task = session.scratch["activity.task"]
    options = data.get("activityOptions", {})
    session.cache.invalidate()
    with exclusive(session.root):
        book = Ledger(_serial(session), runner.emit, session.root)
        previous = book.latest("coffee")
        if previous and previous["state"] in ("pending", "verified"):
            raise Manual("上次操作须先核对，不会重复执行")
        coffee.config(options)
        if task != coffee.REPLAY and runner.observe().scene in {"home", *warrant.PAGES}:
            mission.locate(runner, task)
            runner.task = "activity"
        coffee.run(runner, book, task, "preview", options, None)
    session.cache.invalidate()
    return True


def _activity_coffee_execute(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    data = session.request
    task = session.scratch["activity.task"]
    session.cache.invalidate()
    with exclusive(session.root):
        book = Ledger(_serial(session), runner.emit, session.root)
        row = book.authorize("coffee", task, data.get("token"))
        options = row["options"]
        coffee.run(runner, book, task, "execute", options, row)
        jobs.review(runner, book, "coffee", task)
    session.cache.invalidate()
    return True


def _activity_coffee_check(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    data = session.request
    task = session.scratch["activity.task"]
    session.cache.invalidate()
    with exclusive(session.root):
        book = Ledger(_serial(session), runner.emit, session.root)
        row = _require_check_row(book, "coffee", task, data.get("token"))
        now = runner.observe()
        if (
            task == coffee.REPLAY
            and row["state"] == "pending"
            and now.scene
            in {"home", *warrant.PAGES, "city_events", "city_tasks", "coffee_map"}
        ):
            stage, _ = coffee.config(row["options"])
            if (
                row["before"]["item"] != stage.name
                or row["before"]["cost"] != stage.reward
            ):
                raise Manual("记录中的工坊关卡或标价不一致")
            runner.log("仅前往日常营业核对历史和行程，不会开局")
            coffee.prepare(runner, stage)
            coffee.reconcile_menu(runner, book, row)
        elif now.scene in {"home", *warrant.PAGES}:
            jobs.review(runner, book, "coffee", task)
        elif now.scene == "coffee_result":
            coffee.leave(runner, book, row)
            jobs.review(runner, book, "coffee", task)
        elif now.scene in {"coffee_clear", "coffee_item"}:
            coffee.inspect_clear(runner, book, row)
            jobs.review(runner, book, "coffee", task)
        elif (
            now.scene == "coffee_menu"
            and row.get("replay")
            and row["state"] == "pending"
        ):
            coffee.reconcile_menu(runner, book, row)
        else:
            jobs.review(runner, book, "coffee", task)
    session.cache.invalidate()
    return True


def _activity_done(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    scope = params.get("scope", "activity")
    mode = session.scratch.get("activity.mode") or session.request.get("mode")
    if skipped := session.scratch.pop("coffee.skipped", None) or session.scratch.pop("activity.skipped", None):
        session.record_task("activity", "skip", skipped)
        return True
    if mode == "run":
        message = "任务完成"
    elif scope == "review":
        message = "已归档未核实记录" if mode == "archive" else "资源记录已核对"
    elif mode == "preview":
        message = "资源预览已生成"
    elif session.scratch.get("activity.kind") == "coffee":
        message = "咖啡工坊单局记录已更新"
    else:
        message = "操作结束，进度以纪事为准"
    session.record_task("activity", "done", message)
    return True


def register(registry: CallbackRegistry) -> None:
    # Review & archive
    registry.register_action("MSA_ActivityReviewValidate", _activity_review_validate)
    registry.register_action("MSA_ActivityReviewRun", _activity_review_run)

    # Gift / Coffee
    registry.register_action("MSA_ActivityValidate", _activity_validate)
    registry.register_action("MSA_ActivityRun", _activity_run)
    registry.register_action("MSA_QueueActivity", _queue_activity)
    registry.register_action("MSA_ActivityGiftPreview", _activity_gift_preview)
    registry.register_action("MSA_ActivityGiftExecute", _activity_gift_execute)
    registry.register_action("MSA_ActivityGiftCheck", _activity_gift_check)
    registry.register_action("MSA_ActivityCoffeePreview", _activity_coffee_preview)
    registry.register_action("MSA_ActivityCoffeeExecute", _activity_coffee_execute)
    registry.register_action("MSA_ActivityCoffeeCheck", _activity_coffee_check)
    registry.register_action("MSA_ActivityDone", _activity_done)
