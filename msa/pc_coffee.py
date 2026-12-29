"""Read the PC café from labels and their neighbours, without touch coordinates."""

import re
from dataclasses import replace

from . import screens
from .warrant import unique


def heat_target(view):
    if (view.pc and not view.transition and not screens.overlay(view)
            and screens.at(view, "火候控制", 1151, 675, 22, 12, .9)):
        target = screens.at(view, "精确火候", 924, 359, 22, 170, .90)
        if target:
            return target.point[1]


def scene(view):
    at = screens.at
    if heat_target(view):
        return "coffee_heat"
    if (
        not view.guard and not screens.overlay(view)
        and at(view, "经营评分", 639, 326, 25, 11)
        and at(view, "完成订单数量", 482, 433, 23, 11)
        and at(view, "完成时间", 789, 433, 23, 11)
        and at(view, "点击空白处继续", 640, 668, 20, 6, .94)
    ):
        if at(view, "营业完成", 640, 132, 24, 10):
            return "coffee_score"
        if at(view, "营业失败", 640, 132, 24, 10):
            return "coffee_failed"
    if (
        not view.guard and not screens.overlay(view)
        and at(view, "咖啡豆", 984, 109, 18, 10)
        and at(view, "杯型", 976, 259, 18, 10)
        and at(view, "果香型", 1004, 228, 16, 10)
        and at(view, "木香型", 1197, 229, 16, 10)
        and at(view, "大杯", 1198, 379, 16, 10)
    ):
        return "coffee_beans"
    if (not view.guard and not screens.overlay(view)
            and at(view, "基础配料选择", 1008, 109, 30, 10)
            and at(view, "糖浆", 976, 259, 22, 10)):
        return "coffee_mix"
    if (
        at(view, "结束经营", 640, 276, 30, 12)
        and at(view, "是否退出咖啡工坊[?？]", 640, 350, 40, 13)
        and at(view, "返回", 525, 426)
        and at(view, "退出", 754, 426)
    ):
        return "coffee_exit"
    if screens.overlay(view):
        return ""
    if (
        at(view, "咖啡工坊", 105, 42, 25, 11)
        and at(view, "日常营业", 118, 81, 24, 11)
        and at(view, "峰值营业", 280, 81, 24, 11)
        and at(view, "历史最高营收额", 431, 211, 26, 12)
        and at(view, "营业目标", 407, 275, 22, 12)
        and at(view, "营业奖励", 407, 390, 22, 12)
    ):
        return "coffee_menu"
    if (
        at(view, "咖啡工坊", 100, 40, 36, 18)
        and at(view, "日常营业", 130, 92, 95, 36)
        and at(view, "营业奖励", 742, 464, 320, 100)
        and at(view, "历史最高营收额", 738, 268, 305, 88)
    ):
        if at(view, "峰值营业", 837, 192, 200, 65):
            return "coffee_peak"
        if at(view, "营业目标", 595, 341, 175, 75):
            return "coffee_menu"
    return ""


def title(view, stage):
    return screens.at(
        view, re.escape(stage.name).replace("？", "[?？]"), 740, 192, 350, 68,
        .90 if stage.id == "peak" else .92,
    )


def selected(view, stages):
    found = [
        s
        for s in stages.values()
        if (s.id == "peak") == (view.scene == "coffee_peak") and title(view, s)
    ]
    return found[0] if len(found) == 1 else None


def row(view, stage):
    return screens.at(
        view, re.escape(stage.name).replace("？", "[?？]"), 158, 386, 144, 259, 0.92
    )


def result_button(view, label):
    return screens.at(view, label, 640, 652, 462, 32, 0.94)


def clear_exit(view, *, peak_amount=None):
    """Return the PC receipt's exit only after the reward choice is gone."""
    if not view.pc or view.guard or view.transition or any(
        h.icon in ("coffee_coin_pending", "coffee_coin_conflict")
        or (not h.icon and h.score >= .6 and re.search("购买|支付|充值|领取|补充|消耗|取消|是否|跳过|营业失败|兑换|确认", h.text))
        for h in view.hits
    ):
        return None
    if not (
        screens.at(view, "营业完成", 640, 132, 24, 10)
        and screens.at(view, "获得道具", 640, 276, 22, 18)
        and screens.at(view, "重新挑战", 809, 658, 24, 10, .94)
        and screens.at(view, "退出", 469, 658, 24, 10, .95)
    ):
        return None
    rating = screens.at(view, "经营评分", 573, 181, 24, 25, .92)
    coins = screens.at(view, r"\d{4,6}", 640, 406, 16, 14, .92)
    peak = (coins and 2000 <= int(coins.text) <= 100000 and int(coins.text) % 2000 == 0)
    if peak_amount is not None:
        if not peak or rating or int(coins.text) != peak_amount:
            return None
    elif not rating and not peak:
        return None
    return result_button(view, "退出")


