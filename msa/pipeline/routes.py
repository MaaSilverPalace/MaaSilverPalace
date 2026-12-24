"""Static graph loading/validation and per-request route compilation."""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Any

from .. import flow
from ..flow import Manual
from ..vision import ASSETS
from .actions import CallbackRegistry
from .context import PipelineSession

PIPELINE_DIR = ASSETS / "pipeline"

FORBIDDEN_RECOGNITIONS = frozenset(
    {
        "OCR",
        "TemplateMatch",
        "FeatureMatch",
        "ColorMatch",
        "NeuralNetworkClassify",
        "NeuralNetworkDetect",
    }
)
ALLOWED_RECOGNITIONS = frozenset({"DirectHit", "Custom"})

FORBIDDEN_ACTIONS = frozenset(
    {
        "Click",
        "LongPress",
        "Swipe",
        "MultiSwipe",
        "TouchDown",
        "TouchMove",
        "TouchUp",
        "ClickKey",
        "LongPressKey",
        "KeyDown",
        "KeyUp",
        "InputText",
        "StartApp",
        "StopApp",
        "Shell",
        "Command",
    }
)
ALLOWED_ACTIONS = frozenset({"DoNothing", "Custom", "StopTask"})

SUPPORTED_OPS = frozenset({"run", "practice", "growth", "locate", "activity"})

# Entry node name for each daily task in the fixed queue order.
TASK_ENTRY_NODES = {
    "enter": "Enter_Start",
    "mail": "Mail_Start",
    "sign": "Sign_Start",
    "estate": "Estate_Start",
    "battle": "Battle_Start",
    "warrant": "Warrant_Start",
    "roam": "Roam_Start",
    "gift": "Queue_Gift",
    "coffee": "Queue_Coffee",
}

TASK_DONE_NODES = {
    "enter": "Enter_Done",
    "mail": "Mail_Done",
    "sign": "Sign_Done",
    "estate": "Estate_Done",
    "battle": "Battle_Done",
    "warrant": "Warrant_Done",
    "roam": "Roam_Done",
    "gift": "Queue_Gift",
    "coffee": "Queue_Coffee",
}

# Dynamic route slots populated in pipeline_override at request compile time.
DYNAMIC_SLOTS = frozenset(
    {
        "Run_Next",
        "Enter_Next",
        "Mail_Next",
        "Sign_Next",
        "Estate_Next",
        "Battle_Next",
        "Warrant_Next",
    }
)


def validate_platform(session: PipelineSession) -> None:
    """Reject mismatched serial vs controller platform before any input."""
    serial = session.runner.serial or ""
    serial_pc = serial.startswith("pc-cn-")
    device_pc = session.is_pc
    vision_pc = getattr(session.runner.vision, "pc", None)
    if (type(vision_pc) is bool and vision_pc != device_pc
            or session.request.get("pc", device_pc) is not device_pc
            or session.request.get("serial", serial) != serial):
        raise Manual("所选设备、控制器与识别平台不匹配，已停止运行")
    if serial_pc and not device_pc:
        raise Manual("设备序列号为 PC 国服，但当前控制器不是 PC 端，已停止运行")
    if serial and not serial_pc and device_pc:
        raise Manual("设备序列号为安卓端，但当前控制器为 PC 国服，已停止运行")


def _extract_targets(entries: Any) -> list[str]:
    if not entries:
        return []
    targets = []
    for item in entries:
        if isinstance(item, str):
            targets.append(item)
        elif isinstance(item, dict) and isinstance(item.get("name"), str):
            targets.append(item["name"])
    return targets


def _reco_type(node: dict[str, Any]) -> tuple[str, str | None]:
    reco = node.get("recognition")
    if reco is None:
        return "DirectHit", None
    if isinstance(reco, str):
        return reco, node.get("custom_recognition")
    if isinstance(reco, dict):
        rtype = reco.get("type", "DirectHit")
        param = reco.get("param") or {}
        cname = param.get("custom_recognition") or node.get("custom_recognition")
        return rtype, cname
    return str(reco), None


def _action_type(node: dict[str, Any]) -> tuple[str, str | None]:
    act = node.get("action")
    if act is None:
        return "DoNothing", None
    if isinstance(act, str):
        return act, node.get("custom_action")
    if isinstance(act, dict):
        atype = act.get("type", "DoNothing")
        param = act.get("param") or {}
        cname = param.get("custom_action") or node.get("custom_action")
        return atype, cname
    return str(act), None


