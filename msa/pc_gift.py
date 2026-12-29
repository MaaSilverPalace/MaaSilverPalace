"""PC visitor dialogue and inventory. Never extrapolate a click from a touch slot."""

import re

from . import screens
from .pc_ultrawide import left_panel, left_reader, refresh_left


def recover_panel(view, screen, detect):
    if screens.overlay(view):
        return
    if screens.at(view, "侧写", 85, 32, 16, 10):
        # Preserve the actual text boxes for the level and the moving gift label.
        refresh_left(view, screen, detect, (305, 110, 310, 125),
                     re.compile(r"默契等级|.?赠礼|赠|礼").fullmatch)
    elif scene(view) == "gift_selected":
        # The inventory spans several HUD regions. Associate quantities only
        # with cards at their original positions, never a neighbouring slot.
        refresh_left(view, screen, detect, (24, 550, 940, 90),
                     re.compile(r"\d+/\d+").fullmatch)


def office_action(view):
    """F acts on the highlighted row, which can initially be 互动."""
    from .pc_hud import PROMPT_SCORE, interaction, office_key, office_rows

    if not view.pc or view.scene != "home" or view.in_menu or screens.overlay(view):
        return None
    key = office_key(view)
    if not key:
        return None
    if interaction(view, "对话") and (
            office_rows(view) or screens.at(view, "对话", 732, 375, 30, 12, PROMPT_SCORE)):
        return "F", key.point
    if interaction(view, "互动") and office_rows(view):
        return "wheel", key.point


def open_dialogue(runner):
    from .flow import Manual
    from .jobs import stable

    def read(view):
        if (not view.pc or view.scene != "home" or view.in_menu or screens.overlay(view)
                or any(h.text in {"开启历练", "领取奖励", "咖啡工坊", "解锁训练"} for h in view.hits)):
            raise Manual("未核实事务所的对话按键，未操作")
        return office_action(view)

    action, _ = stable(runner, read, same=lambda a, b: a == b, tolerance=8,
                       timeout_message="未连续确认事务所互动按键，未操作")
    if action == "wheel":
        runner.log("赠礼 · 用滚轮切换到对话")
        runner.device.next_interaction()
        runner.wait(.45)

        def switched(view):
            action = read(view)
            return action if action and action[0] == "F" else None

        # The office HUD can alternate with unknown frames for all six
        # ordinary observations after scrolling. Never send another wheel tick.
        stable(runner, switched, attempts=9, tolerance=8,
               timeout_message="滚轮切换后未连续确认「对话」旁的 F 键，未按键")
    runner.wait(0)
    runner.device.interact()


def talk_options(view):
    options = [
        screens.at(view, text, 961, 430, 230, 146, .84)
        for text in ("赠送礼物", "更换访客", "离开")
    ]
    if not all(options):
        return None
    (x, top), (middle_x, middle), (end_x, bottom) = [h.point for h in options]
    if (
        abs(x - middle_x) <= 16
        and abs(end_x - x) <= 60
        and 36 <= middle - top <= 78
        and abs(bottom - middle - (middle - top)) <= 6
    ):
        return options


def scene(view):
    if not view.pc or view.transition or screens.overlay(view):
        return ""
    if screens.at(view, "赠送礼物", 101, 39, 37, 18) and screens.at(
        view, "默契等级", 1140, 134, 100, 74
    ):
        send = send_button(view)
        clear = screens.at(view, "清空选择", 927, 657, 135, 26, 0.94)
        empty = screens.at(view, "请选择要赠送的礼物", 1105, 657, 124, 26, 0.92)
        if (
            clear
            and send
            and not empty
            and 110 <= send.point[0] - clear.point[0] <= 285
            and abs(send.point[1] - clear.point[1]) <= 6
        ):
            return "gift_selected"
        if empty and not clear and not send:
            return "gift_bag"
    if talk_options(view):
        return "gift_talk"
    return ""


def send_button(view):
    return screens.at(view, "赠送", 1127, 657, 99, 26, 0.95)


