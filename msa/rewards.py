"""The field interaction opens an offer. Only the final button spends energy."""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import energy
from . import screens as s
from .flow import Manual
from .recovery import ENERGY
from .states import identify
from .ui_stability import near, stable_pair
from .vision_view import Hit

COST = {"single": 30, "double": 60, "weekly": 60}
LABEL = {"single": "单倍", "double": "双倍", "weekly": "周奖励"}


def selected(image, *, pc=False):
    import numpy as np

    if image.size != s.BASE:
        return None

    def gold(y):
        x = 876 if pc else 935
        rgb = np.asarray(image.crop((x - 15, y - 15, x + 15, y + 15)), dtype="int16")
        r, g, b = rgb.transpose(2, 0, 1)
        return ((r > 188) & (g > 160) & (r - b > 36)).sum()

    if pc:
        first, second = gold(318), gold(408)
        if 105 <= first <= 220 and second < 15:
            return "single"
        if 105 <= second <= 220 and first < 15:
            return "double"
        return None
    first, second = gold(308), gold(420)
    if 120 <= first <= 400 and second < 25:
        return "single"
    if 120 <= second <= 400 and first < 25:
        return "double"
    return None


@dataclass(frozen=True)
class Offer:
    choice: str
    energy: str
    point: tuple[int, int] | None
    after_gap: bool = False


def _blank(view):
    return not view.guard and not view.hits and (view.dark or view.transition or view.scene == "unknown")


def _offer_gap(view, state, *, weekly=False):
    if _blank(view):
        return True
    if state.key == "unknown" and s.pc_offer_layout(view, weekly=weekly, partial=True):
        energy.checked_balance(view)
        return True
    return False


def inspect(runner):
    for attempt in range(3):
        start = runner.clock()
        image = runner.device.screenshot()
        view = runner.vision.read(image)
        state = identify(view)
        runner.report(state)
        if view.pc != (getattr(runner.device, "is_pc", False) is True):
            raise Manual("领奖平台已变化，未提交")
        if _offer_gap(view, state):
            return None
        if state.key != "battle_claim":
            raise Manual("未核实单倍、双倍和领取按钮，未提交")
        choice = selected(image, pc=True) if view.pc else selected(image)
        have = s.energy(view)
        if have:
            energy.balance(have)
        elif energy.balance_field_count(view) > 1:
            raise Manual("领奖页精力读数冲突，未提交")
        if choice and have and runner.clock() - start <= 3:
            return Offer(
                choice, have, s.claim_button(view).point, after_gap=attempt > 0
            )
        if attempt < 2:
            detail = "精力余额" if not have else "选中档位" if not choice else "截图"
            runner.log(f"领奖页{detail}仍在刷新，重新读取，不点击")
            runner.wait(0.24)
    if not have:
        raise Manual("未读清领奖页右上角的精力余额，未提交")
    if not choice:
        raise Manual("未确认领奖页选中的是单倍还是双倍，未提交")
    raise Manual("领奖画面读取超时，未提交")


def _check_entry_energy(row, current):
    """One tick may be imminent. Further ticks require elapsed combat time."""
    before = row["before"]["have"]
    if current == before:
        return
    gained = energy.balance(current) - energy.balance(before)
    start = row.get("entered_at", row.get("at"))
    if not 0 < gained <= ENERGY.maximum_gain(start):
        raise Manual(f"进本至领奖精力变化异常 · {before} → {current}，未领取")


def _stable_offer(runner, read, error, interval, row=None):
    """Keep the authorization across gaps, never the previous button position."""
    baseline = None
    ticked = False
    # A PC OCR outlier must not become the baseline. Check the fresh pair
    # against the ledger before allowing any selection or claim.
    pc_entry = row is not None and getattr(runner.device, "is_pc", False) is True

    def observe(_):
        nonlocal baseline, ticked
        current = read()
        if current is None:
            return None
        if baseline is None:
            baseline = current
        if (current.point is None) != (baseline.point is None):
            raise Manual(error)
        if pc_entry:
            return current
        if row is not None:
            _check_entry_energy(row, current.energy)
        if current.choice != baseline.choice:
            raise Manual(error)
        if current.energy != baseline.energy:
            if ticked or not energy.gained_one(baseline.energy, current.energy):
                raise Manual(error)
            runner.log("精力增加 1 点，重新确认原档位和余额")
            baseline, ticked = current, True
        return current

    def matches(previous, current):
        if current.after_gap or previous.energy != current.energy or previous.choice != current.choice:
            return False
        if current.point is None:
            return True
        # claim_button admits a box of +/-18 px horizontally and +/-9 vertically.
        if (abs(previous.point[0] - current.point[0]) > 36
                or abs(previous.point[1] - current.point[1]) > 18):
            raise Manual(error)
        return near(previous.point, current.point, 5)

    pair = stable_pair(runner.wait, observe, matches, interval=interval)
    if not pair:
        raise Manual(error)
    if pc_entry:
        _check_entry_energy(row, pair[1].energy)
    return pair[1]