def load_pipeline_graph(pipeline_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """Load all pipeline JSON files and enforce globally unique node names."""
    root = pipeline_dir or PIPELINE_DIR
    graph: dict[str, dict[str, Any]] = {}
    owners: dict[str, str] = {}
    if not root.exists():
        return graph
    for path in sorted(root.rglob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise TypeError(f"任务图文件顶层必须为 JSON 对象：{path.name}")
        for name, node in data.items():
            if name in graph:
                raise ValueError(
                    f"重复的节点名称 {name}：{owners[name]} 与 {path.name}"
                )
            if not isinstance(node, dict):
                raise TypeError(f"节点定义必须为对象：{name} ({path.name})")
            graph[name] = node
            owners[name] = path.name
    return graph


def validate_pipeline_graph(
    graph: dict[str, dict[str, Any]],
    registry: CallbackRegistry,
) -> list[str]:
    """Static validation covering safety rules, callbacks, targets, and platform isolation."""
    errors: list[str] = []
    for name, node in graph.items():
        rtype, rcustom = _reco_type(node)
        if rtype in FORBIDDEN_RECOGNITIONS or rtype not in ALLOWED_RECOGNITIONS:
            errors.append(f"{name}: 禁止使用内置识别类型 {rtype}")
        if rtype == "Custom":
            if not rcustom:
                errors.append(f"{name}: Custom 识别缺少 custom_recognition")
            elif not registry.has_recognition(rcustom):
                errors.append(f"{name}: 未注册的识别回调 {rcustom}")

        atype, acustom = _action_type(node)
        if atype in FORBIDDEN_ACTIONS or atype not in ALLOWED_ACTIONS:
            errors.append(f"{name}: 禁止使用内置动作类型 {atype}")
        if atype == "Custom":
            if not acustom:
                errors.append(f"{name}: Custom 动作缺少 custom_action")
            elif not registry.has_action(acustom):
                errors.append(f"{name}: 未注册的动作回调 {acustom}")

        targets = _extract_targets(node.get("next")) + _extract_targets(
            node.get("on_error")
        )
        for target in targets:
            if target not in graph and target not in DYNAMIC_SLOTS:
                errors.append(f"{name}: 引用了不存在的目标节点 {target}")
            if name.startswith("PC_") and target.startswith("Android_"):
                errors.append(f"{name}: PC 节点禁止跳转到安卓节点 {target}")
            if name.startswith("Android_") and target.startswith("PC_"):
                errors.append(f"{name}: 安卓节点禁止跳转到 PC 节点 {target}")
    return errors


def reachable_nodes(
    graph: dict[str, dict[str, Any]],
    entry: str,
    override: dict[str, Any] | None = None,
) -> set[str]:
    """Compute all node names reachable from entry after applying pipeline_override."""
    merged: dict[str, dict[str, Any]] = {k: dict(v) for k, v in graph.items()}
    for name, patch in (override or {}).items():
        if name in merged:
            merged[name].update(patch)
        else:
            merged[name] = dict(patch)
    visited: set[str] = set()
    pending = deque([entry])
    while pending:
        current = pending.popleft()
        if current in visited or current not in merged:
            continue
        visited.add(current)
        node = merged[current]
        for target in _extract_targets(node.get("next")) + _extract_targets(
            node.get("on_error")
        ):
            if target not in visited:
                pending.append(target)
    return visited


def timing_overrides(session: PipelineSession) -> tuple[int, int, int]:
    """Return (rate_limit_ms, page_timeout_ms, startup_timeout_ms) for this request."""
    rate_limit = 0 if session.simulated_clock else session.runner.timing.poll_ms
    page_timeout = session.runner.timing.page_seconds * 1000
    startup_timeout = session.runner.timeout * 1000
    return rate_limit, page_timeout, startup_timeout


def compile_request(
    session: PipelineSession,
    graph: dict[str, dict[str, Any]] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Validate request parameters and build whitelisted (entry, pipeline_override)."""
    validate_platform(session)
    op = session.op
    if op not in SUPPORTED_OPS:
        raise Manual(f"不支持的任务入口：{op}")

    rate_limit, page_timeout, _ = timing_overrides(session)
    override: dict[str, Any] = {}

    if op == "run":
        selected = session.request.get("tasks")
        queue = flow.plan(selected, session.runner.options)
        session.queue = queue
        if not queue:
            return "Run_End", override
        if set(queue) & {"gift", "coffee"}:
            from .handlers_activity import validate_queue_options

            validate_queue_options(queue, session.request.get("activities"))
        session.battle = session.request.get("battle")
        session.intent = session.request.get("intent")
        _validate_run_battle(session, queue)
        session.can_recover = session.runner.auto_launch is True and (
            session.is_pc or (
                not set(queue).intersection({"gift", "coffee", "roam"})
                and ("battle" not in queue or bool(session.runner.daily_stage))
            )
        )
        # Wire queue sequentially: Enter_Done -> Mail_Start -> ... -> Run_End
        for idx, task in enumerate(queue):
            done_node = TASK_DONE_NODES[task]
            next_entry = (
                TASK_ENTRY_NODES[queue[idx + 1]] if idx + 1 < len(queue) else "Run_End"
            )
            override[done_node] = {"next": [next_entry]}
        _apply_check_mode_pruning(session, override, graph)
        _inject_timing(override, graph, rate_limit, page_timeout)
        return TASK_ENTRY_NODES[queue[0]], override

    if op == "practice":
        intent = session.request.get("intent", "lesson")
        settings = session.request.get("practice")
        if session.is_pc and intent == "lesson" and (
            "intent" not in session.request
            or getattr(settings, "rounds", None) != 1
            or getattr(settings, "refill", None) is not False
        ):
            from ..capabilities import PC_LESSON_HINT

            raise Manual(PC_LESSON_HINT)
        if intent == "lesson" and getattr(settings, "mode", None) == "lesson":
            entry = "Practice_Lesson_Start"
        elif intent == "locate":
            entry = "Practice_Locate_Start"
        elif intent == "refill":
            entry = "Practice_Refill_Start"
        else:
            raise Manual("自动战斗请从任务队列启动")
        _inject_timing(override, graph, rate_limit, page_timeout)
        return entry, override

    if op == "growth":
        _inject_timing(override, graph, rate_limit, page_timeout)
        return "Growth_Start", override

    if op == "locate":
        _inject_timing(override, graph, rate_limit, page_timeout)
        return "Locate_Start", override

    # op == "activity"
    mode = session.request.get("mode")
    if mode not in ("run", "preview", "execute", "check", "archive"):
        raise Manual("无法识别的活动操作模式")
    mission = session.request.get("mission") or {}
    tab = mission.get("tab")
    if tab in ("estate", "battle", "refill", "warrant", "level"):
        if mode not in ("check", "archive"):
            raise Manual("记录操作仅支持核对或归档")
        entry = "Activity_Review_Start"
    else:
        entry = "Activity_Start"
    _inject_timing(override, graph, rate_limit, page_timeout)
    return entry, override


def _validate_run_battle(session: PipelineSession, queue: list[str]) -> None:
    runner = session.runner
    battle = session.battle
    intent = session.intent
    if runner.single_stage is not None or intent == "stage_single":
        from ..daily import validate_single

        validate_single(runner, queue, battle, intent)
    elif runner.daily_stage is not None or intent == "daily_single":
        from .. import daily

        daily.validate(runner, queue, battle, intent)
    elif "battle" in queue:
        from ..combat import validate

        validate(battle, intent)


def _apply_check_mode_pruning(
    session: PipelineSession,
    override: dict[str, Any],
    graph: dict[str, dict[str, Any]] | None,
) -> None:
    """Physically disconnect commit edges whenever check-only mode is requested."""
    if not graph:
        return
    opts = session.runner.options
    if not opts.claim_mail and "Mail_Read" in graph:
        override.setdefault("Mail_Read", {}).update(
            {"next": ["Mail_Blocked", "Mail_Empty", "Mail_Available_CheckOnly"]}
            if "Mail_Available_CheckOnly" in graph
            else {"next": ["Mail_Blocked", "Mail_Empty", "Mail_Available"]}
        )
        if "Mail_Available" in graph and "Mail_Available_CheckOnly" not in graph:
            override.setdefault("Mail_Available", {}).update({"next": ["Mail_Done"]})
    if not opts.claim_sign and "Sign_Ready" in graph:
        override.setdefault("Sign_Ready", {}).update(
            {"next": ["Sign_Blocked", "Sign_CheckOnly"]}
            if "Sign_CheckOnly" in graph
            else {}
        )
    if (
        not opts.claim_warrant
        and not opts.claim_levels
        and "Warrant_Ready" in graph
        and "Warrant_NoClaim" in graph
    ):
        override.setdefault("Warrant_Ready", {}).update({"next": ["Warrant_NoClaim"]})
    if not opts.claim_estate and "Estate_Ready" in graph:
        override.setdefault("Estate_Ready", {}).update(
            {"next": ["Estate_Blocked", "Estate_CheckOnly"]}
            if "Estate_CheckOnly" in graph
            else {}
        )


def _inject_timing(
    override: dict[str, Any],
    graph: dict[str, dict[str, Any]] | None,
    rate_limit: int,
    page_timeout: int,
) -> None:
    if not graph:
        return
    for name, node in graph.items():
        patch = override.get(name, {})
        if "rate_limit" in node:
            patch = dict(patch, rate_limit=rate_limit)
        # Only the default page timeout follows the user's timing preference.
        if node.get("timeout") == 12000:
            patch = dict(patch, timeout=page_timeout)
        if patch:
            override[name] = patch
