"""Validate café spending options and verify rewards, receipts and balances."""

from __future__ import annotations

from . import pc_coffee
from .coffee_view import (
    STAGES,
    _completed,
    _menu_balance,
    _pc_clear,
    clear_cards,
    crystal_info,
    settlement,
    settlement_pending,
    settlement_terms,
)
from .flow import Manual
from .recovery import SCHEDULE
from .warrant import inside


def config(options):
    if not isinstance(options, dict) or options.keys() - {
        "reserve",
        "stage",
        "allowFirst",
        "claimReward",
        "peakLimit", "autoPeak", "clearOnly",
    }:
        raise ValueError("工坊选项无效")
    key = options.get("stage", "intro")
    reserve = options.get("reserve", 0)
    if (
        not isinstance(key, str)
        or key not in STAGES
        or type(options.get("allowFirst", False)) is not bool
        or type(options.get("claimReward", False)) is not bool
        or type(options.get("autoPeak", False)) is not bool
        or type(options.get("clearOnly", False)) is not bool
        or (options.get("autoPeak") and (
            key != "peak" or "peakLimit" in options or options.get("claimReward") is not True
        ))
        or (options.get("clearOnly") and (key == "peak" or options.get("claimReward")))
        or ("peakLimit" in options and (
            key != "peak" or type(options["peakLimit"]) is not int
            or options["peakLimit"] not in range(2, 101, 2)
        ))
        or type(reserve) != int
        or not 0 <= reserve <= 300
    ):
        raise ValueError("请选择受支持的工坊关卡和行程下限")
    return STAGES[key], reserve


def _regenerated(before, after):
    if isinstance(before, int):
        return after == before + 1
    return after == {**before, "have": before["have"] + 1}


def _stable_schedule(runner, read, *, result=False, reserve=0, previous=None, max_have=None):
    """A tick starts a new pair. Keep the previous spending terms across gaps."""
    from .jobs import stable
    from .leisure import check_change

    last = None
    allowed = None
    seen = {}
    stale = False

    def blocked(view):
        nonlocal stale, allowed
        terms = settlement_terms(view, reserve=reserve, max_have=max_have)
        if terms is None:
            return True
        # PC may still be painting the last verified selection after a minus
        # tap. Wait for the change; never repeat the tap on the old frame.
        stale = view.pc and not seen and previous == terms and view.scene == "coffee_result"
        if stale:
            return False
        for key, value in terms.items():
            if key == "have":
                allowed = check_change(allowed, value)
            elif key in seen and seen[key] != value:
                raise Manual("结算标价、份数或行程读数冲突，已停止操作")
        seen.update(terms)
        return False

    def observe(view):
        nonlocal last, allowed
        if stale or (result and settlement_pending(view)):
            return None
        reading = read(view)
        if reading is None:
            # A fading start button does not invalidate a legible ticket count.
            if not result and view.pc and view.scene == "coffee_peak" and (balance := _menu_balance(view)):
                allowed = check_change(allowed, balance[0])
            return None
        current, point = reading
        if last is not None and last != current and not _regenerated(last, current):
            raise Manual("关卡、标价或行程读数冲突，已停止操作")
        if not result:
            allowed = check_change(allowed, current if isinstance(current, int) else current["have"])
        last = current
        return current, point

    return stable(runner, observe, same=lambda previous, current: previous == current,
                  blocked=blocked if result else None)