def stable(runner, settings, row=None):
    second = _stable_offer(runner, lambda: inspect(runner), "领奖页面正在变化，未提交", .22, row)
    if (
        not COST[settings.reward] + settings.reserve
        <= int(second.energy.split("/")[0])
        <= 240
    ):
        raise Manual("领取后低于精力预留值，不会补充")
    return second


def select(runner, settings, row=None):
    if settings.reward == "weekly":
        raise Manual("周本不使用普通历练的奖励选项")
    offer = stable(runner, settings, row)
    if offer.choice != settings.reward:
        runner.wait(0)
        if getattr(runner.device, "is_pc", False) is True:
            runner.device.tap(876, 408 if settings.reward == "double" else 318)
        else:
            runner.device.tap(934, 420 if settings.reward == "double" else 308)
        runner.wait(0.65)
        updated = stable(runner, settings, row)
        if updated.choice != settings.reward or (
            updated.energy != offer.energy
            and not energy.gained_one(offer.energy, updated.energy)
        ):
            raise Manual("档位切换未核实，未点击领取")
        return updated
    return offer


def weekly_result(runner, row, settings):
    left = row["before"].get("weekly")
    if (
        not getattr(runner, "allow_weekly", False)
        or left not in (1, 2, 3)
        or row["before"]["cost"] != 60
        or settings.refill
        or settings.reward != "weekly"
        or row["progress"] != "1/1"
    ):
        raise Manual("未确认周本预算和剩余次数，未提交")

    def verify():
        image = runner.device.screenshot()
        view = runner.vision.read(image)
        state = identify(view)
        runner.report(state)
        if view.pc != (getattr(runner.device, "is_pc", False) is True):
            raise Manual("周本领奖平台已变化，未提交")
        if _offer_gap(view, state, weekly=True):
            return None
        if state.key == "battle_success" and s.victory(view):
            return Offer("weekly", row["before"]["have"], None)
        button = s.weekly_offer(view)
        have = s.energy(view)
        if s.pc_weekly_layout(view):
            # The PC offer omits the weekly quota. Bind it to the exact
            # ledger entry whose stage count and field F prompt we verified.
            verified_count = (
                row.get("id")
                and getattr(runner, "weekly_offer_id", None) == row["id"]
                and getattr(runner, "weekly_left", None) == left
                and row["task"] == s.battle_task(runner.battle_tier, runner.battle_name)
                and selected(image, pc=True) == "single"
            )
            if verified_count and energy.checked_balance(view) is None:
                return None
        else:
            verified_count = s.at(
                view, rf"本周可收取奖励次数[：:]{left}/3", 640, 332, 275, 140, 0.94
            )
        if (
            state.key != "weekly_claim"
            or not button
            or not have.endswith("/240")
            or not settings.reserve + 60 <= int(have.split("/")[0]) <= 240
            or not verified_count
        ):
            raise Manual("未核对周奖励、60 精力和本周次数，未点击领取")
        return Offer("weekly", have, button.point)

    return _stable_offer(runner, verify, "周本结算画面发生变化，未提交", .25, row)


def submit(runner, book, row, settings):
    # Caller holds the ledger lock from entry through settlement.
    if (
        row.get("state") != "verified"
        or not re.fullmatch(r"([1-9]\d?)/\1", row.get("progress", ""))
        or not s.is_battle(row.get("task"))
        or row.get("claim")
        or book.latest("battle") != row
    ):
        raise Manual("本次战斗没有可提交的奖励记录")
    weekly = s.GROUP_BY_NAME.get(row["task"]["name"].rpartition("·")[0]) == "cases"
    if weekly != (settings.reward == "weekly"):
        raise Manual("副本与奖励类型不符，未领取")
    offer = weekly_result(runner, row, settings) if weekly else select(runner, settings, row)
    cost = COST[settings.reward]
    runner.wait(0)
    mode = LABEL[offer.choice]
    pending = book.save(
        row,
        "pending",
        f"{mode}领奖 · 提交前精力 {offer.energy} · 消耗 {cost}",
        claim=offer.choice,
        entry=row["before"]["have"],
        before={
            **row["before"],
            "item": row["task"]["name"],
            "have": offer.energy,
            "cost": cost,
        },
        options={
            **row["options"],
            "reward": settings.reward,
            "reserve": settings.reserve,
        },
    )
    runner.wait(0)
    if offer.point:
        runner.device.tap(*offer.point)
    return pending


