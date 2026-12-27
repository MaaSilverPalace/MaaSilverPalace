"""One café session with verified stage, spending limit and settlement."""

from __future__ import annotations

import re
from contextlib import nullcontext

from . import pc_coffee, screens
from .adb import FocusLost
from .coffee_view import (
    STAGES,
    Stage,
    _completed,
    _menu_balance,
    _pc_clear,
    _schedule,
    add_fields,
    clear_cards,
    counter,
    crystal_info,
    info,
    peak_info,
    peak_score,
    peak_summary,
    round_seconds,
    selected,
    settlement,
    settlement_pending,
    settlement_terms,
    shop_anchor,
)
from .flow import Manual
from .recovery import SCHEDULE
from .warrant import inside

REPLAY = {"tab": "coffee", "name": "咖啡工坊", "progress": ""}


class AlreadyCleared(Manual):
    """The selected normal stage already meets its goal."""


class ScheduleTooLow(Manual):
    """No order was started. A queue may proceed to its next task."""


def route_to_shop(runner, first, *, city_only=False, peak_reserve=None):
    """An independent visit need not have a still-open season mission."""
    from . import screens as s
    from . import warrant
    from .jobs import button, stable

    pc = first.pc
    city = (300, 399) if pc else (215, 413)
    if first.scene in warrant.PAGES:
        runner.return_home(first)
        first = runner.observe()
    if first.scene == "home" and not first.in_menu:
        if not city_only and shop_anchor(first):
            return first
        runner.press(first, "menu", "菜单", scope="空闲行程" if city_only else "")
        first = runner.until(
            {"home"},
            runner.timing.page_seconds,
            "未打开游戏菜单",
            # On cold login the menu header appears before the lower row.
            check=lambda f: f.in_menu and any(
                h.text == "城中动向" and h.score >= .92 and inside(h, city, 24, 14)
                for h in f.hits
            ),
        )
    for scene, label, x, y, dest in (
        ("home", "城中动向", *city, "city_events"),
        ("city_events", "万能事务", 640, 268 if pc else 326, "city_tasks"),
        ("city_tasks", "咖啡工坊", 121 if pc else 183, 522 if pc else 566, "coffee_map"),
    ):
        if city_only and first.scene == "city_events":
            return first
        if first.scene != scene:
            continue

        def item(f, scene=scene, label=label, x=x, y=y):
            if f.pc != pc or f.scene != scene or (scene == "home" and not f.in_menu) or s.overlay(f):
                raise Manual("工坊入口已变化，没有继续点击")
            have = None
            if pc and peak_reserve is not None and scene == "city_events":
                from .leisure import balance

                have = balance(f)
            point = button(f, label, x, y, 24, 14)
            # Android's calibrated navigation tiles are fixed even when their
            # text boxes wobble. Confirm an exact, unique label on each read.
            return have, point if pc else (x, y)

        have, pt = stable(runner, item)
        if have is not None and have - peak_reserve < STAGES["peak"].reward:
            # Only skip on a stable low balance. A missing value still goes
            # through the usual shop price and balance checks before a run.
            runner.return_home(first)
            required = peak_reserve + STAGES["peak"].reward
            raise ScheduleTooLow(f"当前行程 {have}，需 {required}（含预留 {peak_reserve}），未前往工坊")
        runner.wait(0)
        runner.device.tap(*pt)
        runner.log("已点击" + label)
        runner.wait(1.0)
        first = runner.until(
            {dest}, max(30, runner.timing.page_seconds), "未确认" + label + "页面"
        )
    return first


