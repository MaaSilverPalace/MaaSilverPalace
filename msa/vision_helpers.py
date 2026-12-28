"""Stateless image and OCR helpers used by the vision engine."""

from __future__ import annotations

import re
from itertools import pairwise

from PIL import Image

from . import screens
from .dungeons import GROUP_BY_NAME, GROUPS, card_controls, energy_cost
from .training_grid import pc_control_boxes
from .vision_data import EVENT_NAMES, RULES
from .vision_view import Hit


def has_home_anchors(hits: list[Hit]) -> bool:
    return {"bag", "home_anchor"} <= {
        hit.icon for hit in hits if hit.score >= RULES["template_score"]
    }


def valid_menu_fallback(hits, score, box, origin) -> bool:
    cfg = RULES["anchored_menu"]
    return (
        score >= cfg["min_score"]
        and has_home_anchors(hits)
        and max(abs(a - b) for a, b in zip(box[:2], origin))
        <= cfg["position_tolerance"]
    )


def normalized(image: Image.Image) -> Image.Image:
    # Preserve the aspect ratio. 720 refers to the short side on landscape screens.
    scale = 720 / image.height if image.width > image.height else 1
    return (
        image.resize(
            (round(image.width * scale), round(image.height * scale)),
            Image.Resampling.LANCZOS,
        )
        if scale != 1
        else image
    )


# Templates relevant once full-frame OCR already identifies a specific scene.


def as_bgr(image: Image.Image):
    import numpy as np

    cached = getattr(image, "info", {}).get("msa_bgr")
    if (
        isinstance(cached, np.ndarray)
        and cached.dtype == np.uint8
        and cached.shape == (image.height, image.width, 3)
        and cached.flags.c_contiguous
    ):
        return cached
    rgb = image if image.mode == "RGB" else image.convert("RGB")
    return np.frombuffer(rgb.tobytes("raw", "BGR"), dtype=np.uint8).reshape(
        rgb.height, rgb.width, 3
    )


def transition_card(screen):
    """Detect the recurring loading card without OCR of the moving background."""
    if screen.size != screens.BASE:
        return False
    import numpy as np

    # Six tall narrow strokes in the center stay lit while the artwork changes.
    gray = np.asarray(screen.crop((300, 265, 980, 455)).convert("L"), dtype=np.int16)
    edges = gray[:, 5:-5] - np.maximum(gray[:, :-10], gray[:, 10:])
    lit = (edges > 23).sum(0)
    return all(
        max(lit[x - 308 : x - 301]) >= 135 for x in (325, 380, 475, 607, 790, 872)
    )


def daylight_match(scores, *, reward=False):
    # Against a pale sky the diamond behind the compass loses its dark edge.
    # Compensate only when both independent right-side outlines are stronger.
    a, b, m = (scores.get(k, 0) for k in ("home_anchor", "bag", "menu"))
    # Sunset puts the sun behind the right pair instead. In that case
    # demand a strong compass and combined agreement across all three.
    return (
        (a >= 0.62 and b >= 0.72 and m >= 0.62)
        or (a >= 0.35 and b >= 0.81 and m >= 0.68 and b + m >= 1.51)
        or (a >= 0.73 and b >= 0.66 and m >= 0.54 and a + b + m >= 1.97)
        # Looking down at the reward beam washes out all three icons.
        # Require the unique non-spending world interaction as a fourth anchor.
        or (reward and a >= 0.62 and b >= 0.65 and m >= 0.72 and a+b+m >= 2.08)
        or (reward and a >= 0.56 and b >= 0.73 and m >= 0.60 and a + b + m >= 1.94)
    )