def verify_name(view, read):
    """Verify a faint visitor name against two reads of the compact title."""
    from .gift_profile import PORTRAITS
    from .vision import Hit

    if (not view.pc or view.guard or screens.overlay(view)
            or not screens.at(view, "默契等级", 1191, 109, 14, 9, .94)):
        return
    names = [
        h for h in view.hits if not h.icon and h.score >= .78
        and h.text in PORTRAITS and 820 <= h.point[0] <= 1220
        and 92 <= h.point[1] <= 285
    ]
    if len(names) != 1 or names[0].score >= .94:
        return
    label = names[0]
    x, y, w, _ = label.box
    width = 24 * len(label.text)
    if abs(x - 1002) > 5 or abs(y - 138) > 5 or abs(w - width) > 9 or width > 216:
        return
    if read((999, 139, width + 6, 31)) == read((1000, 141, width + 4, 28)) == label.text:
        view.hits[view.hits.index(label)] = Hit(label.text, label.box, .94)


def recipient_names(view):
    from .gift_profile import PORTRAITS

    names, labels = set(), set()
    for h in view.hits:
        if h.icon or h.score < .93:
            continue
        x, y = h.point
        if 820 <= x <= 1220 and 92 <= y <= 285 and h.score >= .94 and h.text in PORTRAITS:
            names.add(h.text)
        elif abs(x - 1110) <= 129 and abs(y - 456) <= 80 and h.text.endswith("今日可接受"):
            who = h.text.removesuffix("今日可接受")
            if who in PORTRAITS:
                labels.add(who)
    return names, labels


def person(view):
    names, _ = recipient_names(view)
    return names.pop() if len(names) == 1 else ""


def recipient(view):
    names, labels = recipient_names(view)
    if len(names) == 1 and names == labels:
        return screens.at(view, re.escape(names.pop()) + "今日可接受", 1110, 456, 129, 80, .93)


def _recover_recipient(view, read):
    """The compact limit caption fades over the scene. Never infer a name from its suffix."""
    from .vision import Hit

    names, labels = recipient_names(view)
    if len(names) != 1 or labels:
        return
    who = names.pop()
    faint = screens.at(view, re.escape(who) + r"(今日|今|日)可接受", 1187, 481, 16, 6, .80)
    if faint and read((1124, 470, 126, 21)) == read((1122, 468, 130, 25)) == who + "今日可接受":
        view.hits[view.hits.index(faint)] = Hit(who + "今日可接受", faint.box, .93)
        return recipient(view)


def daily(view):
    hit = screens.at(view, r"[！!]?今日可赠送[:：]\d{1,2}", 1119, 513, 130, 64, 0.93)
    return re.split("[:：]", hit.text)[-1] if hit else ""


def item_name(view):
    description = screens.at(view, ".*可作为礼物赠送.*", 237, 437, 202, 105, 0.90)
    if not description:
        return ""
    x, y = description.point
    return screens.value(view, ".+", x, y - 35, 106, 17, 0.93)


def _compact_cards(screen):
    """Find the short PC inventory by its coloured bases and grey upper rims.

    The background is translucent and the item often intersects the frame.
    Only a continuous row starting at the first visible slot can be numbered.
    """
    import numpy as np

    strip = np.asarray(screen.crop((0, 567, 1280, 623)).convert("RGB"), dtype=int)
    bottom = strip[51:53]
    bright, chroma = bottom.max(axis=2), np.ptp(bottom, axis=2)
    vivid = (bright > 190) & (chroma > 75)
    # The two-row selection outline lifts the fill towards white. Require
    # the outline directly below the bar before accepting its paler pixels.
    outline = (strip[54].min(axis=1) > 145) & (strip[55].min(axis=1) > 200)
    vivid |= outline & (bright > 230) & (chroma > 50)
    xs = np.flatnonzero(vivid.all(axis=0))
    if not xs.size:
        return []
    cards = []
    # The quantity slash can split the same 49-pixel bar. Allow up to
    # five missing columns only inside a highlighted card (14 between cards).
    for group in np.split(xs, np.flatnonzero(np.diff(xs) > 6) + 1):
        if len(group) < 44:
            continue
        if not 46 <= group[-1] - group[0] + 1 <= 53:
            return []
        cx = round(73 + 63.2 * len(cards))
        if abs(cx - (int(group[0]) + int(group[-1])) / 2) > 2:
            return []
        if np.any(np.diff(group) > 3) and not outline[cx - 20 : cx + 20].all():
            return []
        rim = strip[:, cx - 20 : cx + 20]
        if (np.median(rim[1]) - np.median(rim[2]) < 15
                or np.median(rim[53].max(axis=1)) > 110):
            return []
        cards.append((cx, 594, 54))
    return cards if len(cards) >= 3 else []


