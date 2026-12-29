"""Shared dual-platform navigation mechanics and callback helpers.

Both the PC and Android navigation sub-graphs delegate their common
state-machine steps here; platform modules only keep the callbacks whose
behaviour genuinely differs.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from .. import pc_ui
from ..entry import RETURN_PAGES
from ..flow import Manual, PageTimeout
from ..probes import home_visible, menu_visible, wait_for_arrival
from ..vision import View
from .actions import set_next
from .context import PipelineSession

RETURN_SCENES = RETURN_PAGES


def platform_guard(session: PipelineSession, *, pc: bool, message: str) -> None:
    if session.is_pc != pc:
        raise Manual(message)


# ---------------------------------------------------------------------------
# Shared navigation mechanics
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


def nav_wait_step(session: PipelineSession, prefix: str) -> bool:
    runner = session.runner
    view, state = session.cache.observe(runner, raise_manual=False)
    # After the daily reset the mailbox can hide the login reward until exit.
    returning = session.scratch.get("nav.return")
    if (returning is not None and session.op == "run" and state.mode == "ready"
            and view.scene in {"monthly_card", "monthly_card_reward"}
            and runner.monthly_action(view.scene)):
        if runner.battle_pending or (runner.claim_started and not returning.get("monthly")):
            raise Manual("上一笔操作待核实，未操作月卡")
        session.cache.invalidate()
        runner.handle_monthly(view)
        returning["monthly"] = True
        return True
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
    error = PageTimeout if "nav.open" in session.scratch else Manual
    raise error(hint + "。当前状态 · " + summary)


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
# Shared callback bodies (invoked by PC and Android wrappers)
# ---------------------------------------------------------------------------


def open_page_init(
    session: PipelineSession,
    prefix: str,
    guard: Callable[[PipelineSession], None],
    params: dict[str, Any],
) -> bool:
    guard(session)
    key, label, scenes, ready = _read_open_config(session, params)
    session.scratch[f"{prefix}key"] = key
    session.scratch[f"{prefix}label"] = label
    session.scratch[f"{prefix}target_scenes"] = scenes
    session.scratch[f"{prefix}ready"] = ready
    _init_nav_wait(
        session,
        prefix,
        scenes={"home"} | scenes,
        hint="未找到任务入口",
    )
    session.cache.invalidate()
    return True


def open_page_done(
    session: PipelineSession,
    guard: Callable[[PipelineSession], None],
    argv: CustomAction.RunArg,
) -> bool:
    guard(session)
    view, _state = session.cache.observe(session.runner, raise_manual=False)
    session.scratch["nav.result_view"] = view
    session.subgraph_result.update(
        status="done", scene=view.scene, view=view, node=argv.node_name
    )
    return True


def open_menu(
    session: PipelineSession,
    prefix: str,
    guard: Callable[[PipelineSession], None],
) -> bool:
    guard(session)
    runner = session.runner
    key = session.scratch[f"{prefix}key"]
    label = session.scratch[f"{prefix}label"]
    scenes = session.scratch[f"{prefix}target_scenes"]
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
        prefix,
        scenes={"home"} | scenes,
        hint=f"未能确认菜单中的{label}入口",
        transition="菜单",
        arrival="menu" if key == "warrant" else "",
    )
    return True


def tap_menu_entry(
    session: PipelineSession,
    prefix: str,
    guard: Callable[[PipelineSession], None],
) -> bool:
    guard(session)
    runner = session.runner
    key = session.scratch[f"{prefix}key"]
    label = session.scratch[f"{prefix}label"]
    scenes = session.scratch[f"{prefix}target_scenes"]
    ready = session.scratch.get(f"{prefix}ready")
    screen, _state = session.cache.observe(runner, raise_manual=False)
    runner.press(screen, key, label)
    session.cache.invalidate()
    _init_nav_wait(
        session,
        prefix,
        scenes=scenes,
        hint=label + "页面未打开",
        transition=label,
        check=runner._mailbox_ready if key == "mail" else ready,
        leaving_menu=bool(screen.in_menu and key in ("mail", "events", "warrant")),
        arrival="warrant" if key == "warrant" else "",
    )
    return True


def return_home_init(
    session: PipelineSession,
    prefix: str,
    guard: Callable[[PipelineSession], None],
    context: Context,
    argv: CustomAction.RunArg,
    *,
    act_node: str,
    locate_node: str,
) -> bool:
    guard(session)
    cfg = session.scratch.get("nav.return") or {}
    initial = cfg.get("screen")
    session.scratch[f"{prefix}return_view"] = initial
    if initial is not None:
        set_next(context, argv.node_name, [act_node])
        return True
    _init_nav_wait(
        session,
        prefix,
        scenes=RETURN_SCENES,
        hint="请关闭奖励提示并回到主界面",
    )
    session.cache.invalidate()
    set_next(context, argv.node_name, [locate_node])
    return True


def return_home_store(
    session: PipelineSession,
    prefix: str,
    guard: Callable[[PipelineSession], None],
) -> bool:
    guard(session)
    view, _state = session.cache.observe(session.runner, raise_manual=False)
    session.scratch[f"{prefix}return_view"] = view
    return True


def return_home_done(
    session: PipelineSession,
    guard: Callable[[PipelineSession], None],
    argv: CustomAction.RunArg,
) -> bool:
    guard(session)
    if (session.scratch.get("nav.return") or {}).get("monthly") and session.runner.claim_started:
        home, _ = session.cache.observe(session.runner)
        session.runner.settle_monthly(home)
        session.cache.invalidate()
    session.subgraph_result.update(status="done", scene="home", node=argv.node_name)
    return True


def nav_wait_step_callback(
    session: PipelineSession,
    prefix: str,
    guard: Callable[[PipelineSession], None],
) -> bool:
    guard(session)
    return nav_wait_step(session, prefix)


def nav_blocked_callback(
    session: PipelineSession,
    guard: Callable[[PipelineSession], None],
) -> bool:
    guard(session)
    return _nav_blocked(session)


def nav_timeout_callback(
    session: PipelineSession,
    prefix: str,
    guard: Callable[[PipelineSession], None],
) -> bool:
    guard(session)
    return _nav_timeout(session, prefix)
