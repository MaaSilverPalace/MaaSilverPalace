"""Gift by visible position or preferred purple item. Never buy or switch recipients."""

import re

from . import gift_profile, pc_gift, screens
from .warrant import inside, unique

DAILY_MAX = 12
PERSON_MAX = 3


class NoGiftsLeft(Exception):
    """The game reports no remaining gifts for today or this recipient."""


def config(options):
    if not isinstance(options, dict) or options.keys() - {"recipient", "reserve", "slot", "fillDaily"}:
        raise ValueError("请检查赠礼对象和预留数量")
    reserve = options.get("reserve", 0)
    who = options.get("recipient", "")
    if type(reserve) is not int or not 0 <= reserve <= 9999:
        raise ValueError("保留数量无效")
    if not isinstance(who, str) or (who and who not in gift_profile.PORTRAITS):
        raise ValueError("不支持该赠礼对象")
    slot = options.get("slot", 0)
    if type(slot) is not int or not 0 <= slot <= 14 or type(options.get("fillDaily", False)) is not bool:
        raise ValueError("请核对礼物位置和每日赠送设置")
    return who, reserve


def talk_controls(view):
    """Android visitor menu: gift and leave choices, inside or at the doorstep."""
    if view.pc:
        return None
    gifts = [
        h
        for h in view.hits
        if not h.icon
        and h.score >= 0.90
        and h.text.endswith("赠送礼物")
        and 820 <= h.point[0] <= 960
        and 360 <= h.point[1] <= 435
    ]
    leaves = [
        h
        for h in view.hits
        if not h.icon
        and h.score >= 0.90
        and h.text.endswith("离开")
        and 820 <= h.point[0] <= 940
        and 440 <= h.point[1] <= 520
    ]
    if len(gifts) != 1 or len(leaves) != 1:
        return None
    gift, leave = gifts[0], leaves[0]
    if abs(gift.point[0] - leave.point[0]) > 40 or not 40 <= leave.point[1] - gift.point[1] <= 140:
        return None
    swaps = [
        h
        for h in view.hits
        if not h.icon
        and h.score >= 0.90
        and h.text.endswith("更换访客")
        and 820 <= h.point[0] <= 960
        and 400 <= h.point[1] <= 500
    ]
    return (gift, leave) if len(swaps) <= 1 else None


def scene(view):
    if view.pc:
        if (screens.at(view, "提示", 640, 276, 20, 10, .93)
                and screens.at(view, "确认", 754, 426, 18, 10, .95)
                and visit_cancel(view) and visitor_prompt(view)):
            return "gift_visit"
        return pc_gift.scene(view)

    def has(label, x, y, dx=55):
        return any(
            t.text.endswith(label) and inside(t, (x, y), dx, 16) for t in view.hits
        )

    if has("赠送礼物", 163, 44) and has("默契等级", 1135, 126):
        if has("清空选择", 887, 664) and has("赠送", 1107, 663):
            return "gift_selected"
        if has("请选择要赠送的礼物", 1120, 670):
            return "gift_bag"
    if talk_controls(view):
        return "gift_talk"
    if has("确认", 782, 442) and has("取消", 496, 443) and visitor_prompt(view):
        return "gift_visit"
    return ""


def visit_cancel(view):
    point = (525, 426) if view.pc else (496, 443)
    return screens.at(view, "取消", *point, 22, 12, .93)


def visitor_prompt(view):
    if (
        view.size != screens.BASE
        or view.dark
        or any(
            not h.icon
            and h.score >= 0.6
            and re.search("购买|消耗|解锁|揭示|支付|充值|兑换|不足|补充", h.text)
            for h in view.hits
        )
    ):
        return ""
    # The doorstep prompt repeats the name. Both occurrences must be identical.
    matches = []
    for t in view.hits:
        if t.icon or t.score < 0.94 or not inside(t, (635, 350), 65, 16):
            continue
        match = re.fullmatch(
            r"是否返回事务所[，,]向([\u4e00-\u9fff·]{1,10})赠送礼物[?？]", t.text
        ) or re.fullmatch(
            r"([\u4e00-\u9fff·]{1,10})暂未被邀请来访[，,]是否前往事务所门口向\1赠送礼物[?？]",
            t.text,
        )
        if match:
            matches.append(match[1])
    return matches[0] if len(matches) == 1 else ""


