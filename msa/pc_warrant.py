"""PC Warrant uses a top tab bar and compact rows, unlike the touch layout."""

import re
from dataclasses import replace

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
COLLECT = (937, 658)


def collect_position(hit):
    x, y = hit.point
    return (hit.text == "一键收取" and hit.score >= .94
            and abs(x - COLLECT[0]) <= 12 and abs(y - COLLECT[1]) < 10)


def _confirmed_collect(hit, read):
    # The detector may omit the leading horizontal stroke of 一. Read the
    # entire caption twice, preserving the position of this frame's label.
    if hit.text not in ("一键收取", "键收取") or hit.score < .58:
        return None
    full = replace(hit, text="一键收取", score=1)
    x, y = COLLECT
    if (collect_position(full) and read((x - 41, y - 15, 82, 30))
            == read((x - 36, y - 12, 72, 24)) == full.text):
        return full


def read_collect(view, read):
    x, y = COLLECT
    labels = [(i, h) for i, h in enumerate(view.hits) if not h.icon
              and abs(h.point[0] - x) <= 18 and abs(h.point[1] - y) <= 12]
    if len(labels) == 1:
        i, hit = labels[0]
        if not collect_position(hit) and (full := _confirmed_collect(hit, read)):
            view.hits[i] = full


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
    hit = _confirmed_collect(labels[0], read)
    if not hit:
        return
    x, y = COLLECT
    if all(
        (
            np.asarray(image.crop((edge, y - 9, edge + 16, y + 9))).max(axis=2) < 55
        ).mean()
        > 0.88
        for edge in (x - 65, x + 49)
    ):
        view.hits.append(Hit(hit.text, (x - 41, y - 15, 82, 30), hit.score, "rail_collect"))


def read_xp(view, recognize):
    """The city silhouette behind the bar can hide the small XP fraction."""
    from .vision import Hit
    from .warrant import experience_ratio, inside, ratio

    if any(
        h.score >= .78 and inside(h, (116, 175), 66, 18) and experience_ratio(h.text, pc=True)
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


def read_weekly(view, recognize):
    """The artwork under the book counter can turn an 8 into a plausible 2."""
    from .vision import Hit
    from .warrant import experience_ratio

    offset = {"warrant_book": 0, "warrant_log": 250}.get(view.scene)
    if offset is None:
        return
    labels = [
        h for h in view.hits if not h.icon and h.text.startswith("本周经验上限")
        and 700 < h.point[0] < 1080 and 158 < h.point[1] < 192
    ]
    if len(labels) > 1:
        return

    def counter(text):
        match = re.fullmatch(r"本周经验上限[:：]?(\d{1,5}/12000)", text)
        return experience_ratio(match[1], pc=True) if match else ""

    box = (697 + offset, 166, 157, 20)
    first = counter(recognize(box))
    old = counter(labels[0].text) if labels and labels[0].score >= .78 else ""
    if not first or first == old:
        return
    second = counter(recognize((695 + offset, 165, 163, 22)))
    if second == first:
        if labels:
            view.hits.remove(labels[0])
        view.hits.append(Hit("本周经验上限：" + first, box, .87))
    elif old and second != old:
        # Never report a change when there is no agreement on the amount.
        view.hits.remove(labels[0])


def read_day(view, recognize):
    """The unselected 日 can blend into the dark ornament behind this tab."""
    from .warrant import inside

    if view.single("warrant_day") or not (
        view.single("warrant_week") and view.single("warrant_season")
    ):
        return
    labels = [
        (i, h) for i, h in enumerate(view.hits)
        if not h.icon and inside(h, BUTTONS["warrant_day"])
    ]
    if len(labels) != 1:
        return
    index, hit = labels[0]
    if hit.text in ("当日纪事", "当目纪事") and (
        recognize((93, 286, 78, 29)) == recognize((96, 290, 70, 22)) == "当日纪事"
    ):
        view.hits[index] = replace(hit, text="当日纪事", score=1)


def read_story(view, recognize):
    """A long dash can split a single season objective into two OCR boxes."""
    from .vision import Hit

    def title(text):
        return re.sub(r"^完成任务[一—–－-]{1,3}", "完成任务 · ", text)

    starts = [
        h for h in view.hits
        if not h.icon and re.fullmatch(r"完成任务[一—–－-]{0,2}", h.text) and h.score >= .9
        and 337 <= h.point[0] <= 356 and 254 < h.point[1] < 523
    ]
    for start in starts:
        y = start.point[1]
        right = [
            h for h in view.hits if not h.icon and h.score >= .82
            and 382 <= h.box[0] <= 396 and abs(h.point[1] - y) <= 4
        ]
        if len(right) != 1 or not re.fullmatch(r"[一—–－-]?重案追踪.+", right[0].text):
            continue
        suffix = right[0].text.lstrip("一—–－-")
        box = (312, y - 11, 240, 24)
        text = title(recognize(box))
        if text == "完成任务 · " + suffix == title(recognize((314, y - 9, 235, 21))):
            view.hits.remove(start)
            view.hits.remove(right[0])
            view.hits.append(Hit(text, box))


def read_gift_title(view, recognize):
    """Confirm the exact title and count before joining repeated list rows."""
    for i, hit in enumerate(view.hits):
        x, y = hit.point
        short = re.fullmatch(r"赠送任意色?(\d+)次礼物", hit.text)
        if hit.icon or not short or not (350 < x < 410 and 260 <= y < 520):
            continue
        text = recognize((312, y - 10, 137, 22))
        if text == f"赠送任意角色{short[1]}次礼物" == recognize((314, y - 9, 133, 19)):
            view.hits[i] = replace(hit, text=text)


def active_tab(icons):
    """Identify a single ring among three visible top-bar icons."""
    import numpy as np

    tabs = ("warrant_book", "warrant_log", "warrant_preview")
    y, x = np.ogrid[-24:25, -24:25]
    ring = (x * x + y * y > 400) & (x * x + y * y < 576)
    strip = np.asarray(icons.convert("L"))
    active = []
    for i, name in enumerate(tabs):
        crop = strip[:, i * 60 : i * 60 + 49]
        if (crop[11:37, 10:38] > 145).sum() < 60:
            return
        if (crop[ring] > 152).sum() > 170:
            active.append(name)
    return active[0] if len(active) == 1 else None


def enrich(view, image, recognize):
    import numpy as np

    from .vision import Hit
    from .warrant import TABS, anchors, ratio

    if screens.overlay(view) or active_tab(image.crop((508, 18, 677, 67))) != view.scene:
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
        read_weekly(view, recognize)

    if view.scene != "warrant_log":
        return
    read_collect(view, recognize)
    read_day(view, recognize)
    if not all(view.single("warrant_" + k) for k in TABS):
        return
    shades = [
        np.asarray(image.crop((190, top, 250, top + 15)).convert("L")).mean()
        for top in (301, 365, 429)
    ]
    if sum(n > 160 for n in shades) != 1 or sum(n < 105 for n in shades) != 2:
        return
    view.active_warrant = list(TABS)[shades.index(max(shades))]
    if view.active_warrant == "season":
        read_story(view, recognize)
    elif view.active_warrant == "week":
        read_gift_title(view, recognize)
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