def bright_sky_home(screen, scores, view):
    """A pale sky can wash out all three icons. Require both world controls."""
    anchor, bag, menu = (scores.get(k, 0) for k in ("home_anchor", "bag", "menu"))
    if (
        screen.size != screens.BASE
        or view.size != screens.BASE
        or view.pc or view.guard or view.transition
        or screens.overlay(view)
        or anchor < .4 or bag < .54 or menu < .4 or anchor + bag + menu < 1.55
    ):
        return False
    # A bright wall behind the menu can erase its outline at a tall gate.
    # Require the interaction itself and two strong, independent top icons.
    if menu < .5 and not (
        min(anchor, bag) >= .72
        and screens.at(view, "开启历练", 756, 379, 14, 9, .95)
        and not any(h.text in ("对话", "领取奖励", "咖啡工坊") for h in view.hits)
    ):
        return False
    import numpy as np

    def shape(box, threshold, pattern):
        rgb = np.asarray(screen.crop(box).convert("RGB"), dtype=np.int16)
        low = rgb.min(2)
        neutral = rgb.max(2) - low < 44
        cell = len(rgb) // 8
        reference = np.array([int(c) for c in pattern if c.isdigit()]) / 9

        def matches(cutoff):
            white = (low > cutoff) & neutral
            coverage = white.reshape(8, cell, 8, cell).mean((1, 3)).ravel()
            return np.abs(coverage - reference).mean() < 0.06

        if matches(threshold):
            return True
        # Pale ground can make the translucent button itself brighter than
        # the cutoff. Separate the white glyph from its local background.
        fill, ink = np.percentile(low, (50, 90))
        cutoff = fill + .6 * (ink - fill)
        return ink - fill >= 24 and cutoff > threshold and matches(cutoff)

    # World eye and sprint. A fight uses a different central attack glyph.
    return shape(
        (980, 500, 1060, 580),
        208,
        "10000001 42133115 03500440 55045046 46034065 02511420 42012015 10000000",
    ) and shape(
        (1116, 585, 1180, 649),
        175,
        "00013441 12336982 00148500 00495100 01540000 56632100 00013100 00000000",
    )


def icon_edges(image):
    import numpy as np

    gray = np.asarray(image.convert("L"), dtype="float32")
    edges = np.stack(np.gradient(gray)).clip(-42, 42).ravel()
    return edges / max(1, float(np.linalg.norm(edges)))


def resampled_edges(icon, height):
    """Compare outlines at the device's effective resolution, including scaling blur."""
    size = tuple(max(1, round(n * height / 720)) for n in icon.size)
    scaled = icon.resize(size, Image.Resampling.LANCZOS)
    return icon_edges(scaled.resize(icon.size, Image.Resampling.LANCZOS))


def verify_pc_reward_energy(view, read):
    """On PC the energy icon and circular plus often merge with the digits."""
    if (not view.pc or view.size != screens.BASE or view.dark or view.transition
            or view.guard or screens.energy(view)
            or not (screens.reward_prompt(view) or screens.pc_weekly_layout(view))):
        return
    _verify_pc_energy(view, read, left=1163)


def _verify_pc_energy(view, read, *, left):
    """The entrance and reward panels place the same balance at different offsets."""
    hints = [
        h for h in view.hits if not h.icon and 955 <= h.point[0] <= 1245
        and 25 <= h.point[1] <= 55 and "/" in h.text
    ]
    if len(hints) > 1:
        return
    # Read only the current frame. Never carry a balance over from the gate
    # or a previous frame, and never override a contradictory numeric hint.
    box = (left, 29, 61, 24)
    value = read(box, .96)
    if (not re.fullmatch(r"(?:0|[1-9]\d{0,2})/240", value)
            or int(value.split("/")[0]) > 240
            or read((left + 2, 30, 58, 22), .96) != value):
        return
    if hints:
        hint = hints[0]
        # On the tier screen a glint on the energy icon can be read as
        # a leading dot. Both numeric crops must still agree digit for digit.
        prefix = r"\.?" if left == 1090 else ""
        if not left - 3 <= hint.point[0] <= left + 57 or not re.fullmatch(
            prefix + re.escape(value) + r"[+＋(（]?", hint.text
        ):
            return
        suffix = "+" if hint.text.endswith(("+", "＋")) else ""
        view.hits[view.hits.index(hint)] = Hit(value + suffix, box, .96)
    else:
        view.hits.append(Hit(value, box, .96))


def _touch_refill_plus(image, x):
    """The gold cross spans about 15 px, with dark gaps between all four arms."""
    import numpy as np

    patch = image.crop((x - 10, 31, x + 11, 52)).convert("RGB")
    r, g, b = np.asarray(patch, dtype=np.int16).transpose(2, 0, 1)
    gold = (r > 108) & (g > 95) & (r - b > 10)
    if (gold[8:13, 3:18].any(axis=0).sum() >= 13
            and gold[3:18, 8:13].any(axis=1).sum() >= 13
            and gold[9:12, 9:12].sum() >= 3
            and all(g[i:i + 3, j:j + 3].mean() < 70
                    for i in (3, 15) for j in (3, 15))):
        return x, 41


