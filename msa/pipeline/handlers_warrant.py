"""MaaFramework Pipeline handlers for Detective Warrant (`warrant`) and City Roaming (`roam`)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from .. import daily, game_day, roam, screens, warrant, warrant_claim, warrant_rewards
from ..combat_nav import stable_tap
from ..flow import GUIDE_PAGES, Manual, stable
from ..vision import USER
from .actions import CallbackRegistry, begin_task, finish_task, run_subgraph
from .context import PipelineSession


def _claim_root(session: PipelineSession):
    return session.root if session.root != USER else warrant_claim.USER


def _rewards_root(session: PipelineSession):
    return session.root if session.root != USER else warrant_rewards.USER


# ---------------------------------------------------------------------------
# Pure helper functions
# ---------------------------------------------------------------------------


def _switch_to_book(view, tabs: list[str] | tuple[str, ...]) -> bool:
    return view.scene == "warrant_preview" or (
        not tabs and view.scene == "warrant_log"
    )


def _warrant_page_ready(view, tabs: list[str] | tuple[str, ...]) -> bool:
    if _switch_to_book(view, tabs):
        return bool(view.single("warrant_book"))
    info = warrant.metadata(view)
    if not all(info[k] for k in ("level", "xp", "weekly")):
        return False
    if tabs and view.scene == "warrant_book":
        return bool(view.single("warrant_log"))
    return not tabs or view.active_warrant in warrant.TABS


def _wait_for_warrant(runner, kind: str, check):
    return runner.until(
        {kind},
        runner.timing.page_seconds,
        "未能确认侦探行令页面",
        check=check,
        arrival="warrant",
    )


def _open_warrant_entry(
    session: PipelineSession,
    tabs: list[str] | tuple[str, ...],
    *,
    expect_pc: bool,
):
    if session.is_pc != expect_pc:
        raise Manual("平台与侦探行令入口不匹配，已停止操作")
    runner = session.runner
    ready = lambda v: _warrant_page_ready(v, tabs)
    view = None
    if session.cache.snapshot is not None:
        cached_view, cached_state = session.cache.observe(runner, raise_manual=True)
        if cached_state.mode == "ready" and cached_view.scene in warrant.PAGES:
            view = cached_view
        session.cache.invalidate()
    if view is None:
        view = runner.open_page(
            "warrant", "侦探行令", set(warrant.PAGES), ready=ready
        )
    if not ready(view):
        view = _wait_for_warrant(runner, view.scene, ready)
    session.cache.invalidate()
    return view


def _switch_warrant_view(
    session: PipelineSession,
    view,
    tabs: list[str] | tuple[str, ...],
    *,
    scope: str = "",
):
    runner = session.runner
    ready = lambda v: _warrant_page_ready(v, tabs)
    if _switch_to_book(view, tabs):
        runner.press(view, "warrant_book", "行录", scope=scope)
        view = _wait_for_warrant(runner, "warrant_book", ready)
    info = warrant.metadata(view)
    if tabs and view.scene == "warrant_book":
        runner.press(view, "warrant_log", "行录纪事")
        view = _wait_for_warrant(
            runner, "warrant_log", lambda f: f.active_warrant in warrant.TABS
        )
    session.cache.invalidate()
    return view, info


def _merge_metadata(info: dict[str, Any], current: dict[str, Any]) -> None:
    info["remaining"] = current["remaining"] or info["remaining"]
    info["offer"] |= current["offer"]
    for field in ("level", "xp", "weekly"):
        if info[field] and current[field] and info[field] != current[field]:
            raise Manual("行令进度发生变化，已停止检查")
        info[field] = info[field] or current[field]


def _pick_warrant_outcome(
    runner,
    info: dict[str, Any],
    found: list[warrant.Mission],
    *,
    claimed: int,
    bulk: bool,
    reconciled: bool,
    level_done: bool,
    resumed: bool,
    claim: bool,
    claim_levels: bool,
) -> tuple[str, str]:
    tail = f" · 已核对领取 {claimed} 项" if claimed else ""
    if bulk:
        tail = " · 纪事已一键收取" if claimed else " · 纪事暂无可收取奖励"
    if reconciled:
        tail += " · 已核对上次纪事领取"
    if claim_levels:
        tail += (
            " · 已领等级奖励"
            if level_done
            else " · 已核对上次等级奖励"
            if resumed
            else " · 暂无等级奖励"
        )
    summary = f"行录 {info['level']} 级 · 本周 {info['weekly']}"
    if not bulk:
        summary += f" · 已检查 {len(found)} 项纪事"
    if runner.daily_stage:
        result, note = daily.verdict(found)
        if result == "manual":
            msg = note + tail
            return result, msg
        summary = note + f" · 行录 {info['level']} 级"

    ready = sum(m.status == "可领取" for m in found)
    if ready:
        status, msg = "available", f"{summary}{tail} · {ready} 项纪事待领取"
    elif claimed or level_done:
        status, msg = "claimed", summary + tail
    elif resumed or reconciled:
        status, msg = "reconciled", summary + tail
    elif claim or claim_levels:
        status, msg = (
            "empty",
            summary + (" · 暂无可领取纪事" if claim and not bulk else "") + tail,
        )
    else:
        status, msg = "done", summary + " · 仅检查，未领奖"
    return status, msg


# ---------------------------------------------------------------------------
# Read-only CustomRecognition handlers
# ---------------------------------------------------------------------------


def _warrant_mode_check(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    opts = session.runner.options
    check_only = (not opts.claim_warrant) and (not opts.claim_levels)
    mode = params.get("mode")
    if mode == "check_only":
        return True if check_only else None
    if mode == "active":
        return True if not check_only else None
    return None


def _roam_is_award(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    _params: dict[str, Any],
) -> Any:
    result = session.scratch.get("roam.claim_result")
    return True if result is not None and result.scene == "item_received" else None


# ---------------------------------------------------------------------------
# Roam CustomAction handlers
# ---------------------------------------------------------------------------


def _roam_begin(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    begin_task(session, "roam")
    session.scratch["roam.taken"] = set()
    session.scratch["roam.iterations"] = 0
    session.scratch["roam.loop_done"] = False
    session.scratch["roam.last_view"] = None
    session.scratch["roam.note"] = ""
    session.scratch["roam.claim_result"] = None
    session.scratch["roam.pending_view"] = None
    session.scratch["roam.pending_button"] = None
    session.cache.invalidate()
    if session.current_index > 1:
        runner.return_home()
    session.cache.invalidate()
    session.in_warrant = False
    return True


def _pc_roam_open(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    if not session.is_pc:
        raise Manual("当前设备不是 PC 端，无法执行 PC 城中漫游入口")
    runner = session.runner
    session.cache.invalidate()
    view = runner.open_page("guide", "待办事项", GUIDE_PAGES)
    if view.scene != "guide":

        def tab(page):
            if page.pc and page.guide_header and page.scene == view.scene:
                return screens.at(page, "城中漫游", 251, 158, 25, 12)

        stable_tap(runner, view, tab, "城中漫游")
    runner.wait(1.2)
    session.cache.invalidate()
    return True


def _android_roam_open(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    if session.is_pc:
        raise Manual("当前设备不是安卓端，无法执行安卓城中漫游入口")
    runner = session.runner
    session.cache.invalidate()
    runner.open_page("guide", "待办事项", {"guide"})
    runner.wait(1.2)
    session.cache.invalidate()
    return True


def _roam_check_iteration(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    iterations = int(session.scratch.get("roam.iterations", 0))
    if iterations >= 4:
        session.scratch["roam.loop_done"] = True
        return True
    session.cache.invalidate()
    view = runner.until({"guide"}, 10, "未回到城中漫游")
    session.scratch["roam.last_view"] = view
    button = roam.target(view)
    if not button:
        session.scratch["roam.loop_done"] = True
        session.scratch["roam.pending_view"] = None
        session.scratch["roam.pending_button"] = None
    else:
        session.scratch["roam.loop_done"] = False
        session.scratch["roam.pending_view"] = view
        session.scratch["roam.pending_button"] = button
    return True


def _roam_claim_once(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    view = session.scratch["roam.pending_view"]
    button = session.scratch["roam.pending_button"]
    taken = session.scratch["roam.taken"]
    runner.wait(0.32)
    session.cache.invalidate()
    fresh = runner.observe()
    key = roam.claim_key(view, button)
    if not stable(view, button, fresh, roam.target(fresh)) or key in taken:
        raise Manual("未识别到城中漫游领取结果")
    taken.add(key)
    runner.claim_started = True
    runner.device.tap(*button.point)
    session.cache.invalidate()
    runner.log(
        "城中漫游 · " + ("领取达标任务" if not button.icon else "领取活跃度奖励")
    )
    runner.wait(2)
    result = runner.until({"guide", "item_received"}, 10, "未确认漫游领取结果")
    session.scratch["roam.claim_result"] = result
    session.scratch["roam.claim_key"] = key
    session.scratch["roam.iterations"] = int(session.scratch.get("roam.iterations", 0)) + 1
    session.cache.invalidate()
    return True


def _roam_dismiss_award(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    result = session.scratch["roam.claim_result"]
    runner.dismiss_award(result, "城中漫游", session.scratch["roam.claim_key"])
    runner.claim_started = False
    session.scratch["roam.claim_result"] = None
    session.cache.invalidate()
    return True


def _roam_clear_claim_started(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    session.runner.claim_started = False
    session.scratch["roam.claim_result"] = None
    return True


def _roam_record_note(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    view = session.scratch["roam.last_view"]
    x, y = (251, 542) if view.pc else (150, 593)
    score = screens.value(view, r"\d{1,3}", x, y, 22, 14, 0.85)
    note = "城中漫游 · " + (f"活跃度 {score}" if score else "已检查可领奖励")
    runner.log(note)
    session.scratch["roam.note"] = note
    return True


def _roam_return_home(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    session.cache.invalidate()
    session.runner.return_home()
    session.cache.invalidate()
    session.in_warrant = False
    return True


def _roam_finish(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    note = session.scratch.get("roam.note", "")
    finish_task(session, "roam", "done", note)
    return True


# ---------------------------------------------------------------------------
# Warrant CustomAction handlers
# ---------------------------------------------------------------------------


def _warrant_prepare(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    recovered_resume = bool(session.scratch.pop("warrant.recovered_resume", False))

    if (
        session.current_index > 1
        and not session.in_warrant
        and not recovered_resume
    ):
        session.cache.invalidate()
        runner.return_home()
        session.cache.invalidate()

    resumed = False
    if runner.options.claim_levels:
        if runner.level_reviewed:
            resumed = True
        else:
            _detail, sub = run_subgraph(session, context, "Warrant_ResumeLevel")
            resumed = bool(sub.get("resumed", False))
        runner.level_reviewed = False
    session.scratch["warrant.resumed"] = resumed

    tabs = list(runner.options.warrant_tabs)
    claim = runner.options.claim_warrant is True
    session.scratch["warrant.day"] = game_day.start()
    session.scratch["warrant.tabs"] = tabs
    order = list(tabs)
    pending = None
    if claim:
        pending = warrant_claim.pending_tab(runner, _claim_root(session))
        if pending in order:
            # Verify a late receipt before considering any new claims.
            order.remove(pending)
            order.insert(0, pending)
    session.scratch["warrant.pending"] = pending
    session.scratch["warrant.order"] = order
    return True


def _pc_warrant_open(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    tabs = session.scratch["warrant.tabs"]
    view = _open_warrant_entry(session, tabs, expect_pc=True)
    session.scratch["warrant.view"] = view
    return True


def _pc_warrant_switch_view(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    tabs = session.scratch["warrant.tabs"]
    view = session.scratch["warrant.view"]
    view, info = _switch_warrant_view(session, view, tabs)
    session.scratch["warrant.view"] = view
    session.scratch["warrant.info"] = info
    session.in_warrant = True
    return True


def _android_warrant_open(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    tabs = session.scratch["warrant.tabs"]
    view = _open_warrant_entry(session, tabs, expect_pc=False)
    session.scratch["warrant.view"] = view
    return True


def _android_warrant_switch_view(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    tabs = session.scratch["warrant.tabs"]
    view = session.scratch["warrant.view"]
    view, info = _switch_warrant_view(session, view, tabs)
    session.scratch["warrant.view"] = view
    session.scratch["warrant.info"] = info
    session.in_warrant = True
    return True


def _warrant_check_only(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    if runner.options.claim_warrant or runner.options.claim_levels:
        raise Manual("非仅检查模式不能进入只读检查分支")

    tabs = session.scratch["warrant.tabs"]
    day = session.scratch["warrant.day"]
    view = session.scratch["warrant.view"]
    info = session.scratch["warrant.info"]
    found: list[warrant.Mission] = []

    for idx, tab in enumerate(tabs):
        session.cache.invalidate()
        view = warrant.open_tab(runner, view, tab)
        _merge_metadata(info, warrant.metadata(view))
        rows = warrant.scan_tab(runner, view, tab)
        if "day" in tabs and day != game_day.start():
            raise Manual("行令在检查期间换日，旧进度不计入今天，请重新检查")
        found.extend(rows)
        runner.log(
            f"{warrant.TABS[tab]} · 识别 {len(rows)} 项，已领取 {sum(r.status == '已领取' for r in rows)} 项"
        )
        if idx + 1 < len(tabs):
            session.cache.invalidate()
            view = runner.observe()
            if view.scene != "warrant_log" or view.active_warrant != tab:
                raise Manual("行令页签已变化，请重新检查")

    if "day" in tabs and day != game_day.start():
        raise Manual("行令在检查期间换日，旧进度不计入今天，请重新检查")

    observed = [tab for tab in tabs if any(row.tab == tab for row in found)]
    # Emit "warrant" strictly outside exclusive(root).
    runner.emit("warrant", **info, tabs=observed, items=[asdict(t) for t in found])

    status, message = _pick_warrant_outcome(
        runner,
        info,
        found,
        claimed=0,
        bulk=False,
        reconciled=False,
        level_done=False,
        resumed=False,
        claim=False,
        claim_levels=False,
    )
    session.scratch["warrant.result"] = (status, message)
    return True


def _warrant_init_inspect(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    if not runner.options.claim_warrant and not runner.options.claim_levels:
        raise Manual("仅检查模式禁止进入领取分支")
    view = session.scratch["warrant.view"]
    tabs = session.scratch["warrant.tabs"]
    pending = session.scratch["warrant.pending"]
    claim = runner.options.claim_warrant is True

    session.scratch["warrant.found"] = []
    session.scratch["warrant.claimed"] = 0
    session.scratch["warrant.bulk"] = False
    session.scratch["warrant.reconciled"] = False
    session.scratch["warrant.tab_index"] = 0
    session.scratch["warrant.has_more_tabs"] = False
    session.scratch["warrant.bulk_done"] = False
    session.scratch["warrant.level_done"] = False
    session.scratch["warrant.try_bulk"] = bool(
        claim and not view.pc and not pending and set(tabs) == set(warrant.TABS)
    )
    return True


def _warrant_bulk_claim(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    view = session.scratch["warrant.view"]
    day = session.scratch["warrant.day"]
    claimed = 0

    def bulk(v):
        if (
            v.scene == "warrant_log"
            and warrant.exit_button(v)
            and not screens.overlay(v)
        ):
            return screens.at(v, "一键收取", 818, 664, 24, 12, 0.90)
        return None

    button = bulk(view)
    if not button:
        runner.wait(0.4)
        session.cache.invalidate()
        view = runner.observe()
        if (
            view.scene != "warrant_log"
            or not warrant.exit_button(view)
            or screens.overlay(view)
        ):
            raise Manual("未确认纪事页面，未领取")
        button = bulk(view)
    if button:
        runner.wait(0.35)
        session.cache.invalidate()
        fresh = runner.observe()
        if not stable(view, button, fresh, bulk(fresh)):
            raise Manual("行令一键收取位置已变化")
        runner.claim_started = True
        runner.device.tap(*button.point)
        session.cache.invalidate()
        runner.log("侦探行令 · 已点击纪事一键收取")
        runner.wait(2.3)
        view = runner.until(
            {"warrant_log", "item_received"}, 15, "未确认行令一键收取结果"
        )
        if view.scene == "item_received":
            # Emit "free_receipt" strictly outside exclusive(root).
            runner.dismiss_award(view, "行令一键收取", "chronicle")
            session.cache.invalidate()
            view = runner.until({"warrant_log"}, 12, "未返回纪事")
        if bulk(view):
            raise Manual("行令一键收取结果未确认，未重复提交")
        runner.claim_started = False
        claimed = 1

    info = warrant.metadata(view)
    visible = warrant.missions(view)
    if not any(row.status == "可领取" for row in visible):
        if runner.daily_stage and not daily.progress(visible):
            session.cache.invalidate()
            view = warrant.open_tab(runner, view, "day")
            visible = warrant.scan_tab(runner, view, "day")
        if day != game_day.start():
            raise Manual("行令已换日，请重新检查")
        runner.log("纪事一键收取完成" if claimed else "纪事暂无一键收取奖励")
        session.scratch["warrant.view"] = view
        session.scratch["warrant.info"] = info
        session.scratch["warrant.found"] = visible
        session.scratch["warrant.claimed"] = claimed
        session.scratch["warrant.bulk"] = True
        session.scratch["warrant.reconciled"] = False
        session.scratch["warrant.bulk_done"] = True
        session.cache.invalidate()
        return True

    if claimed:
        raise Manual("纪事仍显示可领取，未重复提交")
    runner.log("纪事有可领取项，但一键收取未识别，核对任务明细")
    session.scratch["warrant.view"] = view
    session.scratch["warrant.bulk_done"] = False
    session.cache.invalidate()
    return True


def _warrant_check_tab_loop(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    order = session.scratch["warrant.order"]
    tabs = session.scratch["warrant.tabs"]
    tab_index = int(session.scratch.get("warrant.tab_index", 0))
    if tab_index < len(order):
        session.scratch["warrant.has_more_tabs"] = True
        return True

    session.scratch["warrant.has_more_tabs"] = False
    day = session.scratch["warrant.day"]
    if "day" in tabs and day != game_day.start():
        raise Manual("行令在检查期间换日，旧进度不计入今天，请重新检查")
    found = session.scratch["warrant.found"]
    if order != list(tabs):
        found.sort(key=lambda r: tabs.index(r.tab))
    pending = session.scratch["warrant.pending"]
    session.scratch["warrant.reconciled"] = bool(
        pending is not None and pending in order
    )
    return True


def _warrant_process_tab(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    order = session.scratch["warrant.order"]
    tabs = session.scratch["warrant.tabs"]
    tab_index = int(session.scratch["warrant.tab_index"])
    tab = order[tab_index]
    view = session.scratch["warrant.view"]
    info = session.scratch["warrant.info"]
    day = session.scratch["warrant.day"]
    pending = session.scratch["warrant.pending"]
    claim = runner.options.claim_warrant is True

    session.cache.invalidate()
    view = warrant.open_tab(runner, view, tab)
    _merge_metadata(info, warrant.metadata(view))
    rows = warrant.scan_tab(runner, view, tab)
    if "day" in tabs and day != game_day.start():
        raise Manual("行令在检查期间换日，旧进度不计入今天，请重新检查")
    if claim and (tab == pending or any(row.status == "可领取" for row in rows)):
        rows, info, count = warrant_claim.collect(
            runner, rows, info, root=_claim_root(session)
        )
        session.scratch["warrant.claimed"] = (
            int(session.scratch.get("warrant.claimed", 0)) + count
        )
    session.scratch["warrant.found"].extend(rows)
    runner.log(
        f"{warrant.TABS[tab]} · 识别 {len(rows)} 项，已领取 {sum(r.status == '已领取' for r in rows)} 项"
    )
    if tab_index + 1 < len(order):
        session.cache.invalidate()
        view = runner.observe()
        if view.scene != "warrant_log" or view.active_warrant != tab:
            raise Manual("行令页签已变化，请重新检查")
    session.scratch["warrant.view"] = view
    session.scratch["warrant.info"] = info
    session.scratch["warrant.tab_index"] = tab_index + 1
    session.cache.invalidate()
    return True


def _warrant_emit_report(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    tabs = session.scratch["warrant.tabs"]
    info = session.scratch["warrant.info"]
    found = session.scratch["warrant.found"]
    observed = [tab for tab in tabs if any(row.tab == tab for row in found)]
    # CRITICAL: emit "warrant" strictly OUTSIDE exclusive(session.root) so
    # __main__.py:notify can acquire exclusive(USER) without deadlock.
    runner.emit("warrant", **info, tabs=observed, items=[asdict(t) for t in found])
    session.scratch["warrant.want_levels"] = bool(
        runner.options.claim_levels is True
    )
    return True


def _warrant_level_rewards(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    info = session.scratch["warrant.info"]
    session.cache.invalidate()
    # Collect the reward and close its popup without opening item details.
    level_done = warrant_rewards.run(runner, info, root=_rewards_root(session))
    session.scratch["warrant.level_done"] = bool(level_done)
    session.cache.invalidate()
    return True


def _warrant_finalize(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    status, message = _pick_warrant_outcome(
        runner,
        session.scratch["warrant.info"],
        session.scratch.get("warrant.found", []),
        claimed=int(session.scratch.get("warrant.claimed", 0)),
        bulk=bool(session.scratch.get("warrant.bulk", False)),
        reconciled=bool(session.scratch.get("warrant.reconciled", False)),
        level_done=bool(session.scratch.get("warrant.level_done", False)),
        resumed=bool(session.scratch.get("warrant.resumed", False)),
        claim=runner.options.claim_warrant is True,
        claim_levels=runner.options.claim_levels is True,
    )
    session.scratch["warrant.result"] = (status, message)
    return True


# ---------------------------------------------------------------------------
# Reusable sub-graph CustomAction handlers
# ---------------------------------------------------------------------------


def _warrant_resume_level(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    previous_task = runner.task
    session.cache.invalidate()
    try:
        runner.task = "warrant"
        resumed = bool(warrant_rewards.resume(runner, _rewards_root(session)))
    finally:
        runner.task = previous_task
    session.cache.invalidate()
    session.subgraph_result.update(
        status="done",
        resumed=resumed,
        message="已核对上次行录等级奖励" if resumed else "无需核对上次行录等级奖励",
    )
    return True


def _warrant_scan_day_init(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    session.clear_scratch("warrant_scanday.")
    session.scratch["warrant_scanday.day"] = game_day.start()
    return True


def _warrant_scan_day_open(
    session: PipelineSession,
    _context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    expect_pc = argv.node_name.startswith("PC_")
    view = _open_warrant_entry(session, ["day"], expect_pc=expect_pc)
    view, info = _switch_warrant_view(session, view, ["day"])
    session.scratch["warrant_scanday.view"] = view
    session.scratch["warrant_scanday.info"] = info
    return True


def _warrant_scan_day_read(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    day = session.scratch["warrant_scanday.day"]
    view = session.scratch["warrant_scanday.view"]
    info = session.scratch["warrant_scanday.info"]

    session.cache.invalidate()
    view = warrant.open_tab(runner, view, "day")
    _merge_metadata(info, warrant.metadata(view))
    rows = warrant.scan_tab(runner, view, "day")
    if day != game_day.start():
        raise Manual("行令在检查期间换日，旧进度不计入今天，请重新检查")
    runner.log(
        f"{warrant.TABS['day']} · 识别 {len(rows)} 项，已领取 {sum(r.status == '已领取' for r in rows)} 项"
    )
    inspection = warrant.Inspection(info, rows, 0, False)
    session.in_warrant = bool(
        runner.last_state is not None and runner.last_state.key == "warrant_log"
    )
    session.subgraph_result.update(
        status="done",
        inspection=inspection,
        info=info,
        rows=rows,
        progress=daily.progress(rows),
        day=day,
    )
    session.cache.invalidate()
    return True


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def register(registry: CallbackRegistry) -> None:
    registry.register_recognition("Warrant_ModeCheck", _warrant_mode_check)
    registry.register_recognition("Warrant_RoamIsAward", _roam_is_award)

    registry.register_action("Warrant_RoamBegin", _roam_begin)
    registry.register_action("Warrant_PC_RoamOpen", _pc_roam_open)
    registry.register_action("Warrant_Android_RoamOpen", _android_roam_open)
    registry.register_action("Warrant_RoamCheckIteration", _roam_check_iteration)
    registry.register_action("Warrant_RoamClaimOnce", _roam_claim_once)
    registry.register_action("Warrant_RoamDismissAward", _roam_dismiss_award)
    registry.register_action(
        "Warrant_RoamClearClaimStarted", _roam_clear_claim_started
    )
    registry.register_action("Warrant_RoamRecordNote", _roam_record_note)
    registry.register_action("Warrant_RoamReturnHome", _roam_return_home)
    registry.register_action("Warrant_RoamFinish", _roam_finish)

    registry.register_action("Warrant_Prepare", _warrant_prepare)
    registry.register_action("Warrant_PC_Open", _pc_warrant_open)
    registry.register_action("Warrant_PC_SwitchView", _pc_warrant_switch_view)
    registry.register_action("Warrant_Android_Open", _android_warrant_open)
    registry.register_action("Warrant_Android_SwitchView", _android_warrant_switch_view)
    registry.register_action("Warrant_CheckOnly", _warrant_check_only)
    registry.register_action("Warrant_InitInspect", _warrant_init_inspect)
    registry.register_action("Warrant_BulkClaim", _warrant_bulk_claim)
    registry.register_action("Warrant_CheckTabLoop", _warrant_check_tab_loop)
    registry.register_action("Warrant_ProcessTab", _warrant_process_tab)
    registry.register_action("Warrant_EmitReport", _warrant_emit_report)
    registry.register_action("Warrant_LevelRewards", _warrant_level_rewards)
    registry.register_action("Warrant_Finalize", _warrant_finalize)

    registry.register_action("Warrant_ResumeLevel", _warrant_resume_level)
    registry.register_action("Warrant_ScanDayInit", _warrant_scan_day_init)
    registry.register_action("Warrant_ScanDayOpen", _warrant_scan_day_open)
    registry.register_action("Warrant_ScanDayRead", _warrant_scan_day_read)
