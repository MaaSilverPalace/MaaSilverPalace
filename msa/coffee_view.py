"""Read-only café menus, orders and settlement panels."""

from __future__ import annotations

import itertools
import json
import re
import unicodedata
from dataclasses import dataclass

from . import pc_coffee, screens
from .flow import ActivityLocked, Manual
from .vision import ASSETS, Hit
from .warrant import inside, unique


@dataclass(frozen=True)
class Stage:
    id: str
    name: str
    goal: int
    reward: int
    menu: tuple[int, int]
    title_x: int
    price_x: int


STAGES = {
    s["Id"]: Stage(
        s["Id"],
        s["Name"],
        s["Goal"],
        s["RewardCost"],
        (s["ListX"], s["ListY"]),
        s["TitleX"],
        s["PriceX"],
    )
    for s in json.loads((ASSETS / "coffee_stages.json").read_text(encoding="utf8"))
}


def selected(view):
    if view.pc and view.scene in ("coffee_peak", "coffee_menu"):
        return pc_coffee.selected(view, STAGES)
    if view.scene == "coffee_peak":
        return STAGES["peak"]
    if view.scene != "coffee_menu":
        return None
    matches = [
        stage
        for stage in STAGES.values()
        for h in view.hits
        if stage.id != "peak" and h.score >= 0.90
        and h.text.replace("?", "？") == stage.name
        and inside(h, (stage.title_x, 202), 20, 12)
    ]
    return matches[0] if len(matches) == 1 else None


def _schedule_label(text):
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    match = re.fullmatch(r"-?(\d{1,3})/300\+?", text)
    return f"{int(match[1])}/300" if match else ""


def _schedule(view):
    """Reconcile only the top-right Android ticket field with its line crop."""
    labels = {h.text for h in view.hits if h.icon == "schedule"}
    if not view.pc:
        labels = {_schedule_label(text) for text in labels}
        labels.discard("")
        x = 1137 if view.scene in {"coffee_result", "coffee_clear"} else 1043
        labels.update(
            text for h in view.hits
            if not h.icon and h.score >= .90 and inside(h, (x, 40), 48, 16)
            and (text := _schedule_label(h.text))
        )
    if len(labels) > 1:
        raise Manual("行程余额读数冲突，已停止操作")
    return next(iter(labels), "")


