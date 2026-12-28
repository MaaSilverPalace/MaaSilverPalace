"""One bounded energy decision per round. Premium currency is never selected."""

from dataclasses import dataclass

from . import screens as s
from .flow import Manual
from .states import identify
from .ui_stability import near, stable_pair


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


def balance_field_count(view):
    return sum(
        not h.icon and h.score >= .9 and "/" in h.text
        and h.point[0] >= 955 and 28 <= h.point[1] <= 52 for h in view.hits
    )


def checked_balance(view):
    """An empty field may recover, while competing counters veto input."""
    value = s.energy(view)
    if not value and not balance_field_count(view):
        return None
    return balance(value)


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


def _other_cost(view):
    return any(
        ("消耗" in h.text and h.text != "消耗1稳定剂补充60精力")
        or any(t in h.text for t in ("购买", "兑换", "支付", "不足", "晶体",
                                     "充值", "付费", "溢出", "额外", "重试", "上限"))
        for h in view.hits if not h.icon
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
        or _other_cost(view)
        or not values or values[0] == 0
    ):
        raise Manual("未同时确认稳定剂、库存与选中框，不会点击确认")
    stock, wallet = values
    balance(s.energy(view))
    return Stock(stock, wallet, s.energy(view), button.point)


def _wait_refill_state(runner, keys, first=None, seconds=5):
    """Wait for a refill dialog transition, tolerating partial fade-in frames."""
    from .combat import read

    end = runner.clock() + seconds
    view = first
    while True:
        if view is not None:
            state = identify(view)
            if state.key in keys:
                return view
            if state.mode == "manual" and state.key not in ("battle_stage", "battle_map", "energy", "energy_refill"):
                raise Manual(state.summary + "，已停止")
        if runner.clock() >= end:
            raise Manual(f"未核实目标页面，已停止 · {runner.last_state.summary}")
        runner.wait(0.35)
        view = read(runner)


def _same_button(first, second):
    """Both OCR centers are already inside the same validated button region."""
    return near(first, second, 5)


def _verify_pc_stock(runner, page, before):
    """Re-open a verified stage preview and cancel even when stock disagrees."""
    from .combat import read
    from .combat_nav import wait_for

    point = s.refill_icon(page)
    stage, tier = s.stage_name(page), s.tier(page)
    # A separate review has no active battle target. The two observed
    # pages identify the preview location without starting that battle.
    if (not point or page.scene not in ("training", "battle_stage")
            or (page.scene == "battle_stage" and not s.entrance(page, tier, stage))
            or (runner.task == "battle"
                and (stage, tier) != (runner.battle_name, runner.battle_tier))):
        raise Manual("未能重新核对稳定剂库存，不会重复补充")
    runner.wait(0)
    runner.device.tap(*point)
    runner.wait(1)
    selector = _wait_refill_state(runner, {"energy_refill"}, read(runner), 5)
    if not selector.pc:
        raise Manual("补充窗口平台已变化，未再次操作")
    first, second, cancel = _selector_pair(runner, selector, closing=True)
    runner.wait(0)
    runner.device.tap(*cancel)
    wait_for(runner, {page.scene}, 10)
    expected = before["held"] - 1, before["crystals"]
    shown = s.energy(second)
    # Passive regeneration can occur while opening the inventory preview.
    if (any(inventory(v) != expected for v in (first, second))
            or (shown != s.energy(page) and not gained_one(s.energy(page), shown))
            or balance(shown) - balance(before["have"]) not in (60, 61)):
        raise Manual("未确认稳定剂减少 1 支且晶体不变，停止后续操作")
    return {"held": expected[0], "crystals": expected[1], "have": shown}