def failure_exit(view):
    """Recognize the PC failure receipt before the generic 获得道具 popup."""
    if not view.pc or view.guard or view.transition or any(
        re.search("购买|支付|充值|领取|补充|消耗|取消|是否|跳过|营业完成", h.text)
        for h in view.hits if not h.icon and h.score >= .6
    ):
        return None
    if (
        screens.at(view, "营业失败", 640, 132, 24, 10)
        and screens.at(view, "营业失败[，,]确认后退出", 640, 441, 22, 11, .94)
        and screens.at(view, "获得道具", 640, 281, 20, 12)
        and screens.at(view, "重新挑战", 809, 658, 24, 10, .94)
        and screens.at(view, "退出", 469, 658, 24, 10, .95)
    ):
        return result_button(view, "退出")


def dismiss_failure(runner, view):
    """Close only a confirmed zero-cost failure, never the retry control."""
    from .flow import Manual
    from .jobs import stable

    def step(f):
        if f.pc and f.scene == "coffee_failed":
            if leave := failure_exit(f):
                return "exit", leave.point
            if not screens.overlay(f) and scene(f) == "coffee_failed":
                return "continue", screens.at(f, "点击空白处继续", 640, 668, 20, 6, .94).point
        raise Manual("未确认 PC 营业失败退出按钮，未操作")

    action, point = stable(runner, step)
    if action != step(view)[0]:
        raise Manual("营业失败页面已变化，未操作")
    runner.wait(0)
    runner.device.tap(*point)
    menus = {"coffee_menu", "coffee_peak"}
    if action == "continue":
        view = runner.until(
            menus | {"coffee_failed"}, 16, "请核对营业失败页面",
            check=lambda f: f.scene in menus or failure_exit(f),
        )
        if view.scene in menus:
            return view
        action, point = stable(runner, step)
        if action != "exit":
            raise Manual("未确认营业失败退出按钮")
        runner.wait(0)
        runner.device.tap(*point)
    return runner.until(menus, 30, "请返回咖啡工坊关卡页")


def result_layout(view):
    if not screens.at(view, "营业完成", 640, 150, 39, 55, 0.93) or view.guard:
        return ""
    claim = result_button(view, "领取奖励")
    leave = result_button(view, "跳过并退出")
    again = result_button(view, "重新挑战")
    skip = result_button(view, "跳过")
    if not claim or (bool(leave) == bool(skip)) or result_button(view, "退出"):
        return ""
    left = leave or skip
    if not (
        left.point[0] < 565
        and claim.point[0] > 718
        and abs(left.point[1] - claim.point[1]) <= 7
        and abs(left.point[0] + claim.point[0] - 1280) < 58
    ):
        return ""
    if bool(again) != bool(leave) or (
        again
        and (abs(again.point[0] - 640) > 40 or abs(again.point[1] - left.point[1]) > 7)
    ):
        return ""
    from .mission import peak_portions

    if screens.at(view, "经营评分", 560, 203, 119, 54, 0.92):
        if peak_portions(view) not in (None, (1, 1)):
            return ""
        return "exit" if leave else "skip"
    if leave and screens.at(view, "获得道具", 640, 253, 35, 52) and peak_portions(view):
        return "peak"
    return ""


def _unlocked(view, screen, stage):
    """The compact PC layout keeps the grey prerequisite caption even after clearing."""
    from PIL import ImageStat

    label = row(view, stage)
    start = view.single("coffee_start")
    if (
        screen is None or screen.size != screens.BASE or not label or not start
        or start.text != "开始制作" or not screens.at(view, "营业目标", 407, 275, 22, 12)
        or not screens.at(view, "历史最高营收额", 431, 211, 26, 12)
        or abs(start.point[0] - 1111) > 16 or abs(start.point[1] - 620) > 10
    ):
        return None
    # Unlocked entries have a cream card and the start caption is lit.
    # Sample right of the name, inside the card, away from its border.
    y = label.point[1]
    r, g, b = ImageStat.Stat(screen.crop((225, y, 290, y + 26))).mean[:3]
    lit = screen.crop((1073, 607, 1151, 633)).convert("L").histogram()
    if r > 180 and g > 150 and r - b > 24 and sum(lit[180:]) >= 80:
        return label