def add_fields(view, read, screen=None):
    if view.pc:
        return pc_coffee.fields(view, read, STAGES, screen)
    stage = selected(view)
    if view.scene == "coffee_peak":
        fields = [
            ("schedule", (1002, 28, 81, 26), r"\d{1,3}/300"),
            ("coffee_cost", (1135, 238, 23, 27), "2"),
            ("coffee_best", (1072, 289, 95, 31), r"\d{1,6}PT|暂无记录"),
            ("coffee_start", (965, 601, 104, 42), "开始制作|开始营业"),
        ]
    elif view.scene == "coffee_clear":
        fields = [("schedule", (1097, 27, 80, 27), r"\d{1,3}/300")]
    elif view.scene == "coffee_result":
        from .mission import coffee_buttons

        layout = coffee_buttons(view)
        first = layout == "skip"
        cost_rect = (877, 608, 30, 27) if first else (954, 608, 20, 26)
        if layout == "peak":
            cost_rect = (948, 612, 31, 20)
            # The enabled minus has a bright horizontal bar on a dark circle.
            if screen is not None and all(
                min(screen.getpixel((x, 352))[:3]) > 140 for x in (498, 503, 508)
            ) and all(max(screen.getpixel((503, y))[:3]) < 115 for y in (345, 360)):
                view.hits.append(Hit("减少份数", (488, 337, 30, 30), 1, "peak_minus"))
        fields = [
            ("schedule", (1097, 27, 80, 27), r"\d{1,3}/300"),
            ("coffee_cost", cost_rect, r"\d{1,3}"),
        ]
    else:
        fields = [("schedule", (1002, 28, 81, 26), r"\d{1,3}/300")]
        if stage:
            fields.extend(
                [
                    (
                        "coffee_cost",
                        (stage.price_x, 190, 31 if stage.reward >= 10 else 21, 27),
                        r"\d{1,2}",
                    ),
                    ("coffee_best", (848, 242, 77, 30), r"\d{1,5}PT|暂无记录"),
                    ("coffee_start", (994, 600, 83, 32), "开始制作"),
                ]
            )
            if screen is not None:
                from PIL import ImageStat

                # Locked rows are grey, unlocked rows are cream. Also verify a lit start button.
                rows = [
                    h.point[1]
                    for h in view.hits
                    if h.score >= 0.89
                    and (h.text.replace("?", "？") == stage.name or (
                        # The left list sometimes drops the leading horizontal
                        # stroke. The full, separate large title matched above.
                        stage.id == "challenge" and h.text == "点小小的挑战"
                        and inside(h, stage.menu, 14, 10) and h.score >= .97
                    ))
                    and h.point[0] < 243
                    and 150 <= h.point[1] <= 635
                ]
                if len(rows) == 1:
                    y = rows[0]
                    rect = (245, y - 5, 325, y + 26)
                    r, g, b = ImageStat.Stat(screen.crop(rect)).mean[:3]
                    whites = sum(
                        screen.crop((993, 600, 1080, 630))
                        .getchannel(0)
                        .histogram()[190:]
                    )
                    if r > 180 and g > 150 and r - b > 24 and whites >= 100:
                        view.hits.append(
                            Hit(stage.id, (245, y - 5, 80, 31), 1, "coffee_unlocked")
                        )
    for kind, rect, pattern in fields:
        value = re.sub(r"\s+", "", read(rect))
        if kind == "schedule":
            value = _schedule_label(value)
        if kind == "coffee_cost" and view.scene == "coffee_result" and not first:
            # A two-digit price can extend left of the single-digit crop.
            if layout == "peak":
                # Tight vertical crop avoids reading the 9 in 96 as a percent sign.
                # The single-digit crop can clip the left side of 100.
                labels = {
                    m[1] for h in view.hits
                    if h.score >= .94 and inside(h, (922, 621), 32, 14)
                    and (m := re.fullmatch(r"消耗[：:](\d{1,3})", h.text))
                }
                if screen is not None and (not value or value == "100"):
                    other = read((945, 612, 37, 20)).strip()
                    if other:
                        labels.add(other)
                if value:
                    labels.add(value)
                # Keep distinct numeric reads so a conflict never becomes a
                # recoverable missing field in the settlement loop.
                if all(re.fullmatch(pattern, label) for label in labels):
                    view.hits.extend(Hit(label, rect, 1, kind) for label in sorted(labels))
                continue
            else:
                wide = read((948, 607, 34, 28)).strip()
                if wide in {"15", "20"} and value in {"", wide, wide[-1]}:
                    value = wide
        if kind == "coffee_best":
            value = value.upper().replace(".PT", "PT")
        if re.fullmatch(pattern, value):
            view.hits.append(Hit(value, rect, 1, kind))


def info(view, stage_id="intro", allow_first=False):
    from .jobs import button, ensure

    stage = selected(view)
    if stage is None or stage.id != stage_id:
        raise Manual("当前关卡与所选关卡不符，请打开咖啡工坊的日常营业")
    if view.pc:
        return pc_coffee.info(view, stage, allow_first)
    if any("需要通关" in h.text and h.score >= .85 and inside(h, (1015,620), 90,30)
           for h in view.hits):
        if stage.id == "peak":
            raise ActivityLocked("峰值营业尚未解锁，请先在咖啡工坊设置中点击「通关普通关卡」")
        raise Manual(f"「{stage.name}」尚未解锁，请先通关前置关卡")
    if stage.id == "peak":
        return peak_info(view, stage)
    ensure(view)
    button(view, f"达到{stage.goal:,}营收" if any(h.text == f"达到{stage.goal:,}营收" for h in view.hits)
           else f"达到{stage.goal}营收", 575, 377)
    button(view, "历史最高营收额", 571, 254)

    def get(k):
        return unique(h.text for h in view.hits if h.icon == k)

    balance, cost = _schedule(view), get("coffee_cost")
    # Two readings of the same PT field must agree if both are available.
    scores = {
        h.text.upper().replace(".PT", "PT")
        for h in view.hits
        if inside(h, (883, 255), 25, 13)
        and h.score >= 0.87
        and re.fullmatch(r"\d{1,5}\.?PT", h.text.upper())
    }
    labels = [
        h
        for h in view.hits
        if h.text == "开始制作"
        and not h.icon
        and h.score >= 0.87
        and inside(h, (1036, 616), 20, 12)
    ]
    no_score = any(
        not h.icon
        and h.text == "暂无记录"
        and h.score > 0.9
        and inside(h, (883, 255), 35, 15)
        for h in view.hits
    )
    first = not scores and no_score and get("coffee_best") == "暂无记录"
    if (
        len(labels) != 1
        or get("coffee_start") != "开始制作"
        or not balance
        or cost != str(stage.reward)
        or (
            not first
            and (len(scores) != 1 or no_score or get("coffee_best") == "暂无记录")
        )
    ):
        raise Manual("关卡解锁状态、行程余额、领奖标价或历史营收不明确")
    score = None if first else int(scores.pop()[:-2])
    have = int(balance.split("/")[0])
    if have > 300:
        raise Manual("行程读数或历史营收不符合要求")
    if score is None or score < stage.goal:
        if get("coffee_unlocked") != stage.id:
            raise Manual("未确认关卡已解锁，请核对列表和开始按钮")
        if allow_first is not True:
            raise Manual("此关尚未通关，请核对所选关卡并勾选「允许首通」")
    return {
        "item": stage.name,
        "have": have,
        "cost": stage.reward,
        "score": score,
        "goal": stage.goal,
    }, labels[0].point


