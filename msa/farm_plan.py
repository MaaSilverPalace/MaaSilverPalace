"""Choose the local battle plan for the desktop worker, AUTO-MAS and PC trials."""

import json
from pathlib import Path
from typing import Any


class PlanError(ValueError):
    """The local plan cannot be selected safely."""


def load_plan(root: Path) -> dict[str, Any] | None:
    """A single legacy entry is unambiguous regardless of the connected device."""
    try:
        plans = json.loads((root / "battle-plans.json").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise PlanError("刷本计划无法核对，请检查 battle-plans.json") from exc
    if not isinstance(plans, dict):
        raise PlanError("刷本计划格式异常，无法核对")
    if not plans:
        return None
    if "$local" in plans:
        plan = plans["$local"]
    elif len(plans) == 1:
        key, plan = next(iter(plans.items()))
        if not key.strip():
            raise PlanError("旧刷本计划缺少设备标识，无法核对")
    else:
        raise PlanError("发现多份旧刷本计划，请先在助手「体力计划」中选择要沿用的计划")
    if (
        not isinstance(plan, dict)
        or not isinstance(plan.get("Revision"), str)
        or not plan["Revision"].strip()
    ):
        raise PlanError("刷本计划版本无法核对")
    return plan