def quantities(vision, image, view):
    from .combat import line

    if not s.victory(view):
        return {}
    # In tier I the bonus and base drops have independent rolls. Never multiply
    # one row, and never assign item names to an unknown grid.
    doubles = [s.at(view, "双倍", x, 289, 12, 9) for x in (360, 483, 606, 728)]
    if view.pc:
        if any("双倍" in h.text for h in view.hits):
            return {}
        centers = [(x, 441) for x in (487, 584, 682, 781)]
    elif all(doubles):
        centers = [(x, 398) for x in (325, 448, 571, 695, 817, 941)] + [
            (325, 536),
            (448, 536),
        ]
    elif not any(doubles) and "双倍" not in {h.text for h in view.hits}:
        first = s.at(view, "1600", 448, 398, 145, 46)
        if not first:
            return {}
        x, y = first.point
        centers = [(x + i * 123, y) for i in range(4)]
    else:
        return {}
    numbers = []
    for x, y in centers:
        if view.pc:
            token = s.value(view, r"[1-9]\d{0,3}", x, y, 16, 9, .93)
        else:
            token = line(vision, image, (x - 31, y - 11, x + 31, y + 14))
        if not token.isdecimal() or not 0 < int(token) < 10000:
            return {}
        numbers.append(int(token))
    for i in range(0, len(numbers), 4):
        if (
            numbers[i] != 1600
            or numbers[i + 3] != 150
            or not all(1 <= n <= 20 for n in numbers[i + 1 : i + 3])
        ):
            return {}
    names = ("盎司", "《万物研究》进阶篇", "《万物研究》入门篇", "声望")
    return {name: sum(numbers[i::4]) for i, name in enumerate(names)}


def single_loot(vision, image, view, task):
    """Only label a calibrated stage, tier and single-payout layout."""
    from .combat import line

    if (
        not s.victory(view)
        or not s.at(view, "150", 756, 466, 14, 9)
        or not s.at(view, "消耗[：:]30", 851, 620, 18, 10)
        or any(h.text == "双倍" for h in view.hits)
    ):
        return {}
    if task == s.battle_task("二阶", "燃烧实验"):
        x, coins, amount, material = 509, 632, 2300, "潜质突破材料 · 燃烧"
    elif task == s.battle_task("一阶", "燃烧实验"):
        x, coins, amount, material = 509, 632, 1600, "潜质突破材料 · 燃烧"
    elif task == s.battle_task("一阶", "英雄的道路"):
        x, coins, amount, material = 632, 509, 1600, "手法钻研材料 · 英雄"
    else:
        return {}
    if not s.at(view, str(amount), coins, 467, 14, 9):
        return {}
    qty = line(vision, image, (x - 31, 456, x + 31, 482))
    if not re.fullmatch(r"[1-9]\d?", qty):
        return {}
    return {material: int(qty), "盎司": amount, "声望": 150}


_PC_BONUS_COLUMNS = (417, 514, 612, 711, 809)


def _bonus_slots(view):
    """Match first-row badges by layout and column across consecutive frames."""
    def row(columns, y, tolerance=9):
        return frozenset((x, y) for x in columns if s.at(view, "双倍", x, y, 12, tolerance, .93))

    if not view.pc:
        return row((360, 483, 606, 728), 289)
    # A scrolling grid raises the first row by 12 px and can fill all six
    # columns. Require alignment across columns, not an isolated label.
    raised = row((*_PC_BONUS_COLUMNS, 908), 288, 6)
    if len(raised) >= 2:
        return raised
    return row(_PC_BONUS_COLUMNS, 300)


def pc_double_grid(view):
    """The PC result puts a bonus badge on each of five bonus drops."""
    return bool(
        view.pc
        and s.victory(view)
        and len([h for h in view.hits if not h.icon and h.text == "双倍"]) == 5
        and _bonus_slots(view) == frozenset((x, 300) for x in _PC_BONUS_COLUMNS)
        and s.at(view, "消耗[：:]30", 809, 627, 17, 9, .92)
        and s.at(view, "150", 781, 387, 14, 9, .93)
        and s.at(view, "150", 683, 497, 14, 9, .93)
    )


@dataclass(frozen=True)
class _Receipt:
    loot: dict[str, int]
    button: Hit | None = None
    slots: frozenset[tuple[int, int]] = frozenset()
    counters: tuple[str, int] | None = None


