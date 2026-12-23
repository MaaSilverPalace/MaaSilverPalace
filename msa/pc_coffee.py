"""Read the PC café from labels and their neighbours, without touch coordinates."""

import re
from dataclasses import replace

from . import screens
from .warrant import unique


def scene(view):
    at = screens.at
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
        view, re.escape(stage.name).replace("？", "[?？]"), 740, 192, 350, 68, 0.92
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
    if screens.at(view, "经营评分", 560, 203, 119, 54, 0.92):
        return "exit" if leave else "skip"
    from .mission import peak_portions

    if leave and screens.at(view, "获得道具", 640, 253, 35, 52) and peak_portions(view):
        return "peak"
    return ""


def fields(view, read, stages):
    from .vision import Hit

    def add(key, h):
        if h:
            view.hits.append(Hit(h.text, h.box, h.score, key))

    balance = screens.at(view, r"\d{1,3}/300[+＋]?", 1090, 40, 140, 20, 0.93)
    if balance:
        # The + is the adjacent refill shortcut. Never use its box for input.
        view.hits.append(Hit(balance.text.rstrip("+＋"), balance.box, balance.score, "schedule"))
    if view.scene == "coffee_result":
        claim = result_button(view, "领取奖励")
        if not claim:
            return
        x, y = claim.point
        price = screens.at(view, r"\d{1,3}", x, y - 42, 94, 24, 0.94)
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
            price = screens.at(view, r"\d{1,2}", 1095, 238, 114, 56, 0.94)
            # The ticket icon is often joined to the price as a single word.
            if (
                screens.at(view, "峰值营业", 905, 163, 25, 10)
                and screens.at(view, "历史最高营收额", 902, 251, 25, 10)
                and screens.at(view, "营业奖励", 878, 369, 25, 10)
            ):
                box = (1189, 199, 20, 20)
                number = read(box)
                if (
                    number == str(stage.reward) == read((1191, 198, 17, 22))
                    and not any(h.text != number and h.score >= .85
                                and re.fullmatch(r"\d+", h.text)
                                and abs(h.point[0] - 1198) < 40
                                and abs(h.point[1] - 209) < 19 for h in view.hits)
                ):
                    view.hits.append(Hit(number, box, .87, "coffee_cost"))
                return
        else:
            x, y = current.point
            price = screens.at(view, r"\d{1,2}", x + 144, y, 105, 22, 0.94)
    else:
        return
    if price:
        x, y, w, h = price.box
        rect = (x - 2, y - 2, w + 4, h + 4)
        if read(rect) == price.text:
            add("coffee_cost", price)


def _peak_description(view):
    """The static café story uses the words 购买 and 兑换 in its prose."""
    if not screens.at(view, "峰值营业", 905, 163, 25, 10):
        return ()
    lines = [
        screens.at(view, pattern, 1044, y, 30, 7, .92)
        for y, pattern in (
            (273, r"在传声管咖啡厅[，,]购买部分饮品[（(]基本为当季新品[）)]可获得积"),
            (292, r"分[，,]用?于兑换传声管咖啡厅的特色?茶具。?但在某些时间段[，,]会"),
            (312, r"特许购买所有饮品都能获得积分[，,]因此许多顾客会特意挑这个"),
        )
    ]
    return lines if all(lines) else ()


def info(view, stage, allow_first):
    from .flow import ActivityLocked, Manual
    from .jobs import ensure

    narrative = _peak_description(view) if stage.id == "peak" else ()
    ensure(replace(view, hits=[h for h in view.hits if h not in narrative]))
    if any(re.search("需要通关|未解锁|尚未开启", h.text) for h in view.hits):
        raise ActivityLocked("咖啡工坊关卡未解锁")

    def field(name):
        return unique(h.text for h in view.hits if h.icon == name)

    balance = field("schedule")
    best = field("coffee_best").replace(".PT", "PT")
    start = view.single("coffee_start")
    if (
        not start or view.guard or view.transition
        or any(re.search("充值|晶体|消耗|购买|兑换", h.text)
               for h in view.hits if h not in narrative and h.score > .7)
        or not re.fullmatch(r"\d{1,3}/300", balance)
        or int(balance.split("/")[0]) > 300
        or field("coffee_cost") != str(stage.reward)
        or not re.fullmatch(r"\d{1,6}PT|暂无记录", best)
        or screens.overlay(view)
    ):
        raise Manual("未核实 PC 营业按钮、历史营收、行程或标价")
    score = None if best == "暂无记录" else int(best[:-2])
    if stage.id != "peak":
        if start.text != "开始制作" or not screens.at(
            view, f"达到(?:{stage.goal}|{stage.goal:,})营收", 657, 384, 234, 76, 0.93
        ):
            raise Manual("未核实所选关卡营业目标")
        if (score is None or score < stage.goal) and (
            not allow_first or not row(view, stage)
        ):
            raise Manual("未确认首通授权和关卡列表")
    return {
        "item": stage.name,
        "have": int(balance.split("/")[0]),
        "cost": stage.reward,
        "score": score,
        "goal": stage.goal,
    }, start.point
