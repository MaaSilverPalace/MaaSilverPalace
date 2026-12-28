"""PC 城中大事. Read the visual sidebar independently of the open event panel."""

import re

from . import screens
from .vision_data import EVENT_NAMES


def header(view):
    # Some OCR passes include the circular compass in the title box.
    return screens.at(view, "城中大事", 95, 43, 24)


_EVENT_ROW_Y = tuple(141 + 71 * i for i in range(8))


def _event_check(rgb, y):
    """Look for both arms of the gold tick, not just a gold illustration."""
    import numpy as np

    r, g, b = rgb[y-40:y+2, 147:195].transpose(2, 0, 1)
    gold = (r > 185) & (g > 152) & (b > 90) & (r - b > 34) & (g - b > 15) & (r - g < 52)
    if gold.sum() < 12:
        return False
    # The vertex lies about 10 px above the label. Compare the narrow
    # strokes with the background on either side, allowing vertical jitter.
    x = np.arange(155, 187)
    band = gold[:, x - 147]
    line = np.rint(30.5 + np.where(x < 165, .82, -.86) * (x - 165))
    peak = 0
    for offset in range(-2, 3):
        distance = np.abs(np.arange(42)[:, None] - line - offset)
        arms = (band & (distance <= 2)).any(axis=0)
        core = band[distance <= 1].mean()
        sides = band[(distance >= 5) & (distance <= 8)].mean()
        if arms[:10].mean() >= .80 and arms[10:].mean() >= .85 and core >= .75 and sides <= .14:
            return True
        peak = max(peak, core - sides)
    # A fragment of a tick is not permission to open that card.
    return False if gold.sum() > 350 and peak < .20 else None


def _event_label(read, y):
    """Recover a small label. False means conflicting names, None means unreadable."""
    for box, check, score in (
        ((50, y - 12, 86, 24), (51, y - 11, 89, 22), .92),
        ((51, y - 10, 71, 21), (52, y - 10, 57, 21), .80),
        ((50, y - 10, 68, 21), (50, y - 9, 63, 20), .80),
    ):
        label = read(box, score)
        # A horizontal rule can merge with the last character. Retry only
        # missing reads. Keep the wider crops for long, legible names.
        if not label and score >= .90:
            box = (52, y - 10, 81, 19)
            label = read(box, score)
        if not re.fullmatch(r"[\u4e00-\u9fff·]{3,8}", label):
            continue
        other = read(check, score)
        if not other and score >= .90 and label in EVENT_NAMES.values():
            other = read((54, y - 14, 72, 27), score)
        # A narrow label crop may truncate a name. Never let it
        # override conflicting sign-in identities in the wide pair.
        if label in EVENT_NAMES.values() or other in EVENT_NAMES.values():
            if other and label != other:
                return False
            if score < .90 or not other:
                return None
        if label == other:
            return label, box, score


def enrich(view, image, read):
    """Count visible event cards independently of their OCR labels."""
    if not view.pc or view.transition:
        return
    # A compass can add a leading letter to the title. Check the text alone
    # and require the card borders below before restoring a missed header.
    noisy = None
    if not header(view):
        noisy = screens.at(view, r"[A-Za-z0-9]城中大事", 95, 43, 24, 10, .75)
        if not noisy or not read:
            return
    if screens.overlay(view):
        return
    import numpy as np

    from .vision_view import Hit

    # The active card grows to the right. The left edge and gold bottom
    # rule stay aligned on both selected and unselected cards.
    rgb = np.asarray(image.crop((0, 0, 220, 660)), dtype=np.int16)
    r, g, b = rgb.transpose(2, 0, 1)
    # Fractional scaling softens the thin gold rule, but its length and
    # vertical contrast still distinguish a fully loaded row.
    gold = (r >= 93) & (g >= 78) & (r - b >= 16) & (g - b >= 9)
    count = 0
    for y in _EVENT_ROW_Y:
        left = gold[y-31:y+5, 44:49].any(axis=1).mean()
        bottom = gold[y+8:y+18, 55:190].mean(axis=1).max()
        if left >= .80 and bottom >= .80:
            # A blurred border also erases a completion stamp. Do not
            # interpret that transitional frame as an unfinished event.
            if np.abs(np.diff(g[y+4:y+20, 55:190], axis=0)).mean(axis=1).max() < 35:
                return
            if y != _EVENT_ROW_Y[count]:
                return
            count += 1
        elif left > .50 or bottom > .50:
            return  # An incomplete card is not evidence of an absent tab.
    if count < 3:
        return
    if noisy:
        box = (58, 30, 79, 26)
        if read(box, .94) != "城中大事":
            return
        view.hits[view.hits.index(noisy)] = Hit("城中大事", box, .94)
    for y in _EVENT_ROW_Y[:count]:
        labels = [h for h in view.hits if not h.icon and 45 <= h.point[0] <= 154
                  and abs(h.point[1] - y) <= 6]
        clear = len(labels) == 1 and labels[0].score >= .94 and (
            labels[0].text in EVENT_NAMES.values()
            or (re.fullmatch(r"[\u4e00-\u9fff·]{4,12}", labels[0].text)
                and not re.search("签到|开幕|十四|四日|推演", labels[0].text))
        )
        result = _event_label(read, y) if read and not clear else None
        if result is False:
            return
        if result:
            text, box, score = result
            if any(h in view.find("sign") and text != h.text for h in labels):
                return
            view.hits[:] = [h for h in view.hits if h not in labels]
            view.hits.append(Hit(text, box, score))
        mark = _event_check(rgb, y)
        if mark:
            view.hits.append(Hit("已完成", (149, y - 35, 42, 36), 1, "pc_event_done"))
        elif mark is None and any(abs(h.point[1] - y) <= 6 for h in view.find("sign")):
            return
    view.hits.append(Hit("活动列表", (45, _EVENT_ROW_Y[count - 1] - 9, 160, 18), 1, "pc_event_list"))


def completed_event(view, key):
    """Match a stamp only to its own tab, never the adjacent event."""
    if (not view.pc or view.transition or not header(view)
            or screens.overlay(view) or not (tab := view.single(key))
            or key not in EVENT_NAMES or tab.text != EVENT_NAMES[key]
            or not 45 <= tab.point[0] <= 154 or not 125 <= tab.point[1] <= 650):
        return False
    return any(h.icon == "pc_event_done" and abs(h.point[0] - 170) <= 6
               and abs(h.point[1] + 17 - tab.point[1]) <= 6 for h in view.hits)


def event_rows(view):
    """Only a fully read PC list can establish that a sign-in tab is missing."""
    if (not view.pc or view.transition or not header(view)
            or screens.overlay(view) or not (end := view.single("pc_event_list"))):
        return ()
    labels = sorted(
        (h for h in view.hits if not h.icon and 45 <= h.point[0] <= 154
         and 125 <= h.point[1] <= 650),
        key=lambda h: h.point[1],
    )
    if not 3 <= len(labels) <= len(_EVENT_ROW_Y) or abs(labels[-1].point[1] - end.point[1]) > 6:
        return ()
    for i, hit in enumerate(labels):
        if (abs(hit.point[1] - _EVENT_ROW_Y[i]) > 6 or hit.score < .80
                or not re.fullmatch(r"[\u4e00-\u9fff·]{3,12}", hit.text)):
            return ()
        if re.search("签到|开幕|十四|四日|推演", hit.text) and not (
            hit in view.find("opening") or hit in view.find("fortnight")
        ):
            return ()
    return tuple(labels)