def recover_coin_amount(view, read):
    """A thin leading digit can fall outside the detected reward label."""
    if (not view.pc or view.guard or view.transition
            or not screens.at(view, "营业完成", 640, 132, 24, 10)
            or not screens.at(view, "获得道具", 640, 276, 22, 18)):
        return
    for i, hit in enumerate(view.hits):
        x, y = hit.point
        if hit.icon or abs(x - 640) > 20 or not re.fullmatch(r"0{4,5}", hit.text):
            continue
        center = 490 if abs(y - 490) <= 15 else 406
        if abs(y - center) > 15:
            continue
        # Read the complete label twice. Never derive it from price or portions.
        amount, check = read((612, center - 8, 56, 17)), read((614, center - 7, 52, 17))
        if not all(re.fullmatch(r"[1-9]\d{3,5}", s or "") and int(s) <= 100000
                   and int(s) % 2000 == 0 for s in (amount, check)):
            view.hits[i] = replace(hit, icon="coffee_coin_pending")
        elif amount != check or amount[1:] != hit.text:
            # The independent crops are reliable even if the original hit was weak.
            view.hits[i] = replace(hit, icon="coffee_coin_conflict")
        else:
            view.hits[i] = replace(hit, text=amount, score=.94)


def peak_coin_amounts(view):
    return {
        int(h.text) for h in view.hits if not h.icon and h.score >= .92
        and abs(h.point[0] - 640) <= 20 and abs(h.point[1] - 490) <= 15
        and re.fullmatch(r"\d{4,6}", h.text)
    }


def _result_cost(view, read, claim):
    """OCR can join the ticket icon and the price to the 消耗 caption."""
    from .mission import peak_portions
    from .vision import Hit

    x, y = claim.point
    labels = [
        (h, m[1]) for h in view.hits
        if not h.icon and h.score >= (.80 if h.text.startswith("消耗") else .85) and abs(h.point[0] - x) <= 94
        and abs(h.point[1] - y + 42) <= 24
        and (m := re.fullmatch(r"(?:消耗[:：]?)?(\d{1,3})", h.text))
    ]
    if len(labels) > 1:
        return None
    if labels:
        price, text = labels[0]
        left, top, w, h = price.box
        if price.text == text and price.score >= .94 and read((left - 2, top - 2, w + 4, h + 4)) == text:
            return price
    # In the compact layout the digits are right of the centre of the
    # button, immediately following a ticket. Never infer them from the goal.
    if abs(y - 658) > 5 or min(abs(x - 865), abs(x - 809)) > 12:
        return None
    # The ticket ends at x+19. Keep a little padding before the digits:
    # starting at x+23 can turn a single 4 into a low-confidence "74".
    box, check = (x + 21, 613, 32, 21), (x + 20, 613, 26, 22)
    if labels and labels[0][1] == "100":
        box, check = (x + 17, 613, 38, 21), (x + 18, 614, 35, 21)
    # Let a clear full caption replace one missing crop. Preserve two
    # matching crops separately so settlement_terms can veto a conflicting
    # caption even during a gap in the rest of the UI.
    # The ticket's slanted edge sometimes turns "56" into "'56". Discard
    # that entire crop, never strip characters to manufacture a price.
    readings = [s for rect in (box, check) if (s := read(rect)) and s.isdecimal()]
    if len(readings) == 2:
        if readings[0] == readings[1] and re.fullmatch(r"[1-9]\d?|100", readings[0]):
            return Hit(readings[0], box, .87)
        return None
    if not labels or not price.text.startswith("消耗") or (readings and readings[0] != text):
        return None
    if readings and price.score >= .94:
        return Hit(text, box, .87)
    # The ticket can lower the caption score or obscure a crop. Require
    # both independent peak fields before relaxing either check.
    if ((readings or price.score >= .94) and (parts := peak_portions(view))
            and text == str(parts[0] * 2) and peak_coin_amounts(view) == {int(text) * 1000}):
        return Hit(text, box, .87)