def prepare(runner, stage, *, peak_reserve=None):
    from .jobs import button, stable

    first = route_to_shop(runner, runner.observe(), peak_reserve=peak_reserve)
    if first.scene == "coffee_map":

        def travel(f):
            if f.scene != "coffee_map" or any(
                re.search("消耗|领取|购买|确认", h.text) for h in f.hits
            ):
                raise Manual("请核对咖啡工坊的快速移动入口")
            return f.scene, button(f, "快速移动", *((1079, 657) if f.pc else (995, 663)))

        _, pt = stable(runner, travel)
        runner.device.tap(*pt)
        runner.log("正在前往临河区 · 等待咖啡工坊招牌")
        runner.wait(2)
        first = runner.until(
            {"home", "coffee_menu", "coffee_peak"},
            80,
            "请走到咖啡工坊前",
            check=lambda view: view.scene in ("coffee_menu", "coffee_peak") or shop_anchor(view),
        )
    if first.scene == "home":

        def near(f):
            return bool(counter(f))

        if not near(first):

            def landmark(f):
                if f.scene != "home" or f.in_menu or near(f):
                    raise Manual("请走近咖啡工坊")
                return f.scene, button(f, "咖啡工坊", 559, 249, 84, 92)

            origin = None
            for step in range(2):
                # The camera can still be settling after fast travel. Re-read
                # only while the same landmark remains in view, without moving.
                sign = None
                for attempt in range(4):
                    try:
                        _, sign = stable(runner, landmark)
                        break
                    except Manual:
                        if attempt == 3:
                            raise
                        runner.wait(.35)
                        fresh = runner.observe()
                        if fresh.scene != "home" or fresh.in_menu or not shop_anchor(fresh):
                            raise
                        if near(fresh):
                            break
                if sign is None:
                    break
                if origin is not None and not (
                    520 <= sign[0] <= 575
                    and 156 <= sign[1] <= 177
                    and 10 <= origin[1] - sign[1] <= 40
                ):
                    raise Manual("工坊招牌未按预期靠近，已停止移动")
                origin = sign
                runner.log(f"正在靠近咖啡工坊 · 第 {step + 1} 段")
                runner.wait(0)
                if first.pc:
                    runner.device.walk(0, -100, 430)
                else:
                    runner.device.gesture(226, 569, 226, 469, 430)
                runner.wait(1.4)
                page = runner.until(
                    {"home"},
                    10,
                    "等待咖啡工坊交互入口",
                    check=lambda f, approach=step == 0 and sign[1] <= 205: (
                        near(f) or (approach and shop_anchor(f))
                    ),
                )
                if near(page):
                    break

        def enter(f):
            if f.pc != first.pc or f.scene != "home" or f.in_menu or not near(f):
                raise Manual("请走到咖啡工坊旁并打开日常营业")
            if f.pc:
                return "F", counter(f).point
            return f.scene, button(f, "咖啡工坊", 759, 380, 64, 25)

        action, pt = stable(runner, enter)
        if action == "F":
            runner.device.interact()
        else:
            runner.device.tap(*pt)
        runner.log("已到柜台，正在读取日常营业")
        first = runner.until({"coffee_menu", "coffee_peak"}, 40, "未识别咖啡工坊营业页")

    if first.scene not in ("coffee_menu", "coffee_peak"):
        raise Manual("未定位到咖啡工坊营业页")
    destination = "coffee_peak" if stage.id == "peak" else "coffee_menu"
    if first.scene != destination:
        label, x = ("峰值营业", 383) if stage.id == "peak" else ("日常营业", 181)

        def tab(f):
            if (f.pc != first.pc or f.size != first.size or f.scene != first.scene
                    or screens.overlay(f)):
                raise Manual("工坊标签已变化")
            if not any(h.text == label and h.score >= .92 for h in f.hits):
                return None  # Wait for a new pair while the tab text fades in.
            if f.pc:
                return label, button(f, label, 130 if label == "日常营业" else 300, 92, 95, 36)
            return label, button(f, label, x, 92, 22, 12)

        _, pt = stable(runner, tab)
        runner.device.tap(*pt)
        first = runner.until({destination}, 12, "未确认切换到" + label)
    # After a first clear the game selects the next title but resets the
    # scrolling list. Bring the row back into view to verify its unlock state.
    already_selected = selected(first) == stage
    if not already_selected or (stage.id != "peak" and not first.single("coffee_unlocked")
                                and any(h.icon == "coffee_best" and h.text == "暂无记录"
                                        for h in first.hits)):
        def visible(f):
            from .screens import overlay
            if f.scene != "coffee_menu" or overlay(f):
                raise Manual("请打开日常营业")
            if f.pc:
                match = pc_coffee.row(f, stage)
                return [match.point] if match else []
            return [
                h.point
                for h in f.hits
                if h.score >= 0.90
                and h.text.replace("?", "？") == stage.name
                and abs(h.point[0] - stage.menu[0]) <= 24 and 150 <= h.point[1] <= 636
            ]

        if not visible(first):
            if first.pc:
                raise Manual("当前 PC 列表未显示所选关卡，未开始营业")
            def list_anchor(f):
                if visible(f):
                    raise Manual("关卡列表正在变化")
                return f.scene, button(f, "奶与咖的交织", 162, 302, 26, 70)

            stable(runner, list_anchor)
            up = stage.id in ("theory", "challenge")
            runner.device.gesture(248, 539 if up else 231, 248, 231 if up else 539, 620)
            runner.wait(1.3)

        if already_selected:
            return

        def target(f):
            hits = visible(f)
            if len(hits) != 1:
                raise Manual(f"未唯一定位「{stage.name}」，未开始营业")
            return stage.id, hits[0]

        _, pt = stable(runner, target)
        runner.device.tap(*pt)
        runner.wait(0.8)


