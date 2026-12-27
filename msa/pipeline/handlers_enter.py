"""MaaFramework 6.0.0 Pipeline handlers for `enter` and dual-platform navigation."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from .. import pc_ui, screens
from ..entry import entrances, unwind
from ..flow import TASK_PAGES, Manual
from ..flow_enter import LaunchBudget
from ..states import State
from ..vision import USER, View
from .actions import CallbackRegistry, begin_task, finish_task, run_subgraph
from .context import PipelineSession
from .nav_android import (
    _android_nav_blocked,
    _android_nav_state,
    _android_nav_timeout,
    _android_nav_wait_step,
    _android_open_menu,
    _android_open_page_done,
    _android_open_page_init,
    _android_return_home_act,
    _android_return_home_done,
    _android_return_home_init,
    _android_return_home_store,
    _android_tap_menu_entry,
)
from .nav_common import nav_wait_step as _nav_wait_step  # noqa: F401
from .nav_pc import (
    _pc_click_menu_entry,
    _pc_nav_blocked,
    _pc_nav_state,
    _pc_nav_timeout,
    _pc_nav_wait_step,
    _pc_open_esc_menu,
    _pc_open_page_done,
    _pc_open_page_init,
    _pc_press_shortcut,
    _pc_return_home_act,
    _pc_return_home_done,
    _pc_return_home_init,
    _pc_return_home_store,
)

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
    valid = entrances(next_task, session.runner.options.claim_levels, before_warrant, pc=session.is_pc)
    if not next_task and session.request.get("reportSchedule") is True:
        valid.add("battle_stage")
    return valid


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
    session.scratch["enter.login_since"] = None
    session.scratch["enter.landed_view"] = None
    return True


def _enter_prepare(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    recovering = bool(session.scratch.get("enter.recovering", False))
    session.scratch["enter.budget"] = runner.prepare_entry(recovering=recovering)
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

    budget = session.scratch["enter.budget"]
    if (branch in {"confirm_download", "restart", "title", "monthly_card"}
            and runner.clock() >= budget.deadline):
        return None
    if branch == "confirm_download":
        return True if state.key == "confirm_download" and not runner.sent["download"] else None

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
        return True if state.mode == "ready" and runner.monthly_action(view.scene) else None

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
        if runner.clock() >= budget.deadline and not budget.advancing(state):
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
    runner.confirm_update(view)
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
    runner.confirm_update(view, restart=True)
    session.scratch["enter.restart_deadline"] = runner.clock() + runner.timeout
    session.cache.invalidate()
    return True


def _enter_restart_wait(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    runner.wait_for_restart(session.scratch["enter.restart_deadline"])
    session.scratch["enter.attempt"] += 1
    session.scratch["enter.accept_title"] = True
    session.scratch["enter.logo_opened"] = False
    session.scratch["enter.wait_hint"] = "等待进入游戏超时"
    session.scratch["enter.budget"] = LaunchBudget(runner.clock() + runner.timeout)
    session.scratch["enter.login_since"] = None
    session.cache.invalidate()
    return True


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
        scope = "更新后 PC 标题标志" if attempt else "PC 标题标志"
        runner.press(view, "start", "显示 PC 开始提示", scope=scope)
        session.scratch["enter.logo_opened"] = True
    else:
        runner.press(view, "start", "进入游戏", scope="更新后标题" if attempt else "")
        session.scratch["enter.accept_title"] = False
    session.scratch["enter.wait_hint"] = "进入游戏后未确认主界面"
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
    view, _state, _valid, _scenes = _enter_observe(session)
    runner.handle_monthly(view)
    session.scratch["enter.accept_title"] = False
    session.scratch["enter.wait_hint"] = "月卡操作后未确认结果，不重复点击"
    session.scratch["enter.login_since"] = None
    session.cache.invalidate()
    return True


def _enter_landed(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    view, _state, _valid, _scenes = _enter_observe(session)
    session.scratch["enter.landed_view"] = session.runner.settle_monthly(view)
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

    budget = session.scratch["enter.budget"]
    budget.observe(state, runner.clock(), runner.timeout)

    session.cache.invalidate()
    runner.wait(max(0, min(runner.timing.poll_ms / 1000, budget.deadline - runner.clock())))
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
    if screen.scene == "battle_stage" and next_task and next_task != "battle":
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

    session.scratch["enter.result"] = ("done", runner.entry_message(attempt))
    return True


def _enter_done(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    finish_task(session, "enter")
    return True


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
