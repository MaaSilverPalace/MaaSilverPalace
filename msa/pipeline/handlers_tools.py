"""MaaFramework pipeline handlers for standalone tools: practice lesson, growth, locate."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from .. import gift_profile, growth, mission, practice, warrant
from ..flow import Manual
from ..probes import settled_list_frame
from ..states import State
from .actions import CallbackRegistry
from .context import PipelineSession

# ---------------------------------------------------------------------------
# Practice Lesson (practice_lesson.json)
# ---------------------------------------------------------------------------


def _practice_lesson_begin(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    runner.task = "practice"
    runner.emit("task", task="practice", status="running", message="正在核对战斗画面")
    raw_settings = session.request.get("practice")
    if raw_settings is None:
        settings = practice.Practice()
    elif isinstance(raw_settings, dict):
        settings = practice.Practice.parse(raw_settings)
    else:
        settings = raw_settings
    session.clear_scratch("practice.")
    session.scratch["practice.settings"] = settings
    session.scratch["practice.sent"] = 0
    return True


def _practice_lesson_ready(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    _params: dict[str, Any],
) -> Any:
    view, state = session.cache.observe(session.runner, raise_manual=False)
    if (
        state.key != "practice"
        or not practice.target(view)
        or not any(
            "角色教学" in h.text
            and "侦探" in h.text
            and h.score >= 0.80
            and h.point[0] < 300
            and 190 < h.point[1] < 247
            for h in view.hits
        )
        or not any(
            h.text == "短按"
            and h.score >= 0.8
            and 310 <= h.point[0] <= 1120
            and 18 <= h.point[1] <= 83
            for h in view.hits
        )
    ):
        return None
    return True


def _practice_lesson_run(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    settings = session.scratch["practice.settings"]
    runner.report(State("practice_active", "侦探教学 · 普攻短按"))
    last_start = None
    sent = 0
    budget = runner.clock() + 12
    for _ in range(settings.presses):
        if last_start is not None:
            # No catch-up presses when the renderer or transport was slow.
            runner.wait(
                max(0, last_start + settings.interval_ms / 1000 - runner.clock())
            )
        before = runner.clock()
        session.cache.invalidate()
        image = runner.device.screenshot()
        point = practice.target(practice.local_view(runner.vision, image))
        if not point:
            break
        if runner.clock() - before > 0.8 or runner.clock() > budget:
            raise Manual(f"练习画面变化或截图超时，已停止 · 短按 {sent} 次")
        runner.wait(0)
        last_start = before
        session.cache.invalidate()
        runner.device.short_press(*point, settings.hold_ms)
        sent += 1
        runner.log(f"普攻短按 {sent}/{settings.presses} · {settings.hold_ms} 毫秒")
    session.scratch["practice.sent"] = sent
    # Read the next instruction once, without resuming or switching exercises.
    runner.wait(1.4)
    session.cache.invalidate()
    return True


def _practice_lesson_final(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    _view, state = session.cache.observe(session.runner, raise_manual=False)
    expect = params.get("expect")
    sent = session.scratch.get("practice.sent", 0)
    settings = session.scratch["practice.settings"]
    if expect == "practice_hold":
        return True if state.key == "practice_hold" else None
    if expect == "practice_complete":
        return True if sent >= settings.presses and state.key == "practice" else None
    return None


def _practice_lesson_set_result(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    kind = params["kind"]
    sent = session.scratch.get("practice.sent", 0)
    if kind == "invalid":
        result = ("manual", "请先进入侦探定制训练的普攻短按教学，核对三个图标模板")
    elif kind == "passed":
        result = ("done", f"普攻教学已通过 · 短按 {sent} 次，已停在蓄力教学")
    elif kind == "still_active":
        result = ("done", f"已发送 {sent} 次短按 · 仍在普攻教学")
    else:
        result = ("manual", f"练习画面已变化，已停止 · 短按 {sent} 次")
    session.scratch["practice.result"] = result
    return True


def _practice_lesson_done(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    status, message = session.scratch["practice.result"]
    session.record_task("practice", status, message)
    session.runner.emit("task", task="practice", status=status, message=message)
    return True


# ---------------------------------------------------------------------------
# Growth Read-Only Scan (growth.json)
# ---------------------------------------------------------------------------


def _growth_begin(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    session.clear_scratch("growth.")
    session.scratch["growth.target"] = ""
    session.scratch["growth.energy"] = ""
    session.scratch["growth.sources"] = {}
    return True


def _growth_page_check(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    _params: dict[str, Any],
) -> Any:
    view, state = session.cache.observe(session.runner, raise_manual=True)
    frame = growth.growth_view(view)
    target = session.scratch.get("growth.target", "")
    if not frame or state.key != "growth" or (target and target != frame.name):
        return None
    energy = state.amount.removeprefix("精力 ") or session.scratch.get(
        "growth.energy", ""
    )
    session.scratch["growth.energy"] = energy
    session.scratch["growth.page"] = frame
    return True


def _growth_record_target(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    frame = session.scratch["growth.page"]
    session.scratch["growth.target"] = frame.name
    session.runner.log(f"正在核对{frame.name}的培养来源")
    return True


def _growth_fail(
    _session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    raise Manual(
        params.get("message", "请打开「待办事项 → 历练 → 培养目标」，并保持同一角色")
    )


def _growth_read(session: PipelineSession, image=None) -> growth.GoalView:
    runner = session.runner
    session.cache.invalidate()
    view = runner.observe(image=image)
    frame = growth.growth_view(view)
    target = session.scratch.get("growth.target", "")
    if (
        not frame
        or runner.last_state.key != "growth"
        or (target and target != frame.name)
    ):
        raise Manual("请打开「待办事项 → 历练 → 培养目标」，并保持同一角色")
    energy = runner.last_state.amount.removeprefix("精力 ") or session.scratch.get(
        "growth.energy", ""
    )
    session.scratch["growth.energy"] = energy
    return frame


def _growth_move(
    session: PipelineSession, page: growth.GoalView, up: bool
) -> growth.GoalView:
    runner = session.runner
    guard = _growth_read(session)
    if not growth.same_page(page, guard):
        # A return swipe can coast for more than a second in MuMu.
        # Permit settling within the same rows, never a different page.
        runner.wait(0.42)
        if [r.name for r in page.rows] != [
            r.name for r in guard.rows
        ] or not growth.same_page(guard, _growth_read(session)):
            raise Manual("培养清单发生变化，已停止滚动")
    session.cache.invalidate()
    runner.device.scroll_growth(up)
    image = settled_list_frame(runner, growth._list_still, 1.15 if up else 1.65)
    return _growth_read(session, image)


def _growth_rewind(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    page = session.scratch["growth.page"]
    for _ in range(7):
        if page.top:
            session.scratch["growth.page"] = page
            return True
        fresh = _growth_move(session, page, False)
        if growth.same_page(page, fresh):
            session.scratch["growth.page"] = fresh
            return True
        page = fresh
    raise Manual("未能确认培养清单顶部，请手动检查")


def _growth_scan_pages(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    target = session.scratch["growth.target"]
    page = session.scratch["growth.page"]
    sources: dict[str, growth.Source] = {}
    conflicts: set[str] = set()
    fresh = page
    for _ in range(9):
        for row in page.rows:
            key = row.name
            old = sources.get(key)
            if old and old.cost and row.cost and old.cost != row.cost:
                conflicts.add(key)
            if (
                not old
                or (row.cost and not old.cost)
                or (row.weekly and not old.weekly)
            ):
                sources[key] = row
        runner.log(f"培养目标 · {target} · 已识别 {len(sources)} 个来源")
        fresh = _growth_move(session, page, True)
        if growth.same_page(page, fresh):
            break
        page = fresh
    else:
        raise Manual("培养来源过多，未能确认清单末尾")
    if not sources or conflicts:
        raise Manual("未读到可靠的培养来源，请检查清单")
    session.scratch["growth.sources"] = sources
    session.scratch["growth.page"] = fresh
    return True


def _growth_emit_result(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    target = session.scratch["growth.target"]
    energy = session.scratch.get("growth.energy", "")
    sources: dict[str, growth.Source] = session.scratch["growth.sources"]
    session.runner.emit(
        "growth",
        name=target,
        energy=energy,
        sources=[asdict(r) for r in sources.values()],
    )
    session.record_task("growth", "done", f"已识别 {len(sources)} 个培养来源")
    return True


# ---------------------------------------------------------------------------
# Locate Navigation (locate.json)
# ---------------------------------------------------------------------------


def _locate_validate(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    session.clear_scratch("locate.")
    row, goal = mission.resolve(session.request.get("mission"))
    runner.task = "locate"
    if not runner.device.foreground():
        raise Manual("请先将游戏切换到前台")
    runner.log("正在查找 · " + row.name)
    session.scratch["locate.row"] = row
    session.scratch["locate.goal"] = goal
    return True


def _locate_open_warrant(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    row = session.scratch["locate.row"]
    session.cache.invalidate()
    view, _ = warrant.open_warrant(runner, [row.tab])
    view = warrant.open_tab(runner, view, row.tab)
    session.scratch["locate.view"] = view
    return True


def _locate_find_target(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    view = session.scratch["locate.view"]
    row = session.scratch["locate.row"]
    pages = (
        (view,)
        if any(m.name == row.name for m in warrant.missions(view))
        else warrant.walk_tab(runner, view, row.tab)
    )
    for current in pages:
        if not any(m.name == row.name for m in warrant.missions(current)):
            continue
        point = mission.confirm_target(runner, current, row)
        session.cache.invalidate()
        runner.device.tap(*point)
        runner.log("已点击该行「前往」，正在核对目标页面")
        session.scratch["locate.deadline"] = runner.clock() + max(
            18, runner.timing.page_seconds
        )
        return True
    raise Manual("没有找到所选任务，请重新检查行令")


def _locate_goal_match(
    session: PipelineSession,
    _context: Context,
    _argv: CustomRecognition.AnalyzeArg,
    params: dict[str, Any],
) -> Any:
    expect = params.get("expect")
    runner = session.runner
    goal = session.scratch["locate.goal"]
    accepted = (goal, "gift_locked") if goal == "profile_gift" else (goal,)
    view, state = session.cache.observe(
        runner,
        accepted_entrances=accepted,
        raise_manual=False,
    )
    if expect == "blocked":
        if state.mode == "manual":
            session.scratch["locate.block_message"] = (
                state.label + "，请在游戏中手动处理"
            )
            return True
        if state.key == "login_pending":
            since = session.scratch.get("locate.login_since")
            if since is None:
                session.scratch["locate.login_since"] = runner.clock()
            elif runner.clock() - since >= 12:
                session.scratch["locate.block_message"] = (
                    "等待登录，请在模拟器内完成登录"
                )
                return True
        else:
            session.scratch.pop("locate.login_since", None)
        return None
    if expect == "gift_locked":
        if (
            goal == "profile_gift"
            and state.mode == "ready"
            and view.scene == "gift_locked"
        ):
            session.scratch["locate.arrived"] = view
            return True
        return None
    if expect == "materials_craft":
        if (
            goal == "materials_craft"
            and state.mode == "ready"
            and view.scene == "materials_craft"
        ):
            session.scratch["locate.arrived"] = view
            return True
        return None
    if expect == "goal":
        if state.mode == "ready" and view.scene == goal:
            session.scratch["locate.arrived"] = view
            return True
        return None
    if expect == "timeout":
        deadline = session.scratch.get("locate.deadline")
        if deadline is not None and runner.clock() > deadline:
            return True
        return None
    return None


def _locate_handle_blocked(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    raise Manual(session.scratch.get("locate.block_message", "游戏画面需手动处理"))


def _locate_handle_locked(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    arrived = session.scratch["locate.arrived"]
    session.cache.invalidate()
    gift_profile.stop_locked(session.runner, arrived, leave=True)
    return True


def _locate_confirm_craft(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    goal = session.scratch["locate.goal"]
    # The recipe icon and slider arrive after the title during the transition.
    for _ in range(2):
        if runner.last_state and "可合成" in runner.last_state.amount:
            break
        runner.wait(0.45)
        session.cache.invalidate()
        if runner.observe().scene != goal or runner.last_state.mode != "ready":
            raise Manual("材料页面已变化，请手动核对配方")
    return True


def _locate_timeout(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    summary = session.runner.last_state.summary if session.runner.last_state else ""
    raise Manual("未确认目标页面，请在游戏内查看，不会重复点击。当前状态 · " + summary)


def _locate_done(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    summary = session.runner.last_state.summary if session.runner.last_state else ""
    session.runner.log("已定位 · " + summary)
    session.record_task("locate", "done", summary)
    return True


def register(registry: CallbackRegistry) -> None:
    # Practice lesson
    registry.register_recognition("MSA_PracticeLessonReady", _practice_lesson_ready)
    registry.register_recognition("MSA_PracticeLessonFinal", _practice_lesson_final)
    registry.register_action("MSA_PracticeLessonBegin", _practice_lesson_begin)
    registry.register_action("MSA_PracticeLessonRun", _practice_lesson_run)
    registry.register_action("MSA_PracticeLessonSetResult", _practice_lesson_set_result)
    registry.register_action("MSA_PracticeLessonDone", _practice_lesson_done)

    # Growth read-only scan
    registry.register_recognition("MSA_GrowthPageCheck", _growth_page_check)
    registry.register_action("MSA_GrowthBegin", _growth_begin)
    registry.register_action("MSA_GrowthRecordTarget", _growth_record_target)
    registry.register_action("MSA_GrowthRewind", _growth_rewind)
    registry.register_action("MSA_GrowthScanPages", _growth_scan_pages)
    registry.register_action("MSA_GrowthEmitResult", _growth_emit_result)
    registry.register_action("MSA_GrowthFail", _growth_fail)

    # Locate navigation
    registry.register_recognition("MSA_LocateGoalMatch", _locate_goal_match)
    registry.register_action("MSA_LocateValidate", _locate_validate)
    registry.register_action("MSA_LocateOpenWarrant", _locate_open_warrant)
    registry.register_action("MSA_LocateFindTarget", _locate_find_target)
    registry.register_action("MSA_LocateHandleBlocked", _locate_handle_blocked)
    registry.register_action("MSA_LocateHandleLocked", _locate_handle_locked)
    registry.register_action("MSA_LocateConfirmCraft", _locate_confirm_craft)
    registry.register_action("MSA_LocateTimeout", _locate_timeout)
    registry.register_action("MSA_LocateDone", _locate_done)
