"""One bounded energy decision per round. Premium currency is never selected."""

from dataclasses import dataclass

from . import screens as s
from .flow import Manual
from .states import identify


class Insufficient(Manual):
    """A stable balance below the next entry cost is a normal stop."""


def balance(value):
    try:
        n, maximum = map(int, value.split("/"))
        if maximum == 240 and 0 <= n <= maximum:
            return n
    except (ValueError, AttributeError):
        pass
    raise Manual("精力读数异常，未执行")


def minimum(settings):
    return 60 if settings.reward == "double" else 30


def gained_one(before, after):
    """A single tick is a reason to sample again, never proof of a debit."""
    return balance(after) == balance(before) + 1


def budget(settings, weekly_count=0):
    available = 240 - settings.reserve
    if available >= minimum(settings):
        available += settings.refill_allowance * 60
    return min(
        settings.cap or available,
        available,
        (settings.rounds + weekly_count) * 30
        if settings.reward == "single"
        else settings.rounds * 60,
    )


def budget_label(settings, remaining):
    if settings.refill and settings.refill_limit == -1 and not settings.cap:
        return "按稳定剂库存补充"
    return f"剩余预算 {remaining} 精力"


def choose(settings, current, remaining, weekly=False):
    usable = min(remaining, current - settings.reserve)
    if weekly:
        return "weekly" if usable >= 60 else None
    if usable >= 60 and settings.reward in ("auto", "double"):
        return "double"
    if usable >= 30 and settings.reward in ("auto", "single"):
        return "single"
    return None


def can_restore(settings, current, remaining, used):
    # Never spend a stabilizer just to convert a valid 30-point run into a double.
    return (
        0 <= used < settings.refill_allowance
        and 0 <= current <= 180
        and current - settings.reserve < minimum(settings)
        and not choose(settings, current, remaining)
        and choose(settings, current + 60, remaining) is not None
    )


def may_restore(runner, settings, current, remaining):
    return getattr(runner, "stabilizer_stock", None) != 0 and can_restore(
        settings, current, remaining, runner.stabilizer_used
    )


@dataclass(frozen=True)
class Stock:
    held: int
    crystals: int
    energy: str
    button: tuple


def inventory(view):
    layout = s.refill_layout(view)
    stock = s.amount(view, *layout.item, 14)
    price = s.amount(view, *layout.crystal, 17)
    wallet = s.amount(view, layout.wallet_x, 40, 26)
    if (not s.refill_cancel(view) or stock is None or not 0 <= stock <= 9999
            or price != wallet or wallet is None):
        return None
    return stock, wallet


def preview_valid(view, pattern):
    layout = s.refill_layout(view)
    return bool(
        identify(view).key == "energy_refill"
        and s.at(view, pattern, 640, layout.cost_y, 23)
        and s.at(view, "确认", *layout.confirm, 16)
        and s.refill_cancel(view)
        and s.energy(view)
    )


def offer(view):
    layout = s.refill_layout(view)
    button = s.at(view, "确认", *layout.confirm, 16, 9, 0.95)
    values = inventory(view)
    if (
        not view.stabilizer_selected
        or view.guard
        or identify(view).key != "energy_refill"
        or not button
        or not s.at(view, "消耗1稳定剂补充60精力", 640, layout.cost_y, 22, 10, 0.96)
        or not s.energy(view)
        or sum(h.text == "确认" for h in view.hits) != 1
        or any(
            "消耗" in h.text
            and h.text != "消耗1稳定剂补充60精力"
            or any(t in h.text for t in ("购买", "兑换", "支付", "不足", "反应釜晶体"))
            for h in view.hits
            if not h.icon
        )
        or not values or values[0] == 0
    ):
        raise Manual("未同时确认稳定剂、库存与选中框，不会点击确认")
    stock, wallet = values
    balance(s.energy(view))
    return Stock(stock, wallet, s.energy(view), button.point)


