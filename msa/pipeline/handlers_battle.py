"""MaaFramework Pipeline handlers for battle (`fight_*`, `daily_single`, `stage_single`),
battle navigation sub-graphs (`Battle_Nav_Locate`), and practice (`locate` / `refill`).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from .. import (
    combat,
    combat_nav,
    daily,
    energy,
    farming,
    game_day,
    route,
    warrant,
)
from .. import screens as s
from ..dungeons import energy_cost
from ..flow import GUIDE_PAGES, Manual
from ..ledger import Ledger
from ..states import identify
from .actions import CallbackRegistry, begin_task, finish_task, run_subgraph, set_next
from .context import PipelineSession


def _battle_start(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    begin_task(session, "battle", checking_daily=False)
    recovered_resume = bool(session.scratch.pop("battle.recovered_resume", False))
    if session.current_index > 1 and not recovered_resume:
        session.runner.return_home()
        session.cache.invalidate()
    return True


def _battle_plan(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    settings = (
        session.battle if session.battle is not None else session.request.get("battle")
    )

    if getattr(runner, "daily_stage", None) is not None:
        daily._terms(runner, settings, runner.daily_stage)
        runner.log("行令日常 · 先检查当日纪事，已消耗精力时跳过战斗")
        start = game_day.start()
        found = daily.progress(warrant.inspect(runner, ["day"]).rows)
        session.cache.invalidate()
        session.in_warrant = bool(
            runner.last_state and runner.last_state.key == "warrant_log"
        )
        if not found or not daily._complete(found[daily.LOGIN]) or start != game_day.start():
            session.scratch["battle.result"] = (
                "manual",
                "未核对到本日全部纪事和登录进度，未进本",
            )
            set_next(context, argv.node_name, ["Battle_Plan_ShortCircuit"])
            return True
        if daily._complete(found[daily.ENERGY]):
            session.scratch["battle.result"] = (
                "satisfied",
                "消耗任意精力已达标，无需战斗",
            )
            set_next(context, argv.node_name, ["Battle_Plan_ShortCircuit"])
            return True
        if found[daily.ENERGY].progress != "0/1":
            session.scratch["battle.result"] = (
                "manual",
                "精力纪事进度不明确，未进本",
            )
            set_next(context, argv.node_name, ["Battle_Plan_ShortCircuit"])
            return True

        runner.daily_window = start
        runner.expected_name = runner.daily_stage
        runner.battle_budget = 30
        runner.round_cost = 0
        try:
            daily.authorize(
                runner, settings, Ledger(runner.serial, runner.emit, session.root)
            )
        except farming.LimitReached as exc:
            session.scratch["battle.result"] = ("quota", str(exc))
            set_next(context, argv.node_name, ["Battle_Plan_ShortCircuit"])
            return True

        runner.log(
            f"消耗任意精力 0/1 · {runner.daily_stage} · 单倍 1 局 · 预留 {settings.reserve}"
        )
        runner.return_home()
        session.cache.invalidate()
        session.in_warrant = bool(
            runner.last_state and runner.last_state.key == "warrant_log"
        )
        session.scratch.update(
            {
                "battle.mode": "daily_single",
                "battle.settings": settings,
                "battle.route": [runner.daily_stage],
                "battle.targets": None,
                "battle.unit": 30,
                "battle.start_budget": 30,
                "battle.limit": 1,
                "battle.next_round": 1,
                "battle.last_message": "",
            }
        )
        set_next(context, argv.node_name, ["Battle_Plan_Ready"])
        return True

    single = getattr(runner, "single_stage", None)
    try:
        book = Ledger(runner.serial, runner.emit, session.root)
        if single is not None:
            farming.stage_allowance(book, runner.farm_revision, single)
            targets = None
        else:
            targets = farming.read_plan(book, runner.farm_revision)
    except farming.LimitReached as exc:
        session.scratch["battle.result"] = ("quota", str(exc))
        set_next(context, argv.node_name, ["Battle_Plan_ShortCircuit"])
        return True

    queue = {name: goal.remaining for name, goal in (targets or {}).items()}
    stage_route = (
        [single] if single is not None else farming.sequence(queue, settings.rounds)
    )
    approved = getattr(runner, "farm_targets", None)
    if (
        stage_route
        and hasattr(runner, "farm_targets")
        and approved is None
        and any(name != s.DRILL for name in stage_route)
    ):
        raise Manual("请重新打开新版助手并确认刷本顺序")
    if approved is not None and approved != stage_route:
        raise Manual("刷本计划或进度已变更，请重新确认")
    if stage_route:
        settings = replace(settings, rounds=len(stage_route))
    unit = energy.minimum(settings)
    start_budget = energy.budget(
        settings, sum(energy_cost(name) == 60 for name in stage_route)
    )
    runner.battle_budget = start_budget
    limit = min(settings.rounds, start_budget // unit)
    if limit < 1:
        session.scratch["battle.result"] = ("done", "已完成 0 局 · 合计 0 精力 · ")
        set_next(context, argv.node_name, ["Battle_Plan_ShortCircuit"])
        return True

    session.scratch.update(
        {
            "battle.mode": "stage_single" if single is not None else "farm",
            "battle.settings": settings,
            "battle.route": stage_route,
            "battle.targets": targets,
            "battle.unit": unit,
            "battle.start_budget": start_budget,
            "battle.limit": limit,
            "battle.next_round": 1,
            "battle.last_message": "",
        }
    )
    set_next(context, argv.node_name, ["Battle_Plan_Ready"])
    return True


def _run_nav_locate(
    session: PipelineSession,
    context: Context,
    *,
    tier: int,
    settings: Any = None,
) -> str:
    """Invoke synchronous `Battle_Nav_Locate` sub-graph without acquiring exclusive(root)."""
    session.scratch["battle_nav.tier"] = tier
    session.scratch["battle_nav.settings"] = settings
    session.scratch["battle_nav.view"] = None
    try:
        _detail, sub = run_subgraph(session, context, "Battle_Nav_Locate")
    finally:
        session.clear_scratch("battle_nav.")
        session.cache.invalidate()

    status = sub.get("status")
    message = sub.get("message", "")
    if status == "done":
        return message
    if status == "insufficient":
        raise energy.Insufficient(message)
    if status == "quota":
        raise farming.LimitReached(message)
    raise Manual(message or "未完成副本定位")


def _battle_round(
    session: PipelineSession,
    context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    mode = session.scratch["battle.mode"]
    base_settings = session.scratch["battle.settings"]
    stage_route = session.scratch["battle.route"]
    targets = session.scratch["battle.targets"]
    limit = session.scratch["battle.limit"]
    number = session.scratch["battle.next_round"]

    if not 1 <= number <= limit or number != session.scratch.get("battle.started", 0) + 1:
        raise Manual("战斗局数异常或重复进入同一局，已停止")
    session.scratch["battle.started"] = number
    runner.wait(0)
    if mode == "daily_single":
        runner.round_number = 1
        runner.repeat_stage = False
        runner.same_next = False
        current_settings = base_settings
    else:
        runner.round_number = number
        runner.expected_name = stage_route[number - 1] if stage_route else s.DRILL
        runner.repeat_stage = number > 1 and runner.expected_name == runner.battle_name
        runner.same_next = number < limit and (
            not stage_route or stage_route[number] == runner.expected_name
        )
        current_settings = (
            targets[runner.expected_name].apply(base_settings)
            if targets
            else base_settings
        )
        runner.round_cost = 0
        runner.emit(
            "task",
            task="battle",
            status="running",
            message=(
                f"{runner.expected_name} · {s.TIERS[current_settings.tier]}"
                f" · 剩余预算 {runner.battle_budget} 精力"
            ),
        )

    try:
        message, after = combat.once(runner, current_settings, session.root)
    except combat.Defeated as exc:
        if mode == "daily_single":
            outcome = {"status": "failed", "message": f"行令日常 · {exc} · 不重试"}
        else:
            outcome = {
                "status": "failed",
                "message": f"{exc} · 已停止后续战斗",
            }
    except farming.LimitReached as exc:
        if mode == "daily_single":
            outcome = {"status": "quota", "message": str(exc)}
        else:
            outcome = {
                "status": "done" if number > 1 else "quota",
                "message": f"已完成 {number - 1} 局 · {exc}",
            }
    except energy.Insufficient as exc:
        if mode == "daily_single":
            outcome = {"status": "limited", "message": str(exc)}
        else:
            outcome = {
                "status": "done" if number > 1 else "limited",
                "message": f"已完成 {number - 1} 局 · {exc}",
            }
    else:
        outcome = {"status": "ok", "message": message, "after": after}
    finally:
        session.cache.invalidate()

    session.scratch["battle.round_outcome"] = outcome
    return True


def _battle_check(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    mode = session.scratch["battle.mode"]
    outcome = session.scratch["battle.round_outcome"]
    settings = session.scratch["battle.settings"]
    stage_route = session.scratch["battle.route"]
    unit = session.scratch["battle.unit"]
    start_budget = session.scratch["battle.start_budget"]
    limit = session.scratch["battle.limit"]
    number = session.scratch["battle.next_round"]

    if outcome["status"] != "ok":
        session.scratch["battle.result"] = (outcome["status"], outcome["message"])
        set_next(context, argv.node_name, ["Battle_Done"])
        return True

    last = outcome["message"]
    after = outcome["after"]

    if mode == "daily_single":
        if runner.round_cost != 30:
            raise Manual("未核实行令日常的单倍结算，请核对记录")
        runner.battle_budget = 0
        session.scratch["battle.result"] = (
            "done",
            f"单倍 1 局 · 消耗 30 精力 · {last}",
        )
        set_next(context, argv.node_name, ["Battle_Done"])
        return True

    price = runner.round_cost
    if price not in (30, 60) or price > runner.battle_budget:
        raise Manual("未核实本局标价，停止下一局")
    runner.battle_budget -= price
    runner.log(last)
    session.scratch["battle.last_message"] = last

    if number == limit:
        session.scratch["battle.result"] = (
            "done",
            f"已完成 {limit} 局 · 合计 {start_budget - runner.battle_budget} 精力 · {last}",
        )
        set_next(context, argv.node_name, ["Battle_Done"])
        return True

    if (
        stage_route
        and stage_route[number] != runner.battle_name
        and getattr(runner, "last_state", None)
        and runner.last_state.key == "battle_stage"
    ):
        combat_nav.close_difficulty(runner)
        session.cache.invalidate()

    current = energy.balance(after)
    if runner.battle_budget < unit:
        session.scratch["battle.result"] = (
            "done",
            f"已完成 {number} 局 · 消耗 {start_budget - runner.battle_budget} 精力，已达预算上限",
        )
        set_next(context, argv.node_name, ["Battle_Done"])
        return True

    if not energy.choose(
        settings, current, runner.battle_budget
    ) and not energy.can_restore(
        settings, current, runner.battle_budget, runner.stabilizer_used
    ):
        session.scratch["battle.result"] = (
            "done",
            f"已完成 {number} 局 · 预计剩余精力 {after}，已达到预留限制",
        )
        set_next(context, argv.node_name, ["Battle_Done"])
        return True

    session.scratch["battle.next_round"] = number + 1
    set_next(context, argv.node_name, ["Battle_Round"])
    return True


def _battle_done(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    if getattr(runner, "daily_stage", None) is not None:
        session.in_warrant = bool(
            runner.last_state and runner.last_state.key == "warrant_log"
        )
    if (
        session.current_index + 1 < len(session.queue)
        and getattr(runner, "last_state", None)
        and runner.last_state.key == "battle_stage"
    ):
        combat_nav.close_difficulty(runner)
        session.cache.invalidate()
    finish_task(session, "battle")
    return True


# ---------------------------------------------------------------------------
# Battle Navigation Sub-graph: Battle_Nav_Locate (PC_* / Android_* isolated)
# ---------------------------------------------------------------------------


def _run_nav_step(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    fn: Callable[[], str | None],
) -> bool:
    """Execute one navigation node, capturing business stops cleanly for subgraph callers."""
    try:
        next_node = fn()
    except energy.Insufficient as exc:
        session.subgraph_result.update(status="insufficient", message=str(exc))
        set_next(context, argv.node_name, ["Battle_Nav_Done"])
        return True
    except farming.LimitReached as exc:
        session.subgraph_result.update(status="quota", message=str(exc))
        set_next(context, argv.node_name, ["Battle_Nav_Done"])
        return True
    except Manual as exc:
        session.subgraph_result.update(status="manual", message=str(exc))
        set_next(context, argv.node_name, ["Battle_Nav_Done"])
        return True
    finally:
        session.cache.invalidate()

    if next_node:
        set_next(context, argv.node_name, [next_node])
    return True


def _pick_nav_next(
    view: Any,
    target: str,
    platform: str,
    *,
    allow_landmark: bool,
    allow_open_gate: bool,
    allow_training: bool,
    allow_map: bool,
) -> str:
    if (
        allow_landmark
        and view.scene == "home"
        and not combat_nav.open_gate(view)
        and view.single("menu")
        and not s.overlay(view)
        and route.landmark(view, target)
    ):
        return f"{platform}_Battle_Nav_Landmark"
    if allow_open_gate and view.scene == "home" and combat_nav.open_gate(view):
        return f"{platform}_Battle_Nav_OpenGate"
    if allow_training and (view.scene in GUIDE_PAGES or view.scene == "home"):
        return f"{platform}_Battle_Nav_Training"
    if allow_map and view.scene == "battle_map":
        return f"{platform}_Battle_Nav_Map"
    return "Battle_Nav_Tier"


def _battle_nav_route(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    target = "PC_Battle_Nav" if session.is_pc else "Android_Battle_Nav"
    set_next(context, argv.node_name, [target])
    return True


def _battle_nav_inspect(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    platform = params["platform"]
    runner = session.runner
    target = runner.battle_name

    def step() -> str:
        view = combat.read(runner)
        session.scratch["battle_nav.view"] = view
        if getattr(runner, "repeat_stage", False):
            return f"{platform}_Battle_Nav_LocalStage"
        return _pick_nav_next(
            view,
            target,
            platform,
            allow_landmark=True,
            allow_open_gate=True,
            allow_training=True,
            allow_map=True,
        )

    return _run_nav_step(session, context, argv, step)


def _battle_nav_local_stage(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    platform = params["platform"]
    runner = session.runner
    target = runner.battle_name

    def step() -> str:
        view = session.scratch["battle_nav.view"]
        if view.scene in GUIDE_PAGES:
            runner.return_home(view)
            view = combat_nav.wait_for(runner, {"home", "menu"}, 8)
        if view.scene == "home" and view.in_menu:
            if platform == "PC":
                if not view.pc:
                    raise Manual("PC 菜单已变化，未按 Esc")
                fresh = combat.read(runner)
                if not fresh.pc or not fresh.in_menu or s.overlay(fresh):
                    raise Manual("PC 菜单已变化，未按 Esc")
                runner.device.back()
                view = combat_nav.wait_for(runner, {"home"}, 10)
            else:

                def menu_close(page):
                    button = page.single("close")
                    if (
                        identify(page).key == "menu"
                        and page.in_menu
                        and not s.overlay(page)
                        and button
                        and abs(button.point[0] - 1185) <= 12
                        and abs(button.point[1] - 42) <= 10
                    ):
                        return button
                    return None

                if not menu_close(view):
                    view = combat_nav.wait_for(runner, {"menu"}, 6, check=menu_close)
                combat_nav.stable_tap(runner, view, menu_close, "关闭游戏菜单")
                view = combat_nav.wait_for(runner, {"home"}, 10)
        if view.scene == "home":
            view = route.seek_gate(runner, target)
        if view.scene != "battle_stage" or s.stage_name(view) != target:
            raise Manual(f"未核实原地「{target}」入口，未重新传送")
        runner.log(f"同关连刷 · 沿用「{target}」入口")
        session.scratch["battle_nav.view"] = view
        return "Battle_Nav_Tier"

    return _run_nav_step(session, context, argv, step)


def _battle_nav_landmark(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    platform = params["platform"]
    runner = session.runner
    target = runner.battle_name

    def step() -> str:
        runner.log(f"已在「{target}」入口附近，直接靠近沙漏")
        view = route.seek_gate(runner, target)
        session.scratch["battle_nav.view"] = view
        return _pick_nav_next(
            view,
            target,
            platform,
            allow_landmark=False,
            allow_open_gate=True,
            allow_training=True,
            allow_map=True,
        )

    return _run_nav_step(session, context, argv, step)


def _battle_nav_open_gate(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    platform = params["platform"]
    runner = session.runner
    target = runner.battle_name

    def step() -> str:
        view = session.scratch["battle_nav.view"]
        combat_nav.stable_tap(runner, view, combat_nav.open_gate, "开启历练")
        view = combat_nav.wait_for(runner, {"battle_stage"})
        if s.stage_name(view) and s.stage_name(view) != target:
            runner.log(
                "附近入口为「"
                + s.stage_name(view)
                + "」，返回目录查找「"
                + target
                + "」"
            )
            view = combat_nav.close_difficulty(runner, s.stage_name(view), s.tier(view))
        session.scratch["battle_nav.view"] = view
        return _pick_nav_next(
            view,
            target,
            platform,
            allow_landmark=False,
            allow_open_gate=False,
            allow_training=True,
            allow_map=True,
        )

    return _run_nav_step(session, context, argv, step)


def _battle_nav_training(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    platform = params["platform"]
    runner = session.runner
    target = runner.battle_name
    settings = session.scratch.get("battle_nav.settings")

    def step() -> str:
        page = combat_nav.training(runner)
        if settings and s.energy(page) and not s.overlay(page):
            have = s.energy(page)
            remaining = getattr(runner, "battle_budget", energy.budget(settings))
            current = energy.balance(have)
            if not energy.choose(
                settings, current, remaining, energy_cost(target) == 60
            ) and not energy.can_restore(
                settings, current, remaining, runner.stabilizer_used
            ):
                runner.wait(0.25)
                fresh = combat.read(runner)
                if (
                    fresh.scene != "training"
                    or s.overlay(fresh)
                    or s.energy(fresh) != have
                ):
                    raise Manual("精力读数变化，尚未前往历练")
                raise energy.Insufficient(
                    f"精力 {have} · 预留 {settings.reserve} · 不足一局，未前往"
                )
        view = combat_nav.select_stage(runner, page, target)
        session.scratch["battle_nav.view"] = view
        return _pick_nav_next(
            view,
            target,
            platform,
            allow_landmark=False,
            allow_open_gate=False,
            allow_training=False,
            allow_map=True,
        )

    return _run_nav_step(session, context, argv, step)


def _battle_nav_map(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    target = runner.battle_name

    def step() -> str:
        view = session.scratch["battle_nav.view"]
        view = combat_nav.travel_to(runner, view, target)
        session.scratch["battle_nav.view"] = view
        return "Battle_Nav_Tier"

    return _run_nav_step(session, context, argv, step)


def _battle_nav_tier(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    target = runner.battle_name
    tier = session.scratch.get("battle_nav.tier", 0)

    def step() -> str:
        view = session.scratch["battle_nav.view"]
        if type(tier) is not int or tier not in range(7):
            raise Manual("阶数无效，未进入历练")

        def level_of(page):
            if s.stage_name(page) != target:
                raise Manual(
                    f"计划为「{target}」，当前副本「{s.stage_name(page) or '未识别'}」，未进入"
                )
            if page.scene != "battle_stage" or not page.unlocked_tier:
                raise Manual("难度页未稳定，未确认最高已解锁阶数")
            if tier > page.unlocked_tier:
                raise Manual(f"{s.TIERS[tier]}尚未解锁，未进入其他难度")
            return tier or page.unlocked_tier

        level = level_of(view)
        name = s.TIERS[level]
        if s.tier(view) != name:

            def choice(page):
                if level_of(page) == level and s.tier(page) == s.tier(view):
                    return s.at(
                        page,
                        re.escape(target) + r"·?" + name,
                        107 if page.pc else 173,
                        s.tier_row(target, level, pc=page.pc),
                        38,
                        14,
                        0.81,
                    )
                return None

            combat_nav.stable_tap(runner, view, choice, name)

            def switched(page):
                if s.stage_name(page) != target or s.overlay(page):
                    raise Manual("切换阶数时副本或页面发生变化，未进本")
                return (
                    s.tier(page) == name
                    and page.unlocked_tier
                    and s.entrance(page, name, target)
                )

            view = combat_nav.wait_for(runner, {"battle_stage"}, check=switched)

        if level_of(view) != level or not s.entrance(view, name, target):
            raise Manual(f"未确认{target}{name}，未进入历练")
        runner.battle_tier = name
        runner.log(f"{target} · 最高已解锁{s.TIERS[view.unlocked_tier]} · 选择{name}")
        message = f"已定位{target}{name} · {s.energy(view)} · 尚未进入"
        session.subgraph_result.update(
            status="done",
            message=message,
            stage=target,
            tier=name,
        )
        return "Battle_Nav_Done"

    return _run_nav_step(session, context, argv, step)


# ---------------------------------------------------------------------------
# Practice: Practice_Locate_Start & Practice_Refill_Start
# ---------------------------------------------------------------------------


def _practice_locate_start(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    runner.task = "practice"
    session.current_task = "practice"
    session.clear_scratch("practice.")
    runner.emit("task", task="practice", status="running", message="正在核对战斗画面")

    settings = session.request.get("practice")
    if settings is None or getattr(settings, "mode", None) not in (
        "basic",
        "skills",
        "burst",
        "party",
    ):
        raise Manual("请先选择实战策略")

    queue = farming.read_plan(
        Ledger(runner.serial, runner.emit, session.root), runner.farm_revision
    )
    runner.battle_name = next(iter(queue)) if queue else s.DRILL
    runner.repeat_stage = False
    if queue:
        settings = queue[runner.battle_name].apply(settings)
    session.scratch["practice.locate_tier"] = settings.tier
    return True


def _practice_locate_run(
    session: PipelineSession,
    context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    tier = session.scratch["practice.locate_tier"]
    message = _run_nav_locate(session, context, tier=tier, settings=None)
    session.scratch["practice.result"] = ("done", message)
    return True


def _practice_refill_start(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    runner.task = "practice"
    session.current_task = "practice"
    session.clear_scratch("practice.")
    runner.emit("task", task="practice", status="running", message="正在核对战斗画面")

    settings = session.request.get("practice")
    if settings is None or getattr(settings, "mode", None) not in (
        "basic",
        "skills",
        "burst",
        "party",
    ):
        raise Manual("请先选择实战策略")
    session.scratch["practice.refill_info"] = []
    return True


def _practice_refill_open(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    try:
        for _ in range(2):
            page = combat.read(runner)
            if (
                page.scene != "training"
                or s.overlay(page)
                or not s.energy(page)
                or not s.at(page, r"\d+/240[+＋]", 1007, 39, 16)
            ):
                raise Manual("请从历练目录预览补充方式")
            runner.wait(0.15)
        runner.device.tap(1049, 41)
        runner.wait(0.95)
    finally:
        session.cache.invalidate()
    return True


def _refill_dialog_valid(view: Any, pattern: str) -> bool:
    return bool(
        identify(view).key == "energy_refill"
        and s.at(view, pattern, 640, 399, 23)
        and s.at(view, "确认", 782, 544, 16)
        and s.at(view, "取消", 495, 544, 16)
        and s.energy(view)
        and not view.guard
    )


def _practice_refill_check(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    params: dict[str, Any],
) -> bool:
    runner = session.runner
    option = params["option"]
    pattern = (
        "消耗1稳定剂补充60精力"
        if option == "stabilizer"
        else "消耗60反应釜晶体补充60精力"
    )
    try:
        view = None
        for _ in range(2):
            view = combat.read(runner)
            if not _refill_dialog_valid(view, pattern):
                raise Manual("补充方式未核实，已停止，不会点击确认")
            runner.wait(0.15)
        assert view is not None
        session.scratch.setdefault("practice.refill_info", []).append(
            s.refill_detail(view)
        )
        if option == "stabilizer":
            # Switch to the second tile (crystal) to inspect it; never tap confirm.
            runner.device.tap(700, 281)
        else:
            # Always tap Cancel after verifying crystal preview; never tap confirm.
            cancel = s.at(view, "取消", 495, 544, 16)
            runner.device.tap(*cancel.point)
        runner.wait(0.85)
    finally:
        session.cache.invalidate()
    return True


def _practice_refill_verify_closed(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    runner = session.runner
    try:
        if combat.read(runner).scene != "training":
            raise Manual("未确认返回历练目录，未点补充")
    finally:
        session.cache.invalidate()
    info = session.scratch.get("practice.refill_info", [])
    session.scratch["practice.result"] = (
        "done",
        "仅预览，已取消 · " + " / ".join(info),
    )
    return True


def _practice_done(
    session: PipelineSession,
    _context: Context,
    _argv: CustomAction.RunArg,
    _params: dict[str, Any],
) -> bool:
    stored = session.scratch.get("practice.result")
    if stored is None:
        raise RuntimeError("任务 practice 缺少业务终态")
    status, message = stored
    session.record_task("practice", status, message)
    session.runner.emit("task", task="practice", status=status, message=message)
    return True


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def register(registry: CallbackRegistry) -> None:
    registry.register_action("MSA_BattleStart", _battle_start)
    registry.register_action("MSA_BattlePlan", _battle_plan)
    registry.register_action("MSA_BattleRound", _battle_round)
    registry.register_action("MSA_BattleCheck", _battle_check)
    registry.register_action("MSA_BattleDone", _battle_done)

    registry.register_action("MSA_BattleNavRoute", _battle_nav_route)
    registry.register_action("MSA_BattleNavInspect", _battle_nav_inspect)
    registry.register_action("MSA_BattleNavLocalStage", _battle_nav_local_stage)
    registry.register_action("MSA_BattleNavLandmark", _battle_nav_landmark)
    registry.register_action("MSA_BattleNavOpenGate", _battle_nav_open_gate)
    registry.register_action("MSA_BattleNavTraining", _battle_nav_training)
    registry.register_action("MSA_BattleNavMap", _battle_nav_map)
    registry.register_action("MSA_BattleNavTier", _battle_nav_tier)

    registry.register_action("MSA_PracticeLocateStart", _practice_locate_start)
    registry.register_action("MSA_PracticeLocateRun", _practice_locate_run)
    registry.register_action("MSA_PracticeDone", _practice_done)
    registry.register_action("MSA_PracticeRefillStart", _practice_refill_start)
    registry.register_action("MSA_PracticeRefillOpen", _practice_refill_open)
    registry.register_action("MSA_PracticeRefillCheck", _practice_refill_check)
    registry.register_action(
        "MSA_PracticeRefillVerifyClosed", _practice_refill_verify_closed
    )
