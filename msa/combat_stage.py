"""Verify the selected stage, weekly quota and energy before entering a fight."""

from __future__ import annotations

import re

from . import energy, farming
from . import screens as s
from .combat_read import read
from .dungeons import energy_cost
from .flow import Manual
from .states import identify
from .ui_stability import near, stable_pair


def check_stage_labels(view, name, tier, cost, action="未进本"):
    """Missing fields can recover. A contradictory label vetoes even a partial frame."""
    if s.unexpected_charge(view, allow_cost=True):
        raise Manual(f"难度页出现额外消耗或确认提示，{action}")
    if s.stage_name(view) not in ("", name) or s.tier(view) not in ("", tier):
        raise Manual(f"副本或难度发生变化，{action}")
    # The selected title can still be visible while the left header fades.
    title_x, title_y = (1026, 81) if view.pc else (931, 91)
    listed = s.stage_price(view)
    balances = set()
    for h in view.hits:
        if h.icon or h.score < .85:
            continue
        x, y = h.point
        if (abs(x - title_x) <= 32 and abs(y - title_y) <= 13
                and (title := re.fullmatch(r"(.+?)·?([一二三四五六]阶)", h.text))
                and title[1] in s.GROUP_BY_NAME and title.groups() != (name, tier)):
            raise Manual(f"副本或难度发生变化，{action}")
        # The extra price on a popup can even match the listed cost.
        price = re.fullmatch(r"消耗(?:精力)?[：:×xX]?[.。·]?(\d+)", h.text)
        if price and (price[1] != str(cost) or (listed and not near(h.point, listed.point, 36))):
            raise Manual(f"历练标价发生变化，{action}")
        if 955 <= x <= 1210 and 28 <= y <= 52 and re.fullmatch(r"\d+/\d+[+＋]?", h.text):
            balances.add(h.text.rstrip("+＋"))
    if len(balances) > 1:
        raise Manual(f"难度页精力读数冲突，{action}")


def stage(runner, *, expected=None, first=None):
    """Keep resource checks across gaps, but never reuse a stale tap target."""
    _, point, have = _stage_pair(
        runner, runner.battle_name, runner.battle_tier, expected=expected, first=first,
    )
    return point, have


def settle_difficulty(runner, first, name):
    """Wait for the opening animation without assuming the displayed tier is the highest."""
    page, _, _ = _stage_pair(runner, name, s.tier(first), first=first, require_locks=True)
    return page


def _stage_pair(runner, name, tier, *, expected=None, first=None, require_locks=False):
    cost = energy_cost(name)
    pc = getattr(runner.vision, "pc", False) is True
    left = getattr(runner, "weekly_left", None) if cost == 60 else None
    gained = False
    highest = 0
    reason = "难度页识别不全"

    def observe(index):
        nonlocal expected, gained, left, highest, reason, tier
        view = first if index == 0 and first is not None else read(runner)
        if view.pc != pc or view.size != s.BASE or s.overlay(view):
            raise Manual("难度页发生变化，未进本")
        if require_locks and not tier and not (view.dark or view.transition):
            # A blank opening frame has no tier. Bind the first title we can
            # read, then reject changes even across a later gap.
            tier = s.tier(view)
        check_stage_labels(view, name, tier, cost)
        if view.dark or view.transition:
            return None
        state = identify(view).key
        if state not in ("battle_stage", "unknown"):
            raise Manual("已离开难度页，未进本")
        current_left = s.weekly_left(view)
        if current_left is not None:
            if cost != 60 or (left is not None and left != current_left):
                raise Manual("本周奖励次数发生变化，未进本")
            if current_left == 0:
                raise farming.LimitReached("本周可收取奖励次数已用完，未进本")
            left = current_left

        have = s.energy(view)
        if have:
            energy.balance(have)
            if expected and expected != have:
                if gained or not energy.gained_one(expected, have):
                    raise Manual("进本前精力读数发生变化，未进本")
                runner.log("进本前精力增加 1 点，重新确认难度和余额")
                gained = True
            expected = have
        hit = s.entrance(view, tier, name)
        if require_locks:
            if view.unlocked_tier:
                if highest and highest != view.unlocked_tier:
                    raise Manual("最高已解锁阶数读数冲突，未选择难度")
                highest = view.unlocked_tier
            if not hit:
                reason = "未确认难度页入口或标价"
                return None
            if not view.unlocked_tier:
                reason = "选中高亮或各阶锁定状态未稳定"
                return None
            reason = "未连续确认相同的阶数、入口和精力"
        if state != "battle_stage" or not hit or not have:
            runner.log("难度页识别不全，等待重新确认入口和精力")
            return None
        return view, hit.point, have

    def matches(first, second):
        if first[2] != second[2]:
            return False
        if not near(first[1], second[1], 5):
            runner.log("入场按钮移动，等待位置稳定")
            return False
        return True

    pair = stable_pair(runner.wait, observe, matches, interval=.26)
    if not pair:
        if require_locks:
            raise Manual(f"{reason}，未确认最高已解锁阶数")
        raise Manual(f"未确认「{name}」的难度、标价和精力")
    runner.weekly_left = left
    return pair[1]