def add_fields(view, screen, read):
    from .vision import Hit

    if view.pc:
        return pc_gift.add_fields(view, screen, read)

    def pixel(x, y):
        return screen.getpixel((x, y))[:3]

    def badge(x):
        return (
            all(
                min(pixel(x + dx, y)) > 235
                for dx, y in ((59, 554), (59, 569), (48, 562), (70, 562))
            )
            and max(pixel(x + 59, 562)) < 100
        )

    def heart(x):
        return all(
            r > 220 and 70 < g < 155 and 70 < b < 155
            for r, g, b in (
                pixel(x + dx, y) for dx, y in ((14, 565), (22, 568), (21, 575))
            )
        )

    def basic(x):
        return all(
            b > 200 and b - r > 36 and b - g > 65
            for r, g, b in (pixel(x + dx, y) for dx, y in ((25, 613), (39, 614)))
        )

    selected = []
    for slot in range(14):
        x = 90 + 79 * slot
        if badge(x):
            selected.append(x)
            view.hits.append(Hit("已选", (x, 550, 67, 67), 1, "gift_mark"))
        if heart(x) and basic(x):
            view.hits.append(Hit("偏好礼物", (x, 550, 67, 67), 1, "gift_choice"))

    # A lone 0 is commonly emitted as a letter, a full-width glyph or omitted
    # by the narrow crop. Normalize it only inside the quota field.
    def limit_digit(text):
        text = text.strip().translate(
            str.maketrans("０１２３Oo〇○◯", "012300000")
        )
        return text if re.fullmatch(r"[0-3]", text) else ""

    limit = limit_digit(read((1094, 454, 26, 40)))
    if not limit:
        for rect in ((1093, 453, 28, 42), (1095, 455, 24, 38)):
            first = limit_digit(read(rect))
            if first and first == limit_digit(
                read((rect[0] - 1, rect[1] - 1, rect[2] + 2, rect[3] + 2))
            ):
                limit = first
                break
    if not limit:
        nearby = {
            limit_digit(h.text)
            for h in view.hits
            if not h.icon
            and h.score >= 0.80
            and abs(h.point[0] - 1107) <= 20
            and abs(h.point[1] - 474) <= 20
        }
        nearby.discard("")
        if len(nearby) == 1:
            limit = nearby.pop()
    if limit:
        view.hits.append(Hit(limit, (1094, 454, 26, 40), 1, "gift_limit"))

    trust_rect = (1110, 218, 51, 28)
    trust_text = read(trust_rect)
    valid_trust = re.fullmatch(r"\d{1,4}/\d{1,4}", trust_text)
    for rect in ((1099, 217, 80, 30), (1100, 218, 78, 28)):
        try:
            first = read(rect)
            second = read((rect[0] + 1, rect[1] + 1, rect[2] - 2, rect[3] - 2))
        except (KeyError, TypeError):
            break
        if re.fullmatch(r"\d{1,4}/\d{1,4}", first) and first == second:
            # Prefer the full-width crop unless it is shorter or padded.
            if (
                not valid_trust
                or (len(first) >= len(trust_text) and not re.match(r"0\d", first))
            ):
                trust_text, trust_rect = first, rect
            break
    if re.fullmatch(r"\d{1,4}/\d{1,4}", trust_text):
        view.hits.append(Hit(trust_text, trust_rect, 1, "trust"))

    gain_rect = (1068, 219, 43, 28)
    gain_text = read(gain_rect)
    # With a wider trust counter (e.g. 300/500), the gain shifts left
    # and the original crop can read "2003" across the two fields.
    if len(selected) == 1 and not re.fullmatch(r"\+\d{1,4}", gain_text):
        gain_rect = (1060, 219, 44, 28)
        gain_text = read(gain_rect)
        if gain_text != read((1059, 220, 45, 26)):
            gain_text = ""
    if re.fullmatch(r"\+\d{1,4}", gain_text):
        view.hits.append(Hit(gain_text, gain_rect, 1, "gain"))
    elif selected and not any(h.icon == "gain" for h in view.hits):
        nearby = {
            h.text
            for h in view.hits
            if not h.icon
            and h.score >= 0.85
            and re.fullmatch(r"\+\d{1,5}", h.text)
            and abs(h.point[0] - 1082) <= 30
            and abs(h.point[1] - 232) <= 16
        }
        if len(nearby) == 1:
            view.hits.append(Hit(nearby.pop(), gain_rect, 1, "gain"))

    # Recover a faint visitor name independently from the accept label.
    names = {
        h.text
        for h in view.hits
        if not h.icon
        and h.score >= 0.92
        and re.fullmatch(r"[\u4e00-\u9fff·]{1,10}", h.text)
        and abs(h.point[0] - 974) <= 85
        and abs(h.point[1] - 180) <= 16
    }
    if not names:
        labels = set()
        for h in view.hits:
            if h.icon or h.score < 0.90:
                continue
            if abs(h.point[0] - 1118) > 66 or abs(h.point[1] - 440) > 19:
                continue
            if (m := re.fullmatch(r"([\u4e00-\u9fff·]{1,10})今日可接受", h.text)) and (
                m[1] in gift_profile.PORTRAITS
            ):
                labels.add(m[1])
        if len(labels) == 1:
            who = labels.pop()
            view.hits.append(Hit(who, (970, 172, 8, 16)))
        else:
            for rect in ((1045, 424, 150, 36), (1043, 423, 154, 38)):
                label = read(rect)
                if (
                    (m := re.fullmatch(r"([\u4e00-\u9fff·]{1,10})今日可接受", label))
                    and m[1] in gift_profile.PORTRAITS
                    and read((rect[0] + 1, rect[1] + 1, rect[2] - 2, rect[3] - 2))
                    == label
                ):
                    view.hits.append(Hit(label, rect))
                    view.hits.append(
                        Hit(m[1], (970, 172, 8, 16))
                    )
                    break
            else:
                for rect in ((892, 162, 164, 34), (890, 160, 168, 38)):
                    who = read(rect)
                    if (
                        who in gift_profile.PORTRAITS
                        and who
                        == read((rect[0] + 1, rect[1] + 1, rect[2] - 2, rect[3] - 2))
                    ):
                        view.hits.append(Hit(who, (970, 172, 8, 16)))
                        break

    for x in selected:
        text, rect = "", None
        for candidate in (
            (x + 28, 590, 41, 25),
            (x + 20, 594, 42, 20),
            (x + 21, 595, 40, 18),
        ):
            value = read(candidate)
            if re.fullmatch(r"([1-9]\d{0,2})/([1-9]\d{0,2})", value):
                text, rect = value, candidate
                break
        match = re.fullmatch(r"([1-9]\d{0,2})/([1-9]\d{0,2})", text)
        box = (x + 28, 590, 41, 25)
        if match and int(match[1]) <= int(match[2]):
            view.hits.append(Hit(text, box, 1, "gift_pick"))
            if len(selected) == 1 and match[1] == "1":
                view.hits.append(Hit(text, box, 1, "gift_amount"))