def exit_menu(runner):
    """Close an idle order list. Never leave an in-progress order or settlement."""
    from .jobs import button, ensure, stable

    def close(f):
        if f.pc:
            if f.scene not in ("coffee_menu", "coffee_peak") or screens.overlay(f):
                raise Manual("未确认 PC 咖啡工坊关卡页")
            return "Esc", button(f, "日常营业", 130, 92, 95, 36)
        icon = f.single("close")
        if f.scene not in ("coffee_menu", "coffee_peak") or not icon or not inside(icon, (1185, 42), 12, 10):
            raise Manual("未确认工坊关卡页关闭按钮")
        if f.scene == "coffee_menu":
            ensure(f)
        elif any(re.search("确认|是否|取消|支付", h.text) for h in f.hits):
            raise Manual("峰值营业存在弹窗，未退出")
        return f.scene, icon.point

    def leave(f):
        if f.scene != "coffee_exit":
            raise Manual("未确认退出工坊的提示")
        ensure(f)
        return f.scene, button(f, "退出", *((754, 426) if f.pc else (782, 443)))

    action, pt = stable(runner, close)
    if action == "Esc":
        runner.device.back()
    else:
        runner.device.tap(*pt)
    runner.wait(0.8)
    page = runner.until({"coffee_exit", "home"}, 15, "等待工坊退出提示")
    if page.scene == "coffee_exit":
        _, pt = stable(runner, leave)
        runner.device.tap(*pt)
        runner.wait(1)
        runner.until({"home"}, 60, "等待返回城市")
    runner.log("已离开咖啡工坊")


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


def _stable_schedule(runner, read, *, result=False):
    """A tick starts a new pair. Keep the previous spending terms across gaps."""
    from .jobs import stable

    last = None
    seen = {}

    def blocked(view):
        terms = settlement_terms(view)
        if terms is None:
            return True
        for key, value in terms.items():
            if key in seen and seen[key] != value and not (key == "have" and _regenerated(seen[key], value)):
                raise Manual("结算标价、份数或行程读数冲突，已停止操作")
        seen.update(terms)
        return False

    def observe(view):
        nonlocal last
        if result and settlement_pending(view):
            return None
        reading = read(view)
        if reading is None:
            return None
        current, point = reading
        if last is not None and last != current and not _regenerated(last, current):
            raise Manual("关卡、标价或行程读数冲突，已停止操作")
        last = current
        return current, point

    return stable(runner, observe, same=lambda previous, current: previous == current,
                  blocked=blocked if result else None)