def peak_info(view, stage):
    from .screens import overlay

    def field(icon):
        return unique(h.text for h in view.hits if h.icon == icon)

    balance, best, start = _schedule(view), field("coffee_best"), field("coffee_start")
    if (overlay(view) or field("coffee_cost") != str(stage.reward)
            or not balance or not re.fullmatch(r"\d{1,3}/300", balance)
            or int(balance.split("/")[0]) > 300 or not best
            or start not in ("开始制作", "开始营业")
            or any(re.search("购买|支付|消耗|解锁条件|不足", h.text) and h.point[1] > 480 for h in view.hits)):
        raise Manual("未确认峰值营业已解锁、开始按钮或行程标价")
    if best != "暂无记录" and not re.fullmatch(r"\d{1,6}PT", best):
        raise Manual("无法核对峰值营业历史营收")
    labels = [h for h in view.hits if not h.icon and h.text == start and h.score >= .92
              and inside(h, (1015, 623), 48, 16)]
    if len(labels) != 1:
        raise Manual("未唯一确认峰值营业开始按钮")
    point = labels[0].point
    return {"item": stage.name, "have": int(balance.split("/")[0]), "cost": stage.reward,
            "score": None if best == "暂无记录" else int(best[:-2]), "goal": 0}, point


def counter(view):
    if view.pc:
        from .pc_hud import prompt

        return prompt(view, "咖啡工坊")
    return next((h for h in view.hits if h.text == "咖啡工坊" and h.score > .9
                 and inside(h, (759, 380), 64, 25)), None)


def shop_machine(view):
    """Only the PC landing pose, with no interaction already under the cursor."""
    if (view.pc and (machine := view.single("coffee_machine")) and not view.single("field_action")
            and not any(not h.icon and (h.text.upper() == "F" or inside(h, (732, 375), 42, 13))
                        for h in view.hits)):
        return machine


def shop_anchor(view):
    # The sign projects higher for a shorter character. It also appears
    # several seconds after the city HUD on a cold load.
    return (
        view.scene == "home"
        and not view.in_menu
        and (counter(view) or shop_machine(view) or any(
            h.text == "咖啡工坊"
            and h.score >= 0.92
            and inside(h, (559, 249), 84, 92)
            for h in view.hits
        ))
    )


def round_seconds(view, *, minimum=30):
    """Limit the service window to the clock displayed above the orders."""
    values = {
        60 * int(m[1]) + int(m[2])
        for h in view.hits
        if not h.icon and h.score >= .85 and inside(h, (640, 33), 60, 14)
        # On the small clock the upper dot can fade, and the time bonus
        # may be attached to the digits. The bonus is already applied.
        and (m := re.fullmatch(r"([0-5])[:：.]([0-5]\d)(?:[+＋][1-4][sS秒])?", h.text.replace(" ", "")))
    }
    if len(values) == 1 and minimum <= (seconds := values.pop()) <= 300:
        return seconds
    return None


def peak_score(view):
    from .jobs import button
    from .screens import overlay

    if view.scene != "coffee_score" or overlay(view):
        raise Manual("未确认峰值营业成绩页")
    score = unique(h.text for h in view.hits if h.score >= .92 and h.text.isdecimal()
                   and inside(h, (640, 360), 26, 13))
    if not score or int(score) > 99999:
        raise Manual("无法确认峰值营业评分")
    return int(score), button(view, "点击空白处继续", 640, 668 if view.pc else 675, 18, 12)