def verify_stage_energy(view, read, image=None):
    """On Android read only the digits and locate the adjacent button by shape."""
    if view.size != screens.BASE or view.dark or view.transition:
        return
    if view.pc:
        if (not screens.energy(view)
                and screens.entrance(view, screens.tier(view), screens.stage_name(view))):
            _verify_pc_energy(view, read, left=1090)
        return
    view.refill_plus = None
    x = screens.TOUCH_ENERGY_PLUS_X.get(view.scene)
    if (not x or screens.overlay(view)
            or (view.scene == "battle_stage"
                and not screens.entrance(view, screens.tier(view), screens.stage_name(view)))):
        return
    labels = [
        h
        for h in view.hits
        if not h.icon
        and 955 <= h.point[0] <= 1168
        and 28 <= h.point[1] <= 52
        and "/" in h.text
    ]
    if len(labels) > 1:
        return
    hint = labels[0] if labels else None
    if hint and (hint.score < .80 or abs(hint.point[0] - (x - 42)) > 16
                 or abs(hint.point[1] - 40) > 8):
        return
    # The full-frame OCR may merge the plus sign or emit it as a separate word.
    # Neither result authorizes a tap. Both digit crops end before the button.
    box = (x - 84, 26, 71, 29)
    digits = read(box)
    if hint and not re.fullmatch(re.escape(digits) + r"[+＋(（]?", hint.text):
        if re.fullmatch(r"\d+/\d+", digits):
            view.hits.remove(hint)
        return
    if not re.fullmatch(r"(?:0|[1-9]\d{0,2})/240", digits) or int(digits.split("/")[0]) > 240:
        return
    needs_second = not hint or hint.score < .90 or hint.text.endswith(("(", "（"))
    if needs_second and read((x - 83, 27, 69, 27)) != digits:
        return
    if hint:
        view.hits[view.hits.index(hint)] = Hit(digits, box, max(.94, hint.score))
    else:
        view.hits.append(Hit(digits, box, .94))
    if image is not None and image.size == screens.BASE:
        view.refill_plus = _touch_refill_plus(image, x)


def _pc_grid_controls(view, joined, read):
    # The energy icon changes the left edge of "30前往". The title stays
    # centred on the same card even when the detector merges both controls.
    x, y = joined.point
    titles = []
    for t in view.hits:
        group = GROUP_BY_NAME.get(t.text)
        if t.icon or t.score < .87 or not group or GROUPS[group]["layout"] != "grid":
            continue
        if not (294 < t.point[0] < 1160 and 155 < t.point[1] < 575):
            continue
        cx, cy, bx, _ = card_controls(view, "grid", *t.point)
        if abs((cx + bx) / 2 - x) <= 16 and abs(cy - y) <= 12:
            titles.append(t)
    if len(titles) != 1:
        return None
    title = titles[0]
    x, y = title.point
    price = str(energy_cost(title.text))
    if joined.text != price + "前往":
        return None

    controls = []
    for expected, rect in zip((price, "前往"), pc_control_boxes(x, y), strict=True):
        left, top, w, h = rect
        hit = read(rect)
        if not hit or hit.text != expected:
            return None
        check = read((left - 2, top - 1, w + 4, h + 2))
        if not check or check.text != expected:
            return None
        controls.append(hit)
    return controls


def split_training_buttons(view, read):
    """At small sizes a price and its adjacent button may form one OCR box."""
    if (
        view.size != screens.BASE
        or view.scene != "training"
        or view.guard
        or screens.overlay(view)
    ):
        return
    for joined in list(view.hits):
        if joined.icon or joined.text != "30前往" or joined.score < 0.94:
            continue
        x, y = joined.point
        _, _, w, h = joined.box
        # Standard PC OCR can include the energy icon (148 px vs 121–133).
        # Both crops must still agree with the title on this card.
        width_ok = (113 if view.pc else 125) <= w <= 165
        if not (width_ok and 18 <= h <= 42 and 350 < x < 1205 and 170 < y < 600):
            continue
        if any(
            other is not joined
            and not other.icon
            and abs(other.point[0] - x) < 86
            and abs(other.point[1] - y) < 18
            for other in view.hits
        ):
            continue
        if view.pc:
            controls = _pc_grid_controls(view, joined, read)
        else:
            cost = read((x - 49, y - 12, 36, 25))
            button = read((x + 16, y - 14, 55, 28))
            if not (cost and button and cost.text == "30" and button.text == "前往"):
                continue
            controls = cost, button
        if controls:
            view.hits.remove(joined)
            view.hits.extend(controls)


