"""Local evidence for scene and control detection on the current frame.

read_lines returns OCR matches in normalized coordinates. raw maps those boxes
back to the source image. read_field strips whitespace from a single match and
returns an empty string for missing or ambiguous text.
"""

import re
import unicodedata

from . import pc_ui, screens
from .pc_anchors import locate
from .vision_view import Hit


def recover_event_sidebar(view, screen, read):
    """Recheck Android labels only on an aligned strip of event cards."""
    if view.pc or view.transition:
        return
    header = screens.at(view, r"[^\u4e00-\u9fff]?城中大事[^\u4e00-\u9fff]?", 167, 46, 36, 16, .78)
    if not header or screens.overlay(view):
        return
    import numpy as np

    # At either stop of the list, a sliver of the seventh card is visible.
    # Its gold rule alone is ambiguous: check against the other card edges.
    r, g, b = np.asarray(screen.crop((108, 0, 265, 660)), dtype=np.int16).transpose(2, 0, 1)
    gold = ((r > 85) & (g > 70) & (r - b > 11) & (g - b > 6)).mean(axis=1)

    def rule(y):
        return gold[y-3:y+4].max() >= .80

    if rule(197) and rule(622):
        centers = (166, 254, 343, 431, 520, 609)
        if rule(640):
            view.event_clip = "bottom"
    elif rule(112) and rule(127) and rule(641):
        centers = (184, 273, 361, 450, 539, 627)
        view.event_clip = "top"
    else:
        return
    # A particle next to the compass sometimes joins the title as punctuation.
    if header.text != "城中大事" or header.score < .90:
        box = (119, 30, 85, 28)
        if read(box, .94) != "城中大事":
            return
        view.hits[view.hits.index(header)] = Hit("城中大事", box, .94)
    for y in centers:
        labels = [h for h in view.hits if not h.icon and 45 < h.point[0] < 290
                  and abs(h.point[1] - y) <= 9]
        if len(labels) > 1 or (labels and len(labels[0].text) >= 4):
            continue
        box = (96, y - 11, 80, 20)
        text = read(box, .85)
        if not re.fullmatch(r"[\u4e00-\u9fff]{3,4}", text):
            continue
        # The highlighted artwork can hide a glyph. Require the independent
        # detail title or a second local read, never infer a label by its slot.
        title = screens.at(view, text, 1158, 139, 68, 14)
        old = labels[0] if labels else None
        partial = old and any(text[:i] + text[i+1:] == old.text for i in range(len(text)))
        if old:
            if old in view.find("sign") or re.search("签到|开幕|十四|四日|推演", old.text + text):
                continue
            # The highlight can leave only one usable glyph. A weak fragment
            # must overlap the crop, but does not count as corroboration.
            if not partial and not (old.score < .85 and len(old.text) <= 2 and set(old.text) & set(text)):
                continue
        floor = .85 if partial or title else .92
        if not title and read((95, y - 12, 80, 22), floor) != text:
            continue
        if old:
            view.hits.remove(old)
        view.hits.append(Hit(text, box, floor))


def recover_refill_stock(view, screen, read_lines):
    """Recover one isolated digit missed by the full-frame PC text detector."""
    if (not view.pc or view.size != screens.BASE or screen.size != screens.BASE
            or view.scene != "energy_refill" or not screens.refill_cancel(view)):
        return
    x, y = screens.refill_layout(view).item
    existing = [h for h in view.hits if not h.icon
                and abs(h.point[0] - x) <= 39 and abs(h.point[1] - y) <= 10]
    if len(existing) > 1 or (existing and existing[0].score >= .87):
        return
    # The narrow crops must not truncate a longer count. The bright card
    # outline is outside these strips, and its top glow ends above them.
    for left, right in ((x - 38, x - 6), (x + 6, x + 38)):
        if screen.crop((left, y - 3, right, y + 8)).convert("L").getextrema()[1] >= 175:
            return
    boxes = ((x - 15, y - 6, 30, 17), (x - 12, y - 7, 24, 18))
    digit = existing[0].text if existing else None
    score = 1.0
    for box in boxes:
        lines = read_lines(box, .97)
        if len(lines) != 1 or lines[0].score < .97:
            return
        text = lines[0].text.strip()
        if not re.fullmatch(r"[0-9]", text) or (digit is not None and digit != text):
            return
        digit = text
        score = min(score, lines[0].score)
    hit = Hit(digit, boxes[0], score)
    if existing:
        view.hits[view.hits.index(existing[0])] = hit
    else:
        view.hits.append(hit)