def run(runner, book, task, mode, options, row):
    stage, reserve = config(options)
    if mode in ("run", "preview"):
        if options.get("autoPeak") and getattr(runner.device, "is_pc", False) is True:
            prepare(runner, stage, peak_reserve=reserve)
        else:
            prepare(runner, stage)
    before, point = _stable_schedule(
        runner, lambda view: info(view, stage.id, options.get("allowFirst", False))
    )
    if options.get("clearOnly") and (before["score"] or 0) >= stage.goal:
        raise AlreadyCleared(f"「{stage.name}」已通关")
    claim = options.get("claimReward", False)
    budget = options.get("peakLimit", stage.reward)
    required = reserve + (budget if claim else 0)
    if before["have"] < required:
        raise ScheduleTooLow(f"当前行程 {before['have']}，需 {required}（含预留 {reserve}），已跳过本局")
    if mode in ("run", "preview"):
        record = "首次挑战" if before["score"] is None else f"历史 {before['score']} PT"
        row = book.preview(
            "coffee",
            task,
            before,
            f"{stage.name} · {record} · 行程 {before['have']}/300 · "
            + ("按可用行程领取，每份 2 行程" if options.get("autoPeak")
               else f"仅达到 {budget} 行程档时领取" if claim and stage.id == "peak" and "peakLimit" in options
               else f"领奖消耗 {stage.reward} 行程" if claim else "跳过营业奖励"),
            options,
            replay=task == REPLAY,
        )
        if mode == "preview":
            return
    if row["options"] != options or (
        row["before"] != before and not _regenerated(row["before"], before)
    ):
        raise Manual("关卡、余额或历史营收有变化，请重新预览")
    pending = book.boundary(
        row, runner, point, f"已记录行程与标价 · {stage.name}"
        + (f" · 目标 {stage.goal} PT" if stage.goal else " · 持续接单至结算")
    )
    try:
        play(runner, book, pending, inspect_items=mode != "run")
    except FocusLost:
        interrupted(book, pending["id"])
        raise


def interrupted(book, token):
    row = book.latest("coffee")
    if not row or row["id"] != token or row["state"] not in {"pending", "verified"}:
        return
    book.save(
        row,
        row["state"],
        f"{row['before']['item']} · 游戏离开前台，已停止",
        interrupted=True,
    )


def stable_peak_summary(runner):
    """Only the score and continue button are required to leave the score card."""
    from .jobs import stable

    counts = []

    def read(view):
        (score, count), point = peak_summary(view)
        counts.append(count)
        return score, point

    score, point = stable(runner, read)
    # Use only the pair accepted by stable, even if the card was still moving.
    completed = counts[-1] if counts[-1] == counts[-2] else None
    return (score, completed), point