def icon(view, key):
    return unique(h.text for h in view.hits if h.icon == key)


def person(view):
    if view.pc:
        return pc_gift.person(view)
    return screens.value(view, r"[\u4e00-\u9fff·]{1,10}", 974, 180, 85, 16, 0.92)


def recipient_label(view):
    """The accept label repeats the recipient name independently of the title."""
    names = set()
    for h in view.hits:
        if h.icon or h.score < 0.90:
            continue
        if abs(h.point[0] - 1118) > 66 or abs(h.point[1] - 440) > 19:
            continue
        m = re.fullmatch(r"([\u4e00-\u9fff·]{1,10})今日可接受", h.text)
        if m and m[1] in gift_profile.PORTRAITS:
            names.add(m[1])
    return names.pop() if len(names) == 1 else ""


def visitor(view):
    if view.pc:
        return person(view)
    who = person(view)
    if who:
        label = recipient_label(view)
        # Conflicting independent labels are never resolved in favour of one.
        return who if not label or who == label else ""
    return recipient_label(view)


def daily(view):
    from .jobs import field

    if view.pc:
        return pc_gift.daily(view)
    return field(view, (1138, 510, 60, 16), r"今日可赠送[:：](\d{1,2})")


def detail(view):
    return " · ".join(
        s
        for s in (
            visitor(view),
            "今日可赠送 " + daily(view) if daily(view) else "",
            "默契 " + icon(view, "trust") if icon(view, "trust") else "",
        )
        if s
    )


