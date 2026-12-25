"""PC-only navigation callbacks (`assets/pipeline/nav_pc.json`)."""

from __future__ import annotations

from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from .. import pc_ui, warrant
from ..entry import unwind
from ..flow import GUIDE_PAGES, Manual
from . import nav_common
from .actions import set_next
from .context import PipelineSession

PREFIX = "pc_nav."


def _pc_guard(session: PipelineSession) -> None:
    nav_common.platform_guard(
        session, pc=True, message="当前设备不是 PC 端，禁止执行 PC 导航"
    )


def _pc_nav_state(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    _pc_guard(session)
    return nav_common._nav_state_eval(
        session, PREFIX, params, allow_pc_shortcut=True
    )


def _pc_open_page_init(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    return nav_common.open_page_init(session, PREFIX, _pc_guard, params)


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
    session.cache.invalidate()
    runner.confirm_shortcut(screen, shortcut)
    runner.device.shortcut(shortcut)
    runner.sent[action] += 1
    runner.log(f"已按 {shortcut} 打开{label}")
    session.cache.invalidate()
    runner.wait(runner.timing.post_tap_ms / 1000)
    nav_common._init_nav_wait(
        session,
        PREFIX,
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
    return nav_common.open_menu(session, PREFIX, _pc_guard)


def _pc_click_menu_entry(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.tap_menu_entry(session, PREFIX, _pc_guard)


def _pc_open_page_done(
    session: PipelineSession,
    _context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.open_page_done(session, _pc_guard, argv)


def _pc_return_home_init(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.return_home_init(
        session,
        PREFIX,
        _pc_guard,
        context,
        argv,
        act_node="PC_ReturnHome_Act",
        locate_node="PC_ReturnHome_Locate",
    )


def _pc_return_home_store(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.return_home_store(session, PREFIX, _pc_guard)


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
        session.cache.invalidate()
        runner.confirm_control(
            screen, pc_ui.exit_anchor, "PC 页面已变化，未按 Esc", interval=.25, sliding=True
        )
        runner.device.back()
        runner.log("已按 Esc 返回上一级")
        if nav_common._early_home_after_close(session) is not None:
            set_next(context, argv.node_name, ["PC_ReturnHome_Done"])
            return True
        nav_common._init_nav_wait(
            session,
            PREFIX,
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
    return nav_common.return_home_done(session, _pc_guard, argv)


def _pc_nav_wait_step(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.nav_wait_step_callback(session, PREFIX, _pc_guard)


def _pc_nav_blocked(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.nav_blocked_callback(session, _pc_guard)


def _pc_nav_timeout(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.nav_timeout_callback(session, PREFIX, _pc_guard)
