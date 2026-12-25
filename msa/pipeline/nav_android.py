"""Android-only navigation callbacks (`assets/pipeline/nav_android.json`)."""

from __future__ import annotations

from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from .. import warrant
from ..entry import unwind
from ..flow import GUIDE_PAGES, Manual
from . import nav_common
from .actions import set_next
from .context import PipelineSession

PREFIX = "android_nav."


def _android_guard(session: PipelineSession) -> None:
    nav_common.platform_guard(
        session, pc=False, message="当前设备不是安卓端，禁止执行安卓导航"
    )


def _android_nav_state(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    _android_guard(session)
    return nav_common._nav_state_eval(
        session, PREFIX, params, allow_pc_shortcut=False
    )


def _android_open_page_init(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    return nav_common.open_page_init(session, PREFIX, _android_guard, params)


def _android_open_menu(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.open_menu(session, PREFIX, _android_guard)


def _android_tap_menu_entry(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.tap_menu_entry(session, PREFIX, _android_guard)


def _android_open_page_done(
    session: PipelineSession,
    _context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.open_page_done(session, _android_guard, argv)


def _android_return_home_init(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.return_home_init(
        session,
        PREFIX,
        _android_guard,
        context,
        argv,
        act_node="Android_ReturnHome_Act",
        locate_node="Android_ReturnHome_Locate",
    )


def _android_return_home_store(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.return_home_store(session, PREFIX, _android_guard)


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
        if nav_common._early_home_after_close(session) is not None:
            set_next(context, argv.node_name, ["Android_ReturnHome_Done"])
            return True
        nav_common._init_nav_wait(
            session,
            PREFIX,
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
            if nav_common._early_home_after_close(session) is not None:
                set_next(context, argv.node_name, ["Android_ReturnHome_Done"])
                return True
            nav_common._init_nav_wait(
                session,
                PREFIX,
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
        nav_common._init_nav_wait(
            session,
            PREFIX,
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
    return nav_common.return_home_done(session, _android_guard, argv)


def _android_nav_wait_step(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.nav_wait_step_callback(session, PREFIX, _android_guard)


def _android_nav_blocked(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.nav_blocked_callback(session, _android_guard)


def _android_nav_timeout(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    return nav_common.nav_timeout_callback(session, PREFIX, _android_guard)
