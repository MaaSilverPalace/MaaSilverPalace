"""Read-only gift menus, visitor details and batch selection state."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import replace

from . import gift_profile, pc_gift, screens
from .ui_stability import near
from .warrant import inside, unique

DAILY_MAX = 12
PERSON_MAX = 3


class NoGiftsLeft(Exception):
    """The game reports no remaining gifts for today or this recipient."""


def config(options):
    if not isinstance(options, dict) or options.keys() - {
        "recipient", "reserve", "slot", "fillDaily", "count", "rarity"
    }:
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
    count = options.get("count")
    if count is not None and (type(count) is not int or not 1 <= count <= PERSON_MAX):
        raise ValueError("单次赠送数量需为 1 至 3 件")
    rarity = options.get("rarity", "")
    if rarity not in ("", "favorite", "purple", "gold"):
        raise ValueError("不支持该赠礼策略")
    return who, reserve


def gift_count(options):
    if "count" in options and options["count"] is not None:
        return options["count"]
    return PERSON_MAX if options.get("fillDaily") is True else 1


def gift_rarity(options):
    return options.get("rarity", "") or ""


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


def visit_blocked(view):
    """Exclude only the title and confirmation of the free return dialog."""
    native = {
        "提示": (640, 276 if view.pc else 256),
        "确认": (754, 426) if view.pc else (782, 442),
    }
    # During a fade the labels can outlive scene recognition. Their positions
    # still identify the native text, but never authorize the tap.
    others = []
    for h in view.hits:
        pos = native.get(h.text)
        if (pos and not h.icon and h.score >= .55
                and abs(h.point[0] - pos[0]) <= 20 and abs(h.point[1] - pos[1]) <= 10):
            del native[h.text]
        else:
            others.append(h)
    return screens.unexpected_charge(replace(view, hits=others)) or any(
        not h.icon and h.score >= .6
        and re.search("购买|消耗|解锁|揭示|支付|花费|付费|充值|兑换|不足|补充", h.text)
        for h in others
    )


def visitor_prompt(view):
    if view.size != screens.BASE or view.dark or visit_blocked(view):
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


def _strip_origin(screen):
    """Align the visible Android cards by their gold or purple bottom rails."""
    import numpy as np

    r, g, b = np.asarray(screen.crop((0, 613, 1206, 614)), dtype=np.int16)[0, :, :3].T
    color = ((b > 200) & (b - r > 36) & (b - g > 65)) | ((r > 200) & (g > 165) & (b < 130))
    edges = np.flatnonzero(np.diff(color, prepend=False, append=False))
    # A swipe can leave a clipped card before the first complete rail.
    offsets = [(x - 93 + 4) % 79 - 4 for x, end in edges.reshape(-1, 2) if 55 <= end - x <= 66]
    if not offsets:
        return 123
    shift = int(np.median(offsets))
    return 123 if abs(shift) <= 1 else 123 + shift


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

    def gold(x):
        return all(
            r > 200 and g > 165 and b < 130 and r - b > 100
            for r, g, b in (pixel(x + dx, y) for dx, y in ((25, 613), (39, 614)))
        )

    view.gift_origin = _strip_origin(screen)
    selected = []
    for slot in range(14):
        x = view.gift_origin - 33 + 79 * slot
        if x + 67 > 1206:
            break
        if badge(x):
            selected.append((slot + 1, x))
            view.hits.append(Hit("已选", (x, 550, 67, 67), 1, "gift_mark"))
        loved = heart(x)
        if basic(x):
            view.hits.append(Hit("偏好" if loved else "普通", (x, 550, 67, 67), 1, "gift_purple"))
            if loved:
                view.hits.append(Hit("偏好礼物", (x, 550, 67, 67), 1, "gift_choice"))
        elif gold(x):
            view.hits.append(Hit("偏好" if loved else "普通", (x, 550, 67, 67), 1, "gift_gold"))

    # A lone 0 is commonly emitted as a letter, a full-width glyph or omitted
    # by the narrow crop. Normalize it only inside the quota field.
    def limit_digit(text):
        text = text.strip().translate(
            str.maketrans("０１２３Oo〇○◯", "012300000")
        )
        return text if re.fullmatch(r"[0-3]", text) else ""

    def quantity(text):
        text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
        return text if re.fullmatch(r"[1-9]\d{0,2}/[1-9]\d{0,2}", text) else ""

    def read_count(boxes, center, tolerance, parse, label):
        # Keep neighboring cards and the trust counter out of the vote. A
        # missing line is recoverable, contradictory digits are not.
        values = {
            value for h in view.hits
            if not h.icon and h.score >= .90 and inside(h, center, *tolerance)
            and (value := parse(h.text))
        }
        for rect in boxes:
            if value := parse(read(rect)):
                values.add(value)
            if len(values) > 1:
                readings = "、".join(sorted(values))
                view.hits.append(Hit(f"{label}读数冲突（{readings}）", boxes[0], 1, "gift_conflict"))
                return ""
        return next(iter(values), "")

    limit = read_count(
        ((1094, 454, 26, 40), (1093, 453, 28, 42)), (1107, 474), (20, 20), limit_digit, "个人限额"
    )
    if not limit and not any(h.icon == "gift_conflict" for h in view.hits):
        limit = unique(
            limit_digit(h.text) for h in view.hits
            if not h.icon and h.score >= .80 and inside(h, (1107, 474), 20, 20)
        )
    if limit:
        view.hits.append(Hit(limit, (1094, 454, 26, 40), 1, "gift_limit"))

    trust_rect = (1099, 217, 80, 30)
    trust_text = read(trust_rect)
    if not re.fullmatch(r"\d{1,4}/\d{1,4}", trust_text) or re.match(r"0\d", trust_text):
        trust_rect = (1110, 218, 51, 28)
        trust_text = read(trust_rect)
    if re.fullmatch(r"\d{1,4}/\d{1,4}", trust_text):
        view.hits.append(Hit(trust_text, trust_rect, 1, "trust"))

    # The tooltip slides in from the right. Detection can miss the first
    # characters while the entire title is already legible in a line crop.
    if selected:
        title = screens.at(view, ".+", 307, 398, 122, 15, .80)
        if title and title.box[0] > 207:
            rect = (190, 382, 240, 31)
            full = read(rect).strip()
            if full != title.text and full.endswith(title.text):
                view.hits[view.hits.index(title)] = Hit(full, rect)

    gain_rect = (1060, 219, 44, 28)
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
    elif selected:
        gain_text = read(gain_rect)
        # Read the left crop first. The right crop can include the leading
        # digit of the trust counter, e.g. "+100" next to "340" becomes "+1003".
        if not re.fullmatch(r"\+\d{1,4}", gain_text):
            gain_rect = (1068, 219, 43, 28)
            gain_text = read(gain_rect)
        if re.fullmatch(r"\+\d{1,4}", gain_text):
            view.hits.append(Hit(gain_text, gain_rect, 1, "gain"))

    # Recover the visitor name when the title or acceptance label fades.
    names, labels = _recipient_names(view)
    if not names and len(labels) <= 1:
        if len(labels) == 1:
            who = labels.pop()
            view.hits.append(Hit(who, (970, 172, 8, 16)))
        else:
            label_rect = (1045, 424, 150, 36)
            label = read(label_rect)
            if (
                (m := re.fullmatch(r"([\u4e00-\u9fff·]{1,10})今日可接受", label))
                and m[1] in gift_profile.PORTRAITS
            ):
                view.hits.append(Hit(label, label_rect))
                view.hits.append(Hit(m[1], (970, 172, 8, 16)))
            else:
                who = read((892, 162, 164, 34))
                if who in gift_profile.PORTRAITS:
                    view.hits.append(Hit(who, (970, 172, 8, 16)))

    for slot, x in selected:
        box = (x + 28, 590, 41, 25)
        # The quantity is right-aligned. Including more of the artwork on
        # the left can turn "1/5" into "51/5" even at high OCR confidence.
        text = read_count(
            (box, (x + 33, 594, 33, 22), (x + 29, 592, 38, 21)),
            (x + 48, 602), (23, 12), quantity, f"第 {slot} 格已选数量/库存",
        )
        if text:
            count, have = map(int, text.split("/"))
            if count > have:
                detail = f"第 {slot} 格已选 {count} 件超过库存 {have} 件"
                view.hits.append(Hit(detail, box, 1, "gift_conflict"))
                continue
            view.hits.append(Hit(text, box, 1, "gift_pick"))
            if len(selected) == 1 and count == 1:
                view.hits.append(Hit(text, box, 1, "gift_amount"))


def icon(view, key):
    return unique(h.text for h in view.hits if h.icon == key)


def _check_gift_readings(view):
    from .flow import Manual

    if screens.free_claim_blocked(view):
        raise Manual("赠礼页有其他弹窗或费用，未赠送")
    names, labels = _recipient_names(view)
    if len(names | labels) > 1:
        raise Manual("收礼人读数冲突，未赠送")
    for h in view.hits:
        if h.icon == "gift_conflict":
            raise Manual(f"{h.text}，未赠送")
    return next(iter(names | labels), "")


def person(view):
    if view.pc:
        return pc_gift.person(view)
    return screens.value(view, r"[\u4e00-\u9fff·]{1,10}", 974, 180, 85, 16, 0.92)


def _recipient_names(view):
    """Keep conflicting readings distinct from an absent title or label."""
    if view.pc:
        return pc_gift.recipient_names(view)
    names, labels = set(), set()
    for h in view.hits:
        if h.icon or h.score < 0.90:
            continue
        x, y = h.point
        if h.score >= 0.92 and abs(x - 974) <= 85 and abs(y - 180) <= 16:
            if re.fullmatch(r"[\u4e00-\u9fff·]{1,10}", h.text):
                names.add(h.text)
        elif abs(x - 1118) <= 66 and abs(y - 440) <= 19:
            m = re.fullmatch(r"([\u4e00-\u9fff·]{1,10})今日可接受", h.text)
            if m and m[1] in gift_profile.PORTRAITS:
                labels.add(m[1])
    return names, labels


def visitor(view):
    if view.pc:
        return person(view)
    if view.size != screens.BASE or view.dark:
        return ""
    names, labels = _recipient_names(view)
    candidates = names | labels
    return candidates.pop() if len(candidates) == 1 else ""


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
    x = view.gift_origin + 79 * (slot - 1)
    return (x, 583) if x + 34 <= 1206 else None


def _rarity_points(view, rarity):
    """Rank visible cards for both Android batches and individual PC gifts."""
    preferred = "gift_gold" if rarity == "gold" else "gift_purple"

    def priority(hit):
        other_quality = hit.icon != preferred
        no_heart = hit.text != "偏好"
        if rarity == "favorite":
            return no_heart, other_quality, hit.point[0]
        return other_quality, no_heart, hit.point[0]

    cards = (h for h in view.hits if h.icon in ("gift_purple", "gift_gold"))
    return [h.point for h in sorted(cards, key=priority)]


def _bag_choices(view, slot, rarity, *, allow_empty=False):
    from .flow import Manual
    from .jobs import ensure

    ensure(view)
    _check_gift_readings(view)
    who = visitor(view)
    today, limit = daily(view), icon(view, "gift_limit")
    if (
        screens.overlay(view)
        or view.scene != "gift_bag"
        or not who
        or (view.pc and not pc_gift.recipient(view))
        or not today
        or not limit
        or int(today) > DAILY_MAX
        or int(limit) > PERSON_MAX
    ):
        raise Manual("未确认角色、可赠送次数或个人限额")
    if any(h.icon == "gift_mark" for h in view.hits):
        raise Manual("礼物页已有已选礼物，请先清空选择")
    today, limit = int(today), int(limit)
    if not today or not limit:
        raise NoGiftsLeft(f"{who} · 今日赠礼次数已用完")
    if slot:
        point = _slot_point(view, slot)
        choices = [point] if point else []
        missing = f"没有确认第 {slot} 格礼物的位置，未选择"
    elif rarity:
        choices = _rarity_points(view, rarity)
        missing = "未确认可用的紫色或金色礼物，未选择"
    else:
        choices = [h.point for h in view.hits if h.icon == "gift_choice"]
        missing = "未确认带爱心的紫色礼物，未选择"
    if not choices and not allow_empty:
        raise Manual(missing)
    return who, choices, today, limit


def candidate(view, slot=0, rarity=""):
    who, choices, _, _ = _bag_choices(view, slot, rarity)
    return who, choices[0]


def _accepts(view, who):
    # The acceptance line is dimmer than the nameplate. Only use a faint
    # line when its full text independently agrees with the clear name.
    threshold = .85 if person(view) == who else .90
    return screens.at(view, re.escape(who) + "今日可接受", 1118, 440, 66, 19, threshold)


def selected(view, slot=0, rarity="", *, known=None):
    """Read one selection. During a replay retain any visible terms across OCR gaps."""
    from .flow import Manual
    from .jobs import button, ensure

    ensure(view)
    who = _check_gift_readings(view)
    if screens.overlay(view) or view.scene != "gift_selected":
        raise Manual("请核对角色与赠送界面")
    marks = [h.point for h in view.hits if h.icon == "gift_mark"]
    amount, gain = icon(view, "gift_amount"), icon(view, "gain")
    today, limit = daily(view), icon(view, "gift_limit")
    allowed = (
        [_slot_point(view, slot)] if slot
        else _rarity_points(view, rarity) if rarity
        else [h.point for h in view.hits if h.icon == "gift_choice"]
    )
    if view.pc and marks and rarity and not slot:
        # A neighbouring card's colour says nothing about a fading selection.
        allowed = [p for p in allowed if near(marks[0], p, 4)]
    if (len(marks) > 1
            or (marks and any(allowed) and not any(p and near(marks[0], p, 4) for p in allowed))
            or (amount and not re.fullmatch(r"1/[1-9]\d{0,2}", amount))
            or (gain and not re.fullmatch(r"\+[1-9]\d{0,3}" if slot or rarity else r"\+200", gain))):
        raise Manual("礼物选框、数量或默契加成不符，未赠送")
    if ((today and not 0 < int(today) <= DAILY_MAX)
            or (limit and not 0 < int(limit) <= PERSON_MAX)):
        raise Manual("未确认剩余赠送次数")
    before = {
        "person": who, "item": _item_name(view), "cost": 1,
        "have": int(amount.split("/")[1]) if amount else None,
        "slot": marks[0][0] if marks else None,
        "today": int(today) if today else None, "limit": int(limit) if limit else None,
        "trust": icon(view, "trust"), "gain": gain,
    }
    if known is not None:
        # Starting on a preselected card skips the inventory preview.
        if marks:
            for h in view.hits:
                if (h.icon in {"gift_purple", "gift_gold"} and near(h.point, marks[0], 4)
                        and known.setdefault("quality", h.icon) != h.icon):
                    raise Manual("所选礼物品质已变化，未赠送")
        for key, value in before.items():
            if value is None or value == "":
                continue
            original = known.setdefault(key, value)
            if key == "slot" and near((value,), (original,), 4):
                before[key] = original
            elif value != original:
                raise Manual("赠礼对象、礼物、数量、加成或剩余额度已变化，未赠送")
    if (not all(before.values()) or not any(allowed)
            or not (pc_gift.recipient(view) if view.pc else _accepts(view, who))):
        if known is not None:
            return None
        raise Manual("未确认收礼人、所选礼物、数量、余量和默契加成，未赠送")
    return before, (pc_gift.send_button(view).point if view.pc else button(view, "赠送", 1107, 663))


def _item_name(view):
    # The tooltip's description identifies the panel. Require a single OCR
    # title above it, regardless of the gift's language or punctuation.
    if view.pc:
        name = pc_gift.item_name(view)
    else:
        if not screens.at(view, ".*可作为礼物赠送.*", 320, 432, 140, 18, .80):
            return ""
        name = screens.value(view, ".+", 307, 398, 122, 15, .80)

    # OCR may omit a book-title mark or alternate between full/half width.
    name = unicodedata.normalize("NFKC", name).strip(' 《〈》〉“”"「」『』')
    if not any(c.isalnum() for c in name) or re.fullmatch(r"\+\d+|\d+/\d+", name):
        return ""
    if name in {"赠送", "清空选择", "赠送礼物", "默契等级"} or "可作为礼物赠送" in name:
        return ""
    return name.replace("貓", "猫").replace("(", "（").replace(")", "）")


def _batch_picks(view):
    picks = []
    for h in view.hits:
        if h.icon != "gift_pick":
            continue
        match = re.fullmatch(r"([1-9]\d{0,2})/([1-9]\d{0,2})", h.text)
        if not match:
            return None
        dx = h.point[0] - view.gift_origin - 15
        index = round(dx / 79)
        if not near((dx, h.point[1]), (79 * index, 602), 4):
            return None
        card = index + 1
        if not 1 <= card <= 14:
            return None
        count, have = int(match[1]), int(match[2])
        if not 1 <= count <= have:
            return None
        picks.append(
            {
                "card": card,
                "slot": view.gift_origin + 79 * (card - 1),
                "count": count,
                "have": have,
            }
        )
    picks.sort(key=lambda p: p["card"])
    return picks if len({p["card"] for p in picks}) == len(picks) else None


def _selection_state(view):
    from .flow import Manual
    from .jobs import button, ensure

    ensure(view)
    _check_gift_readings(view)
    if screens.overlay(view) or view.scene != "gift_selected":
        return None
    who = visitor(view)
    if not who or not _accepts(view, who):
        return None
    marks = [h.point for h in view.hits if h.icon == "gift_mark"]
    picks = _batch_picks(view)
    if not marks or not picks or len(marks) != len(picks):
        return None
    if any(not near(mark, (p["slot"], 583), 4)
           for mark, p in zip(sorted(marks), picks, strict=True)):
        raise Manual("已选礼物标记与数量不一致，未送出")
    item = _item_name(view)
    today, limit = daily(view), icon(view, "gift_limit")
    gain, trust = icon(view, "gain"), icon(view, "trust")
    if (
        not item
        or not trust
        or not re.fullmatch(r"\+\d{1,5}", gain or "")
        or not today
        or not limit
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


def _batch_plan(view, slot, rarity="", count=PERSON_MAX, *, allow_empty=False):
    from .flow import Manual

    who, choices, today, limit = _bag_choices(view, slot, rarity, allow_empty=allow_empty)
    if not choices:
        return None
    point = choices[0]
    if slot:
        order = [i for i in range(slot, 15) if _slot_point(view, i)]
    elif rarity:
        order = [
            (p[0] - view.gift_origin) // 79 + 1
            for p in choices
            if 1 <= (p[0] - view.gift_origin) // 79 + 1 <= 14
        ]
        if not order:
            raise Manual("可用礼物位置无效，未选择")
    else:
        start = (point[0] - view.gift_origin) // 79 + 1
        if not 1 <= start <= 14:
            raise Manual("偏好礼物位置无效，未选择")
        order = [i for i in range(start, 15) if _slot_point(view, i)]
    return {
        "person": who,
        "today": today,
        "limit": limit,
        "trust": icon(view, "trust"),
        "order": order,
        "origin": view.gift_origin,
        "point": point,
        "want": min(today, limit, count),
    }, point