def _balance_labels(view):
    return [
        (h, m[1]) for h in view.hits
        if not h.icon and h.score >= .80
        and abs(h.point[0] - 1090) <= 140 and abs(h.point[1] - 40) <= 20
        and (m := re.fullmatch(r"-?(\d{1,3}/300)[+＋]?", h.text))
    ]


def _balance(view, read):
    """The compact ticket icon can look like a minus or a leading zero."""
    from .vision import Hit

    if view.size != screens.BASE or view.dark or view.guard:
        return None
    labels = _balance_labels(view)
    if len(labels) != 1:
        return None
    label, raw = labels[0]
    amount = int(raw.split("/")[0])
    if amount > 300:
        return None
    value = f"{amount}/300"
    if raw == value and label.score >= .93 and not label.text.startswith("-"):
        return Hit(value, label.box, label.score)
    if view.scene not in {"coffee_menu", "coffee_peak", "coffee_result", "coffee_clear"}:
        return None
    shift = 80 if view.scene in {"coffee_result", "coffee_clear"} else 0
    if abs(label.point[0] - 1120 - shift) > 20 or abs(label.point[1] - 40) > 7:
        return None
    # Include the hundreds digit in both crops and exclude the refill shortcut.
    box = (1086 + shift, 30, 62, 21)
    if read(box) == value == read((1084 + shift, 29, 64, 23)):
        return Hit(value, box, label.score)


def fields(view, read, stages, screen=None):
    from .vision import Hit

    def add(key, h):
        if h:
            view.hits.append(Hit(h.text, h.box, h.score, key))

    add("schedule", _balance(view, read))
    if view.scene == "coffee_result":
        claim = result_button(view, "领取奖励")
        if claim:
            add("coffee_cost", _result_cost(view, read, claim))
        # The enabled minus has a bright bar with dark pixels above and below.
        if (screen is not None and screen.size == screens.BASE and result_layout(view) == "peak"
                and all(min(screen.getpixel((x, 350))[:3]) > 150 for x in (525, 530, 535))
                and all(max(screen.getpixel((530, y))[:3]) < 105 for y in (342, 358))):
            view.hits.append(Hit("减少份数", (515, 335, 30, 30), 1, "peak_minus"))
        return
    elif view.scene in ("coffee_menu", "coffee_peak") and (
        stage := selected(view, stages)
    ):
        current = title(view, stage)
        history = screens.at(view, "历史最高营收额", 720, 268, 330, 88)
        if not history:
            return
        add(
            "coffee_best",
            screens.at(
                view, r"\d{1,6}\.?PT|暂无记录", 916, history.point[1], 293, 19, 0.92
            ),
        )
        add(
            "coffee_start",
            screens.at(view, "开始制作|开始营业", 1074, 625, 135, 48, 0.94),
        )
        if stage.id == "peak":
            # The ticket icon is often joined to the price as a single word.
            if (
                screens.at(view, "峰值营业", 905, 163, 25, 10)
                and screens.at(view, "历史最高营收额", 902, 251, 25, 10)
                and screens.at(view, "营业奖励", 878, 369, 25, 10)
            ):
                box = (1189, 199, 20, 20)
                number = read(box)
                other = read((1191, 198, 17, 22))
                prices = {h.text for h in view.hits if not h.icon and h.score >= .85
                          and h.text.isdecimal() and abs(h.point[0] - 1198) < 40
                          and abs(h.point[1] - 209) < 19}
                prices.update(n for n in (number, other) if n and n.isdecimal())
                if prices - {str(stage.reward)}:
                    view.hits.append(Hit("标价冲突", box, .87, "coffee_cost_conflict"))
                elif number == other == str(stage.reward):
                    view.hits.append(Hit(number, box, .87, "coffee_cost"))
                return
            price = screens.at(view, r"\d{1,2}", 1095, 238, 114, 56, 0.94)
        else:
            x, y = current.point
            if label := _unlocked(view, screen, stage):
                view.hits.append(Hit(stage.id, label.box, label.score, "coffee_unlocked"))
            price = screens.at(view, r"\d{1,2}", x + 144, y, 105, 22, 0.94)
    else:
        return
    if price:
        x, y, w, h = price.box
        rect = (x - 2, y - 2, w + 4, h + 4)
        value = read(rect)
        if value == price.text:
            add("coffee_cost", price)
        elif price.text != str(stage.reward) or (value and value.isdecimal()):
            add("coffee_cost_conflict", price)


