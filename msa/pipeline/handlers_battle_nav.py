"""Battle navigation sub-graph callbacks (`Battle_Nav_Locate`).

The navigation primitives themselves live in :mod:`msa.combat_nav`; this module
only adapts them to the pipeline callback protocol and node routing.
"""

from __future__ import annotations

from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction

from .. import combat, combat_nav, energy, farming, route
from .. import screens as s
from ..flow import GUIDE_PAGES, Manual
from .actions import run_subgraph, set_next
from .context import PipelineSession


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


def _run_nav_step(
    session: PipelineSession,
    context: Context,
    argv: CustomAction.RunArg,
    fn,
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
        exited = combat_nav.other_pc_stage(runner, view, target) if platform == "PC" else None
        if exited:
            view = exited
        session.scratch["battle_nav.view"] = view
        if combat_nav.repeat_at_gate(runner, view):
            return f"{platform}_Battle_Nav_LocalStage"
        return _pick_nav_next(
            view,
            target,
            platform,
            allow_landmark=True,
            allow_open_gate=not exited,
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
        view = combat_nav.local_stage(
            runner, view, target, pc=platform == "PC", wait_unknown=False
        )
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
        view = combat_nav.open_local_gate(runner, view, target)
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
        view = combat_nav.locate_training(runner, target, settings)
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
        view, name = combat_nav.select_tier(runner, view, target, tier)
        session.scratch["battle_nav.view"] = view
        message = f"已定位{target}{name} · {s.energy(view)} · 尚未进入"
        session.subgraph_result.update(
            status="done",
            message=message,
            stage=target,
            tier=name,
        )
        return "Battle_Nav_Done"

    return _run_nav_step(session, context, argv, step)
