"""PC keyboard/mouse menus. Coordinates are in the 720p recognition frame."""

import re
from itertools import pairwise

from . import pc_events, screens

completed_event = pc_events.completed_event
event_rows = pc_events.event_rows

# Only destinations with an independently verified arrival page are usable.
SHORTCUTS = {"events": "F1", "guide": "F2", "warrant": "L"}

ENTRIES = {
    "events": (300, 319),
    "guide": (371, 319),
    "estate": (902, 399),
    "warrant": (976, 319),
    "mail": (944, 217),
}


def practice_scene(view):
    """The detective's PC lesson has no touch buttons. The captions scroll with the combo."""
    if (
        not view.pc
        or view.transition
        or not screens.at(view, "角色教学[·：:]?侦探", 94, 179, 18, 8, .86)
        # Background effects and mouse glyphs can obscure one control label.
        or sum(bool(control) for control in (
            screens.at(view, "(?i)esc", 46, 60, 12, 9, .70),
            screens.at(view, "锁定0?", 1211, 367, 15, 9, .78),
            screens.at(view, "化解", 1212, 395, 15, 9, .90),
            screens.at(view, "(?i)闪避(?:shift)?", 1200, 422, 24, 9, .85),
        )) < 3
        or screens.overlay(view)
        or any(word in h.text for h in view.hits for word in
               ("退出", "消耗", "领取", "点击任意处", "点击空白处"))
    ):
        return ""
    # Slashes can split the title at the dot. Read only its single left-hand row.
    title = "".join(
        h.text for h in sorted(view.hits, key=lambda h: h.point[0])
        if not h.icon and h.score >= .86 and 50 <= h.point[0] <= 215
        and abs(h.point[1] - 206) <= 9
    ).replace("·", "").replace("双刀剑", "双刃剑")
    # During the transition the left edge of the next title fades in last.
    # This state is a receipt only and never authorizes another attack.
    if (
        screens.at(view, "长按", 640, 68, 12, 8, .92)
        and screens.at(view, "强化重击", 640, 157, 12, 10, .92)
        and title in ("蓄力攻击双刃剑真与诡教学", "力攻击双刃剑真与诡教学")
        and not any("短按" in h.text for h in view.hits)
    ):
        return "practice_hold"
    if (
        any("长按" in h.text or "蓄力" in h.text for h in view.hits)
        or title != "普攻双刃剑真与诡教学"
    ):
        return ""
    steps = []
    for n in range(1, 6):
        step = screens.at(view, f"普攻{n}段?", 655, 157, 345, 10, .90)
        if step and screens.at(view, "短按", step.point[0], 68, 12, 8, .92):
            steps.append((n, step.point[0], step.text.endswith("段")))
    for (a, x1, full1), (b, x2, full2) in pairwise(steps):
        if not (full1 or full2):
            continue
        if b == a + 1 and 94 <= x2 - x1 <= 119:
            return "practice"
        # A slash can cross one segment number. Check the two outer numbers,
        # their double spacing and the middle short-press caption.
        if (b == a + 2 and 201 <= x2 - x1 <= 225
                and screens.at(view, "短按", (x1 + x2) // 2, 68, 12, 8, .92)):
            return "practice"
    return ""


def menu(view):
    """The two banks of tiles identify the Esc menu independently of its title."""
    if (
        not view.pc
        or view.size != screens.BASE
        or view.dark
        or view.transition
        or screens.overlay(view)
    ):
        return False
    return (
        sum(
            bool(screens.at(view, label, x, y, threshold=.80))
            for label, x, y in (
                ("城中大事", 300, 319),
                ("角色", 445, 319),
                ("背包", 372, 399),
                ("待办事项", 371, 319),
            )
        )
        >= 2
        and sum(
            bool(screens.at(view, label, x, y, threshold=.80))
            for label, x, y in (
                ("地图", 1050, 319),
                ("侦探行令", 976, 319),
                ("地产", 902, 399),
                ("线索板", 1050, 399),
            )
        )
        >= 2
    )


def target(view, key, hits):
    if not menu(view) or len(hits) != 1:
        return None
    hit = hits[0]
    x, y = ENTRIES[key]
    # View.find has already matched a caption and checked OCR confidence.
    # The small estate caption scored .92–.93 on a fully open Esc menu.
    if abs(hit.point[0] - x) > 15 or abs(hit.point[1] - y) > 10:
        return None
    if key == "mail" and (hit.icon != "mail" or hit.score < .94):
        return None
    return hit


def envelope(image):
    """Check the frame, both folds and the dark spaces in the unlabelled mail icon."""
    tile = image.crop((930, 208, 958, 227)).convert("L")

    def lit(x, y):
        return tile.getpixel((x, y)) > 135

    return (
        all(lit(x, 18) and lit(x, 0) for x in (5, 10, 15, 20))
        and all(lit(0, y) and lit(27, y) for y in (8, 12, 15))
        and all(lit(x, y) for x, y in ((5, 7), (10, 10), (14, 11), (18, 9), (23, 6)))
        and not any(lit(x, y) for x, y in ((5, 14), (13, 3), (13, 15), (23, 11)))
    )


def is_title_logo(view):
    return bool(getattr(view, "pc", False) is True and (target := view.single("start"))
                and not target.icon and target.text == "白银之城")


START_ROI = (489, 493, 302, 32)


def title_prompts(hits):
    x, y, w, h = START_ROI
    return [hit for hit in hits if x <= hit.point[0] <= x + w
            and abs(hit.point[1] - (y + h / 2)) <= h]


def title_start(view):
    """The PC title can show the logo and right rail without TAP TO START."""
    if (not view.pc or view.size != screens.BASE or view.dark or view.transition
            or not view.on_title or screens.overlay(view)):
        return None
    logo = screens.at(view, "白银之城", 640, 330, 27, 22, .7)
    if not logo or not all(screens.at(view, text, 1237, y, 13, 10, .93)
                           for text, y in (("公告", 180), ("设置", 247), ("登出", 313),
                                           ("修复", 381), ("退出", 663))):
        return None
    if not (screens.at(view, r"版本号[：:]\d+(?:\.\d+){2,4}", 98, 682, 47, 14, .88)
            and screens.at(view, ".*(?:出版单位|著作权人).*", 640, 677, 128, 11, .85)):
        return None
    if any(h is not logo and not h.icon and h.score >= .52
           and h.point[0] < 1180 and 48 < h.point[1] < 650 for h in view.hits):
        return None
    return logo


def _office_captions(view, image, read):
    """Locate missing captions from the other row or a focused F keycap."""
    from . import pc_hud
    from .vision import Hit

    upper = screens.at(view, "互动", 721, 350, 20, 8, pc_hud.PROMPT_SCORE)
    lower = screens.at(view, "对话", 721, 400, 20, 8, pc_hud.PROMPT_SCORE)
    if (upper and lower) or view.dark or view.transition:
        return
    if not upper and not lower and not any(
        _focused_row(image, y) and _f_glyph(image, y) for y in (350, 400)
    ):
        return
    if (view.guard or view.in_menu or screens.overlay(view) or screens.free_claim_blocked(view)
            or pc_hud.office_conflict(view)):
        return
    for text, y, found in (("互动", 350, upper), ("对话", 400, lower)):
        if found:
            continue
        inner = (705, y - 8, 33, 18)
        if read((704, y - 10, 36, 22)) == read(inner) == text:
            view.hits.append(Hit(text, inner, .95))


def _office_legends(view, read):
    from . import pc_hud
    from .vision import Hit

    if not (screens.at(view, "(?i)alt|esc", 1225, 68, 22, 12, .78)
            or screens.at(view, "(?i)alt", 722, 68, 18, 10, .88)):
        return False
    if not pc_hud.indoor_sprint(view) and not (
        screens.at(view, "抓取", 1223, 578, 22, 10, .92)
        and screens.at(view, "观察", 1223, 606, 22, 10, .92)
        and pc_hud.office_rows(view)
    ):
        return False
    if (not screens.at(view, pc_hud.CHAT, 84, 687, 27, 13, .88)
            and read((67, 680, 40, 15)) == read((70, 681, 35, 14)) == "Enter"):
        view.hits.append(Hit("Enter", (67, 680, 40, 15), .94))
    if (not screens.at(view, "观察", 1223, 606, 22, 10, .92)
            and read((1201, 598, 31, 17)) == read((1203, 600, 27, 13)) == "观察"):
        view.hits.append(Hit("观察", (1201, 598, 31, 17), .94))
    return bool(
        screens.at(view, pc_hud.CHAT, 84, 687, 27, 13, .88)
        and screens.at(view, "观察", 1223, 606, 22, 10, .92)
    )


def _outdoor_legends(view, read):
    """Recover the outdoor control strip when a reflective floor hides the text."""
    from . import pc_hud
    from .vision import Hit

    if not (
        screens.at(view, pc_hud.CHAT, 84, 687, 27, 13, .90)
        and screens.at(view, "(?i)alt", 1225, 68, 22, 12, .82)
        and (screens.at(view, "(?i).{0,2}shi(?:ft?|t)?", 1212, 634, 32, 10, .86)
             or screens.at(view, "(?i).{0,2}ctrl", 1213, 662, 32, 10, .92)
             or screens.at(view, "开启历练|领取奖励", 732, 375, 24, 11, pc_hud.PROMPT_SCORE))
        and not view.in_menu and not view.find("battle_exit")
        and not pc_hud.world_anchor(view)
    ):
        return
    # Key names alone never authorize movement. Re-read the actual captions,
    # leaving the usual multi-legend and overlay checks in world_anchor intact.
    for text, box, alternate in (
        ("功能轮盘", (1160, 683, 47, 15), (1158, 681, 51, 19)),
        ("缓行", (1185, 655, 29, 15), (1183, 653, 33, 19)),
        ("观察", (1202, 544, 29, 15), (1200, 542, 33, 19)),
        ("召唤马匹", (1178, 572, 49, 15), (1179, 573, 47, 13)),
        ("跳跃", (1177, 595, 37, 23), (1182, 600, 27, 13)),
        ("冲刺", (1179, 625, 33, 19), (1182, 628, 27, 13)),
    ):
        if screens.at(view, text + pc_hud.KEY_SUFFIX, 1210, box[1] + box[3] // 2, 40, 11, .80):
            continue
        if read(box) == text and read(alternate) == text:
            view.hits.append(Hit(text, box, .94))


def _world_fields(view, read):
    """Read small legends only with an independently visible world HUD."""
    from . import pc_hud
    from .vision import Hit

    if view.guard or view.transition or screens.overlay(view):
        return
    _outdoor_legends(view, read)
    wheel = screens.at(view, r"(?i)功能轮盘(?:tab)?", 1201, 690, 38, 11, .88)
    walk = screens.at(view, r"(?i)(?:缓行|奔跑)(?:ctrl)?", 1214, 662, 38, 11, .88)
    lobby = _office_legends(view, read)
    # In the office and café the keyboard text can merge with the caption.
    # Require the surrounding legends and two independent readings of each gap.
    if not (wheel and walk) and (
        lobby or screens.at(view, "(?i)enter", 84, 687, 27, 13, .88)
        and screens.at(view, "(?i)alt", 1225, 68, 22, 12, .88)
        and pc_hud.indoor_mouse(view)
    ):
        if not wheel and read((1161, 683, 51, 17)) == read((1162, 684, 48, 15)) == "功能轮盘":
            wheel = Hit("功能轮盘", (1161, 683, 51, 17), .94)
            view.hits.append(wheel)
        if not walk and read((1181, 653, 32, 19)) == read((1183, 655, 27, 15)) == "缓行":
            walk = Hit("缓行", (1181, 653, 32, 19), .94)
            view.hits.append(walk)
    if not (wheel and walk or pc_hud.world_anchor(view)):
        return
    if wheel and walk and not screens.at(view, r"(?i)alt|esc", 1225, 68, 22, 12, .78):
        box = (1211, 61, 28, 16)
        if read(box) == read((1210, 62, 31, 15)) == "Alt":
            view.hits.append(Hit("Alt", box, .94))
    # The selected line's icon can be merged with its caption by OCR.
    # The centre then moves left by 16 px, while both row heights stay fixed.
    if screens.at(view, "互动", 721, 350, 20, 8, pc_hud.PROMPT_SCORE):
        if not pc_hud.office_rows(view):
            return
        if (screens.at(view, "观察", 1223, 606, 22, 10, .92)
                and not screens.at(view, "抓取", 1223, 578, 22, 10, .92)
                and read((1201, 570, 31, 17)) == read((1203, 572, 27, 13)) == "抓取"):
            view.hits.append(Hit("抓取", (1201, 570, 31, 17), .94))
        elif (screens.at(view, "抓取", 1223, 578, 22, 10, .92)
                and not screens.at(view, "观察", 1223, 606, 22, 10, .92)
                and read((1201, 598, 31, 17)) == read((1203, 600, 27, 13)) == "观察"):
            view.hits.append(Hit("观察", (1201, 598, 31, 17), .94))
        return
    labels = ("咖啡工坊", "开启历练", "领取奖励", "解锁训练", "对话")
    present = [h for h in view.hits if not h.icon and h.text in labels
               and abs(h.point[0] - 732) <= 30 and abs(h.point[1] - 375) <= 12]
    if not present:
        rect = (705, 365, 60, 21)
        text = read(rect, pc_hud.PROMPT_SCORE)
        if text in labels and read((706, 367, 58, 18), pc_hud.PROMPT_SCORE) == text:
            # A shallow full-frame box can misread the last glyph on the
            # highlighted counter. Verify the row before replacing that box.
            if text == "咖啡工坊":
                weak = [h for h in view.hits if not h.icon and pc_hud.PROMPT_SCORE <= h.score < .90
                        and abs(h.point[0] - 735) <= 10 and abs(h.point[1] - 375) <= 6
                        and len(h.text) < len(text) and len(set(h.text) & set(text)) >= 2]
                if len(weak) == 1 and read((704, 366, 62, 20), .94) == text:
                    view.hits.remove(weak[0])
            view.hits.append(Hit(text, rect, pc_hud.PROMPT_SCORE))


def refill_fields(view, read):
    """The title can merge with the background lettering on the quantity step."""
    from .vision import Hit

    if (view.guard or view.transition
            or not screens.at(view, "稳定剂", 560, 359, 12, 9, .95)
            or not screens.at(view, "精力", 718, 359, 14, 9, .95)
            or not screens.at(view, r"兑换次数[：:]1", 640, 395, 15, 9, .95)):
        return
    if (not screens.at(view, "精力补充", 426, 224, 19, 11, .94)
            and read((382, 209, 89, 31)) == read((384, 211, 86, 28)) == "精力补充"):
        view.hits.append(Hit("精力补充", (382, 209, 89, 31), .94))
    if (not screens.at(view, r"\d+", 450, 428, 10, 8, .60)
            and read((440, 416, 19, 23)) == read((442, 418, 15, 19)) == "1"):
        view.hits.append(Hit("1", (440, 416, 19, 23), .94))


def _practice_fields(view, read):
    """An attack effect may hide a text region from detection while leaving it legible."""
    from .vision import Hit

    if (not any(h.text in ("短按", "长按") and abs(h.point[1] - 68) <= 8
                for h in view.hits) or view.transition or screens.overlay(view)):
        return
    for box in ((50, 170, 92, 20), (51, 197, 150, 19)):
        x, y, w, h = box
        # Do not overwrite conflicting full-frame readings for a different lesson.
        if any(not t.icon and t.score >= .70 and x <= t.point[0] <= x + w
               and abs(t.point[1] - y - h // 2) <= 9 for t in view.hits):
            continue
        if label := read(box, .90):
            view.hits.append(Hit(label, box, .90))


def _focused_row(image, y):
    """Look for the thin gold top, bottom and left edges, not the text color."""
    import numpy as np

    patch = image.crop((663, y - 22, 823, y + 23)).convert("RGB")
    r, g, b = np.asarray(patch, dtype=np.int16).transpose(2, 0, 1)
    gold = (r >= 142) & (g >= 125) & (r - b >= 14) & (g - b >= 5)
    return (gold[:8, 14:].mean(axis=1).max() >= .65
            and gold[-8:, 14:].mean(axis=1).max() >= .65
            and gold[9:-9, :7].mean(axis=0).max() >= .65
            and gold[9:-9, 14:].mean() < .25)


def _compass(image):
    """Detect the fixed compass medallions, ignoring terrain and heading."""
    import numpy as np

    patch = np.asarray(image.crop((64, 33, 190, 158)).convert("L"))
    dy, dx = np.mgrid[-8:9, -8:9]
    radius = dx * dx + dy * dy
    marks = np.stack([patch[y + dy, x + dx] for x, y in ((63, 9), (9, 62), (63, 115), (116, 62))])
    core = marks[:, radius <= 25].mean(1)
    rim = marks[:, (radius >= 36) & (radius <= 58)].mean(1)
    return np.count_nonzero((core < 83) & (rim - core > 20) & (rim > 78)) >= 3


# White stroke counts per 2x2 cell inside a single highlighted field option.
# No scenery, keycap, character name or account data is part of the pattern.
_FIELD_LABELS = {
    "开启历练": "01112202022200202020220402 02222004000400204000322310 02222304100200204040312231 "
                "02222004400400203040401120 03022003400402221040213123 11022001410401020220201221",
    "领取奖励": "23112202130000122210202020 30232104120220323040421122 11222204120212220310441124 "
                "02322204122400023020442224 22122214422300022100322214 02010301020120010140214222",
}


def _field_caption(image):
    import numpy as np

    value = np.asarray(image.crop((707, 368, 763, 384))).min(2)
    # Adapt to exposure, but require visible strokes in all four characters.
    ink = value > max(90, np.percentile(value, 90) * .65)
    windows = np.lib.stride_tricks.sliding_window_view(ink, (12, 52)).reshape(-1, 12, 52)
    counts = windows.reshape(-1, 6, 2, 26, 2).sum((2, 4)).reshape(-1, 156)
    complete = windows.reshape(-1, 12, 4, 13).sum((1, 3)).min(1) >= 20
    for label, rows in _FIELD_LABELS.items():
        expected = [int(n) for n in rows if n != " "]
        if (complete & (np.abs(counts - expected).mean(1) < .35)).any():
            return label
    return ""


def _trial_badge(image):
    """The completed objective has a tick below the bright arena exit door."""
    import numpy as np

    if np.asarray(image.crop((47, 34, 56, 48)).convert("L")).mean() < 160:
        return False
    patch = np.asarray(image.crop((25, 173, 45, 191)).convert("L")) > 145
    windows = np.lib.stride_tricks.sliding_window_view(patch, (14, 16))
    # Sample the two arms of the tick and the unlit pixels on both sides.
    center = np.array([6, 7, 8, 9, 9, 8, 7, 6, 5, 4, 3])
    x = np.arange(2, 13)
    stroke = windows[..., center, x].sum(-1)
    clear = (windows[..., center - 3, x] | windows[..., center + 3, x]).sum(-1)
    return bool(((stroke >= 9) & (clear <= 3)).any())


def _world_icons(view, image):
    from .party import pc_reserves
    from .vision import Hit

    if view.dark or view.guard or view.transition or view.in_menu:
        return
    if _trial_badge(image):
        view.hits.append(Hit("历练完成", (27, 175, 16, 14), icon="trial_complete"))
    if _compass(image) and len(pc_reserves(image)) >= 2:
        from .pc_anchors import locate

        view.hits.append(Hit("小地图", (64, 33, 126, 125), icon="world_map"))
        # Fast travel can put the machine 9 px lower with a different camera height.
        if box := locate(image, "coffee_machine", threshold=.88, vertical_margin=18):
            view.hits.append(Hit("咖啡机", box, icon="coffee_machine"))
    # A selected interaction is not a settlement button. Check its own
    # outline and lettering, independently of the key legend and OCR.
    if _focused_row(image, 375) and (caption := _field_caption(image)):
        view.hits.append(Hit(caption, (709, 370, 52, 12), icon="field_action"))


def _f_glyph(image, y):
    """Only the letter inside the key, independent of the frame and polarity."""
    import numpy as np

    ink = np.asarray(image.crop((625, y - 6, 636, y + 7)).convert("L"), dtype=np.int16)
    # Slide the stem and two bars over the inner 11x13 area. The gaps
    # between and below them distinguish F from P and E.
    patches = np.lib.stride_tricks.sliding_window_view(ink, (10, 6)).reshape(-1, 10, 6)
    gap = np.median(patches[:, 6:9, 2:], axis=(1, 2))
    contrast = np.median(patches[:, :, 0], axis=1) - gap
    delta = patches - gap[:, None, None]
    lit = delta * np.sign(contrast)[:, None, None] > .42 * np.abs(contrast)[:, None, None]
    return bool(np.any(
        (np.abs(contrast) >= 70) & lit[:, 0, 0] & (lit[:, :, 0].sum(1) >= 8)
        & (lit[:, :2].any(1).sum(1) >= 5) & (lit[:, 4:6, :5].any(1).sum(1) >= 4)
        & (lit[:, 2:4, 2:].sum((1, 2)) <= 1) & (lit[:, 6:, 2:].sum((1, 2)) <= 2)
    ))


def _prompt_key(view, image, read):
    from . import pc_hud
    from .vision import Hit

    # A reward caption looks like an overlay until its own F has been
    # recognized. Identify the key locally first. Prompt and HUD consumers
    # still check for conflicting actions and dialogs before allowing input.
    if view.dark or view.transition or view.guard:
        return
    if pc_hud.office_rows(view):
        rows = (350, 400)
        if not view.find("office_focus"):
            for y in rows:
                if _focused_row(image, y):
                    view.hits.append(Hit("选中", (665, y - 18, 158, 37), 1, "office_focus"))
    elif screens.at(view, "开启历练|领取奖励|解锁训练|咖啡工坊|对话", 732, 375, 30, 12, pc_hud.PROMPT_SCORE):
        rows = (375,)
    else:
        return
    found = pc_hud.prompt_keys(view)
    if found and len(rows) == 1:
        return
    # Preserve conflicts between a keycap and the OCR row. A matching
    # caption and keycap are two observations of the same control.
    keys = [y for y in rows if _f_glyph(image, y)]
    for y in keys:
        if not any(abs(h.point[1] - y) <= 10 for h in found):
            view.hits.append(Hit("F", (621, y - 8, 18, 18), 1))
    if not found and not keys and read:
        keys = [y for y in rows if read((623, y - 7, 15, 16)) == read((622, y - 7, 16, 16)) == "F"]
        if len(keys) == 1:
            view.hits.append(Hit("F", (623, keys[0] - 7, 15, 16), .94))


def enrich(view, image, read=None):
    from . import pc_hud
    from .route import pc_gate_caption
    from .vision import Hit

    if menu(view) and not view.find("mail") and envelope(image):
        view.hits.append(Hit("邮箱", (930, 208, 28, 19), 1, "mail"))
    pc_events.enrich(view, image, read)
    if not view.pc or view.size != screens.BASE:
        return
    _world_icons(view, image)
    if not (view.dark or view.transition or view.guard) and (gate := pc_gate_caption(view, image)):
        view.hits.append(Hit(gate.text, gate.box, gate.score, "gate_landmark"))
    if read:
        _office_captions(view, image, read)
    office = pc_hud.office_rows(view)
    if office:
        _prompt_key(view, image, read)
        if pc_hud.office_key(view) and pc_hud.world_anchor(view):
            return
    if read:
        _practice_fields(view, read)
        _world_fields(view, read)
        if any(h.text == "稳定剂" for h in view.hits):
            refill_fields(view, read)
    if not office:
        _prompt_key(view, image, read)


def mail_claim(view, hits):
    """Only the bottom-left attachment control, never text in a message."""
    if (len(hits) != 1 or view.guard or view.transition
            or not screens.at(view, "邮件|邮箱", 89, 43, 18, 10)
            or not screens.at(view, "删除已读", 101, 654, 18, 10)):
        return None
    target = hits[0]
    if (target.score >= .92 and abs(target.point[0] - 252) <= 16
            and abs(target.point[1] - 654) <= 10):
        return target


def exit_anchor(view):
    """Evidence for pressing Escape, never a mouse target."""
    if not view.pc or view.dark or view.transition or screens.overlay(view):
        return None
    if view.scene == "mailbox" and (
        view.find("mail_empty") or view.single("mail_all", bottom=0.8)
    ):
        return screens.at(view, "邮件|邮箱", 89, 43)
    if view.scene in {"signin", "event_list"} and (view.find("sign") or event_rows(view)):
        header = pc_events.header(view)
        if header and view.event_name == "fortnight":
            # OCR alternates between including and excluding the icon next
            # to 城中大事. The event title stays fixed in the content pane.
            return screens.at(view, "十四日推演", 1144, 157) or header
        return header
    if view.scene in {"guide", "training", "tutorial"} and view.guide_header:
        return screens.at(view, "待办事项", 97, 32)
    if view.scene in {"warrant_book", "warrant_log", "warrant_preview"}:
        return screens.at(view, "侦探行令", 97, 32)


def _estate_icons(view, image):
    """Match the building crest and the blue assistance medallion together."""
    import numpy as np

    from .vision import Hit

    def gold(rgb):
        r, g, b = rgb
        return (r > 145) & (g > 122) & (r - b > 23) & (g - b > 12)

    # Tall gold pillars, a peaked roof and a dark opening between the pillars.
    crest = gold(np.asarray(image.crop((33, 26, 64, 62)), dtype=np.int16).transpose(2, 0, 1))
    if not (.22 < crest.mean() < .45 and crest[9:32, 3:8].mean() > .40
            and crest[9:32, 23:28].mean() > .40 and crest[5:17, 13:18].mean() > .40
            and crest[23:30, 7:10].mean() < .28):
        return
    r, g, b = np.asarray(image.crop((1203, 83, 1255, 125)), dtype=np.int16).transpose(2, 0, 1)
    blue = (b > 48) & (b - r > 26) & (b - g > 12) & (r < 75)
    if blue[11:41, :45].mean() < .40 or blue[17:32, 36:45].mean() < .55:
        return
    view.hits.append(Hit("城市地产", (33, 26, 31, 36), icon="estate_crest"))
    # A running assignment has the same blue background but a grey symbol
    # and no red notification. A red pixel elsewhere is never sufficient.
    hand = gold((r, g, b))[22:42, 11:36]
    dot = ((r > 165) & (r - g > 78) & (r - b > 75))[:17, 34:52]
    if .14 < hand.mean() < .46 and 32 <= dot.sum() <= 110:
        view.hits.append(Hit("协助完成", (1203, 87, 45, 45), icon="estate_assist_ready"))


def _estate_panel(view):
    # The phase text over the moving map is frequently absent in full-frame OCR.
    title = screens.at(view, "城市地产", 103, 42)
    if view.single("estate_crest"):
        return title or screens.at(view, "里程碑", 68, 178) or screens.at(
            view, r"当前可领取[*★]?|(?:[0-5]\d[:：])?[0-5]\d后可领取收益", 222, 75, 48, 10, .85
        )
    return title and (screens.at(view, "里程碑", 68, 178) or screens.at(view, "计划阶段", 639, 100))


def estate_header(view):
    return bool(_estate_panel(view) and not screens.overlay(view, estate=True))


def _estate_assistance_fields(view, read):
    from .vision import Hit

    badge = screens.at(view, r"\d(?:/\d)?", 1225, 139, 16, 10, .8)
    reminder = screens.assistance(view)
    if not reminder and not (badge and "/" in badge.text):
        # Check the entire hint before the modal filter sees “领取奖励”.
        box = (1035, 98, 159, 26)
        text = read(box).replace(",", "，")
        if (text in ("协助完成，可领取奖励", "协助完成可领取奖励")
                and text == read((1037, 99, 155, 24)).replace(",", "，")):
            old = screens.at(view, r"协助完成[，,]?可领取奖励", 1114, 111, 24, 10, .5)
            if old:
                view.hits.remove(old)
            reminder = Hit(text, box)
            view.hits.append(reminder)

    if badge and (not reminder or badge.score >= .94):
        return
    box = (1206, 126, 38, 24)
    text = read(box)
    if badge and text != badge.text:
        return
    if reminder:
        if text not in ("1", "2", "3") or text != read((1211, 127, 29, 23)):
            return
    elif text not in ("1/1", "2/2", "3/3") or text != read((1209, 127, 34, 22)):
        return
    if badge:
        view.hits.remove(badge)
    view.hits.append(Hit(text, box))


# Seven-digit totals can shift the OCR centre left to x=981. Keep the
# original right edge (1031), well clear of the neighbouring coin balance.
_ESTATE_BONDS = (1002, 40, 29)


def estate_fields(view, read, image=None, *, read_amount=None):
    """A separator can be misread as a decimal point, the small badge can be missed."""
    from .vision import Hit

    if view.transition or view.guard or view.dark or view.size != screens.BASE:
        return
    if image is not None:
        _estate_icons(view, image)
    if not _estate_panel(view):
        if not (screens.at(view, "计划阶段", 639, 100) and screens.at(view, "里程碑", 68, 178)):
            return
        box = (61, 28, 86, 28)
        if read(box) != "城市地产":
            return
        view.hits.append(Hit("城市地产", box))
    _estate_assistance_fields(view, read)
    if not estate_header(view):
        return
    ready = screens.at(view, r"当前可领取[*★]?", 242, 75, 20, 8, .8)
    if ready and ready.score < .92 and read((209, 64, 73, 22)) == "当前可领取":
        view.hits[view.hits.index(ready)] = Hit("当前可领取", ready.box)
    _estate_amount_fields(view, read_amount or read)


def _estate_amount_fields(view, read):
    from .vision import Hit

    def number(text):
        return text.replace(".", ",").replace("，", ",")

    for x, y, dx, box in (
        (122, 103, 26, (57, 89, 93, 28)), (265, 103, 19, (222, 89, 65, 28)),
        # Six-digit balances start just right of the currency icons. Both
        # crops must include the leading digit without clipping its left edge.
        (*_ESTATE_BONDS, (966, 28, 68, 25)), (1105, 40, 23, (1071, 28, 69, 25)),
    ):
        hits = [hit for hit in view.hits if not hit.icon
                and abs(hit.point[0] - x) <= dx and abs(hit.point[1] - y) <= 9]
        left, top, w, h = box
        if len(hits) == 1:
            old = hits[0]
            text = number(old.text)
            # Whole-frame OCR sometimes retains just the final three digits
            # at high confidence, both in the wallet and in uncollected income.
            tail = len(text) == 3 and text.isdigit()
            grouped = r"[1-9]\d{0,2}(?:,\d{3})+"
            if not tail and not re.fullmatch(grouped, text):
                continue
            if not tail and old.text == text and old.score >= (.94 if y == 40 else .87):
                continue
            # Crop inside the translucent income panel to exclude scenery.
            inset = 0 if y == 40 else 3
            label = number(read((left + 1, top + inset, w - 2, h - 3 - inset)))
            if not re.fullmatch(grouped, label):
                continue
            compatible = (label == text or (tail and label.endswith("," + text))
                          or (old.score < .94 and label[1:] == text[1:]))
            if compatible and label == number(read((left + 2, top + 1, w - 2, h - 4))):
                view.hits[view.hits.index(old)] = Hit(label, old.box)
            elif label != text:
                view.hits.remove(old)
        elif y == 40 and not hits:
            # A short wallet balance may be undetected. Keep the leading edge
            # of the number in both crops, changing only the vertical margin.
            label = read(box)
            if re.fullmatch(r"0|[1-9][0-9]{0,2}", label) and label == read((left, top + 2, w, h - 5)):
                view.hits.append(Hit(label, box))


def income(view):
    if not estate_header(view):
        return None
    bonds = screens.amount(view, *_ESTATE_BONDS)
    coins = screens.amount(view, 1105, 40, 23)
    ready = screens.at(view, r"当前可领取[*★]?", 242, 75, 20, 8, 0.92)
    cooldown = screens.value(
        view, r"(?:[0-5]\d[:：])?[0-5]\d后可领取收益", 214, 75, 40, 10, 0.85
    ).removesuffix("后可领取收益").replace("：", ":")
    if len(cooldown) == 2:
        cooldown = "00:" + cooldown
    if bonds is None or coins is None or bool(ready) == bool(cooldown):
        return None
    production = None
    if ready:
        left = screens.amount(view, 122, 103, 26)
        right = screens.amount(view, 265, 103, 19)
        if not (
            left
            and right
            and screens.at(view, r"\+\d+/分钟", 68, 132, 24, 9, 0.86)
            and screens.at(view, r"\+\d+/分钟", 248, 132, 24, 9, 0.86)
        ):
            return None
        production = left, right
    return screens.Income(
        bonds,
        coins,
        (156, 105) if ready else None,
        cooldown,
        production,
    )