def _cards(screen):
    """Require a contiguous row of square frames with a common pitch and baseline."""
    import cv2
    import numpy as np

    if cards := _compact_cards(screen):
        return cards
    roi = np.asarray(screen.crop((0, 500, 1280, 651)).convert("L"))
    edges = cv2.Canny(roi, 30, 80)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if (
            46 <= w <= 74
            and abs(w - h) <= 4
            and cv2.contourArea(c) > 0.80 * w * h
            and x >= 5
            and x + w < 1275
        ):
            boxes.append((x + w // 2, y + h // 2 + 500, w))
    # Inner and outer edges can both be visible.
    centers = []
    for x, y, side in sorted(boxes, key=lambda box: -box[2]):
        if not any(abs(a - x) <= 5 and abs(b - y) <= 5 for a, b, _ in centers):
            centers.append((x, y, side))
    row = sorted(centers)
    if not (3 <= len(row) <= 21):
        return []
    first, baseline, side = row[0]
    pitch = (row[-1][0] - first) / (len(row) - 1)
    if not side <= pitch <= side + 22:
        return []
    if any(
        abs(x - first - i * pitch) > 3 or abs(y - baseline) > 3 or abs(size - side) > 4
        for i, (x, y, size) in enumerate(row)
    ):
        return []
    # A badge can hide the outer edge of the selected card. Align the
    # inner edge to its neighbours only after checking every frame above.
    step = float(np.median(np.diff([x for x, _, _ in row])))
    left = int(np.median([x - i * step for i, (x, _, _) in enumerate(row)]))
    _, y, w = np.median(row, axis=0).astype(int).tolist()
    return [
        (round(left + i * step), y, w) if abs(x - left - i * step) <= 2 else (x, b, s)
        for i, (x, b, s) in enumerate(row)
    ]


def _trust(view, read):
    from .vision import Hit

    fraction = r"\d{1,4}/[1-9]\d{0,3}"
    bonus = r"\+[1-9]\d{0,3}"
    trust = screens.at(view, fraction, 1137, 222, 115, 88, .93)
    if trust:
        x, y = trust.point
        gain = screens.at(view, bonus, x - 58, y, 45, 10, .93)
        if gain or view.scene != "gift_selected":
            return trust, gain
    # The full-frame pass sometimes joins the two small counters, e.g.
    # +400780/1800. Read both fields from the compact panel independently.
    if (view.scene != "gift_selected" or not screens.at(view, "默契等级", 1191, 109, 14, 9)
            or not recipient(view)):
        return trust, None
    left, right = (1127, 185, 36, 20), (1163, 185, 56, 20)
    a, b = read(left), read(right)
    if (not re.fullmatch(bonus, a) or not re.fullmatch(fraction, b)
            or read((1129, 187, 34, 16)) != a or read((1164, 187, 55, 16)) != b):
        return trust, None
    labels = [
        h.text for h in view.hits if not h.icon and h.score >= .87
        and 1126 < h.point[0] < 1220 and 184 < h.point[1] < 206
    ]
    if sorted(labels) != sorted([a, b]) and labels != [a + b]:
        return trust, None
    return Hit(b, right), Hit(a, left)


def _quality(bar):
    if all(b > 200 and b - r > 36 and b - g > 65 for r, g, b in bar):
        return "gift_purple"
    if all(r > 200 and g > 165 and b < 130 and r - b > 100 for r, g, b in bar):
        return "gift_gold"


def add_fields(view, screen, read):
    """Take quantities from the right-hand panel and the *detected* inventory card."""
    from .vision import Hit

    def add(key, hit):
        if hit:
            view.hits.append(Hit(hit.text, hit.box, hit.score, key))

    label = recipient(view) or _recover_recipient(view, read)
    if label:
        x, y = label.point
        limit = screens.at(view, "[0-3]", x, y + 27, 49, 13, 0.94)
        if abs(x - 1187) <= 16 and abs(y - 481) <= 6:
            # The compact layout shows remaining / 3 and a separate (+0).
            # The denominator or the preview delta must never become the quota.
            # A tight vertical crop can turn the slash into a 7. A wider
            # margin preserves it while still excluding the preview delta.
            value = read((1154, 492, 52, 38))
            if "/" not in value:
                value = read((1157, 492, 48, 32))
            if re.fullmatch("[0-3]/3", value) and read((1156, 491, 22, 34)) == value[0]:
                if any(
                    not h.icon and h.score >= .94 and h.text != value
                    and re.fullmatch("[0-3]/3", h.text)
                    and abs(h.point[0] - 1180) <= 12 and abs(h.point[1] - 508) <= 8
                    for h in view.hits
                ):
                    add("gift_conflict", Hit("个人限额读数冲突", (1154, 492, 52, 38)))
                    return
                limit = Hit(value[0], (1156, 491, 22, 34))
            else:
                limit = None
        elif not limit:
            # The single digit is frequently absent from full-frame OCR.
            for dx in (0, -9):
                rect = (x + dx - 11, y + 12, 22, 31)
                value = read(rect)
                if re.fullmatch("[0-3]", value) and value == read(
                    (x + dx - 12, y + 11, 24, 33)
                ):
                    limit = Hit(value, rect)
                    break
        add("gift_limit", limit)
    trust, gain = _trust(view, read)
    if trust and int(trust.text.split("/")[0]) <= int(trust.text.split("/")[1]):
        add("trust", trust)
        add("gain", gain)

    # The recipient and quotas above are on the right. The item strip and
    # its selected quantities start at the left edge, even past the HUD.
    screen, read = left_panel(screen), left_reader(screen, read)
    cards = _cards(screen)
    if not cards:
        return
    # Never assign a slot number from a partial row clipped on the left.
    numbered = cards[0][0] <= 135 or (
        len(cards) >= 14 and abs(cards[0][0] + cards[-1][0] - 1280) < 12
    )
    for i, (cx, cy, w) in enumerate(cards, 1):
        rect = (cx - w // 2, cy - w // 2, w, w)
        if numbered and i <= 14:
            view.hits.append(Hit(str(i), rect, 1, "gift_slot"))

        def pixel(dx, dy, cx=cx, cy=cy, w=w):
            return screen.getpixel((cx + round(dx * w / 67), cy + round(dy * w / 67)))[
                :3
            ]

        badge = (
            all(
                min(pixel(dx, dy)) > 225
                for dx, dy in ((26, -29), (26, -14), (15, -21), (37, -21))
            )
            and max(pixel(26, -21)) < 110
        )
        heart = [pixel(-19, -18), pixel(-11, -15), pixel(-12, -8)]
        quality = _quality([pixel(-8, 29), pixel(6, 29)])
        if not quality and (cy, w) == (594, 54):
            # Compact cards have two coloured rows at 618–619. Scaling the
            # normal layout samples the dark edge at 617 until selection.
            quality = _quality([
                screen.getpixel((cx + dx, y))[:3] for y in (618, 619) for dx in (-6, 5)
            ])
            if not quality and badge and min(screen.getpixel((cx, 622))[:3]) > 200:
                # The darker end of the selected gradient retains its original
                # hue even when the centre clips. Keep the same quality test.
                quality = _quality([
                    screen.getpixel((cx + dx, y))[:3] for y in (618, 619) for dx in (-23, -21)
                ])
        loved = all(r > 220 and 70 < g < 155 and 70 < b < 155 for r, g, b in heart)
        if quality:
            view.hits.append(Hit("偏好" if loved else "普通", rect, 1, quality))
            if quality == "gift_purple" and loved:
                view.hits.append(Hit("偏好礼物", rect, 1, "gift_choice"))
        amount = screens.at(
            view, r"[1-9]\d?/[1-9]\d{0,2}", cx + 10, cy + 17, 20, 12, 0.93
        )
        if badge or amount:
            view.hits.append(Hit("已选", rect, 1, "gift_mark"))
        if badge:
            if not amount:
                box = (cx - w // 10, cy + w // 12, round(w * 0.64), round(w * 0.40))
                value = read(box)
                if re.fullmatch(r"1/[1-9]\d{0,2}", value) and value == read(
                    (box[0] - 1, box[1] - 1, box[2] + 2, box[3] + 2)
                ):
                    amount = Hit(value, box)
            add("gift_amount", amount)


def slot_point(view, slot):
    matches = [
        h.point for h in view.hits if h.icon == "gift_slot" and h.text == str(slot)
    ]
    if len(matches) == 1:
        return matches[0]