def recover_scene_cues(view, screen, read_lines):
    """Check reward energy and tutorial arrows before template selection."""
    hits = view.hits
    if not view.pc and view.size == screens.BASE and (hint := screens.reward_energy_hint(view)):
        box = (1106, 26, 72, 30)
        lines = read_lines(box, 0.96)
        if len(lines) == 1 and lines[0].text.strip() == hint.text[:-1]:
            hits[hits.index(hint)] = Hit(hint.text[:-1], box, lines[0].score)
    if view.size == screens.BASE and screens.blue_intro(view):
        import numpy as np

        # Only the first page has a bright right arrow and a dim left one.
        def bright(x):
            return (
                np.asarray(screen.crop((x - 8, 296, x + 8, 314))).min(2) > 148
            ).sum()

        if 20 < bright(1034) < 100 and bright(246) < 12:
            hits.append(Hit("下一页", (1026, 296, 16, 18), 1, "blue_next"))


def recover_navigation_labels(view, screen, raw, read_lines, rules):
    """Recheck the guide and title prompt only after finding their page anchors."""
    hits = view.hits
    if (
        view.guide_header
        and not view.single("training")
        and screen.size == (1280, 720)
    ):
        # The icon beside this word is sometimes joined to the text by full-frame OCR.
        roi = (438, 146, 41, 28) if view.pc else tuple(rules["guide"]["training_roi"])
        for match in read_lines(roi, 0.92):
            if match.text.strip() == "历练":
                hits.append(Hit("历练", raw(roi), match.score))
    # The spaced English letters are often split or missed by the text detector.
    # Read this region directly, only after confirming the title menu.
    if view.pc and view.on_title and view.size == screens.BASE and not view.guard:
        # The PC prompt uses spaced letters and a higher baseline. A
        # full-screen detector often returns only "LI", "C" and "K".
        roi = pc_ui.START_ROI
        prompt = read_lines(roi, 0.89)
        if pc_ui.title_prompts(view.find("start")) or screens.overlay(view):
            return
        if len(prompt) == 1 and re.sub(r"\s+", "", prompt[0].text).upper() == "CLICKTOSTART":
            hits.append(Hit("CLICKTOSTART", roi, prompt[0].score, "start"))
        elif box := locate(screen, "title_logo", threshold=.90):
            # The animated wordmark often reads as 门银城. Replace only its
            # own large OCR box. title_start still checks the rail and footer.
            hits[:] = [h for h in hits if not (
                not h.icon and h.box[2] >= 180 and h.box[3] >= 50
                and abs(h.point[0] - 640) <= 27 and abs(h.point[1] - 330) <= 22
                and len(set(h.text) & set("白银之城")) >= 2
            )]
            hits.append(Hit("白银之城", box, .90, template_match=True))
    elif view.on_title and not view.single("start") and screen.width >= 820:
        x, y, w, h = rules["title"]["start_roi"]
        roi = (x + (screen.width - 1280) // 2, y, w, h)
        prompt = read_lines(roi, 0.84)
        for match in prompt:
            text = unicodedata.normalize(
                "NFKC", re.sub(r"\s+", "", match.text)
            ).upper()
            if text == rules["title"]["expected"]:
                hits.append(Hit(text, raw(match.box), match.score, "start"))


def recover_menu_labels(view, raw, read_lines):
    """Look for missing shortcuts on the already verified Android menu."""
    for key, label, region in (
        ("estate", "地产", (946, 404, 48, 24)),
        ("guide", "待办事项", (259, 302, 91, 26)),
    ):
        if view.single(key):
            continue
        matches = read_lines(region, 0.94)
        if len(matches) == 1 and matches[0].text == label:
            view.hits.append(Hit(label, raw(region), matches[0].score))


def recover_stage_labels(view, read_field):
    """Confirm the selected stage, price and tier labels from local OCR."""
    if not (
        (name := screens.stage_name(view))
        and screens.enemies(view)
        and screens.at(view, "进入历练", *((1112, 657) if view.pc else (1038, 663)))
    ):
        return
    hits = view.hits
    # A gold divider and the energy icon often split the selected title
    # and price. A cropped OCR read must corroborate the panel title.
    if not screens.tier(view):
        regions = ((963, 68, 160, 27), (963, 66, 168, 30)) if view.pc else (
            (853, 77, 175, 30), (847, 75, 183, 33)
        )
        for rect in regions:
            label = read_field(rect, 0.84)
            if re.fullmatch(re.escape(name) + r"·?[一二三四五六]阶", label):
                hits.append(Hit(label, rect))
                break
    if not view.pc and not screens.stage_price(view):
        title = screens.at(
            view, r"消耗[：:][.。·]?\d+", 1039, 617, 20, 10, 0.79
        )
        price = read_field((1067, 606, 27, 24), 0.84)
        if title and price in ("30", "60") and re.fullmatch(
            r"消耗[：:][.。·]?" + price, title.text
        ):
            hits.remove(title)
            hits.append(Hit("消耗：" + price, title.box))
    if screens.tier(view):
        for i, level in enumerate(screens.TIERS[1:], 1):
            y = screens.tier_row(name, i, pc=view.pc)
            rect = (65, y - 12, 103, 23) if view.pc else (115, y - 15, 128, 29)
            if not screens.at(
                view, re.escape(name) + r"·?" + level, 107 if view.pc else 173, y, 38, 14, 0.81
            ):
                label = read_field(rect, 0.84)
                if re.fullmatch(re.escape(name) + r"·?" + level, label):
                    hits.append(Hit(label, rect))


def recover_training_costs(view, scale, raw, read_control, read_lines):
    """Look for costs obscured by an energy icon on the training page."""
    hits = view.hits
    # On weekly cards the energy icon can merge with the cost in full-frame OCR.
    if not view.pc and not view.guard and not screens.overlay(view):
        for title in list(hits):
            x, y = title.point
            if (title.icon or title.score < .87 or not (294 < x < 1100 and 155 < y < 200)
                    or screens.GROUP_BY_NAME.get(title.text) != "cases"):
                continue
            if any(h.text.isdecimal() and abs(h.point[0]-x-122) < 36
                   and abs(h.point[1]-y) < 18 for h in hits):
                continue
            cost = read_control((x + 118, y - 11, 30, 24))
            if cost and cost.text == str(screens.energy_cost(title.text)):
                hits.append(cost)
    # The energy icon sometimes merges with the amount. Retry just the digits.
    for button in [
        t
        for t in hits
        if t.text == "前往"
        and 170 < t.point[1] / scale < 600
        and t.score > 0.85
    ]:
        bx, by = [round(n / scale) for n in button.point]
        if any(
            t.text.isdecimal()
            and t.score >= 0.78
            and abs(t.point[0] / scale - (bx - 78)) < 30
            and abs(t.point[1] / scale - by) < 17
            for t in hits
        ):
            continue
        roi = (bx - 97, by - 11, 37, 25)
        if roi[0] < 0:
            continue
        for match in read_lines(roi, 0.90):
            if re.fullmatch(r"[1-9]\d{0,2}", match.text):
                hits.append(Hit(match.text, raw(roi), match.score))