def _peak_total(row, balance=None):
    """Maximum spend allowed by score and reserve, not a required quantity."""
    if type(row.get("score")) is not int or row["score"] < 500:
        raise Manual("峰值营业未确认可领取的份数")
    usable = (row["before"]["have"] if balance is None else balance) - row["options"].get("reserve", 0)
    return 2 * min(50, row["score"] // 500, usable // 2)


def _peak_selection(runner, row, *, resume=False):
    if _peak_total(row) < 2:
        raise Manual("可用行程不足一份")
    expected = None
    previous = None
    minimum = row["before"]["have"]
    reserve = row["options"].get("reserve", 0)
    while True:
        max_have = row["before"]["have"] + SCHEDULE.maximum_gain(row.get("entered_at", row.get("at")))

        def read(view, expected=expected, minimum=minimum, max_have=max_have):
            if resume and (not view.pc or not pc_coffee.peak_coin_amounts(view)):
                return None
            # Android keeps the selected count even if the balance regenerates
            # while the result is open. Cross-check it against the price.
            end, point = settlement(view, 2, claim=True, score=row["score"], portions=expected,
                                    auto_peak=True, reserve=reserve)
            selected = end["rewardCost"] // 2
            # A long round can straddle a recovery tick. Never fund a new
            # spending budget from an unexplained extra digit in the header.
            if not minimum <= end["have"] <= max_have:
                raise Manual("行程余额与本局开始时不符，未提交")
            target = _peak_total(row, end["have"]) // 2
            if view.pc and selected < _peak_total(row) // 2:
                raise Manual("份数低于本局预期，未提交")
            if selected <= target:
                return end, point
            minus = view.single("peak_minus")
            if not minus:
                return None
            if not inside(minus, (530, 350) if view.pc else (503, 352), 4, 4):
                raise Manual("未识别到峰值营业减少份数按钮")
            return end, minus.point

        end, point = _stable_schedule(runner, read, result=True, reserve=reserve,
                                     previous=previous, max_have=max_have)
        minimum = end["have"]
        if end["rewardCost"] <= _peak_total(row, minimum):
            return end, point
        runner.wait(0)
        runner.device.tap(*point)
        selected = end["rewardCost"] // 2
        previous = {"have": minimum, "cost": str(end["rewardCost"]),
                    "portions": f"{selected}/{min(50, row['score'] // 500)}"}
        expected = selected - 1
        runner.wait(.35)


def claim_reward(runner, book, row, *, resume=False):
    """An unpaid round can submit once. Review never replays a claim."""
    stage, reserve = config(row["options"])
    if (row["options"].get("claimReward") is not True or row["state"] != "pending"
            or row.get("claimSent") or row["before"]["item"] != stage.name
            or row["before"]["cost"] != stage.reward or book.latest("coffee") != row):
        raise Manual("本局领奖记录不匹配，不会重复领取")
    auto = row["options"].get("autoPeak")
    if auto:
        end, point = _peak_selection(runner, row, resume=resume)
    else:
        end, point = _stable_schedule(
            runner, lambda f: settlement(f, stage.reward, claim=True, score=row.get("score")), result=True
        )
    total = end["rewardCost"]
    if auto:
        if total not in range(2, _peak_total(row, end["have"]) + 1, 2):
            raise Manual("峰值营业份数超出可领取范围，未提交")
    elif total != row["options"].get("peakLimit", stage.reward):
        raise Manual("领奖总价与目标档位不符，未提交领取")
    if end["have"] < row["before"]["have"] or end["have"] - total < reserve:
        raise Manual("行程减少或领奖后低于预留，未提交领取")
    runner.wait(0)
    row = book.save(row, "pending", f"领取营业奖励 · {total} 行程",
                    claimSent=True, claimBalance=end["have"], claimCost=total)
    runner.claim_started = True
    runner.device.tap(*point)
    runner.wait(1)
    finish_claim(runner, book, row)


def finish_claim(runner, book, row):
    """A submitted claim can only close its receipt and check the debit."""
    from .free_rewards import close_button, dismissal_blocked
    from .jobs import button, stable

    stage, reserve = config(row["options"])
    total = row.get("claimCost", stage.reward)
    allowed = (stage.reward,)
    if row["options"].get("autoPeak") and type(row.get("claimBalance")) is int:
        allowed = range(2, _peak_total(row, row["claimBalance"]) + 1, 2)
    elif stage.id == "peak" and row.get("score") is not None:
        allowed = (stage.reward * min(50, row["score"] // 500),)
    if (row != book.latest("coffee") or row["state"] != "pending"
            or row.get("claimSent") is not True or row["options"].get("claimReward") is not True
            or row["before"]["item"] != stage.name or row["before"]["cost"] != stage.reward
            or type(total) is not int or total not in allowed or total <= 0
            or (not row["options"].get("autoPeak") and total != row["options"].get("peakLimit", stage.reward))
            or type(row.get("claimBalance")) is not int or row["claimBalance"] < reserve + total):
        raise Manual("未确认本次营业领奖记录，未操作")
    end = {"have": row["claimBalance"], "rewardCost": total}
    menus = {"coffee_menu", "coffee_peak"}
    receipts = {"coffee_clear", "item_received"}
    while True:
        result = runner.until(menus | receipts, 25, "未确认营业领奖结果，不重复领取")
        if result.scene in menus:
            break
        receipts.remove(result.scene)

        def exit_receipt(f, expected=result.scene):
            if f.scene == expected == "coffee_clear":
                if f.pc:
                    amount = total * 1000 if stage.id == "peak" else None
                    if close := pc_coffee.clear_exit(f, peak_amount=amount):
                        return f.scene, close.point
                    raise Manual("未核实 PC 营业奖励回执，未重复提交")
                if stage.id == "peak" and not any(
                    h.text == str(total * 1000) and h.score >= .92
                    and inside(h, (640, 415), 16, 12) for h in f.hits
                ):
                    raise Manual("峰值营业奖励与扣减不符，未重复提交")
                return f.scene, button(f, "退出", 427, 664, 24, 14)
            if f.scene == expected == "item_received":
                if close := close_button(f):
                    return f.scene, close.point
                if f.pc and not dismissal_blocked(f):
                    return None
            raise Manual("营业回执变化，未继续操作")
        _, pt = stable(runner, exit_receipt)
        runner.wait(0)
        runner.device.tap(*pt)
        runner.wait(0.6)

    have, _ = _stable_schedule(runner, _menu_balance)
    expected = end["have"] - total
    if have not in (expected, expected + 1):
        raise Manual("行程变化与营业标价不一致，已提交一次，未重复领取")
    reward = f"古董币 +{total * 1000:,}" if stage.id == "peak" else "已领取营业奖励"
    if have == expected + 1:
        reward += " · 行程自然恢复 1 点"
    book.save(row, "verified", f"{stage.name}{_completed(row)} · {reward} · 行程 {end['have']} → {have}",
              after={**end, "have": have}, rewardClaimed=True)
    runner.claim_started = False


def leave(runner, book, row, *, inspect_items=True):
    from .jobs import stable

    below = ("peakLimit" in row.get("options", {}) and "score" in row
             and row["score"] < row["options"]["peakLimit"] * 250)
    if row.get("claimSent") or (row.get("options", {}).get("claimReward") and not below):
        raise Manual("领奖模式只核对结果，不会重复领取或跳过奖励")
    end, pt = _stable_schedule(
        runner, lambda f: settlement(f, row["before"]["cost"], score=row.get("score")), result=True
    )
    if row.get("after") and row["after"] != end and not _regenerated(row["after"], end):
        raise Manual("已核对过的行程余额有变化，请手动退出")
    message = f"营业完成 · 空闲行程 {row['before']['have']} → {end['have']} · 仅跳过奖励"
    if below:
        message = (f"峰值营业 {row['score']:,} PT · 未到 {row['options']['peakLimit'] * 250:,} PT"
                   f" · 已跳过领奖 · 空闲行程 {end['have']}/300")
    pc = getattr(runner.device, "is_pc", False) is True
    if not pc:
        row = book.save(row, "verified", message, rewardClaimed=False, after=end)
    runner.wait(0)
    runner.device.tap(*pt)
    screen = runner.until(
        {"coffee_menu", "coffee_peak", "home", "coffee_clear"}, 35, "请手动返回关卡列表"
    )
    if screen.scene == "coffee_clear":
        if pc:
            _, exit_point = stable(runner, _pc_clear)
            runner.device.tap(*exit_point)
            runner.until({"coffee_menu", "coffee_peak"}, 30, "未能返回工坊")
        elif inspect_items:
            inspect_clear(runner, book, row)
        else:
            _, exit_point = stable(runner, clear_cards)
            runner.device.tap(*exit_point)
            runner.until({"coffee_menu", "home"}, 30, "未能返回工坊")
    if pc:
        have, _ = _stable_schedule(runner, _menu_balance)
        if have < end["have"] or end["have"] < row["before"]["have"]:
            raise Manual("跳过营业奖励后行程减少，请核对")
        if not below:
            message = f"营业完成{_completed(row)} · 空闲行程 {row['before']['have']} → {have} · 已跳过奖励"
        book.save(row, "verified", message, rewardClaimed=False, after={**end, "have": have})


def inspect_clear(runner, book, row):
    from .jobs import stable

    if (
        row["state"] != "verified"
        or row.get("after", {}).get("rewardCost") != row["before"]["cost"]
    ):
        raise Manual("上次跳过奖励的记录未确认，停止操作")
    if runner.observe().scene == "coffee_item":
        if not row.get("inspecting"):
            raise Manual("请先关闭物品详情")
        _, pt = stable(runner, crystal_info)
        runner.device.tap(*pt)
        runner.until({"coffee_clear"}, 8, "请回到首通结果页")
    cards, exit_point = stable(runner, clear_cards)
    owned = None
    amounts = []
    for x, amount in cards:
        row = book.save(
            row,
            "verified",
            f"首通自动发放 · 核对第 {len(amounts) + 1} 份物品",
            inspecting=True,
        )
        runner.device.tap(x, 356)
        runner.until({"coffee_item"}, 7, "首通物品未识别，请核对详情")
        stock, close = stable(runner, crystal_info)
        if owned is not None and stock != owned:
            raise Manual("首通详情持有量不一致")
        owned = stock
        amounts.append(amount)
        runner.device.tap(*close)
        runner.until({"coffee_clear"}, 8, "首通结果页已变化，请手动复核")
        current, exit_point = stable(runner, clear_cards)
        if current != cards:
            raise Manual("首通物品已变化，停止操作")
    if sum(amounts) > owned:
        raise Manual("首通数量与持有量不符")
    book.save(
        row,
        "verified",
        f"自动结算 · 反应釜晶体 +{sum(amounts)} · 当前 {owned}",
        inspecting=False,
        drops=amounts,
        after={**row["after"], "crystals": owned},
    )
    runner.device.tap(*exit_point)
    runner.until({"coffee_menu", "home"}, 30, "请返回工坊或游戏主界面")