def reconcile(runner, book, row, *, receipt=None):
    from .combat import read

    page_id = None
    before = row["before"]
    # The inventory receipt may update before the stage HUD. Ignore only
    # the original balance, and only until the first fresh reading.
    cached = before["have"] if receipt is not None else None

    def inspect(_):
        nonlocal page_id, cached
        view = read(runner)
        if view.dark or view.transition or (view.scene == "unknown" and not s.overlay(view)):
            return None
        if view.scene not in ("training", "battle_stage") or s.overlay(view):
            raise Manual("未识别到历练页面，不会重复使用稳定剂")
        stage, tier = s.stage_name(view), s.tier(view)
        if view.scene == "battle_stage" and (not stage or not tier):
            return None
        identity = (view.pc, view.size, view.scene, stage, tier)
        if page_id and page_id != identity:
            raise Manual("精力核对页面已变化，不会重复使用稳定剂")
        page_id = identity
        have = s.energy(view)
        if not have or have == cached:
            return None
        cached = None
        return view, have, s.refill_icon(view)

    def matches(a, b):
        if a[1] != b[1]:
            if gained_one(a[1], b[1]):
                return False
            raise Manual("精力读数不稳定，已停止")
        return (not b[0].pc or receipt is not None
                or (a[2] and b[2] and near(a[2], b[2], 4)))

    pair = stable_pair(runner.wait, inspect, matches, interval=.3)
    if not pair:
        raise Manual("精力读数不稳定，已停止")
    second, have, _ = pair[1]
    change = balance(have) - balance(before["have"])
    if change not in (60, 61):
        raise Manual("未确认精力增加 60 点，已暂停后续操作。请检查道具与精力")
    after = {"have": have}
    if receipt is not None:
        held, crystals, shown = receipt
        if ((held, crystals) != (before["held"] - 1, before["crystals"])
                or (shown != have and not gained_one(shown, have))):
            raise Manual("未确认稳定剂减少 1 支且晶体不变，停止后续操作")
        after.update(held=held, crystals=crystals)
    elif second.pc:
        after.update(_verify_pc_stock(runner, second, before))
    if not second.pc and second.scene == "battle_stage":
        # No input followed this Android receipt. It can start the next
        # entrance check, but only the next fresh frame can provide a tap.
        runner.refill_stage_frame = second
    book.save(
        row,
        "complete",
        f"稳定剂 1 支 · 精力 {before['have']} → {after['have']}",
        after=after,
        matched=True,
    )
    return after["have"]


def _confirm_exchange(runner, book, row, page, settings):
    """Only continue the active choice, never a quantity dialog found on startup."""
    from .combat import read

    before = row["before"]
    first = s.stabilizer_exchange(page)
    if (not first or row["kind"] != "refill" or row["state"] != "pending"
            or row.get("exchangeSent") or before["item"] != "稳定剂" or before["cost"] != 1
            or first[0] != before["held"] or balance(first[1]) > 180
            or (first[1] != before["have"] and not gained_one(before["have"], first[1]))):
        raise Manual("稳定剂数量、库存或精力不符，未确认兑换")

    def observe(index):
        if not index:
            return first
        view = read(runner)
        if view.pc != page.pc or view.size != page.size or view.guard:
            raise Manual("兑换窗口发生变化，未确认")
        if view.dark or (view.scene == "unknown" and not view.hits):
            return None
        current = s.stabilizer_exchange(view)
        if not current or current[0] != before["held"]:
            raise Manual("未核实稳定剂兑换数量或库存，未确认")
        if current[1] != before["have"] and not gained_one(before["have"], current[1]):
            raise Manual("兑换精力读数冲突，未确认")
        return current

    def matches(previous, current):
        return (previous[1] == current[1] and _same_button(previous[2], current[2])
                and _same_button(previous[3], current[3]))

    pair = stable_pair(runner.wait, observe, matches)
    if not pair:
        raise Manual("兑换按钮或精力读数持续不稳定，未确认")
    second = pair[1]
    if book.latest("refill") != row:
        raise Manual("稳定剂兑换记录已变化，未确认")
    # The first selector click reserved one use. Re-evaluate *that* use, as a
    # natural tick can now pay for the round without spending a stabilizer.
    if not can_restore(settings, balance(second[1]), runner.battle_budget, runner.stabilizer_used - 1):
        from .combat_nav import wait_for

        runner.wait(0)
        runner.device.tap(*second[3])
        returned = wait_for(runner, {"battle_stage", "energy_refill"}, 10,
                            transient=("energy_exchange",))
        if returned.scene == "energy_refill":
            _leave_refill(runner, returned, before, cancelled=True)
            returned = wait_for(runner, {"battle_stage"}, 10, transient=("energy_refill",))
        if (returned.pc != page.pc or s.energy(returned) != second[1]
                or not s.entrance(returned, runner.battle_tier, runner.battle_name)):
            raise Manual("取消兑换后未核实原副本和精力，已停止")
        runner.stabilizer_used -= 1
        return book.save(row, "cancelled", "精力自然恢复，已取消兑换", after={"have": second[1]})
    runner.wait(0)
    pending = book.save(row, "pending", "已核对兑换 1 支稳定剂 · 补充 60 精力",
                        exchangeSent=True, before={**before, "have": second[1]})
    runner.wait(0)
    runner.device.tap(*second[2])
    return pending