def peak_summary(view):
    score, point = peak_score(view)
    position = (482, 463) if view.pc else (443, 494)
    count = screens.at(view, r"\d{1,3}", *position, 18, 12, .92)
    return (score, int(count.text) if count else None), point


def settlement_terms(view, *, reserve=0, max_have=None):
    """Visible terms can veto a claim even on a frame too incomplete to authorize it."""
    if view.pc and view.find("coffee_coin_conflict"):
        raise Manual("峰值营业奖励金额读数冲突，未领奖")
    if view.guard or screens.unexpected_charge(view, allow_cost=True):
        return None
    # The exit and claim captions are mirrored. Use the opposite caption only
    # to locate the printed cost during a gap, never to infer a tap position.
    anchors = [
        (hit.point[0] if hit.text == "领取奖励" else view.size[0] - hit.point[0], hit.point[1] - 42)
        for hit in view.hits
        if hit.text in ("领取奖励", "跳过并退出", "跳过") and hit.point[1] >= 620
    ]
    prices = {h.text for h in view.hits if h.icon == "coffee_cost"}
    balances = {_schedule_label(h.text) for h in view.hits if h.icon == "schedule"}
    balances.discard("")
    portions = set()
    for hit in view.hits:
        if hit.icon or hit.score < .55:
            continue
        if re.search("购买|支付|兑换|充值|不足|确认|取消|是否", hit.text):
            return None
        # A weak reading of the printed price is still in the price area.
        # Only the independently verified coffee_cost can authorize a claim.
        x, y = hit.point
        near_cost = (any(abs(x - cx) <= 94 and abs(y - cy) <= 24 for cx, cy in anchors)
                     if view.pc else any(inside(hit, anchor, 94, 24) for anchor in anchors))
        if match := re.fullmatch(r"消耗[:：x×X]?(\d*)", hit.text):
            if not near_cost:
                return None
            if match[1]:
                prices.add(match[1])
        elif near_cost and hit.score >= .85 and re.fullmatch(r"\d{1,3}", hit.text):
            prices.add(hit.text)
        if (hit.score >= .90 and inside(hit, (1137, 40), 140 if view.pc else 48, 20)
                and (balance := _schedule_label(hit.text))):
            balances.add(balance)
        if (hit.score >= .92 and inside(hit, (640, 400 if view.pc else 415), 30, 15)
                and re.fullmatch(r"\d{1,2}/\d{1,2}", hit.text.replace(" ", ""))):
            portions.add(hit.text.replace(" ", ""))
    if len(balances) > 1:
        raise Manual("行程余额读数冲突，已停止操作")
    if len(prices) > 1 or len(portions) > 1:
        raise Manual("结算标价或份数读数冲突，已停止操作")
    terms = {}
    if prices:
        terms["cost"] = prices.pop()
    if balances:
        terms["have"] = int(balances.pop().split("/")[0])
    if portions:
        terms["portions"] = portions.pop()
        if view.pc and (coins := pc_coffee.peak_coin_amounts(view)) and pc_coffee.result_layout(view) == "peak":
            total = int(terms["portions"].split("/")[0]) * STAGES["peak"].reward
            # During a reduction the coin preview can lag or lose a digit.
            # It never authorizes spending. Verify it on the payable selection.
            # A missing balance is never actionable. Only ignore preview lag
            # when even the highest possible balance would require a reduction.
            have = terms.get("have", max_have)
            reducing = reserve and have is not None and total > have - reserve
            if len(coins) > 1 or (not reducing and coins != {total * 1000}):
                raise Manual("峰值营业奖励金额与所选份数不符，未领奖")
    return terms


def settlement_pending(view):
    """Incomplete frames may shed the result classification along with a caption."""
    if view.pc and view.find("coffee_coin_pending"):
        return True
    prompt = any("需要耗费空闲行程领取" in h.text and h.score >= .9 for h in view.hits)
    if view.scene in ("reward", "unknown"):
        return prompt or any(h.text == "营业完成" for h in view.hits)
    return view.scene == "coffee_result" and (
        not prompt or not _schedule(view) or not any(h.icon == "coffee_cost" for h in view.hits)
    )