def _slot_point(view, slot):
    if view.pc:
        return pc_gift.slot_point(view, slot)
    return (123 + 79 * (slot - 1), 583)


def candidate(view, slot=0):
    from .flow import Manual
    from .jobs import ensure

    ensure(view)
    who = visitor(view)
    if (
        screens.overlay(view)
        or view.scene != "gift_bag"
        or not who
        or (view.pc and not pc_gift.recipient(view))
        or not daily(view)
        or not icon(view, "gift_limit")
        or int(daily(view)) > DAILY_MAX
        or int(icon(view, "gift_limit")) > PERSON_MAX
    ):
        raise Manual("未确认角色、可赠送次数或个人限额")
    if not int(daily(view)) or not int(icon(view, "gift_limit")):
        raise NoGiftsLeft(f"{who} · 今日赠礼次数已用完")
    if slot and not any(h.icon == "gift_mark" for h in view.hits):
        point = _slot_point(view, slot)
        if not point:
            raise Manual(f"没有确认第 {slot} 格礼物的位置，未选择")
        return who, point
    choices = [h.point for h in view.hits if h.icon == "gift_choice"]
    if not choices or any(h.icon == "gift_mark" for h in view.hits):
        raise Manual("未确认带爱心的紫色礼物，未选择")
    return who, choices[0]


def selected(view, slot=0):
    from .flow import Manual
    from .jobs import button, ensure, field

    ensure(view)
    who = visitor(view)
    if (
        screens.overlay(view)
        or view.scene != "gift_selected"
        or not who
        or not (pc_gift.recipient(view) if view.pc else
                screens.at(view, re.escape(who) + "今日可接受", 1118, 440, 66, 19, 0.90))
    ):
        raise Manual("请核对角色与赠送界面")
    marks = [h.point for h in view.hits if h.icon == "gift_mark"]
    item = pc_gift.item_name(view) if view.pc else field(
        view, (254, 398, 90, 15), r"([\u4e00-\u9fff·]{2,14})")
    # The same name can alternate between these two glyphs as the visitor moves.
    if item == "自律机械貓咪玩偶":
        item = "自律机械猫咪玩偶"
    amount = icon(view, "gift_amount")
    trust = icon(view, "trust")
    if (
        len(marks) != 1
        or (slot and marks[0] != _slot_point(view, slot))
        or (not slot and marks[0] not in [h.point for h in view.hits if h.icon == "gift_choice"])
        or not re.fullmatch(r"1/[1-9]\d{0,2}", amount or "")
        or not item
        or not trust
        or (not slot and icon(view, "gain") != "+200")
        or (slot and not re.fullmatch(r"\+[1-9]\d{0,3}", icon(view, "gain") or ""))
        or not any("可作为礼物赠送" in h.text for h in view.hits)
    ):
        if slot:
            raise Manual(f"未确认第 {slot} 格的礼物、数量和默契加成，未送出")
        raise Manual("需选中 1 件角色偏好的紫色礼物，请核对礼物名称、图标及数量")
    today, limit = int(daily(view) or 0), int(icon(view, "gift_limit") or 0)
    if not 0 < limit <= PERSON_MAX or not 0 < today <= DAILY_MAX:
        raise Manual("未确认剩余赠送次数")
    return {
        "person": who,
        "item": item,
        "have": int(amount.split("/")[1]),
        "cost": 1,
        "slot": marks[0][0],
        "today": today,
        "limit": limit,
        "trust": trust,
    }, (pc_gift.send_button(view).point if view.pc else button(view, "赠送", 1107, 663))


def _normalized_item(name):
    # The same name can alternate between these two glyphs as the visitor moves.
    return "自律机械猫咪玩偶" if name == "自律机械貓咪玩偶" else name


def _batch_picks(view):
    picks = []
    for h in view.hits:
        if h.icon != "gift_pick":
            continue
        match = re.fullmatch(r"([1-9]\d{0,2})/([1-9]\d{0,2})", h.text)
        if not match:
            return None
        dx = h.point[0] - 138
        if dx < 0 or dx % 79:
            return None
        card = dx // 79 + 1
        if not 1 <= card <= 14:
            return None
        count, have = int(match[1]), int(match[2])
        if not 1 <= count <= have:
            return None
        picks.append(
            {
                "card": card,
                "slot": 123 + 79 * (card - 1),
                "count": count,
                "have": have,
            }
        )
    picks.sort(key=lambda p: p["card"])
    return picks if len({p["card"] for p in picks}) == len(picks) else None