def _selector_pair(runner, first, *, closing=False):
    """Wait through incomplete frames. Discard positions across a gap, not the stock check."""
    from .combat import read

    known = {}
    reason = "补充窗口尚未稳定"

    def observe(attempt):
        nonlocal reason
        view = read(runner) if attempt else first
        if view.pc != first.pc or view.size != first.size or view.guard:
            raise Manual("补充窗口或设备发生变化，已停止")
        fading = view.dark or view.transition or (view.scene == "unknown" and not view.hits)
        if not fading and identify(view).key != "energy_refill":
            raise Manual("已离开精力补充窗口，已停止")
        layout = s.refill_layout(view)
        held = s.amount(view, *layout.item, 14)
        if not closing and held != 0 and _other_cost(view):
            raise Manual("补充窗口出现其他消耗或警告，未提交")
        # A missing control invalidates its position, not the independent
        # stock and price readings on the same frame.
        for key, value in (("held", held), ("crystals", s.amount(view, *layout.crystal, 17)),
                           ("crystals", s.amount(view, layout.wallet_x, 40, 26))):
            if value is not None and known.setdefault(key, value) != value:
                raise Manual("稳定剂库存或晶体余额发生变化，已停止")
        have = checked_balance(view)
        if have is not None:
            previous = known.setdefault("have", have)
            if have != previous and have != previous + 1:
                raise Manual("补充页面精力读数冲突，已停止")
            known["have"] = have
        if fading:
            reason = "等待补充窗口重新出现超时"
            return None
        cancel = s.refill_cancel(view)
        confirm = s.at(view, "确认", *layout.confirm, 16, 9, .95)
        stock = inventory(view)
        needs_offer = not closing and held != 0
        if not cancel or (needs_offer and not confirm):
            reason = "未连续识别到补充窗口按钮"
        elif have is None or (stock is None and (closing or held != 0)):
            reason = "未连续读清精力、稳定剂库存或晶体余额"
        elif needs_offer and not (view.stabilizer_selected and s.at(
            view, "消耗1稳定剂补充60精力", 640, layout.cost_y, 22, 10, .96
        )):
            reason = "未连续确认稳定剂选中框和消耗说明"
        else:
            reason = "补充窗口按钮位置或精力读数持续不稳定"
            return view, cancel.point, confirm.point if needs_offer else None
        return None

    def matches(previous, current):
        return (s.energy(previous[0]) == s.energy(current[0])
                and _same_button(previous[1], current[1])
                and (current[2] is None or _same_button(previous[2], current[2])))

    pair = stable_pair(runner.wait, observe, matches)
    if not pair:
        raise Manual(reason + "，已停止")
    return pair[0][0], pair[1][0], pair[1][1]


def _leave_refill(runner, page, before, *, cancelled=False):
    """Check both balances before dismissing the returned selector."""
    _, fresh, cancel = _selector_pair(runner, page, closing=True)
    stock = inventory(fresh)
    have = s.energy(fresh)
    spent = 0 if cancelled else 1
    gain = balance(have) - balance(before["have"]) - spent * 60
    if stock != (before["held"] - spent, before["crystals"]) or gain not in (0, 1):
        raise Manual("未核实返回后的精力、稳定剂余量或晶体不变，不重复兑换")
    runner.wait(0)
    runner.device.tap(*cancel)
    return (*stock, have)


def dismiss_refill_result(runner, view):
    """A PC energy receipt may only appear when loading into the fight."""
    from .combat import read
    from .free_rewards import close_button, dismissal_blocked

    def close(index):
        frame = read(runner) if index else view
        if frame.pc != view.pc or frame.size != view.size or dismissal_blocked(frame):
            raise Manual("精力回执已变化，未点击")
        amounts = [h.text for h in frame.hits if not h.icon and h.text.isdecimal()]
        if amounts and amounts != ["60"]:
            raise Manual("精力回执已变化，未点击")
        if frame.dark or frame.transition:
            return None
        if frame.scene not in ("item_received", "unknown"):
            raise Manual("精力回执已变化，未点击")
        y, dx, dy = (439, 12, 11) if frame.pc else (465, 16, 14)
        if s.at(frame, "60", 640, y, dx, dy, .95):
            return close_button(frame)

    if getattr(runner, "refill_result_pending", False) is not True or view.scene != "item_received":
        raise Manual("未确认本局的 60 精力回执，未点击")
    pair = stable_pair(runner.wait, close, lambda a, b: near(a.point, b.point, 5))
    if not pair:
        raise Manual("未连续核实本局的 60 精力回执，未点击")
    runner.refill_result_pending = False
    runner.wait(0)
    runner.device.tap(*pair[1].point)
    runner.log("已关闭补充 60 精力的物品结果")
    runner.wait(.65)


