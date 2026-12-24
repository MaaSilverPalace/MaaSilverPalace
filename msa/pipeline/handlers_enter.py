"""MaaFramework 6.0.0 Pipeline handlers for `enter` and dual-platform navigation."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from .. import pc_hud, pc_ui, screens, warrant
from ..adb import FocusLost
from ..entry import RETURN_PAGES, entrances, unwind
from ..flow import GUIDE_PAGES, TASK_PAGES, Manual, stable
from ..probes import home_visible, menu_visible, wait_for_arrival
from ..states import State, identify, inactive
from ..vision import USER, View
from .actions import CallbackRegistry, begin_task, finish_task, run_subgraph, set_next
from .context import PipelineSession

RETURN_SCENES = RETURN_PAGES


# ---------------------------------------------------------------------------
# Public reusable navigation helpers (invoking platform-isolated sub-graphs)
# ---------------------------------------------------------------------------


def open_page(
    session: PipelineSession,
    context: Context,
    key: str,
    label: str,
    scenes: set[str] | list[str] | tuple[str, ...],
    *,
    ready: Callable[[View], Any] | None = None,
) -> View:
    """Open a game page through the platform-isolated PC or Android nav sub-graph."""
    prefix = "pc_nav." if session.is_pc else "android_nav."
    entry = "PC_OpenPage" if session.is_pc else "Android_OpenPage"
    saved_open = session.scratch.get("nav.open")
    saved_prefix = {k: v for k, v in session.scratch.items() if k.startswith(prefix)}
    session.scratch["nav.open"] = {
        "key": key,
        "label": label,
        "scenes": set(scenes),
        "ready": ready,
    }
    try:
        _detail, result = run_subgraph(session, context, entry)
        if result.get("status") != "done" or "view" not in result:
            raise Manual(label + "页面未打开")
        return result["view"]
    finally:
        if saved_open is None:
            session.scratch.pop("nav.open", None)
        else:
            session.scratch["nav.open"] = saved_open
        session.clear_scratch(prefix)
        session.scratch.update(saved_prefix)


def return_home(
    session: PipelineSession,
    context: Context,
    screen: View | None = None,
) -> None:
    """Return to home/menu through the platform-isolated PC or Android nav sub-graph."""
    prefix = "pc_nav." if session.is_pc else "android_nav."
    entry = "PC_ReturnHome" if session.is_pc else "Android_ReturnHome"
    saved_return = session.scratch.get("nav.return")
    saved_prefix = {k: v for k, v in session.scratch.items() if k.startswith(prefix)}
    session.scratch["nav.return"] = {"screen": screen}
    try:
        _detail, result = run_subgraph(session, context, entry)
        if result.get("status") != "done":
            raise Manual("未确认已返回主界面")
    finally:
        if saved_return is None:
            session.scratch.pop("nav.return", None)
        else:
            session.scratch["nav.return"] = saved_return
        session.clear_scratch(prefix)
        session.scratch.update(saved_prefix)


# ---------------------------------------------------------------------------
# `enter` task handlers
# ---------------------------------------------------------------------------


def _enter_valid_scenes(
    session: PipelineSession, next_task: str | None, before_warrant: bool
) -> set[str]:
    return entrances(next_task, session.runner.options.claim_levels, before_warrant, pc=session.is_pc)


def _enter_observe(session: PipelineSession) -> tuple[View, State, set[str], set[str]]:
    valid: set[str] = session.scratch["enter.valid"]
    accept_title = bool(session.scratch.get("enter.accept_title", True))
    scenes = valid | {"title"} if accept_title else set(valid)
    accept_update = bool(session.runner.restart_after_update)
    view, state = session.cache.observe(
        session.runner,
        accepted_entrances=tuple(sorted(scenes)),
        accept_update=accept_update,
        raise_manual=False,
    )
    return view, state, valid, scenes


def _enter_start(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    begin_task(session, "enter")
    runner = session.runner
    recovering = bool(session.scratch.get("enter.recovering", False))
    override_next = session.scratch.get("enter.override_next_task")
    if override_next is not None:
        next_task = override_next
    else:
        next_task = session.queue[1] if len(session.queue) > 1 else None
        if runner.daily_stage and next_task == "battle":
            next_task = "warrant"
    before_warrant = (not recovering) and ("warrant" in session.queue[2:])
    valid = _enter_valid_scenes(session, next_task, before_warrant)

    session.scratch["enter.next_task"] = next_task
    session.scratch["enter.before_warrant"] = before_warrant
    session.scratch["enter.valid"] = valid
    session.scratch["enter.attempt"] = 0
    session.scratch["enter.accept_title"] = True
    session.scratch["enter.logo_opened"] = False
    session.scratch["enter.wait_hint"] = "等待进入游戏超时"
    session.scratch["enter.wait_transition"] = ""
    session.scratch["enter.deadline"] = None
    session.scratch["enter.progress"] = None
    session.scratch["enter.login_since"] = None
    session.scratch["enter.landed_view"] = None
    session.scratch["enter.monthly_card_taps"] = 0
    session.scratch["enter.monthly_card_claimed"] = False
    return True


def _enter_prepare(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    recovering = bool(session.scratch.get("enter.recovering", False))
    if not runner.device.foreground():
        if session.is_pc:
            raise FocusLost("PC 游戏不在前台，请切回游戏后再运行")
        if not recovering:
            runner.report(inactive(runner.device))
        if not runner.auto_launch:
            raise Manual("未开启自动启动，请手动进入游戏")
        if recovering and not runner.device.at_launcher():
            raise Manual("已离开安卓桌面，取消自动恢复")
        runner.report(State("launch", "启动安卓国服", "wait"))
        runner.log("正在启动安卓国服")
        runner.device.launch()
        for _ in range(25):
            if runner.device.foreground():
                break
            runner.wait(0.6)
        else:
            raise Manual("游戏未切换到前台，请检查启动状态")

    session.scratch["enter.deadline"] = runner.clock() + runner.timeout
    session.scratch["enter.progress"] = None
    session.scratch["enter.login_since"] = None
    session.scratch["enter.accept_title"] = True
    session.scratch["enter.wait_hint"] = "等待进入游戏超时"
    session.scratch["enter.wait_transition"] = ""
    session.scratch["enter.monthly_card_taps"] = 0
    session.scratch["enter.monthly_card_claimed"] = False
    session.cache.invalidate()
    return True


def _enter_state(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    """Read-only recognizer for Enter_Wait branches."""
    branch = params.get("branch", "")
    runner = session.runner
    view, state, valid, _scenes = _enter_observe(session)

    if branch == "blocked":
        if state.mode == "manual":
            return {"detail": {"reason": "manual", "key": state.key}}
        if view.scene == "reward":
            from ..warrant_rewards import receipt_button

            if receipt_button(view) and "reward" not in valid:
                return {"detail": {"reason": "reward_receipt"}}
        return None

    if branch == "confirm_download":
        return True if state.key == "confirm_download" else None

    if branch == "restart":
        return True if state.key == "restart" else None

    if branch == "title":
        accept_title = bool(session.scratch.get("enter.accept_title", True))
        if accept_title and state.mode == "ready" and view.scene == "title":
            if session.scratch.get("enter.logo_opened") and pc_ui.is_title_logo(view):
                return None
            return True
        return None

    if branch == "monthly_card":
        if state.mode == "ready" and view.scene in (
            "monthly_card",
            "monthly_card_reward",
        ):
            return True
        return None

    if branch == "landed":
        if view.scene == "reward":
            from ..warrant_rewards import receipt_button

            if receipt_button(view) and "reward" in valid:
                return True
        if state.mode == "ready" and view.scene in valid:
            return True
        return None

    if branch == "timeout":
        login_since = session.scratch.get("enter.login_since")
        if (
            state.key == "login_pending"
            and login_since is not None
            and runner.clock() - login_since >= 12
        ):
            return {"detail": {"reason": "login"}}
        if runner.task == "enter" and state.mode == "wait" and state.progress:
            value = (state.key, float(state.progress.rstrip("%")))
            prev = session.scratch.get("enter.progress")
            if not prev or value[0] != prev[0] or value[1] > prev[1]:
                # Progressing download/shader build extends deadline in Enter_WaitStep.
                return None
        deadline = session.scratch.get("enter.deadline")
        transition = session.scratch.get("enter.wait_transition", "")
        if deadline is not None and runner.clock() > deadline and not transition:
            return {"detail": {"reason": "deadline"}}
        return None

    return None


def _enter_blocked(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    view, state, valid, _scenes = _enter_observe(session)
    if state.mode == "manual":
        raise Manual(state.label + "，请在游戏中手动处理")
    if view.scene == "reward":
        from ..warrant_rewards import receipt_button

        if receipt_button(view) and "reward" not in valid:
            raise Manual(
                "检测到行录奖励弹窗，已停止"
            )
    raise Manual(state.label + "，请在游戏中手动处理")


def _enter_download_confirm(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    view, _state, _valid, _scenes = _enter_observe(session)
    button = screens.update_download(view)
    if not button:
        raise Manual("无法核实游戏资源下载提示")
    runner.wait(0.35)
    session.cache.invalidate()
    fresh = runner.observe(accept_update=True)
    if not stable(view, button, fresh, screens.update_download(fresh)):
        raise Manual("更新提示已变化，未提交")
    if not runner.sent["download"]:
        runner.device.tap(*button.point)
        runner.sent["download"] += 1
        runner.log("已确认下载游戏资源")
    deadline = session.scratch.get("enter.deadline")
    if deadline is not None and runner.clock() > deadline:
        raise Manual("游戏资源下载未开始，不重复提交")
    session.cache.invalidate()
    runner.wait(1)
    return True


def _enter_restart_confirm(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    if session.scratch.get("enter.attempt", 0) > 0:
        raise Manual("更新后再次出现重启提示，已停止以避免循环")
    view, _state, _valid, _scenes = _enter_observe(session)
    button = screens.update_restart(view)
    if not button:
        raise Manual("重启提示与已知的更新完成页面不符，未点击确认")
    runner.wait(0.35)
    session.cache.invalidate()
    fresh = runner.observe(accept_update=True)
    confirm = screens.update_restart(fresh)
    if runner.last_state.key != "restart" or not stable(view, button, fresh, confirm):
        raise Manual("重启提示已变化，未点击确认")
    runner.device.tap(*confirm.point)
    runner.log("已确认游戏更新完成，等待客户端重启")
    runner.report(State("restarting", "更新完成 · 等待游戏重启", "wait"))
    session.scratch["enter.restart_deadline"] = runner.clock() + runner.timeout
    session.cache.invalidate()
    return True


def _enter_restart_wait(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    """Wait for the client to exit and restart without tripping CaptureController FocusLost."""
    runner = session.runner
    deadline = session.scratch.get("enter.restart_deadline")
    if deadline is None:
        deadline = runner.clock() + runner.timeout
    away = None
    launched = False
    while runner.clock() < deadline:
        runner.wait(0.6)
        try:
            image = runner.device.screenshot()
        except FocusLost:
            if away is None:
                away = runner.clock()
                runner.report(
                    State("update_exit", "游戏已退出 · 等待自动重启", "wait")
                )
            elif (
                not launched
                and runner.clock() - away >= 3
                and runner.device.at_launcher()
            ):
                runner.report(State("launch", "更新后重新启动安卓国服", "wait"))
                runner.log("已返回模拟器桌面，正在重新打开游戏")
                runner.device.launch()
                launched = True
            continue
        away = None
        state = identify(runner.vision.read(image))
        if state.key == "restart":
            continue
        runner.report(state)
        if state.mode == "manual":
            raise Manual(state.label + "，请在模拟器中手动处理")
        if state.key not in {"black", "portrait", "unknown"}:
            session.scratch["enter.attempt"] = (
                session.scratch.get("enter.attempt", 0) + 1
            )
            session.scratch["enter.accept_title"] = True
            session.scratch["enter.wait_hint"] = "等待进入游戏超时"
            session.scratch["enter.wait_transition"] = ""
            session.scratch["enter.deadline"] = runner.clock() + runner.timeout
            session.scratch["enter.progress"] = None
            session.scratch["enter.login_since"] = None
            session.cache.invalidate()
            return True
    raise Manual("更新后未确认游戏重新启动，不重复点击或拉起游戏")


def _enter_tap_title(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    view, _state, _valid, _scenes = _enter_observe(session)
    attempt = session.scratch.get("enter.attempt", 0)
    if pc_ui.is_title_logo(view):
        runner.press(view, "start", "显示 PC 开始提示", scope="PC 标题标志")
        session.scratch["enter.logo_opened"] = True
    else:
        runner.press(view, "start", "进入游戏", scope="更新后标题" if attempt else "")
        session.scratch["enter.accept_title"] = False
    session.scratch["enter.wait_hint"] = "进入游戏后未确认主界面"
    session.scratch["enter.wait_transition"] = ""
    session.scratch["enter.deadline"] = runner.clock() + runner.timeout
    session.scratch["enter.progress"] = None
    session.scratch["enter.login_since"] = None
    session.cache.invalidate()
    return True


def _enter_monthly_card(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    taps = int(session.scratch.get("enter.monthly_card_taps", 0))
    if taps >= 4:
        raise Manual("月卡奖励界面未能关闭，请在游戏中手动处理")
    view, _state, _valid, _scenes = _enter_observe(session)
    if view.scene == "monthly_card":
        if view.pc and runner.sent.get("monthly_card_claim"):
            raise Manual("月卡领取已提交，未重复点击，请核对奖励画面")
        button = screens.monthly_card_claim(view)
        if not button:
            raise Manual("无法核实月卡领取按钮")
        runner.wait(0.35)
        session.cache.invalidate()
        fresh = runner.observe()
        if fresh.scene != "monthly_card":
            session.cache.invalidate()
            return True
        confirm = screens.monthly_card_claim(fresh)
        if not stable(view, button, fresh, confirm) or (
            view.pc and screens.monthly_card_days(view) != screens.monthly_card_days(fresh)
        ):
            raise Manual("月卡画面已变化，未点击领取")
        days = screens.monthly_card_days(fresh)
        runner.device.tap(*confirm.point)
        runner.sent["monthly_card_claim"] += 1
        session.scratch["enter.monthly_card_taps"] = taps + 1
        session.scratch["enter.monthly_card_claimed"] = True
        runner.log(f"检测到月卡每日奖励（剩余 {days} 天），已点击领取")
        if view.pc:
            runner.wait(1.3)
    elif view.scene == "monthly_card_reward":
        button = screens.monthly_card_close(view)
        if not button:
            raise Manual("无法核实月卡关闭区域")
        runner.wait(0.35)
        session.cache.invalidate()
        fresh = runner.observe()
        if fresh.scene != "monthly_card_reward":
            session.cache.invalidate()
            return True
        confirm = screens.monthly_card_close(fresh)
        if not stable(view, button, fresh, confirm):
            raise Manual("月卡奖励画面已变化，未点击关闭")
        days = screens.monthly_card_days(fresh)
        qty = screens.monthly_card_amount(fresh)
        runner.device.tap(*confirm.point)
        runner.sent["monthly_card_close"] += 1
        session.scratch["enter.monthly_card_taps"] = taps + 1
        session.scratch["enter.monthly_card_claimed"] = True
        extra = f" · 数量 {qty}" if qty else ""
        runner.log(f"已关闭月卡奖励弹窗（剩余 {days} 天{extra}）")
    else:
        session.cache.invalidate()
        return True

    session.scratch["enter.accept_title"] = False
    session.scratch["enter.wait_hint"] = "领取月卡后未确认主界面"
    session.scratch["enter.wait_transition"] = ""
    session.scratch["enter.deadline"] = runner.clock() + runner.timeout
    session.scratch["enter.progress"] = None
    session.scratch["enter.login_since"] = None
    session.cache.invalidate()
    runner.wait(runner.timing.post_tap_ms / 1000)
    return True


def _enter_landed(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    view, _state, _valid, _scenes = _enter_observe(session)
    session.scratch["enter.landed_view"] = view
    return True


def _enter_timeout(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    login_since = session.scratch.get("enter.login_since")
    if (
        runner.last_state
        and runner.last_state.key == "login_pending"
        and login_since is not None
        and runner.clock() - login_since >= 12
    ):
        raise Manual("等待登录，请在模拟器内完成登录")
    hint = session.scratch.get("enter.wait_hint", "等待进入游戏超时")
    summary = runner.last_state.summary if runner.last_state else "未知画面"
    raise Manual(hint + "。当前状态 · " + summary)


def _enter_wait_step(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    _view, state, _valid, _scenes = _enter_observe(session)
    if state.key == "login_pending":
        if session.scratch.get("enter.login_since") is None:
            session.scratch["enter.login_since"] = runner.clock()
    else:
        session.scratch["enter.login_since"] = None

    if runner.task == "enter" and state.mode == "wait" and state.progress:
        value = (state.key, float(state.progress.rstrip("%")))
        prev = session.scratch.get("enter.progress")
        if not prev or value[0] != prev[0] or value[1] > prev[1]:
            # As long as the client is progressing, do not time out a multi-GB update.
            session.scratch["enter.deadline"] = runner.clock() + runner.timeout
            session.scratch["enter.progress"] = value

    deadline = session.scratch.get("enter.deadline")
    transition = session.scratch.get("enter.wait_transition", "")
    if deadline is not None and runner.clock() > deadline and transition:
        runner.log(f"{transition}切换较慢，继续等待 20 秒，不重复点击")
        session.scratch["enter.wait_transition"] = ""
        session.scratch["enter.deadline"] = runner.clock() + 20

    session.cache.invalidate()
    runner.wait(runner.timing.poll_ms / 1000)
    return True


def _enter_cleanup(
    session: PipelineSession,
    context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    screen: View = session.scratch["enter.landed_view"]
    valid: set[str] = session.scratch["enter.valid"]
    next_task: str | None = session.scratch.get("enter.next_task")
    before_warrant: bool = bool(session.scratch.get("enter.before_warrant", False))
    attempt: int = int(session.scratch.get("enter.attempt", 0))
    ledger_root = None if session.root == USER else session.root

    if (
        screen.scene == "item_received"
        and runner.options.claim_levels
        and (next_task == "warrant" or before_warrant)
    ):
        from .. import warrant_rewards

        previous = runner.task
        try:
            runner.task = "warrant"
            if warrant_rewards.resume(runner, root=ledger_root):
                runner.level_reviewed = True
                session.cache.invalidate()
                screen = runner.until(
                    {"warrant_book"}, runner.timing.page_seconds, "未确认返回行录"
                )
        finally:
            runner.task = previous
            session.cache.invalidate()

    if screen.scene == "item_received":
        runner.dismiss_award(screen, "已有物品结果", "previous")
        session.cache.invalidate()
        screen = runner.until(
            valid - {"item_received"},
            runner.timing.page_seconds,
            "关闭物品结果后未确认页面",
        )
        session.cache.invalidate()

    if screen.scene in ("reward", "item_detail"):
        from .. import warrant_rewards

        if screen.scene == "reward" and not warrant_rewards.receipt_button(screen):
            raise Manual("当前弹窗不是可核对的行录回执，未点击")
        if not before_warrant:
            session.scratch["enter.result"] = (
                "done",
                "已确认物品画面，准备核对上次行录记录",
            )
            return True
        previous = runner.task
        try:
            runner.task = "warrant"
            if not warrant_rewards.resume(runner, root=ledger_root):
                raise Manual("当前物品画面没有对应的行录提交记录，未操作")
            runner.level_reviewed = True
        finally:
            runner.task = previous
            session.cache.invalidate()
        runner.log("已核对上次行录奖励，继续本次队列")
        screen = runner.until(
            {"warrant_book"}, runner.timing.page_seconds, "核对后未确认行录"
        )
        session.cache.invalidate()

    if next_task:
        screen = unwind(runner, screen, TASK_PAGES[next_task])
        session.cache.invalidate()
    if screen.scene == "battle_stage" and next_task != "battle":
        from ..combat_nav import close_difficulty

        stage, tier = screens.stage_name(screen), screens.tier(screen)
        if not stage or not tier or not screens.entrance(screen, tier, stage):
            raise Manual("未核实当前副本难度页，请手动返回主界面")
        runner.log(f"日常任务从「{stage}·{tier}」开始，核对后关闭难度页")
        screen = close_difficulty(runner, stage, tier)
        session.cache.invalidate()

    if (
        next_task
        and screen.scene != "home"
        and screen.scene not in TASK_PAGES[next_task]
    ):
        return_home(session, context, screen)

    message = "已完成更新重启并确认游戏画面" if attempt else "已确认游戏画面"
    if session.scratch.get("enter.monthly_card_claimed"):
        message += "（已领取月卡奖励）"
    session.scratch["enter.result"] = ("done", message)
    return True


def _enter_done(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    finish_task(session, "enter")
    return True


# ---------------------------------------------------------------------------
# Shared navigation mechanics (invoked by platform-strict PC / Android callbacks)
# ---------------------------------------------------------------------------


def _init_nav_wait(
    session: PipelineSession,
    prefix: str,
    *,
    scenes: set[str],
    hint: str,
    transition: str = "",
    check: Callable[[View], Any] | None = None,
    leaving_menu: bool = False,
    arrival: str = "",
    seconds: int | None = None,
) -> None:
    runner = session.runner
    limit = runner.timing.page_seconds if seconds is None else seconds
    session.scratch[f"{prefix}wait_scenes"] = set(scenes)
    session.scratch[f"{prefix}hint"] = hint
    session.scratch[f"{prefix}transition"] = transition
    session.scratch[f"{prefix}check"] = check
    session.scratch[f"{prefix}leaving_menu"] = leaving_menu
    session.scratch[f"{prefix}arrival"] = arrival
    session.scratch[f"{prefix}deadline"] = runner.clock() + limit
    session.scratch[f"{prefix}login_since"] = None
    session.scratch[f"{prefix}settling"] = 0
    session.scratch[f"{prefix}saw_loading"] = False


def _nav_state_eval(
    session: PipelineSession,
    prefix: str,
    params: dict[str, Any],
    *,
    allow_pc_shortcut: bool,
) -> Any:
    runner = session.runner
    branch = params.get("branch", "")
    phase = params.get("phase", "")
    view, state = session.cache.observe(runner, raise_manual=False)

    if branch == "blocked":
        if state.mode == "manual":
            return {"detail": {"key": state.key}}
        return None

    if branch == "timeout":
        login_since = session.scratch.get(f"{prefix}login_since")
        if (
            state.key == "login_pending"
            and login_since is not None
            and runner.clock() - login_since >= 12
        ):
            return {"detail": {"reason": "login"}}
        deadline = session.scratch.get(f"{prefix}deadline")
        transition = session.scratch.get(f"{prefix}transition", "")
        if deadline is not None and runner.clock() > deadline and not transition:
            return {"detail": {"reason": "deadline"}}
        return None

    if state.mode != "ready":
        return None

    key = session.scratch.get(f"{prefix}key", "")
    target_scenes: set[str] = session.scratch.get(f"{prefix}target_scenes", set())

    if phase == "locate":
        if branch == "target":
            return True if view.scene in target_scenes else None
        if branch == "shortcut" and allow_pc_shortcut:
            shortcut = pc_ui.SHORTCUTS.get(key)
            if (
                shortcut
                and view.scene == "home"
                and view.pc
                and not view.in_menu
                and session.is_pc
                and (runner.task not in {"warrant", "locate"} or key == "warrant")
            ):
                return True
            return None
        if branch == "need_menu":
            return True if view.scene == "home" and not view.single(key) else None

    if phase == "menu" and branch == "home_entry":
        return True if view.scene == "home" and bool(view.single(key)) else None

    if phase == "target" and branch == "arrived":
        check = session.scratch.get(f"{prefix}check")
        if view.scene in target_scenes and (not check or bool(check(view))):
            return True
        return None

    if phase == "return_locate" and branch == "found":
        return True if view.scene in RETURN_SCENES else None

    if phase == "return_wait" and branch == "home":
        return True if view.scene == "home" else None

    return None


def _nav_wait_step(session: PipelineSession, prefix: str) -> bool:
    runner = session.runner
    view, state = session.cache.observe(runner, raise_manual=False)
    if state.key == "login_pending":
        if session.scratch.get(f"{prefix}login_since") is None:
            session.scratch[f"{prefix}login_since"] = runner.clock()
    else:
        session.scratch[f"{prefix}login_since"] = None

    deadline = session.scratch.get(f"{prefix}deadline")
    transition = session.scratch.get(f"{prefix}transition", "")
    if deadline is not None and runner.clock() > deadline and transition:
        runner.log(f"{transition}切换较慢，继续等待 20 秒，不重复点击")
        session.scratch[f"{prefix}transition"] = ""
        deadline = runner.clock() + 20
        session.scratch[f"{prefix}deadline"] = deadline

    poll = runner.timing.poll_ms / 1000
    arrival = session.scratch.get(f"{prefix}arrival", "")
    leaving_menu = bool(session.scratch.get(f"{prefix}leaving_menu", False))
    wait_scenes: set[str] = session.scratch.get(f"{prefix}wait_scenes", set())

    session.cache.invalidate()

    if arrival and runner.fast_frames and poll <= 0.7 and deadline is not None and runner.clock() < deadline:
        settling = int(session.scratch.get(f"{prefix}settling", 0))
        if view.scene in wait_scenes and settling < 2:
            session.scratch[f"{prefix}settling"] = settling + 1
            runner.wait(0.2)
            return True
        if view.scene == "world_loading":
            session.scratch[f"{prefix}saw_loading"] = True
        if view.scene in ("unknown", "black") or (
            arrival == "menu" and view.scene == "world_loading"
        ):
            early = arrival == "estate" and not session.scratch.get(
                f"{prefix}saw_loading", False
            )
            image = wait_for_arrival(runner, arrival, poll, deadline, early=early)
            if image is not None:
                # wait_for_arrival already asked for one ADB capture when it
                # could not rule out arrival. Hand that exact frame to the
                # immediately following recognition cycle; the next real
                # screenshot, input, or viewport change invalidates it.
                session.cache.store(image, getattr(runner.device, "current", None))
                session.cache.preserve_once()
            return True

    runner.wait(poll)
    if (
        leaving_menu
        and state.key == "menu"
        and runner.fast_frames
        and poll <= 0.7
        and deadline is not None
        and runner.clock() + poll < deadline
    ):
        probe = runner.device.screenshot()
        if menu_visible(runner.vision, probe):
            runner.wait(poll)
    return True


def _nav_blocked(session: PipelineSession) -> bool:
    _view, state = session.cache.observe(session.runner, raise_manual=False)
    raise Manual(state.label + "，请在游戏中手动处理")


def _nav_timeout(session: PipelineSession, prefix: str) -> bool:
    runner = session.runner
    login_since = session.scratch.get(f"{prefix}login_since")
    if (
        runner.last_state
        and runner.last_state.key == "login_pending"
        and login_since is not None
        and runner.clock() - login_since >= 12
    ):
        raise Manual("等待登录，请在模拟器内完成登录")
    hint = session.scratch.get(f"{prefix}hint", "等待页面超时")
    summary = runner.last_state.summary if runner.last_state else "未知画面"
    raise Manual(hint + "。当前状态 · " + summary)


def _early_home_after_close(session: PipelineSession) -> View | None:
    runner = session.runner

    def sample():
        runner.wait(max(0, min(0.64, 1.32 - runner.timing.post_tap_ms / 1000)))
        image = runner.device.screenshot()
        return image if home_visible(runner.vision, image) else None

    def ready(view):
        return view.scene == "home" and (view.in_menu or view.single("menu"))

    session.cache.invalidate()
    result = runner.early_page(0.8, sample, ready)
    session.cache.invalidate()
    return result


def _read_open_config(
    session: PipelineSession, params: dict[str, Any]
) -> tuple[str, str, set[str], Callable[[View], Any] | None]:
    cfg = dict(session.scratch.get("nav.open") or {})
    cfg.update(params)
    key = cfg.get("key")
    label = cfg.get("label") or key
    scenes = set(cfg.get("scenes") or ())
    ready = cfg.get("ready")
    if not key or not scenes:
        raise Manual("页面导航缺少目标入口或目标场景配置")
    return str(key), str(label), scenes, ready


# ---------------------------------------------------------------------------
# PC-only navigation callbacks (`assets/pipeline/nav_pc.json`)
# ---------------------------------------------------------------------------


def _pc_guard(session: PipelineSession) -> None:
    if not session.is_pc:
        raise Manual("当前设备不是 PC 端，禁止执行 PC 导航")


def _pc_nav_state(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    _pc_guard(session)
    return _nav_state_eval(session, "pc_nav.", params, allow_pc_shortcut=True)


def _pc_open_page_init(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    _pc_guard(session)
    key, label, scenes, ready = _read_open_config(session, params)
    session.scratch["pc_nav.key"] = key
    session.scratch["pc_nav.label"] = label
    session.scratch["pc_nav.target_scenes"] = scenes
    session.scratch["pc_nav.ready"] = ready
    _init_nav_wait(
        session,
        "pc_nav.",
        scenes={"home"} | scenes,
        hint="未找到任务入口",
    )
    session.cache.invalidate()
    return True


def _pc_press_shortcut(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _pc_guard(session)
    runner = session.runner
    key = session.scratch["pc_nav.key"]
    label = session.scratch["pc_nav.label"]
    scenes = session.scratch["pc_nav.target_scenes"]
    ready = session.scratch.get("pc_nav.ready")
    shortcut = pc_ui.SHORTCUTS.get(key)
    if not shortcut:
        raise Manual(f"{label}不支持 PC 快捷键")

    screen, _state = session.cache.observe(runner, raise_manual=False)
    action = (runner.task, runner.round_number, runner.recovered, "shortcut", key)
    if runner.sent[action]:
        raise Manual(f"已按过 {shortcut}，请核对{label}页面")
    runner.wait(0.22)
    session.cache.invalidate()
    fresh = runner.observe()
    if (
        runner.last_state.key != "home"
        or not screen.single("menu")
        or not pc_hud.world_anchor(screen)
        or not pc_hud.world_anchor(fresh)
        or not stable(screen, screen.single("menu"), fresh, fresh.single("menu"))
    ):
        raise Manual(f"主城画面已变化，未按 {shortcut}")
    runner.device.shortcut(shortcut)
    runner.sent[action] += 1
    runner.log(f"已按 {shortcut} 打开{label}")
    session.cache.invalidate()
    runner.wait(runner.timing.post_tap_ms / 1000)
    _init_nav_wait(
        session,
        "pc_nav.",
        scenes=scenes,
        hint=f"{label}页面未打开，请核对键位 {shortcut}",
        transition=label,
        check=ready,
        arrival="warrant" if key == "warrant" else "",
    )
    return True


def _pc_open_esc_menu(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _pc_guard(session)
    runner = session.runner
    key = session.scratch["pc_nav.key"]
    label = session.scratch["pc_nav.label"]
    scenes = session.scratch["pc_nav.target_scenes"]
    screen, _state = session.cache.observe(runner, raise_manual=False)
    if not screen.in_menu:
        if screen.find(key):
            raise Manual(f"{label}入口不唯一，未点击")
        if not screen.single("menu"):
            raise Manual("未确认主界面菜单图标，请在识别调试中检查菜单模板")
        runner.press(screen, "menu", "菜单")
    else:
        runner.log(f"菜单已打开，等待识别{label}入口")
    session.cache.invalidate()
    _init_nav_wait(
        session,
        "pc_nav.",
        scenes={"home"} | scenes,
        hint=f"未能确认菜单中的{label}入口",
        transition="菜单",
        arrival="menu" if key == "warrant" else "",
    )
    return True


def _pc_click_menu_entry(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _pc_guard(session)
    runner = session.runner
    key = session.scratch["pc_nav.key"]
    label = session.scratch["pc_nav.label"]
    scenes = session.scratch["pc_nav.target_scenes"]
    ready = session.scratch.get("pc_nav.ready")
    screen, _state = session.cache.observe(runner, raise_manual=False)
    runner.press(screen, key, label)
    session.cache.invalidate()
    _init_nav_wait(
        session,
        "pc_nav.",
        scenes=scenes,
        hint=label + "页面未打开",
        transition=label,
        check=runner._mailbox_ready if key == "mail" else ready,
        leaving_menu=bool(screen.in_menu and key in ("mail", "events", "warrant")),
        arrival="warrant" if key == "warrant" else "",
    )
    return True


def _pc_open_page_done(
    session: PipelineSession,
    _context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _pc_guard(session)
    view, _state = session.cache.observe(session.runner, raise_manual=False)
    session.scratch["nav.result_view"] = view
    session.subgraph_result.update(
        status="done", scene=view.scene, view=view, node=argv.node_name
    )
    return True


def _pc_return_home_init(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _pc_guard(session)
    cfg = session.scratch.get("nav.return") or {}
    initial = cfg.get("screen")
    session.scratch["pc_nav.return_view"] = initial
    if initial is not None:
        set_next(context, argv.node_name, ["PC_ReturnHome_Act"])
        return True
    _init_nav_wait(
        session,
        "pc_nav.",
        scenes=RETURN_SCENES,
        hint="请关闭奖励提示并回到主界面",
    )
    session.cache.invalidate()
    set_next(context, argv.node_name, ["PC_ReturnHome_Locate"])
    return True


def _pc_return_home_store(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _pc_guard(session)
    view, _state = session.cache.observe(session.runner, raise_manual=False)
    session.scratch["pc_nav.return_view"] = view
    return True


def _pc_return_home_act(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _pc_guard(session)
    runner = session.runner
    screen = unwind(runner, session.scratch["pc_nav.return_view"])

    if screen.scene == "home":
        set_next(context, argv.node_name, ["PC_ReturnHome_Done"])
        return True
    if screen.scene in ("coffee_menu", "coffee_peak"):
        from ..coffee import exit_menu

        exit_menu(runner)
        session.cache.invalidate()
        set_next(context, argv.node_name, ["PC_ReturnHome_Done"])
        return True
    if screen.scene == "estate":
        from ..estate import leave

        leave(runner, screen)
        session.cache.invalidate()
        set_next(context, argv.node_name, ["PC_ReturnHome_Done"])
        return True

    if screen.scene in (
        {"mailbox", "event_list", "signin"} | GUIDE_PAGES | set(warrant.PAGES)
    ):
        # A direct shortcut can expose the title before its animation settles.
        # Require a stable pair of pc_ui.exit_anchor on the same page before Esc.
        for _ in range(3):
            anchor = pc_ui.exit_anchor(screen)
            runner.wait(0.25)
            session.cache.invalidate()
            fresh = runner.observe()
            if (
                runner.last_state.mode != "ready"
                or fresh.scene != screen.scene
                or fresh.event_name != screen.event_name
                or screens.overlay(fresh)
            ):
                raise Manual("PC 页面已变化，未按 Esc")
            if anchor and stable(screen, anchor, fresh, pc_ui.exit_anchor(fresh)):
                break
            screen = fresh
        else:
            raise Manual("PC 页面未稳定，未按 Esc")
        runner.device.back()
        runner.log("已按 Esc 返回上一级")
        if _early_home_after_close(session) is not None:
            set_next(context, argv.node_name, ["PC_ReturnHome_Done"])
            return True
        _init_nav_wait(
            session,
            "pc_nav.",
            scenes={"home"},
            hint="未确认已返回 PC 主界面或菜单",
            transition="关闭PC 页面",
        )
        set_next(context, argv.node_name, ["PC_ReturnHome_WaitHome"])
        return True

    raise Manual("未确认 PC 返回主界面路径")


def _pc_return_home_done(
    session: PipelineSession,
    _context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _pc_guard(session)
    session.subgraph_result.update(status="done", scene="home", node=argv.node_name)
    return True


def _pc_nav_wait_step(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _pc_guard(session)
    return _nav_wait_step(session, "pc_nav.")


def _pc_nav_blocked(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _pc_guard(session)
    return _nav_blocked(session)


def _pc_nav_timeout(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _pc_guard(session)
    return _nav_timeout(session, "pc_nav.")


# ---------------------------------------------------------------------------
# Android-only navigation callbacks (`assets/pipeline/nav_android.json`)
# ---------------------------------------------------------------------------


def _android_guard(session: PipelineSession) -> None:
    if session.is_pc:
        raise Manual("当前设备不是安卓端，禁止执行安卓导航")


def _android_nav_state(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    _android_guard(session)
    return _nav_state_eval(session, "android_nav.", params, allow_pc_shortcut=False)


def _android_open_page_init(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    _android_guard(session)
    key, label, scenes, ready = _read_open_config(session, params)
    session.scratch["android_nav.key"] = key
    session.scratch["android_nav.label"] = label
    session.scratch["android_nav.target_scenes"] = scenes
    session.scratch["android_nav.ready"] = ready
    _init_nav_wait(
        session,
        "android_nav.",
        scenes={"home"} | scenes,
        hint="未找到任务入口",
    )
    session.cache.invalidate()
    return True


def _android_open_menu(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _android_guard(session)
    runner = session.runner
    key = session.scratch["android_nav.key"]
    label = session.scratch["android_nav.label"]
    scenes = session.scratch["android_nav.target_scenes"]
    screen, _state = session.cache.observe(runner, raise_manual=False)
    if not screen.in_menu:
        if screen.find(key):
            raise Manual(f"{label}入口不唯一，未点击")
        if not screen.single("menu"):
            raise Manual("未确认主界面菜单图标，请在识别调试中检查菜单模板")
        runner.press(screen, "menu", "菜单")
    else:
        runner.log(f"菜单已打开，等待识别{label}入口")
    session.cache.invalidate()
    _init_nav_wait(
        session,
        "android_nav.",
        scenes={"home"} | scenes,
        hint=f"未能确认菜单中的{label}入口",
        transition="菜单",
        arrival="menu" if key == "warrant" else "",
    )
    return True


def _android_tap_menu_entry(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _android_guard(session)
    runner = session.runner
    key = session.scratch["android_nav.key"]
    label = session.scratch["android_nav.label"]
    scenes = session.scratch["android_nav.target_scenes"]
    ready = session.scratch.get("android_nav.ready")
    screen, _state = session.cache.observe(runner, raise_manual=False)
    runner.press(screen, key, label)
    session.cache.invalidate()
    _init_nav_wait(
        session,
        "android_nav.",
        scenes=scenes,
        hint=label + "页面未打开",
        transition=label,
        check=runner._mailbox_ready if key == "mail" else ready,
        leaving_menu=bool(screen.in_menu and key in ("mail", "events", "warrant")),
        arrival="warrant" if key == "warrant" else "",
    )
    return True


def _android_open_page_done(
    session: PipelineSession,
    _context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _android_guard(session)
    view, _state = session.cache.observe(session.runner, raise_manual=False)
    session.scratch["nav.result_view"] = view
    session.subgraph_result.update(
        status="done", scene=view.scene, view=view, node=argv.node_name
    )
    return True


def _android_return_home_init(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _android_guard(session)
    cfg = session.scratch.get("nav.return") or {}
    initial = cfg.get("screen")
    session.scratch["android_nav.return_view"] = initial
    if initial is not None:
        set_next(context, argv.node_name, ["Android_ReturnHome_Act"])
        return True
    _init_nav_wait(
        session,
        "android_nav.",
        scenes=RETURN_SCENES,
        hint="请关闭奖励提示并回到主界面",
    )
    session.cache.invalidate()
    set_next(context, argv.node_name, ["Android_ReturnHome_Locate"])
    return True


def _android_return_home_store(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _android_guard(session)
    view, _state = session.cache.observe(session.runner, raise_manual=False)
    session.scratch["android_nav.return_view"] = view
    return True


def _android_return_home_act(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _android_guard(session)
    runner = session.runner
    screen = unwind(runner, session.scratch["android_nav.return_view"])

    if screen.scene == "home":
        set_next(context, argv.node_name, ["Android_ReturnHome_Done"])
        return True
    if screen.scene in ("coffee_menu", "coffee_peak"):
        from ..coffee import exit_menu

        exit_menu(runner)
        session.cache.invalidate()
        set_next(context, argv.node_name, ["Android_ReturnHome_Done"])
        return True
    if screen.scene == "estate":
        from ..estate import leave

        leave(runner, screen)
        session.cache.invalidate()
        set_next(context, argv.node_name, ["Android_ReturnHome_Done"])
        return True
    if screen.scene in warrant.PAGES:
        if not warrant.exit_button(screen):
            raise Manual("未确认侦探行令关闭图标")
        runner.press(screen, "warrant_close", "关闭侦探行令")
        if _early_home_after_close(session) is not None:
            set_next(context, argv.node_name, ["Android_ReturnHome_Done"])
            return True
        _init_nav_wait(
            session,
            "android_nav.",
            scenes={"home"},
            hint="请关闭行令返回主界面",
            transition="关闭行令",
        )
        set_next(context, argv.node_name, ["Android_ReturnHome_WaitHome"])
        return True
    if screen.scene in {"mailbox", "event_list", "signin"} | GUIDE_PAGES:
        if screen.scene == "training":
            close = screen.single("close")
            if not close or not warrant.inside(close, (1185, 42)):
                raise Manual("未确认历练页关闭按钮，停止切换任务")
        label = (
            "待办事项"
            if screen.scene in GUIDE_PAGES
            else "邮箱"
            if screen.scene == "mailbox"
            else "城中大事"
        )
        if screen.single("close"):
            runner.press(screen, "close", "关闭" + label)
            if _early_home_after_close(session) is not None:
                set_next(context, argv.node_name, ["Android_ReturnHome_Done"])
                return True
            _init_nav_wait(
                session,
                "android_nav.",
                scenes={"home"},
                hint=f"无法从{label}返回主界面",
                transition="关闭" + label,
            )
            set_next(context, argv.node_name, ["Android_ReturnHome_WaitHome"])
            return True
        session.cache.invalidate()
        fresh = runner.observe()
        if (
            screen.scene != "mailbox"
            or fresh.scene != "mailbox"
            or runner.last_state.mode != "ready"
        ):
            raise Manual("页面已变化，未发送返回键")
        runner.device.back()
        session.cache.invalidate()
        runner.wait(0.8)
        _init_nav_wait(
            session,
            "android_nav.",
            scenes={"home"},
            hint=f"无法从{label}返回主界面",
            transition="关闭" + label,
        )
        set_next(context, argv.node_name, ["Android_ReturnHome_WaitHome"])
        return True

    raise Manual("未确认安卓返回主界面路径")


def _android_return_home_done(
    session: PipelineSession,
    _context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _android_guard(session)
    session.subgraph_result.update(status="done", scene="home", node=argv.node_name)
    return True


def _android_nav_wait_step(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _android_guard(session)
    return _nav_wait_step(session, "android_nav.")


def _android_nav_blocked(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _android_guard(session)
    return _nav_blocked(session)


def _android_nav_timeout(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _android_guard(session)
    return _nav_timeout(session, "android_nav.")


# ---------------------------------------------------------------------------
# Registry hook
# ---------------------------------------------------------------------------


def register(registry: CallbackRegistry) -> None:
    """Register all enter & dual-platform navigation recognizers and actions."""
    # Recognizers
    registry.register_recognition("MSA_EnterState", _enter_state)
    registry.register_recognition("MSA_PC_NavState", _pc_nav_state)
    registry.register_recognition("MSA_Android_NavState", _android_nav_state)

    # Enter actions
    registry.register_action("MSA_EnterStart", _enter_start)
    registry.register_action("MSA_EnterPrepare", _enter_prepare)
    registry.register_action("MSA_EnterBlocked", _enter_blocked)
    registry.register_action("MSA_EnterDownloadConfirm", _enter_download_confirm)
    registry.register_action("MSA_EnterRestartConfirm", _enter_restart_confirm)
    registry.register_action("MSA_EnterRestartWait", _enter_restart_wait)
    registry.register_action("MSA_EnterTapTitle", _enter_tap_title)
    registry.register_action("MSA_EnterMonthlyCard", _enter_monthly_card)
    registry.register_action("MSA_EnterLanded", _enter_landed)
    registry.register_action("MSA_EnterTimeout", _enter_timeout)
    registry.register_action("MSA_EnterWaitStep", _enter_wait_step)
    registry.register_action("MSA_EnterCleanup", _enter_cleanup)
    registry.register_action("MSA_EnterDone", _enter_done)

    # PC navigation actions
    registry.register_action("MSA_PC_OpenPageInit", _pc_open_page_init)
    registry.register_action("MSA_PC_OpenPageDone", _pc_open_page_done)
    registry.register_action("MSA_PC_PressShortcut", _pc_press_shortcut)
    registry.register_action("MSA_PC_OpenEscMenu", _pc_open_esc_menu)
    registry.register_action("MSA_PC_ClickMenuEntry", _pc_click_menu_entry)
    registry.register_action("MSA_PC_ReturnHomeInit", _pc_return_home_init)
    registry.register_action("MSA_PC_ReturnHomeStore", _pc_return_home_store)
    registry.register_action("MSA_PC_ReturnHomeAct", _pc_return_home_act)
    registry.register_action("MSA_PC_ReturnHomeDone", _pc_return_home_done)
    registry.register_action("MSA_PC_NavWaitStep", _pc_nav_wait_step)
    registry.register_action("MSA_PC_NavBlocked", _pc_nav_blocked)
    registry.register_action("MSA_PC_NavTimeout", _pc_nav_timeout)

    # Android navigation actions
    registry.register_action("MSA_Android_OpenPageInit", _android_open_page_init)
    registry.register_action("MSA_Android_OpenPageDone", _android_open_page_done)
    registry.register_action("MSA_Android_OpenMenu", _android_open_menu)
    registry.register_action("MSA_Android_TapMenuEntry", _android_tap_menu_entry)
    registry.register_action("MSA_Android_ReturnHomeInit", _android_return_home_init)
    registry.register_action("MSA_Android_ReturnHomeStore", _android_return_home_store)
    registry.register_action("MSA_Android_ReturnHomeAct", _android_return_home_act)
    registry.register_action("MSA_Android_ReturnHomeDone", _android_return_home_done)
    registry.register_action("MSA_Android_NavWaitStep", _android_nav_wait_step)
    registry.register_action("MSA_Android_NavBlocked", _android_nav_blocked)
    registry.register_action("MSA_Android_NavTimeout", _android_nav_timeout)


__all__ = ["open_page", "register", "return_home"]
