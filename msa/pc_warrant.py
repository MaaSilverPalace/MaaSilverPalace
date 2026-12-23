"""PC Warrant uses a top tab bar and compact rows, unlike the touch layout."""

import re

from . import screens

BUTTONS = {
    "warrant": (976, 319),
    "warrant_book": (532, 42),
    "warrant_log": (592, 42),
    "warrant_close": (1230, 42),
    "warrant_day": (130, 300),
    "warrant_week": (130, 364),
    "warrant_season": (130, 428),
}

BADGE = (536, 12, 31, 29)


def rail(view, image, read):
    """The PC level tab is the leftmost of the three top icons."""
    import numpy as np

    from .vision import Hit

    if not view.single("warrant_log") or screens.overlay(view):
        return
    x, y, width, height = BADGE
    red, green, blue = np.asarray(
        image.crop((x, y, x + width, y + height)), dtype=int
    ).transpose(2, 0, 1)
    dots = ((red > 175) & (red - green > 95) & (blue < 100)).sum()
    labels = [
        h
        for h in view.hits
        if not h.icon
        and h.score >= 0.58
        and 380 < h.point[0] < 1020
        and 626 < h.point[1] < 687
    ]
    strip = np.asarray(image.crop((380, 647, 1020, 673)))
    if dots <= 4 and not labels and (strip.max(axis=2) < 75).mean() < 0.02:
        view.hits.append(Hit("无等级奖励", BADGE, 1, "rail_empty"))
        return
    if not 18 <= dots <= 160 or len(labels) != 1:
        return
    hit = labels[0]
    x, y = hit.point
    if (
        hit.text != "一键收取"
        or hit.score < 0.94
        or not (540 < x < 937 and abs(y - 658) < 10)
    ):
        return
    if read((x - 41, y - 15, 82, 30)) == read(
        (x - 36, y - 12, 72, 24)
    ) == "一键收取" and all(
        (
            np.asarray(image.crop((edge, y - 9, edge + 16, y + 9))).max(axis=2) < 55
        ).mean()
        > 0.88
        for edge in (x - 65, x + 49)
    ):
        view.hits.append(Hit(hit.text, hit.box, hit.score, "rail_collect"))


def read_xp(view, recognize):
    """The city silhouette behind the bar can hide the small XP fraction."""
    from .vision import Hit
    from .warrant import inside, ratio

    if any(
        h.score >= .78 and inside(h, (116, 175), 66, 18) and ratio(h.text)
        for h in view.hits
    ):
        return
    box = (84, 166, 78, 22)
    text = recognize(box)
    if (
        re.fullmatch(r"(?:0|[1-9]\d{0,3})/1000", text)
        and ratio(text)
        and text == recognize((85, 168, 75, 18))
    ):
        view.hits.append(Hit(text, box, .87))


def enrich(view, image, recognize):
    import numpy as np

    from .vision import Hit
    from .warrant import TABS, anchors, ratio

    if screens.overlay(view):
        return
    # The bright ring around one of the three icons proves which tab is active.
    tabs = ("warrant_book", "warrant_log", "warrant_preview")
    y, x = np.ogrid[-24:25, -24:25]
    ring = (x * x + y * y > 400) & (x * x + y * y < 576)
    strip = np.asarray(image.crop((508, 18, 677, 67)).convert("L"))
    active = []
    for i, name in enumerate(tabs):
        crop = strip[:, i * 60 : i * 60 + 49]
        if (crop[11:37, 10:38] > 145).sum() < 60:
            return
        if (crop[ring] > 152).sum() > 170:
            active.append(name)
    if active != [view.scene]:
        return
    for key, label in (("warrant_book", "行录"), ("warrant_log", "纪事")):
        cx, cy = BUTTONS[key]
        view.hits.append(Hit(label, (cx - 12, cy - 12, 24, 24), 1, key))
    if view.scene == "warrant_preview":
        return
    rect = (31, 145, 52, 49)
    level = recognize(rect)
    if re.fullmatch(r"[1-9]\d{0,2}", level) and recognize((33, 149, 49, 42)) == level:
        view.hits.append(Hit(level, rect, 1, "warrant_level"))
        read_xp(view, recognize)

    if view.scene != "warrant_log" or not all(
        view.single("warrant_" + k) for k in TABS
    ):
        return
    shades = [
        np.asarray(image.crop((190, top, 250, top + 15)).convert("L")).mean()
        for top in (301, 365, 429)
    ]
    if sum(n > 160 for n in shades) != 1 or sum(n < 105 for n in shades) != 2:
        return
    view.active_warrant = list(TABS)[shades.index(max(shades))]
    for _, row in anchors(view):
        if row + 49 > 541:
            continue
        # A partial fill on the progress bar often adds spurious leading digits.
        # Prefer a consistent pair of crops over a low-confidence whole-frame read.
        box = (344, row + 31, 46, 18)
        text = recognize(box)
        if not re.fullmatch(r"\d{1,2}/\d{1,2}", text) or not ratio(text):
            continue
        if recognize((345, row + 32, 43, 15)) != text:
            continue
        old = [
            h
            for h in view.hits
            if not h.icon
            and 320 < h.point[0] < 425
            and abs(h.point[1] - row - 40) < 10
            and ratio(h.text)
        ]
        if any(h.score >= 0.94 and h.text != text for h in old):
            continue
        view.hits[:] = [h for h in view.hits if h not in old]
        view.hits.append(Hit(text, box))