def _selection_state(view):
    from .flow import Manual
    from .jobs import button, ensure, field

    ensure(view)
    if screens.overlay(view) or view.scene != "gift_selected":
        return None
    who = visitor(view)
    if not who or not screens.at(
        view, re.escape(who) + "今日可接受", 1118, 440, 66, 19, 0.90
    ):
        return None
    marks = [h.point for h in view.hits if h.icon == "gift_mark"]
    picks = _batch_picks(view)
    if not marks or not picks or len(marks) != len(picks):
        return None
    if set(marks) != {(p["slot"], 583) for p in picks}:
        raise Manual("已选礼物标记与数量不一致，未送出")
    item = _normalized_item(
        field(view, (254, 398, 90, 15), r"([\u4e00-\u9fff·]{2,14})")
    )
    today, limit = daily(view), icon(view, "gift_limit")
    gain, trust = icon(view, "gain"), icon(view, "trust")
    if (
        not item
        or not trust
        or not re.fullmatch(r"\+\d{1,5}", gain or "")
        or not today
        or not limit
        or not any("可作为礼物赠送" in h.text for h in view.hits)
    ):
        return None
    today, limit = int(today), int(limit)
    if not 0 < limit <= PERSON_MAX or not 0 < today <= DAILY_MAX:
        raise Manual("未确认剩余赠送次数")
    total = sum(p["count"] for p in picks)
    if total > PERSON_MAX:
        raise Manual("已选礼物超出个人限额，未送出")
    return {
        "person": who,
        "picks": picks,
        "total": total,
        "item": item,
        "trust": trust,
        "gain": int(gain[1:]),
        "today": today,
        "limit": limit,
        "send": button(view, "赠送", 1107, 663),
    }


def _batch_plan(view, slot):
    from .flow import Manual
    from .jobs import ensure

    ensure(view)
    who = visitor(view)
    if (
        screens.overlay(view)
        or view.scene != "gift_bag"
        or not who
        or not daily(view)
        or not icon(view, "gift_limit")
        or int(daily(view)) > DAILY_MAX
        or int(icon(view, "gift_limit")) > PERSON_MAX
    ):
        raise Manual("未确认角色、可赠送次数或个人限额")
    if any(h.icon == "gift_mark" for h in view.hits):
        raise Manual("礼物页已有已选礼物，请先清空选择")
    today, limit = int(daily(view)), int(icon(view, "gift_limit"))
    if not today or not limit:
        raise NoGiftsLeft(f"{who} · 今日赠礼次数已用完")
    if slot:
        point = _slot_point(view, slot)
        if not point:
            raise Manual(f"没有确认第 {slot} 格礼物的位置，未选择")
        start = slot
    else:
        choices = [h.point for h in view.hits if h.icon == "gift_choice"]
        if not choices:
            raise Manual("未确认带爱心的紫色礼物，未选择")
        point = choices[0]
        start = (point[0] - 123) // 79 + 1
        if not 1 <= start <= 14:
            raise Manual("偏好礼物位置无效，未选择")
    return {
        "person": who,
        "today": today,
        "limit": limit,
        "trust": icon(view, "trust"),
        "start": start,
        "point": point,
        "want": min(today, limit),
    }, point


def _wait_batch_selection(runner, plan, expected_counts, total, previous_gain):
    from .flow import Manual

    previous = None
    for attempt in range(24):
        if attempt:
            runner.wait(0.25)
        view = runner.observe()
        if runner.last_state.mode != "ready":
            previous = None
            continue
        info = _selection_state(view)
        if info is None:
            previous = None
            continue
        if info["person"] != plan["person"]:
            raise Manual("赠礼对象已变化")
        if info["today"] != plan["today"] or info["limit"] != plan["limit"]:
            raise Manual("赠礼余量已变化，未送出")
        if plan["trust"] and info["trust"] != plan["trust"]:
            raise Manual("默契读数已变化，未送出")
        if info["total"] < total:
            previous = None
            continue
        if info["total"] > total:
            raise Manual("已选礼物数量超出预期，未送出")
        if {p["card"]: p["count"] for p in info["picks"]} != expected_counts:
            raise Manual("已选礼物数量与预期不符，未送出")
        if info["gain"] <= previous_gain:
            raise Manual("未确认新增礼物的默契加成，未送出")
        if previous is not None and previous == info:
            return view, info
        previous = info
    raise Manual("未确认已选礼物，未送出")


