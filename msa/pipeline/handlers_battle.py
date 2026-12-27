"""MaaFramework Pipeline handlers for battle (`fight_*`, `daily_single`, `stage_single`),
battle navigation sub-graphs (`Battle_Nav_Locate`), and practice (`locate` / `refill`).
"""

from __future__ import annotations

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
    warrant,
)
from .. import screens as s
from ..combat_modes import COMBAT_MODES
from ..dungeons import energy_cost
from ..flow import Manual
from ..ledger import Ledger
from .actions import CallbackRegistry, begin_task, finish_task, set_next
from .context import PipelineSession
from .handlers_battle_nav import (
    _battle_nav_inspect,
    _battle_nav_landmark,
    _battle_nav_local_stage,
    _battle_nav_map,
    _battle_nav_open_gate,
    _battle_nav_route,
    _battle_nav_tier,
    _battle_nav_training,
    _run_nav_locate,
)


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
        and not getattr(runner, "accept_saved_plan", False)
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
                f" · {energy.budget_label(current_settings, runner.battle_budget)}"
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
    ) and not energy.may_restore(runner, settings, current, runner.battle_budget):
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
    if session.current_index + 1 < len(session.queue) and runner.last_state:
        # Android finishes on the receipt, so the last reported frame can
        # still be victory even though its sole exit tap has already gone out.
        if (not session.is_pc and runner.last_state.key == "battle_success"
                and session.scratch.get("battle.round_outcome", {}).get("status") == "ok"):
            combat_nav._after_exit(runner, combat.read(runner))
            session.cache.invalidate()
        if runner.last_state.key == "battle_stage":
            combat_nav.close_difficulty(runner)
            session.cache.invalidate()
    finish_task(session, "battle")
    return True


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
    if getattr(settings, "mode", None) not in COMBAT_MODES:
        raise Manual("请先选择实战策略")

    session.scratch["practice.locate_tier"] = combat.location_tier(runner, settings, session.root)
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
    if getattr(settings, "mode", None) not in COMBAT_MODES:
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
        combat_nav.open_refill_preview(runner)
    finally:
        session.cache.invalidate()
    return True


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
            if not energy.preview_valid(view, pattern):
                raise Manual("补充方式未核实，已停止，不会点击确认")
            runner.wait(0.15)
        assert view is not None
        session.scratch.setdefault("practice.refill_info", []).append(
            s.refill_detail(view)
        )
        if option == "stabilizer":
            # Switch to the second tile (crystal) to inspect it; never tap confirm.
            runner.device.tap(*s.refill_layout(view).preview)
        else:
            # Always tap Cancel after verifying crystal preview; never tap confirm.
            cancel = s.refill_cancel(view)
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