def finish(runner, book, pending, *, review=False):
    saved = (
        review
        and pending["state"] == "verified"
        and pending.get("receipt") is True
        and pending.get("claim") == "single"
        and bool(pending.get("loot"))
    )
    if (
        not pending.get("claim")
        or (pending["state"] != "pending" and not saved)
        or pending != book.latest("battle")
    ):
        raise Manual("没有待核对的领奖记录")
    started = runner.clock()
    deadline = started + 22
    double = pending["claim"] == "double"
    weekly = pending["claim"] == "weekly"
    timeout = "等待结算超时，本次已停止"

    def observe(_):
        if runner.clock() >= deadline:
            raise Manual(timeout)
        image = runner.device.screenshot()
        view = runner.vision.read(image)
        state = identify(view)
        runner.report(state)
        if view.pc != (getattr(runner.device, "is_pc", False) is True):
            raise Manual("结算平台变化，未退出历练")
        if _blank(view):
            return None
        button = s.victory(view) if state.key == "battle_success" else None
        if view.pc and weekly and not review:
            from . import pc_weekly

            # Only this submitted weekly transaction may accept a result
            # without a replay button, or a return to the same difficulty page.
            if state.key == "battle_stage":
                current = pc_weekly.returned_balance(view, pending)
                return _Receipt({}, counters=current) if current else None
            button = button or pc_weekly.result_exit(view)
        if not button:
            if review:
                raise Manual("核对时结算画面发生变化，未退出历练")
            # The PC world HUD briefly fades back in between claiming at
            # the marker and the victory panel. Wait without sending input.
            arena = (state.key in {"weekly_arrived", "weekly_complete"}
                     if weekly else state.key == "battle_arrived")
            if (view.pc and (state.key == "home" or arena) and not view.in_menu
                    and not s.overlay(view) and not s.unexpected_charge(view)
                    and runner.clock() - started <= 4):
                return None
            if view.pc and state.key == "unknown":
                if not weekly and s.pc_weekly_layout(view):
                    raise Manual("结算档位与选择不一致，未操作")
                if ((view.guard or s.unexpected_charge(view, allow_cost=True))
                        and not s.pc_offer_layout(view, weekly=weekly, partial=True)):
                    raise Manual("结算页出现额外消耗或提示，未退出历练")
            if state.key not in (
                "unknown",
                "black",
                "weekly_claim" if weekly else "battle_claim",
                "world_loading",
            ):
                raise Manual("结算画面发生变化，未退出历练")
            return None
        if view.dark or view.transition:
            return None
        if s.unexpected_charge(view, allow_cost=True):
            raise Manual("结算页出现额外消耗或提示，未退出历练")
        if not double and any(h.text == "双倍" for h in view.hits if not h.icon):
            raise Manual("结算档位与选择不一致，未操作")
        # The buttons can fade in before the badges. Wait for evidence of
        # the submitted multiplier, without reopening or repeating the claim.
        slots = _bonus_slots(view) if double else frozenset()
        if double and not slots:
            return None
        # Keep unknown layouts unlabelled. Require two identical observations.
        items = {}
        if pending.get("task") == s.BATTLE:
            items = quantities(runner.vision, image, view)
        elif pending["claim"] == "single":
            items = single_loot(runner.vision, image, view, pending.get("task"))
        if review and not items:
            raise Manual("未能核对上次单倍结算的掉落清单，未退出历练")
        if saved and items != pending["loot"]:
            raise Manual("掉落与上次记录不符，未退出历练")
        return _Receipt(items, button, slots)

    def matches(a, b):
        if a.counters or b.counters:
            return a.counters == b.counters
        return (
            a.loot == b.loot and a.button.text == b.button.text
            and near(a.button.point, b.button.point, 5)
            and (not double or not a.slots.isdisjoint(b.slots))
        )

    runner.wait(.48)
    pair = stable_pair(runner.wait, observe, matches, attempts=46, interval=.48)
    if not pair:
        raise Manual(timeout)
    latest = pair[1]
    if latest.counters:
        return book.save(
            pending, "verified", "已核实周奖励次数与精力扣减",
            loot={}, receipt=True, evidence="weekly_counters",
        )
    message = "历练成功 · " + (
        "、".join(f"{k} +{n}" for k, n in latest.loot.items()) or "已获得奖励"
    )
    # Preserve an already-saved receipt and timestamp on manual review.
    result = pending if saved else book.save(
        pending, "verified", message, loot=latest.loot, receipt=True
    )
    runner.wait(0)
    runner.device.tap(*latest.button.point)
    runner.wait(1.2)
    return result