def _run_batch(runner, book, task, mode, options, row):
    from .flow import Manual
    from .jobs import stable

    target, _ = config(options)
    slot = options.get("slot", 0)
    name = prepare(runner, target, slot, select=False)
    plan, _ = stable(
        runner, lambda view: _batch_plan(view, slot), attempts=10, keep=True
    )
    if target and plan["person"] != target:
        raise Manual("当前赠礼对象与指定收礼人不符，未赠礼")
    if name and name != plan["person"]:
        raise Manual("访客已变化")
    want = plan["want"]
    picked = {}
    total = 0
    gain = 0
    card = plan["start"]
    info = None
    while total < want:
        if card > 14:
            raise Manual("礼物库存不足或低于预留数量，未送出")
        existing = picked.get(card)
        if existing and existing["count"] >= existing["have"]:
            card += 1
            continue
        point = (123 + 79 * (card - 1), 583)
        expected = {c: value["count"] for c, value in picked.items()}
        expected[card] = existing["count"] + 1 if existing else 1
        runner.wait(0)
        runner.device.tap(*point)
        _, info = _wait_batch_selection(
            runner, plan, expected, total + 1, gain
        )
        by_card = {p["card"]: p for p in info["picks"]}
        if existing:
            if info["item"] != existing["item"]:
                raise Manual("聚焦礼物与已选礼物不一致，未送出")
            if by_card[card]["have"] != existing["have"]:
                raise Manual("礼物库存读数已变化，未送出")
            existing["count"] = expected[card]
        else:
            picked[card] = {
                "card": card,
                "slot": point[0],
                "item": info["item"],
                "count": 1,
                "have": by_card[card]["have"],
            }
        total += 1
        gain = info["gain"]
    if info is None:
        raise Manual("未确认已选礼物，未送出")
    picks = [picked[c] for c in sorted(picked)]
    items = [
        {
            "slot": p["slot"],
            "item": p["item"],
            "count": p["count"],
            "have": p["have"],
        }
        for p in picks
    ]
    summary = " + ".join(f"{p['item']} × {p['count']}" for p in picks)
    before = {
        "person": plan["person"],
        "item": summary,
        "items": items,
        "have": items[0]["have"],
        "cost": want,
        "slot": items[0]["slot"],
        "today": plan["today"],
        "limit": plan["limit"],
        "trust": info["trust"],
        "gain": f"+{info['gain']}",
    }
    point = info["send"]
    if mode in ("run", "preview"):
        row = book.preview(
            "gift",
            task,
            before,
            f"{before['person']} · {summary} · 本次 {want} 件 · 今日可送 {before['today']} 次",
            options,
            replay=task["tab"] == "gift",
        )
        if mode == "preview":
            return
    if (
        mode not in ("run", "execute")
        or not row
        or row["before"] != before
        or row["options"] != options
    ):
        raise Manual("礼物、角色或每日余量已变化，请重新预览")
    runner.wait(0)
    pending = book.boundary(row, runner, point, f"正在赠送 {want} 件礼物")
    runner.wait(2)
    verify(runner, book, pending)