def _verify_pc_stock(runner, page, before):
    """Re-open a verified stage preview and cancel even when stock disagrees."""
    from .combat import read
    from .combat_nav import wait_for

    point = s.refill_icon(page)
    if (not point or not s.entrance(page, runner.battle_tier, runner.battle_name)):
        raise Manual("未能重新核对稳定剂库存，不会重复补充")
    runner.wait(0)
    runner.device.tap(*point)
    runner.wait(1)
    first = read(runner)
    runner.wait(.25)
    second = read(runner)
    cancel = s.refill_cancel(second)
    if (not first.pc or not second.pc or not cancel or not s.refill_cancel(first)
            or s.refill_cancel(first).point != cancel.point):
        raise Manual("无法核对补充后的取消按钮，未再次操作")
    runner.wait(0)
    runner.device.tap(*cancel.point)
    wait_for(runner, {"battle_stage"}, 10)
    expected = before["held"] - 1, before["crystals"]
    if any(inventory(v) != expected or s.energy(v) != s.energy(page) for v in (first, second)):
        raise Manual("未确认稳定剂减少 1 支且晶体不变，停止后续操作")
    return {"held": expected[0], "crystals": expected[1]}


def reconcile(runner, book, row):
    from .combat import read

    def inspect():
        view = read(runner)
        if view.scene not in ("training", "battle_stage") or s.overlay(view):
            raise Manual("未识别到历练页面，不会重复使用稳定剂")
        return view

    first = inspect()
    runner.wait(0.3)
    second = inspect()
    have = s.energy(second)
    if (not have or have != s.energy(first) or first.pc != second.pc
            or (second.pc and s.refill_icon(first) != s.refill_icon(second))):
        raise Manual("精力读数不稳定，已停止")
    before = row["before"]
    change = balance(have) - balance(before["have"])
    if change not in (60, 61):
        raise Manual("未确认精力增加 60 点，已暂停后续操作。请检查道具与精力")
    after = {"have": have}
    if second.pc:
        after.update(_verify_pc_stock(runner, second, before))
    book.save(
        row,
        "complete",
        f"稳定剂 1 支 · 精力 {before['have']} → {have}",
        after=after,
        matched=True,
    )
    return have


def restore(runner, book, have, settings):
    from .combat import read
    from .combat_nav import wait_for

    if not may_restore(runner, settings, balance(have), runner.battle_budget):
        raise Manual("本次不再允许补充精力")
    # The caller holds the ledger lock and checked the entrance on two frames.
    page = read(runner)
    if (
        s.tier(page) != runner.battle_tier
        or not s.entrance(page, runner.battle_tier, runner.battle_name)
        or s.energy(page) != have
        or not (point := s.refill_icon(page))
    ):
        raise Manual("未找到难度页的精力加号，未补充")
    runner.wait(0)
    runner.device.tap(*point)
    runner.wait(1)
    first_view = read(runner)
    runner.wait(0.25)
    second_view = read(runner)
    if all(
        identify(view).key == "energy_refill"
        and not view.guard
        and s.energy(view) == have
        and s.amount(view, *s.refill_layout(view).item, 14) == 0
        and view.pc == page.pc
        and s.refill_cancel(view)
        for view in (first_view, second_view)
    ):
        runner.wait(0)
        runner.device.tap(*s.refill_cancel(second_view).point)
        wait_for(runner, {"battle_stage"}, 10)
        raise Insufficient("稳定剂已用完，未使用晶体")
    first = offer(first_view)
    second = offer(second_view)
    if first != second or second.energy != have or first_view.pc != page.pc or second_view.pc != page.pc:
        raise Manual("补充数量或余额发生变化，未提交")
    expected = getattr(runner, "stabilizer_stock", None)
    if expected is not None and second.held != expected:
        raise Manual("稳定剂库存与上次补充记录不符，未继续使用")
    row = book.preview(
        "refill",
        s.REFILL,
        {
            "item": "稳定剂",
            "held": second.held,
            "crystals": second.crystals,
            "have": have,
            "cost": 1,
        },
        f"本次第 {runner.stabilizer_used + 1} 支稳定剂，补充 60 精力",
        {},
        replay=True,
    )
    runner.wait(0)
    runner.stabilizer_used += 1
    pending = book.boundary(row, runner, second.button, "正在使用 1 支稳定剂")
    runner.wait(1.25)
    wait_for(runner, {"battle_stage"}, 10)
    after = reconcile(runner, book, pending)
    runner.stabilizer_stock = second.held - 1
    label = "核实剩余" if page.pc else "预计剩余"
    runner.log(f"已用稳定剂 {runner.stabilizer_used} 支 · {label} {runner.stabilizer_stock} 支")
    return after