def pc_sign_sidebar(view, read):
    """Verify a missing active label against its title and the PC sidebar rows."""
    if not view.pc or view.size != screens.BASE or not (active := view.event_name):
        return
    label = EVENT_NAMES[active]
    if (
        view.scene != "signin" or screens.overlay(view)
        or not screens.at(view, "城中大事", 86, 43)
        or not screens.at(view, label, 1174, 142, 70, 32)
        or any(h.point[0] < 320 for h in view.find(active))
    ):
        return
    # The selected row can disappear from full-frame OCR. A single gap
    # between visible rows or one row above the list is recoverable.
    rows = sorted(
        h.point[1] for h in view.hits
        if not h.icon and h.score >= .85 and len(h.text) >= 3
        and 45 <= h.point[0] <= 150 and 125 <= h.point[1] <= 650
    )
    if len(rows) < 2:
        return
    gaps = [(a + b) // 2 for a, b in pairwise(rows) if abs(b - a - 142) <= 6]
    if abs(rows[0] - 212) <= 5 and abs(rows[1] - rows[0] - 71) <= 5:
        gaps.append(rows[0] - 71)
    if len(gaps) != 1:
        return
    y = gaps[0]
    box = (49, y - 12, 84, 24)
    if read(box) == label and read((51, y - 11, 86, 22)) == label:
        view.hits.append(Hit(label, box, .94))


def fortnight_arrows(view, image):
    """The two weeks share the title. Only one arrow is visible at a time."""
    import numpy as np

    def visible(x):
        tile = np.asarray(image.crop((x-30, 375, x+30, 444)).convert("RGB"))
        return (tile.max(axis=2) < 115).sum() > 900 and (
            tile[24:46, 18:44].min(axis=2) > 213
        ).sum() > 12

    left, right = visible(631), visible(1220)
    if left == right or screens.overlay(view):
        return
    if right and (screens.at(view, "07", 1159, 442, 24, 14, .8)
                  or screens.at(view, "04", 743, 442, 24, 14, .8)):
        view.hits.append(Hit("下一页", (1206,394,30,30), 1, "fortnight_next"))
    if left and (screens.at(view, "08", 744, 253, 24, 14, .8)
                 or screens.at(view, "09", 881, 253, 24, 14, .8)):
        view.hits.append(Hit("上一页", (616,394,30,30), 1, "fortnight_prev"))


def opening_arrows(view, image):
    """Detect the horizontal scroll indicator on the 7-day opening sign-in strip."""
    if view.size != screens.BASE or image.size != screens.BASE or screens.overlay(view):
        return
    import numpy as np

    def visible(x, y):
        tile = np.asarray(image.crop((x - 24, y - 28, x + 24, y + 28)).convert("RGB"))
        bright = int((tile.min(axis=2) > 215).sum())
        return 65 <= bright <= 260

    left = visible(341, 500)
    right = visible(1219, 503)
    if left == right:
        return
    if right:
        view.hits.append(Hit("向右查看", (1204, 488, 30, 30), 1, "opening_next"))
    else:
        view.hits.append(Hit("向左查看", (326, 485, 30, 30), 1, "opening_prev"))


def estate_fields(view, read):
    """Recover wallet OCR only after recognizing the Android estate header."""
    if not (
        screens.at(view, "计划阶段", 639, 115)
        and screens.at(view, "里程碑", 122, 213)
        and not screens.overlay(view, estate=True)
    ):
        return
    if not screens.at(view, "城市地产", 161, 43):
        box = (121, 31, 88, 28)
        if read(box) != "城市地产":
            return
        view.hits.append(Hit("城市地产", box))
    for x, dx, box, wide in (
        (900, 25, (857, 30, 80, 24), (857, 30, 94, 24)),
        (1026, 26, (988, 30, 81, 24), (985, 27, 87, 29)),
    ):
        if screens.amount(view, x, 40, dx) is not None:
            continue
        old = screens.at(view, r"[1-9]\d{0,2}(?:[.，,]\d{3})+", x, 40, dx, 9, 0.87)
        if old:
            # Keep the last digit in the shifted crop without the currency crest.
            if x == 900 and old.point[0] >= 902:
                box = (870, 29, 80, 27)
            if (value := read(box)) == old.text.replace(".", ",").replace("，", ","):
                view.hits.append(Hit(value, box))
            continue
        if any(
            not h.icon
            and abs(h.point[0] - x) <= dx
            and abs(h.point[1] - 40) <= 9
            and re.search(r"\d", h.text)
            for h in view.hits
        ):
            continue
        value = read(wide)
        if re.fullmatch(r"0|[1-9][0-9]{0,2}", value):
            view.hits.append(Hit(value, wide))