def prepare(runner, target="", slot=0, *, select=True):
    from .flow import Manual
    from .jobs import button, stable

    first = runner.observe()
    if first.scene in {"unknown", "world_loading", "black"}:
        from .flow import TASK_PAGES

        first = runner.until(
            {"home", *TASK_PAGES["gift"], "gift_locked"}, 15, "请打开角色或赠礼页"
        )
    first = gift_profile.open_profile(runner, first, target)
    first = gift_profile.choose(runner, first, target)
    if first.scene == "profile_gift" and not target:
        target = gift_profile.name(first)
        if not target:
            raise Manual("未识别当前角色姓名")
    name = target or None
    if first.scene == "profile_gift":

        def profile(f):
            # A single animated frame can drop the page labels even though the
            # same profile remains on screen. Wait for legible frames instead.
            if screens.overlay(f) or f.scene != "profile_gift":
                return None
            who = gift_profile.name(f)
            if who and who != target:
                raise Manual("侧写与指定收礼人不符，未打开赠礼")
            if not f.pc:
                body = gift_profile.android_body(f)
                if body and body.text != target:
                    raise Manual("侧写标题和角色名未同时确认，未打开赠礼")
                if not who or not body:
                    return None  # Wait for two fresh, legible frames after the animation.
            elif not who or not gift_profile.matching_body(f, target):
                raise Manual("侧写标题和角色名未同时确认，未打开赠礼")
            if f.pc:
                button(f, "赠礼", 557, 162, 18, 12)
                return who, (547, 191)
            return who, button(f, "赠礼", 732, 96)

        name, pt = stable(runner, profile, attempts=10, keep=True)
        runner.device.tap(*pt)
        first = runner.until(
            {"gift_visit", "gift_talk", "gift_bag"}, 12, "请进入事务所的赠礼页"
        )
    if first.scene == "gift_visit":

        def visit(f):
            target = visitor_prompt(f)
            if (
                f.scene != "gift_visit"
                or not target
                or (name and name != target)
                or not visit_cancel(f)
                or sum(h.text == "确认" and h.score >= 0.6 for h in f.hits) != 1
            ):
                raise Manual("返回事务所的角色与预览不符")
            doorstep = any("事务所门口" in h.text for h in f.hits)
            point = (754, 426) if f.pc else (782, 442)
            return (target, doorstep), button(f, "确认", *point)

        (name, doorstep), pt = stable(runner, visit)
        place = "事务所门口" if doorstep else "事务所"
        runner.log(f"赠礼 · 前往{place}，收礼人 {name}")
        runner.device.tap(*pt)

        def office_option(f, label, x, y, dx, dy, threshold):
            hits = [
                h
                for h in f.hits
                if not h.icon
                and h.score >= threshold
                and re.fullmatch(r"[|｜丨│回囬]?" + label, h.text)
                and abs(h.point[0] - x) <= dx
                and abs(h.point[1] - y) <= dy
            ]
            return hits[0] if len(hits) == 1 else None

        def office_ready(f):
            # The home HUD can appear before the visitor's actions.
            if f.pc and f.scene == "home":
                return bool(pc_gift.office_action(f))
            return f.scene != "home" or (
                not f.in_menu
                and not screens.overlay(f)
                and office_option(f, "对话", 741, 410, 42, 16, 0.78)
            )

        first = runner.until(
            {"gift_talk", "gift_bag", "home"},
            55,
            "未确认访客，请走到对应访客旁，打开「对话」",
            check=office_ready,
        )
        if first.scene == "home":

            def dialogue(f):
                hit = None if f.pc or f.scene != "home" else office_option(
                    f, "对话", 741, 410, 42, 16, 0.78
                )
                if not hit or not office_ready(f):
                    raise Manual("请走到对应访客旁，打开「对话」")
                return "对话", hit.point

            if first.pc:
                pc_gift.open_dialogue(runner)
            else:
                _, pt = stable(runner, dialogue)
                runner.device.tap(*pt)
            first = runner.until({"gift_talk", "gift_bag"}, 18, "未确认访客赠礼菜单")
    if first.scene == "gift_talk":

        def option(f):
            controls = talk_controls(f)
            if (
                f.scene != "gift_talk"
                or screens.overlay(f)
                or not person(f)
                or (name and name != person(f))
                or (not f.pc and not controls)
            ):
                raise Manual("访客身份未确认，停止赠礼")
            return person(f), (
                pc_gift.talk_options(f)[0].point if f.pc else controls[0].point
            )

        visitor, pt = stable(runner, option)
        name = visitor
        runner.device.tap(*pt)
        first = runner.until({"gift_bag"}, 12, "未确认礼物库存")
    if first.scene == "gift_bag":
        who, pt = stable(runner, lambda view: candidate(view, slot))
        if target and who != target:
            raise Manual("当前赠礼对象与指定收礼人不符，未赠礼")
        if name and name != who:
            raise Manual("访客已变化")
        name = who
        if select:
            runner.device.tap(*pt)
            runner.until({"gift_selected"}, 8, "未确认礼物选择，只选取一次")
    return name


