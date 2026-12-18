"""PC keyboard/mouse menus. Coordinates are in the 720p recognition frame."""

from . import screens

# Only destinations with an independently verified arrival page are usable.
SHORTCUTS = {"events": "F1", "guide": "F2", "warrant": "L"}

ENTRIES = {
    "events": (300, 319),
    "guide": (371, 319),
    "estate": (902, 399),
    "warrant": (976, 319),
    "mail": (944, 217),
}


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
            bool(screens.at(view, label, x, y))
            for label, x, y in (
                ("城中大事", 300, 319),
                ("角色", 445, 319),
                ("背包", 372, 399),
                ("待办事项", 371, 319),
            )
        )
        >= 2
        and sum(
            bool(screens.at(view, label, x, y))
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
    if hit.score < 0.94 or abs(hit.point[0] - x) > 15 or abs(hit.point[1] - y) > 10:
        return None
    if key == "mail" and hit.icon != "mail":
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


def enrich(view, image):
    from .vision import Hit

    if menu(view) and not view.find("mail") and envelope(image):
        view.hits.append(Hit("邮箱", (930, 208, 28, 19), 1, "mail"))
    # The 18 px F key is frequently missed by full-frame OCR. Verify the
    # box, stem, both horizontal strokes and their dark negative space.
    if (
        view.pc
        and view.size == screens.BASE
        and not view.guard
        and not any(h.text.upper() == "F" for h in view.hits)
        and screens.at(view, "开启历练|领取奖励|解锁训练", 732, 375, 15, 8, 0.95)
    ):
        key = image.crop((619, 365, 641, 386)).convert("L")
        light = (
            (2, 6),
            (2, 13),
            (8, 2),
            (15, 2),
            (20, 9),
            (9, 7),
            (9, 11),
            (9, 14),
            (14, 6),
            (13, 10),
        )
        dark = ((5, 6), (5, 14), (12, 8), (13, 14), (16, 10), (17, 15))
        if all(key.getpixel(p) > 116 for p in light) and all(
            key.getpixel(p) < 85 for p in dark
        ):
            view.hits.append(Hit("F", (621, 367, 18, 18), 1))


def exit_anchor(view):
    """Evidence for pressing Escape, never a mouse target."""
    if not view.pc or view.dark or view.transition or screens.overlay(view):
        return None
    if view.scene == "mailbox" and (
        view.find("mail_empty") or view.single("mail_all", bottom=0.8)
    ):
        return screens.at(view, "邮件|邮箱", 89, 43)
    if view.scene in {"signin", "event_list"} and view.find("sign"):
        return screens.at(view, "城中大事", 86, 43)
    if view.scene in {"guide", "training", "tutorial"} and view.guide_header:
        return screens.at(view, "待办事项", 97, 32)
    if view.scene in {"warrant_book", "warrant_log", "warrant_preview"}:
        return screens.at(view, "侦探行令", 97, 32)


def estate_header(view):
    return bool(
        screens.at(view, "城市地产", 103, 42)
        and screens.at(view, "计划阶段", 639, 100)
        and screens.at(view, "里程碑", 68, 178)
        and not screens.overlay(view, estate=True)
    )


def income(view):
    if not estate_header(view):
        return None
    bonds = screens.amount(view, 1008, 40, 23)
    coins = screens.amount(view, 1105, 40, 23)
    ready = screens.at(view, r"当前可领取[*★]?", 242, 75, 20, 8, 0.92)
    cooldown = screens.value(
        view, r"[0-5]\d[:：][0-5]\d后可领取收益", 214, 75, 40, 10, 0.85
    )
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
        cooldown[:5].replace("：", ":"),
        production,
    )