def _peak_description(view):
    """The static café story uses the words 购买 and 兑换 in its prose."""
    if not screens.at(view, "峰值营业", 905, 163, 25, 10):
        return ()
    lines = [
        screens.at(view, pattern, 1044, y, 30, 7, .92)
        for y, pattern in (
            # The CPU recognizer can drop 啡 in both occurrences of 咖啡厅.
            (273, r"在传声管咖啡?厅[，,]购买部分饮品[（(]基本为当季新品[）)]可获得积"),
            (292, r"分[，,]用?于兑换传声管咖啡?厅的特色?茶具。?但在某些时间段[，,]会"),
            (312, r"特许购买所有饮品都能获得积分[，,]因此许多顾客会特意挑这个"),
        )
    ]
    return lines if all(lines) else ()


def info(view, stage, allow_first):
    from .flow import ActivityLocked, Manual
    from .jobs import ensure

    narrative = _peak_description(view) if stage.id == "peak" else ()
    ensure(replace(view, hits=[h for h in view.hits if h not in narrative]))
    active = view.single("coffee_unlocked")
    active = active and active.text == stage.id and stage.id != "peak"
    caption = active and screens.at(view, "需要通关前置关卡", 440, 241, 16, 8, .94)
    if any(h is not caption and re.search("需要通关|未解锁|尚未开启", h.text) for h in view.hits):
        raise ActivityLocked("咖啡工坊关卡未解锁")

    def field(name):
        return unique(h.text for h in view.hits if h.icon == name)

    balance = field("schedule")
    best = field("coffee_best").replace(".PT", "PT")
    start = view.single("coffee_start")
    cost = field("coffee_cost")
    if stage.id == "peak":
        # A non-unique raw label produces no derived field. Conflicting
        # values must not look like a field that is still fading in.
        amounts = {int(raw.split("/")[0]) for _, raw in _balance_labels(view)}
        prices = {h.text for h in view.hits if not h.icon and h.score >= .94
                  and re.fullmatch(r"\d{1,2}", h.text)
                  and abs(h.point[0] - 1095) <= 114 and abs(h.point[1] - 238) <= 56}
        if len(amounts) > 1 or prices - {str(stage.reward)}:
            raise Manual("峰值营业行程或标价冲突，未开始营业")
    if (
        view.guard or view.transition or view.find("coffee_cost_conflict")
        or any(re.search("充值|晶体|消耗|购买|兑换", h.text)
               for h in view.hits if h not in narrative and h.score > .7)
        or (view.find("schedule") and (not re.fullmatch(r"\d{1,3}/300", balance)
                                      or int(balance.split("/")[0]) > 300))
        or (view.find("coffee_cost") and cost != str(stage.reward))
        or (not start and view.find("coffee_start"))
        or screens.overlay(view)
    ):
        raise Manual("未核实 PC 营业按钮、历史营收、行程或标价")
    if not start or not cost or not balance:
        if stage.id == "peak":
            return None
        raise Manual("未核实 PC 营业按钮、行程或标价")
    if not re.fullmatch(r"\d{1,6}PT|暂无记录", best):
        # Peak history can fade in after the tab, price and start button.
        if stage.id == "peak" and not any(h.icon == "coffee_best" for h in view.hits):
            return None
        raise Manual("未唯一核实 PC 历史营收")
    score = None if best == "暂无记录" else int(best[:-2])
    if stage.id != "peak":
        goal = f"达到(?:{stage.goal}|{stage.goal:,})营收"
        compact = screens.at(view, "营业目标", 407, 275, 22, 12)
        area = (426, 309, 22, 9) if compact else (657, 384, 234, 76)
        if start.text != "开始制作" or not screens.at(view, goal, *area, 0.93):
            raise Manual("未核实所选关卡营业目标")
        if (score is None or score < stage.goal) and (
            not allow_first or not row(view, stage) or (compact and not active)
        ):
            raise Manual("未确认首通授权和关卡列表")
    return {
        "item": stage.name,
        "have": int(balance.split("/")[0]),
        "cost": stage.reward,
        "score": score,
        "goal": stage.goal,
    }, start.point