def play(runner, book, pending, *, inspect_items=True):
    from .orders import serve

    def submitted(count, description, sales):
        nonlocal pending
        entry = {"order": count, "recipe": description, "sales": sales}
        pending = book.save(
            pending,
            "pending",
            f"第 {count} 单 · {description}"
            + (f" · 营收 {sales} PT" if sales is not None else ""),
            orders=count,
            receipts=[*pending.get("receipts", []), entry],
        )

    stage = pending.get("options", {}).get("stage")
    # Load during the transition into the shop. Restore the queue's original
    # reader before the result, balance and reward checks.
    peak = stage == "peak" and getattr(runner.device, "is_pc", False) is not True
    reader = getattr(runner.vision, "timed_ocr", nullcontext) if peak else nullcontext
    with reader():
        if peak:
            backend = getattr(runner.vision, "backend", "auto")
            reason = getattr(runner.vision, "fallback", "")
            mode = "DirectML 快速模式" if backend == "fast" else f"常规模式（{backend}）"
            runner.log("峰值营业 · 配单识别 · " + mode + (f" · 快速模式回退 {reason}" if reason else ""))
        first = runner.until({"coffee_beans"}, 60, "请核对营业状态")
        seconds = round_seconds(first)
        deadline = runner.clock() + max(260, (seconds or 300) + 20)
        served = serve(
            runner, submitted, pending["before"]["goal"],
            heat=stage in {"bold", "challenge", "theory", "peak"}, seconds=seconds,
        )
    pending = book.save(
        pending, "pending", f"已提交 {served} 份订单 · 等待自动结算", orders=served
    )
    result = runner.until(
        {"coffee_result", "coffee_failed", "coffee_score"},
        330 if not pending["before"]["goal"] else max(12, round(deadline - runner.clock())),
        "未识别到营业结果，不会再次挑战",
    )
    if result.scene == "coffee_score":
        if pending["options"].get("stage") != "peak":
            raise Manual("当前成绩页与所选营业模式不一致")
        (score, completed), point = stable_peak_summary(runner)
        summary = f"峰值营业 · 经营评分 {score}"
        fields = {"score": score}
        if completed is not None and completed <= served:
            summary += f" · 完成 {completed} 单"
            fields["completedOrders"] = completed
        pending = book.save(pending, "pending", summary, **fields)
        runner.wait(0)
        runner.device.tap(*point)
        result = runner.until({"coffee_result", "coffee_failed"}, 15, "未确认峰值营业领奖页面")
    if result.scene == "coffee_failed":
        book.save(pending, "failed", "营业未达标，未消耗行程")
        if result.pc:
            pc_coffee.dismiss_failure(runner, result)
        raise Manual("营业未达标，未领取奖励，不自动重开")
    if result.pc:
        # The PC receipt slides up after the buttons first become legible.
        # Never use the moving frame for a price or a click.
        runner.wait(.55)
    if pending["options"].get("peakLimit") and pending.get("score", 0) < pending["options"]["peakLimit"] * 250:
        if "score" not in pending:
            raise Manual("未确认峰值营业评分，未领取奖励")
        leave(runner, book, pending, inspect_items=False)
    elif pending["options"].get("claimReward") is True:
        claim_reward(runner, book, pending)
    else:
        leave(runner, book, pending, inspect_items=inspect_items)


