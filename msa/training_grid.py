"""Recover training controls from the current card, never its list index."""

import re

from . import screens
from .dungeons import GROUP_BY_NAME, GROUPS, card_controls, catalogue, energy_cost
from .ui_stability import near

TITLE_TOLERANCE = 32
# Rightmost title centre with the entire price crop inside the PC strip.
PC_STRIP_LAST_X = 1120 - 125
LOCKED = ("未解锁", "暂未开放", "未开放")


def titles_near(view, point):
    return [
        h for h in view.hits if not h.icon and h.text in GROUP_BY_NAME
        and near(h.point, point, TITLE_TOLERANCE)
    ]


def merged_controls(view, cx, cy, bx):
    """Use the same bounds for local OCR and the last pre-tap price check."""
    return [
        h for h in view.hits if not h.icon and re.fullmatch(r"\d+前往", h.text)
        and abs(h.point[0] - (cx + bx) / 2) < 36 and abs(h.point[1] - cy) < 22
    ]


def _verified(read, box):
    """The text must survive a small change of crop on this frame."""
    x, y, w, h = box
    if x < 2 or y < 1 or x + w + 2 > 1280 or y + h + 1 > 720:
        return None
    first = read(box)
    if not first or first.score < .94:
        return None
    second = read((x - 2, y - 1, w + 4, h + 2))
    if second and second.score >= .94 and first.text == second.text:
        return first


def _recover_titles(view, group, read):
    # The icon shifts the centre of the price box. Read the actual title above
    # a verified price/button pair, never infer the stage from its neighbours.
    for button in list(view.hits):
        bx, by = button.point
        if (button.icon or button.text != "前往" or button.score < .92
                or not (330 < bx < 1240 and 265 < by < 630)):
            continue
        x, y = bx - 27, by - 113
        titles = titles_near(view, (x, y))
        if len(titles) > 1 or (titles and titles[0].score >= .87):
            continue
        prices = [
            h for h in view.hits if not h.icon and h.text.isdecimal()
            and abs(h.point[0] - (bx - 80)) < 32 and abs(h.point[1] - by) < 18
        ]
        if len(prices) != 1 or prices[0].score < .83 or prices[0].text != str(GROUPS[group]["energy"]):
            continue
        title = _verified(read, (x - 56, y - 15, 112, 30))
        if not title or GROUP_BY_NAME.get(title.text) != group:
            continue
        if titles and titles[0].text != title.text:
            continue
        if titles:
            view.hits.remove(titles[0])
        view.hits.append(title)


def pc_control_boxes(x, y):
    # The PC energy icon is left of both digits. A crop based on the
    # Android button offset cuts the second digit off even at 99% confidence.
    return (x - 57, y + 80, 29, 23), (x - 5, y + 79, 49, 25)


def _recover_controls(view, title, read):
    x, y = title.point
    layout = GROUPS[GROUP_BY_NAME[title.text]]["layout"]
    cx, cy, bx, by = card_controls(view, layout, x, y)
    if by > 630 or len(titles_near(view, title.point)) != 1:
        return
    row = [h for h in view.hits if not h.icon and abs(h.point[1] - by) < 22]
    costs = [h for h in view.hits if not h.icon and h.text.isdecimal()
             and abs(h.point[0] - cx) < 36 and abs(h.point[1] - cy) < 22]
    buttons = [h for h in row if h.text in ("前往", *LOCKED)
               and abs(h.point[0] - bx) < 45]
    joined = merged_controls(view, cx, cy, bx) if layout == "grid" else []
    if (not (costs or buttons or joined)
            or len(costs) > 1 or len(buttons) > 1 or len(joined) > 1
            or (joined and (costs or buttons))):
        return
    price = str(energy_cost(title.text))
    if ((costs and costs[0].text != price) or (buttons and buttons[0].text != "前往")
            or (joined and joined[0].text != price + "前往")):
        return
    if layout == "vertical":
        # PC strip cards place the digits beside the title. Full-frame
        # detection can merge them with the animated crest (e.g. 我30).
        # Only a fully visible price and its own travel button qualify.
        if not view.pc or not buttons or buttons[0].score < .92 or x > PC_STRIP_LAST_X:
            return
        price_box = (x + 95, y - 11, 29, 23)
        button_box = buttons[0].box
    elif view.pc:
        if joined:
            # The energy crest widens the OCR box and lowers its confidence.
            # Use it only to locate a row. Verify price and action separately.
            left, _, width, _ = joined[0].box
            if not left <= cx < bx < left + width:
                return
        price_box, button_box = pc_control_boxes(x, y)
    elif joined:
        _, _, w, h = joined[0].box
        if not (125 <= w <= 165 and 18 <= h <= 42):
            return
        mx, my = joined[0].point
        price_box = (mx - 49, my - 12, 36, 25)
        button_box = (mx + 16, my - 14, 55, 28)
    else:
        price_box = (cx - 11, cy - 13, 34, 25)
        button_box = (bx - 23, by - 15, 55, 28)
    # Never replace an explicit conflicting field. Commit the local reads
    # together so a partial crop cannot turn a locked card into a destination.
    changes = []
    for old, threshold, expected, box in (
        (costs, .83, price, price_box),
        (buttons, .92, "前往", button_box),
    ):
        if old and old[0].score >= threshold:
            continue
        recovered = _verified(read, box)
        if not recovered:
            return
        if recovered.text != expected:
            # Keep a verified price change or lock visible to select_stage,
            # so it stops even if the next frame shows the original card.
            if ((expected == price and recovered.text.isdecimal())
                    or (expected == "前往" and recovered.text in LOCKED)):
                view.hits.append(recovered)
            return
        changes.append((old, recovered))
    for old, recovered in changes:
        if old:
            view.hits.remove(old[0])
        view.hits.append(recovered)
    if joined:
        view.hits.remove(joined[0])


def recover(view, read):
    """Use the measured layout only within the recognized catalogue."""
    if view.size != screens.BASE or view.scene != "training":
        return False
    group = catalogue(view).group
    if not group or (not view.pc and group != "technique"):
        return False
    if view.dark or view.guard or view.transition or screens.overlay(view) or screens.free_claim_blocked(view):
        return True
    if not view.pc:
        _recover_titles(view, group, read)
    for name in GROUPS[group]["stages"]:
        titles = [h for h in view.hits if not h.icon and h.text == name
                  and h.point[0] > 294 and 155 < h.point[1] < 575]
        if len(titles) == 1 and titles[0].score >= .87:
            _recover_controls(view, titles[0], read)
    return True
