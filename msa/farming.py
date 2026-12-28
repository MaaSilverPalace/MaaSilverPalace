"""Apply the local battle plan to this device's verified settlements."""

import json
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from . import game_day, screens
from .combat_modes import SAVED_MODES, saved_mode
from .dungeons import GROUPS, energy_cost
from .farm_plan import PlanError, load_plan
from .flow import Manual


class LimitReached(Manual):
    """There is no automatic stage left at the front of this plan."""


STAGES = {
    (group["label"], name) for group in GROUPS.values() for name in group["stages"]
}


def _local_time(value):
    result = datetime.fromisoformat(value)
    if result.tzinfo is not None or result.year == 1:
        raise ValueError("Invalid plan date")
    return result


def _settled(book, since):
    # The ledger appends multiple states for one run. Only the final, successful
    # transaction counts, regardless of tier and single/double payout.
    # The executor counts only completed rounds from this click, including
    # earlier stages of the same queue. Explicit history views may read disk.
    final = book.run_battles if book.run_battles is not None else {}
    if book.run_battles is None and book.path.exists():
        with book.path.open(encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                if row["serial"] == book.serial and row["kind"] == "battle":
                    final[row["id"]] = row
    total = Counter()
    for row in final.values():
        if _local_time(row.get("claim_at", row["at"])) < since:
            continue
        if not screens.is_battle(row["task"]):
            continue
        if not row.get("claim") or row["state"] == "failed":
            continue
        if (
            row["state"] != "complete"
            or (row.get("matched") is not True and row.get("settlement") != "result")
            or row.get("receipt") is not True
            or row["claim"]
            not in (
                ("weekly",)
                if energy_cost(row["task"]["name"].rpartition("·")[0]) == 60
                else ("single", "double")
            )
        ):
            continue
        total[row["task"]["name"].rpartition("·")[0]] += 1
    return total


@dataclass(frozen=True)
class Target:
    remaining: int
    tier: int | None
    mode: str | None

    def apply(self, defaults):
        # A stage may change tactics, never the shared energy authorization.
        return replace(
            defaults,
            tier=defaults.tier if self.tier is None else self.tier,
            mode=self.mode or defaults.mode,
        )


def read_plan(book, revision, now=None, *, include_complete=False):
    """Load one revision of the ordered targets, or None for a standalone drill."""
    now = now or datetime.now()
    try:
        plan = load_plan(book.root)
        if plan is None:
            if revision is not None:
                raise Manual("刷本计划已变更，请重新运行")
            return None
        if not UUID(plan["Revision"]).int:
            raise ValueError
        if revision != plan["Revision"]:
            raise Manual("刷本计划已变更，请重新运行")
        if type(plan["Enabled"]) is not bool or type(plan["Daily"]) is not bool:
            raise ValueError
        if not plan["Enabled"]:
            return None
        since = _local_time(plan["Since"])
        if plan["Daily"]:
            since = max(since, game_day.start(now))
        if since > now:
            raise Manual("刷本计划时间异常，请核对本机时间")
        goals = plan["Goals"]
        if not isinstance(goals, list) or len(goals) > len(STAGES):
            raise ValueError
        outstanding = {}
        for goal in goals:
            key = (goal["Category"], goal["Name"])
            cap = goal["Limit"]
            tier = goal.get("Tier")
            mode = saved_mode(goal.get("Mode"))
            if (
                key not in STAGES
                or key in outstanding
                or type(cap) is not int
                or not 1 <= cap <= 99
                or (
                    tier is not None
                    and (type(tier) is not int or not 0 <= tier < len(screens.TIERS))
                )
                or (mode is not None and mode not in SAVED_MODES)
                or not isinstance(goal["Marks"], list)
            ):
                raise ValueError
            left = cap - sum(_local_time(at) >= since for at in goal["Marks"])
            outstanding[key] = Target(left, tier, mode)
        credits = _settled(book, since)
        queue = {
            name: replace(target, remaining=target.remaining - credits[name])
            for (_, name), target in outstanding.items()
            if include_complete or target.remaining > credits[name]
        }
        if queue or include_complete:
            return queue
        raise LimitReached("刷本计划已完成" if goals else "计划为空，已暂停自动战斗")
    except PlanError as exc:
        raise Manual(str(exc)) from exc
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
        raise Manual("刷本计划或结算记录无法核对，未开始战斗") from exc


def pending(book, revision, now=None):
    plan = read_plan(book, revision, now)
    return {name: target.remaining for name, target in plan.items()} if plan else None


def stage_allowance(book, revision, stage):
    """A dedicated target still shares any matching stage limit."""
    plan = read_plan(book, revision, include_complete=True)
    if plan and stage in plan and plan[stage].remaining <= 0:
        raise LimitReached(f"「{stage}」已达刷本上限，未进本")


def daily_allowance(book, revision, stage, since):
    stage_allowance(book, revision, stage)
    try:
        if _settled(book, since):
            raise LimitReached("本游戏日已有核实的结算记录，不为行令重复进本")
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
        raise Manual("无法核实行令日常的结算记录，未进本") from exc


def allowance(book, revision, now=None):
    queue = pending(book, revision, now)
    return sum(queue.values()) if queue else None


def sequence(queue, limit):
    if not queue:
        return []
    return [name for name, count in queue.items() for _ in range(min(limit, count))][
        :limit
    ]
