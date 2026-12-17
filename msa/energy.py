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
    return min(
        settings.cap or 240,
        240 - settings.reserve,
        (settings.rounds + weekly_count) * 30
        if settings.reward == "single"
        else settings.rounds * 60,
    )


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
        settings.refill
        and not used
        and 0 <= current <= 180
        and current - settings.reserve < 30
        and not choose(settings, current, remaining)
        and choose(settings, current + 60, remaining) is not None
    )


@dataclass(frozen=True)
class Stock:
    held: int
    crystals: int
    energy: str
    button: tuple


def offer(view):
    button = s.at(view, "确认", 782, 544, 16, 9, 0.95)
    stock = s.amount(view, 580, 343, 14)
    price = s.amount(view, 700, 343, 17)
    wallet = s.amount(view, 1175, 40, 26)
    if (
        not view.stabilizer_selected
        or view.guard
        or identify(view).key != "energy_refill"
        or not button
        or not s.at(view, "消耗1稳定剂补充60精力", 640, 399, 22, 10, 0.96)
        or not s.at(view, "取消", 495, 544, 16, 9, 0.95)
        or any(
            "消耗" in h.text
            and h.text != "消耗1稳定剂补充60精力"
            or any(t in h.text for t in ("购买", "兑换", "支付", "不足", "反应釜晶体"))
            for h in view.hits
            if not h.icon
        )
        or stock is None
        or not 1 <= stock <= 9999
        or price != wallet
        or wallet is None
    ):
        raise Manual("未同时确认稳定剂、库存与选中框，不会点击确认")
    return Stock(stock, wallet, s.energy(view), button.point)


def reconcile(runner, book, row):
    from .combat import read

    def inspect():
        view = read(runner)
        if view.scene not in ("training", "battle_stage") or s.overlay(view):
            raise Manual("请回到历练目录或难度页核对稳定剂，不会再次使用")
        return s.energy(view)

    have = inspect()
    runner.wait(0.3)
    if not have or have != inspect():
        raise Manual("精力读数不稳定，等待手动核对")
    before = row["before"]
    change = balance(have) - balance(before["have"])
    if change not in (60, 61):
        raise Manual("未确认精力增加 60 点，已暂停后续操作。请检查道具与精力")
    book.save(
        row,
        "complete",
        f"稳定剂 1 支 · 精力 {before['have']} → {have}",
        after={"have": have},
        matched=True,
    )
    return have


def restore(runner, book, have):
    from .combat import read
    from .combat_nav import wait_for

    if runner.stabilizer_used or balance(have) > 180:
        raise Manual("本次不再允许补充精力")
    # The caller holds the ledger lock and checked the entrance on two frames.
    page = read(runner)
    if (
        s.tier(page) != runner.battle_tier
        or not s.entrance(page, runner.battle_tier, runner.battle_name)
        or s.energy(page) != have
        or not s.at(page, r"\d+/240[+＋]", 1055, 40, 15, 9, 0.91)
    ):
        raise Manual("未找到难度页的精力加号，未补充")
    runner.wait(0)
    runner.device.tap(1097, 41)
    runner.wait(1)
    first = offer(read(runner))
    runner.wait(0.25)
    second = offer(read(runner))
    if first != second or second.energy != have:
        raise Manual("补充数量或余额发生变化，未提交")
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
        "仅使用 1 支稳定剂，补充 60 精力",
        {},
        replay=True,
    )
    runner.wait(0)
    runner.stabilizer_used = True
    pending = book.boundary(
        row, runner, second.button, "已记录稳定剂和精力，等待核对，不重复提交"
    )
    runner.wait(1.25)
    wait_for(runner, {"battle_stage"}, 10)
    return reconcile(runner, book, pending)