def settlement(view, price=4, *, claim=False, score=None, portions=None, auto_peak=False, reserve=0):
    from .jobs import button
    from .mission import coffee_buttons, peak_portions

    if view.scene != "coffee_result" or view.find("coffee_coin_pending") or not any(
        "需要耗费空闲行程领取" in h.text and h.score >= 0.9 for h in view.hits
    ):
        raise Manual("未核对到营业结算与行程提示")
    layout = coffee_buttons(view)
    if not layout or (layout == "peak") != (price == STAGES["peak"].reward):
        raise Manual("营业模式与结算布局不符，未领取奖励")
    balance = _schedule(view)
    if not balance or not re.fullmatch(r"\d{1,3}/300", balance):
        raise Manual("结算标价或行程不明，请核对")
    have = int(balance.split("/")[0])
    if layout == "peak":
        selected_count, available = peak_portions(view)
        if score is not None and available != min(50, score // 500):
            raise Manual("峰值营业份数与成绩不符，未领奖")
        # A skip has no target quantity. The game can select only the
        # affordable portion of the score, even before any button is pressed.
        if portions is None and claim:
            if view.pc:
                portions = min(available, have // price)
            elif not auto_peak:
                portions = available
        if (portions is not None and selected_count != portions) or (available > 1 and score is None):
            raise Manual("未确认峰值营业奖励份数，未领奖")
        price *= selected_count
        if auto_peak and price > have:
            raise Manual("所选奖励超过当前行程，未领奖")
    cost = unique(h.text for h in view.hits if h.icon == "coffee_cost")
    if cost != str(price) or have > 300 or settlement_terms(view, reserve=reserve) is None:
        raise Manual("结算标价或行程不明，请核对")
    if auto_peak and price > have - reserve:
        # A selection above budget has no claim coordinate.
        return {"have": have, "rewardCost": price}, None
    if view.pc:
        label = "领取奖励" if claim else "跳过" if layout == "skip" else "跳过并退出"
        target = pc_coffee.result_button(view, label)
        if not target:
            raise Manual("未确认 PC 营业结算按钮")
        return {"have": have, "rewardCost": int(cost)}, target.point
    point = (
        button(view, "跳过", 427, 663)
        if layout == "skip"
        else button(view, "跳过并退出", 357, 663)
    )
    if claim:
        point = button(view, "领取奖励", 851 if layout == "skip" else 922, 663, 23, 12)
    return {"have": have, "rewardCost": int(cost)}, point


def _menu_balance(view):
    value = _schedule(view)
    if view.scene in {"coffee_menu", "coffee_peak"} and not value:
        return None  # The header can fade in after the receipt on either platform.
    if (view.scene not in {"coffee_menu", "coffee_peak"} or not re.fullmatch(r"\d{1,3}/300", value)
            or int(value.split("/")[0]) > 300):
        raise Manual("未读到结算后的行程，未重复操作")
    return int(value.split("/")[0]), (0, 0)


def _completed(row):
    if "completedOrders" in row:
        return f" · 完成 {row['completedOrders']} 单 · {row['score']:,} PT"
    return ""


def _pc_clear(view):
    if view.scene == "coffee_clear" and (close := pc_coffee.clear_exit(view)):
        return view.scene, close.point
    raise Manual("未核实 PC 首通回执，已停止操作")


def clear_cards(view):
    """Only inspect automatic first-clear drops after verifying the paid skip."""
    from .jobs import button

    if view.scene != "coffee_clear":
        raise Manual("请回到首通结算页")
    marks = sorted(
        h.point[0]
        for h in view.hits
        if h.text == "首通" and h.score >= 0.90 and 295 <= h.point[1] <= 315
    )
    cards = []
    for x in marks:
        values = [
            h
            for h in view.hits
            if h.score >= 0.93
            and re.fullmatch(r"\d{1,3}", h.text)
            and inside(h, (x - 35, 415), 10, 8)
        ]
        if len(values) != 1 or int(values[0].text) == 0 or not 485 <= x - 35 <= 795:
            raise Manual("首通物品数量不明确，请手动核对")
        cards.append((x - 35, int(values[0].text)))
    if (
        not 1 <= len(cards) <= 3
        or abs((marks[0] + marks[-1]) / 2 - 675) > 8
        or any(abs(b - a - 120) > 7 for a, b in itertools.pairwise(marks))
    ):
        raise Manual("未识别首通物品卡片")
    # Use the centred slot locations so an OCR shift of a pixel is harmless.
    return tuple(
        (640 + (2 * i - len(cards) + 1) * 60, n) for i, (_, n) in enumerate(cards)
    ), button(view, "退出", 427, 664)


def crystal_info(view):
    from .jobs import ensure, field

    ensure(view)
    count = field(view, (379, 435, 35, 12), r"(\d{1,7})")
    if view.scene != "coffee_item" or not count:
        raise Manual("未核对到反应釜晶体持有量")
    return int(count), (1046, 115)