def _refill_stage(runner, have):
    """A missing control or a recovery tick invalidates the caller's stage pair."""
    from .combat import read

    page = read(runner)
    last = have

    def sample(index):
        nonlocal last
        view = read(runner) if index else page
        if view.pc != page.pc or view.size != s.BASE or s.overlay(view):
            raise Manual("补充前历练页面发生变化，未补充")
        if view.dark or view.transition or view.scene == "unknown":
            return None
        if view.scene != "battle_stage" or not s.entrance(view, runner.battle_tier, runner.battle_name):
            raise Manual("补充前未核实原副本和难度，未补充")
        if checked_balance(view) is None:
            return None
        current = s.energy(view)
        if current != last and (last != have or not gained_one(have, current)):
            raise Manual("补充前精力读数发生变化，未补充")
        last = current
        point = s.refill_icon(view)
        return (view, current, point) if point else None

    first = sample(0)
    if first and first[1] == have:
        return page, have  # Uninterrupted continuation of the verified entrance.
    pair = stable_pair(runner.wait, lambda i: sample(i) if i else first,
                       lambda a, b: a[1] == b[1] and near(a[2], b[2], 4))
    if not pair:
        raise Manual("未连续确认原副本精力加号或余额，未补充")
    fresh, current, _ = pair[1]
    if current != have:
        runner.log("补充前精力自然恢复 1 点，已重新核实")
    return fresh, current


def restore(runner, book, have, settings):
    from .combat import read
    from .combat_nav import wait_for

    if not may_restore(runner, settings, balance(have), runner.battle_budget):
        raise Manual("本次不再允许补充精力")
    # The caller holds the ledger lock and checked the entrance on two frames.
    page, have = _refill_stage(runner, have)
    if not may_restore(runner, settings, balance(have), runner.battle_budget):
        return have
    point = s.refill_icon(page)
    if not point:
        raise Manual("未找到难度页的精力加号，未补充")
    runner.wait(0)
    runner.device.tap(*point)
    runner.wait(1)
    selector = _wait_refill_state(runner, {"energy_refill"}, read(runner), 5)
    first_view, second_view, cancel = _selector_pair(runner, selector)
    current = s.energy(second_view)
    if page.pc != selector.pc or (current != have and not gained_one(have, current)):
        raise Manual("补充前精力或页面发生变化，未提交")
    have = current
    needed = may_restore(runner, settings, balance(have), runner.battle_budget)
    empty = all(s.amount(v, *s.refill_layout(v).item, 14) == 0 for v in (first_view, second_view))
    if not needed or empty:
        runner.wait(0)
        runner.device.tap(*cancel)
        wait_for(runner, {"battle_stage"}, 10, transient=("energy_refill",))
        if not needed:
            runner.log("精力自然恢复，已取消补充")
            return have
        raise Insufficient("稳定剂已用完，未使用晶体")
    first = offer(first_view)
    second = offer(second_view)
    if (first.held, first.crystals) != (second.held, second.crystals):
        raise Manual("稳定剂库存或晶体余额发生变化，未提交")
    if first.energy != second.energy or second.energy != have:
        raise Manual("补充页面精力读数不稳定，未提交")
    if not _same_button(first.button, second.button):
        raise Manual("补充确认按钮位置发生变化，未提交")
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
    next_page = _wait_refill_state(runner, {"battle_stage", "energy_exchange"}, None, 10)
    receipt = None
    if identify(next_page).key == "energy_exchange":
        pending = _confirm_exchange(runner, book, pending, next_page, settings)
        if pending["state"] == "cancelled":
            return pending["after"]["have"]
        runner.refill_result_pending = True
        runner.wait(1)
        result = wait_for(runner, {"battle_stage", "energy_refill", "item_received"}, 10,
                          transient=("energy_exchange",))
        if result.scene == "item_received":
            dismiss_refill_result(runner, result)
            result = wait_for(runner, {"battle_stage", "energy_refill"}, 10)
        if result.scene == "energy_refill":
            receipt = _leave_refill(runner, result, pending["before"])
            result = wait_for(runner, {"battle_stage", "item_received"}, 10,
                              transient=("energy_refill",))
            if result.scene == "item_received":
                dismiss_refill_result(runner, result)
                wait_for(runner, {"battle_stage"}, 10)
    after = reconcile(runner, book, pending, receipt=receipt)
    runner.stabilizer_stock = second.held - 1
    label = "核实剩余" if page.pc else "预计剩余"
    runner.log(f"已用稳定剂 {runner.stabilizer_used} 支 · {label} {runner.stabilizer_stock} 支")
    return after
