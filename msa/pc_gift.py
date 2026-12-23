"""PC visitor dialogue and inventory. Never extrapolate a click from a touch slot."""

import re

from . import screens


def talk_options(view):
    options = [
        screens.at(view, text, 961, 430, 230, 146, 0.94)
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


def person(view):
    from .gift_profile import PORTRAITS

    matches = [
        h.text
        for h in view.hits
        if not h.icon
        and h.score >= 0.94
        and h.text in PORTRAITS
        and 820 <= h.point[0] <= 1220
        and 92 <= h.point[1] <= 285
    ]
    return matches[0] if len(matches) == 1 else ""


def recipient(view):
    who = person(view)
    return who and screens.at(
        view, re.escape(who) + "今日可接受", 1110, 456, 129, 80, 0.93
    )


def daily(view):
    hit = screens.at(view, r"今日可赠送[:：]\d{1,2}", 1119, 513, 130, 64, 0.93)
    return hit.text[6:] if hit else ""


def item_name(view):
    description = screens.at(view, ".*可作为礼物赠送.*", 237, 437, 202, 105, 0.90)
    if not description:
        return ""
    x, y = description.point
    return screens.value(view, r"[\u4e00-\u9fff·]{2,14}", x, y - 35, 106, 17, 0.93)


def _cards(screen):
    """Require a contiguous row of square frames with a common pitch and baseline."""
    import cv2
    import numpy as np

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


def add_fields(view, screen, read):
    """Take quantities from the right-hand panel and the *detected* inventory card."""
    from .vision import Hit

    def add(key, hit):
        if hit:
            view.hits.append(Hit(hit.text, hit.box, hit.score, key))

    label = recipient(view)
    if label:
        x, y = label.point
        limit = screens.at(view, "[0-3]", x, y + 27, 49, 13, 0.94)
        if not limit:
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
    trust = screens.at(view, r"\d{1,4}/[1-9]\d{0,3}", 1137, 222, 115, 88, 0.93)
    if trust and int(trust.text.split("/")[0]) <= int(trust.text.split("/")[1]):
        add("trust", trust)
        x, y = trust.point
        add("gain", screens.at(view, r"\+\d{1,4}", x - 58, y, 45, 10, 0.93))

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

        heart = [pixel(-19, -18), pixel(-11, -15), pixel(-12, -8)]
        purple = [pixel(-8, 29), pixel(6, 29)]
        if all(r > 220 and 70 < g < 155 and 70 < b < 155 for r, g, b in heart) and all(
            b > 200 and b - r > 36 and b - g > 65 for r, g, b in purple
        ):
            view.hits.append(Hit("偏好礼物", rect, 1, "gift_choice"))
        badge = (
            all(
                min(pixel(dx, dy)) > 225
                for dx, dy in ((26, -29), (26, -14), (15, -21), (37, -21))
            )
            and max(pixel(26, -21)) < 110
        )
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