def _peak_total(row, balance=None):
    """Maximum spend allowed by score and reserve, not a required quantity."""
    if type(row.get("score")) is not int or row["score"] < 500:
        raise Manual("峰值营业未确认可领取的份数")
    usable = (row["before"]["have"] if balance is None else balance) - row["options"].get("reserve", 0)
    return 2 * min(50, row["score"] // 500, usable // 2)


def _peak_selection(runner, row):
    if _peak_total(row) < 2:
        raise Manual("可用行程不足一份")
    expected = None
    minimum = row["before"]["have"]
    while True:
        def read(view, expected=expected, minimum=minimum):
            # Android keeps the selected count even if the balance regenerates
            # while the result is open. Cross-check it against the price.
            end, point = settlement(view, 2, claim=True, score=row["score"], portions=expected, auto_peak=True)
            selected = end["rewardCost"] // 2
            # A long round can straddle a recovery tick. Never fund a new
            # spending budget from an unexplained extra digit in the header.
            gain = SCHEDULE.maximum_gain(row.get("entered_at", row.get("at")))
            if not minimum <= end["have"] <= row["before"]["have"] + gain:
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

        end, point = _stable_schedule(runner, read, result=True)
        minimum = end["have"]
        if end["rewardCost"] <= _peak_total(row, minimum):
            return end, point
        runner.wait(0)
        runner.device.tap(*point)
        expected = end["rewardCost"] // 2 - 1
        runner.wait(.35)


def claim_reward(runner, book, row):
    """Only the running round may issue the paid input. Review never replays it."""
    stage, reserve = config(row["options"])
    if (row["options"].get("claimReward") is not True or row["state"] != "pending"
            or row.get("claimSent") or row["before"]["item"] != stage.name
            or row["before"]["cost"] != stage.reward or book.latest("coffee") != row):
        raise Manual("本局领奖记录不匹配，不会重复领取")
    auto = row["options"].get("autoPeak")
    if auto:
        end, point = _peak_selection(runner, row)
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
    from .free_rewards import close_button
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
            if f.scene == expected == "item_received" and (close := close_button(f)):
                return f.scene, close.point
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


def finish_replay(runner, book, row):
    """Do not open or update the season log for an independent café round."""
    if row["state"] != "verified" or "after" not in row:
        raise Manual(
            f"请在结算页或「{row['before']['item']}」的日常营业页核对，不会重开"
        )
    if row.get("claimSent") and row.get("rewardClaimed"):
        # The debit was already verified on two menu frames. Do not overwrite
        # that receipt with a third, potentially incomplete, OCR reading.
        book.save(row, "complete", row["message"])
        return
    current = runner.observe()
    if current.scene in ("coffee_menu", "coffee_peak"):
        balance = _schedule(current)
        if not balance:
            raise Manual("请等待关卡列表显示空闲行程后再次核对")
        value = int(balance.split("/")[0])
        if value > 300:
            raise Manual("请复核工坊余额")
        row = {**row, "after": {**row["after"], "have": value}}
    elif current.scene != "home":
        raise Manual("请回到工坊列表核对结果")
    before = row["before"]
    # The last order can go straight to the score screen without a sales update.
    if row.get("score") is not None:
        summary = _completed(row) or f" · 经营评分 {row['score']:,} PT"
    else:
        last = next((e["sales"] for e in reversed(row.get("receipts", [])) if e.get("sales") is not None), None)
        summary = f" · 最近营收 {last} PT" if last is not None else " · 营业完成"
    book.save(
        row,
        "complete",
        f"{before['item']}{summary} · 行程 {before['have']} → {row['after']['have']}",
    )


def reconcile_menu(runner, book, row):
    """Read-only recovery for an interrupted independent round whose result was missed."""
    if (row.get("claimSent") or not row.get("replay")
            or row["state"] != "pending" or row["task"] != REPLAY):
        raise Manual("请在原任务核对结果")
    stage, _ = config(row["options"])
    before = row["before"]
    if before["item"] != stage.name or before["cost"] != stage.reward:
        raise Manual("记录的关卡或标价不匹配")
    now, _ = _stable_schedule(runner, lambda f: info(f, stage.id, True))
    if before["score"] is not None and (
        now["score"] is None or now["score"] < before["score"]
    ):
        raise Manual("历史营收低于开始前，请确认账号和关卡")
    best = "暂无记录" if now["score"] is None else f"{now['score']} PT"
    book.save(
        row,
        "complete",
        f"{stage.name} · 行程 {before['have']} → {now['have']} · 历史最高 {best} · 本局结算未确认",
        after={"have": now["have"], "score": now["score"]},
        settlementSeen=False,
    )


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


__all__ = [
    "REPLAY",
    "STAGES",
    "AlreadyCleared",
    "ScheduleTooLow",
    "Stage",
    "_completed",
    "_menu_balance",
    "_pc_clear",
    "_peak_selection",
    "_peak_total",
    "add_fields",
    "claim_reward",
    "clear_cards",
    "config",
    "counter",
    "crystal_info",
    "exit_menu",
    "finish_claim",
    "finish_replay",
    "info",
    "inspect_clear",
    "interrupted",
    "leave",
    "peak_info",
    "peak_score",
    "peak_summary",
    "play",
    "prepare",
    "reconcile_menu",
    "round_seconds",
    "route_to_shop",
    "run",
    "selected",
    "settlement",
    "shop_anchor",
    "stable_peak_summary",
]