def run(runner, book, task, mode, options, row):
    from .flow import Manual
    from .jobs import stable, validate

    target, reserve = config(options)
    slot = options.get("slot", 0)
    if (
        options.get("fillDaily") is True
        and reserve == 0
        and getattr(runner.device, "is_pc", False) is not True
        and mode in ("run", "preview")
    ):
        return _run_batch(runner, book, task, mode, options, row)
    expected = prepare(runner, target, slot) if mode in ("run", "preview") else target
    before, point = stable(runner, lambda view: selected(view, slot))
    if expected and before["person"] != expected:
        raise Manual("赠礼对象已变化")
    validate(before, {"reserve": reserve})
    if mode in ("run", "preview"):
        row = book.preview(
            "gift",
            task,
            before,
            f"{before['person']} · {before['item']} × 1 · 库存 {before['have']} → {before['have'] - 1} · 今日可送 {before['today']} 次",
            options,
            replay=task["tab"] == "gift",
        )
        if mode == "preview":
            return
    if (
        mode not in ("run", "execute")
        or not row
        or row["before"] != before
        or row["options"] != options
    ):
        raise Manual("礼物、角色或每日余量已变化，请重新预览")
    runner.wait(0)
    pending = book.boundary(row, runner, point, "正在赠送 1 件礼物")
    runner.wait(2)
    verify(runner, book, pending)


def verify(runner, book, row):
    from .flow import Manual

    before = row["before"]
    pc = getattr(runner.device, "is_pc", False) is True
    sent = before.get("cost", 1)
    if type(sent) is not int or not 1 <= sent <= PERSON_MAX:
        raise Manual("赠礼件数无效，未核对")
    pages = {"gift_talk", "gift_bag"}
    hint = "未识别到赠礼结果，不会再次赠送"
    f = runner.until(pages | {"item_received"}, 30 if pc else 25, hint)
    for _ in range(3):
        if f.scene != "item_received":
            break
        # A trust level-up can cover the inventory after the voice line.
        # The free popup proves no debit. Still require both updated quotas.
        if row["state"] != "pending" or row["kind"] != "gift":
            raise Manual(hint)
        runner.dismiss_award(f, "赠礼后获得物品", "gift", book=book)
        f = runner.until(pages | {"item_received"}, 18, hint)
    if f.scene == "item_received":
        raise Manual(hint)
    who = visitor(f)
    if who and who != before["person"]:
        raise Manual("角色已变化，未再次赠送")

    def complete(view):
        if view.scene != "gift_bag" or screens.overlay(view):
            return False
        if view.pc:
            return bool(
                pc_gift.recipient(view)
                and person(view) == before["person"]
                and daily(view)
                and icon(view, "gift_limit")
            )
        return bool(
            visitor(view) == before["person"]
            and daily(view)
            and icon(view, "gift_limit")
        )

    def changed(view):
        return bool(
            complete(view)
            and int(daily(view)) == before["today"] - sent
            and int(icon(view, "gift_limit")) == before["limit"] - sent
        )

    if not changed(f):
        if complete(f):
            raise Manual(hint)

        def settled(view):
            who = visitor(view)
            if who and who != before["person"]:
                raise Manual("角色已变化，未再次赠送")
            return changed(view)

        # A trust level-up animation or a zero remaining quota can leave the
        # first inventory frame incomplete. Wait for a settled receipt frame.
        f = runner.until({"gift_bag"}, 18 if pc else 15, hint, check=settled)
    runner.wait(0.35)
    next_page = runner.observe()
    if runner.last_state.mode != "ready" or not changed(next_page):
        raise Manual("赠礼余量还未稳定，不会再次赠送")
    trust = icon(next_page, "trust")
    count = f"已送 {sent} 件 · " if sent > 1 else ""
    book.save(
        row,
        "verified",
        f"赠礼完成 · {count}剩余次数 {before['today']} → {daily(next_page)}",
        after={
            "today": int(daily(next_page)),
            "limit": int(icon(next_page, "gift_limit")),
            "trust": trust if trust == icon(f, "trust") else "",
        },
    )
