"""Estate callbacks for the free daily reward pipeline (`estate.json`)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from .. import estate as estate_mod
from .. import game_day, screens
from ..flow import Manual
from ..ledger import Ledger, exclusive
from ..states import State
from .context import PipelineSession
from .daily_common import blocked_message, require_platform


# ---------------------------------------------------------------------------
# Estate callbacks
# ---------------------------------------------------------------------------


def _open_estate_for_platform(session: PipelineSession, *, platform: str) -> None:
    require_platform(session, platform)

    runner = session.runner
    view, state = session.cache.observe(runner, raise_manual=False)
    if state.mode == "manual":
        raise Manual(state.label + "，请在游戏中手动处理")
    if state.mode == "ready" and view.scene in {"home", "estate"}:
        scene = view
    else:
        session.cache.invalidate()
        scene = runner.until(
            {"home", "estate"}, runner.timing.page_seconds, "请回到游戏菜单或城市地产"
        )
    if scene.scene == "home":
        if not scene.in_menu:
            runner.press(scene, "menu", "菜单")
        elif not scene.single("estate"):
            runner.log("菜单已打开，等待识别地产入口")
        if not scene.single("estate"):
            session.cache.invalidate()
            scene = runner.until(
                {"home"},
                runner.timing.page_seconds,
                "未识别地产入口",
                check=lambda v: v.in_menu and v.single("estate"),
                transition="菜单",
                arrival="menu",
            )
        runner.press(scene, "estate", "地产")
        runner.report(State("estate_loading", "正在进入城市地产", "wait"))
        runner.wait(1.0)
        session.cache.invalidate()
        scene = runner.until(
            {"estate"},
            max(40, runner.timing.page_seconds),
            "未确认城市地产",
            transition="进入地产",
            arrival="estate",
        )
    session.cache.store_observed(
        runner, scene, runner.last_state, preserve_once=True
    )


def _pc_open_estate(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _open_estate_for_platform(session, platform="PC")
    return True


def _android_open_estate(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    _open_estate_for_platform(session, platform="Android")
    return True


def _estate_state(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    view, state = session.cache.observe(session.runner, raise_manual=False)
    branch = params.get("branch")
    if branch == "blocked":
        return True if state.mode == "manual" else None
    if branch == "ready":
        return (
            True
            if state.mode == "ready"
            and view.scene == "estate"
            and screens.income(view) is not None
            else None
        )
    return None


def _estate_blocked(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    blocked_message(session)


def _estate_timeout(
    _session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    raise Manual("未确认地产余额或领取状态")


def _estate_check_only(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    view, _ = session.cache.observe(session.runner, raise_manual=True)
    info = screens.income(view)
    if not info:
        raise Manual("未确认地产余额或领取状态")
    if info.ready:
        session.scratch["estate.result"] = ("available", info.summary + " · 可领取，仅检查")
    else:
        session.scratch["estate.result"] = (
            "empty",
            info.summary + " · " + info.wait + " 后可收取",
        )
    return True


def _estate_claim(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    if not runner.options.claim_estate:
        raise Manual("当前为仅检查模式，禁止收取地产收益")
    scene, _ = session.cache.observe(runner, raise_manual=True)
    if session.is_pc != scene.pc:
        raise Manual("地产页面与所选设备不匹配")
    if runner.options.claim_estate and runner.serial:
        scene = estate_mod.assist(runner, scene)
        session.cache.invalidate()
    info = screens.income(scene)
    if not info:
        raise Manual("未确认地产余额或领取状态")
    if not runner.serial:
        raise Manual("未确认设备，未收取收益")

    with exclusive(session.root):
        book = Ledger(runner.serial, runner.emit, session.root)
        last = book.latest("estate")
        if (
            last
            and last["state"] == "pending"
            and (
                not info.ready
                or game_day.start(datetime.fromisoformat(last["at"])) >= game_day.start()
                or not estate_mod._archive_stale(
                    book, last, info, estate_mod.checked(runner), review=False
                )
            )
        ):
            message = estate_mod.reconcile(runner, book, last, collect=True)
            session.cache.invalidate()
            session.scratch["estate.result"] = ("done", message)
            return True
        if info.wait:
            session.scratch["estate.result"] = (
                "empty",
                "收益冷却中 · " + info.wait + " 后可领取",
            )
            return True
        runner.wait(0.25)
        again = estate_mod.checked(runner)
        if (
            not again
            or not again.ready
            or again.balances() != info.balances()
            or max(abs(x - y) for x, y in zip(again.ready, info.ready)) > 6
        ):
            raise Manual("地产余额或入口发生变化，未收取收益")
        row = book.preview(
            "estate", screens.ESTATE, info.balances(), info.summary, {}, replay=True
        )
        runner.wait(0)
        runner.claim_started = True
        # Prefer the centre of the income panel on Android when both frames verify production.
        point = (
            (301, 119)
            if not scene.pc and info.production and again.production
            else again.ready
        )
        row = book.boundary(row, runner, point, "正在收取地产收益")
        message = estate_mod.reconcile(runner, book, row, collect=True)
        session.cache.invalidate()
        session.scratch["estate.result"] = ("done", message)
        return True


def _estate_leave(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    if session.current_index + 1 < len(session.queue):
        screen, state = session.cache.observe(session.runner, raise_manual=True)
        if state.mode == "ready" and screen.scene == "estate":
            estate_mod.leave(session.runner, screen)
            session.cache.invalidate()
    return True
