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


def is_title_logo(view):
    return bool(getattr(view, "pc", False) is True and (target := view.single("start"))
                and not target.icon and target.text == "白银之城")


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


def _world_fields(view, read):
    """Read small legends only with an independently visible world HUD."""
    from .vision import Hit

    if (
        view.guard or view.transition or screens.overlay(view)
        or not screens.at(view, r"(?i)功能轮盘(?:tab)?", 1201, 690, 38, 11, .88)
        or not screens.at(view, r"(?i)(?:缓行|奔跑)(?:ctrl)?", 1214, 662, 38, 11, .88)
    ):
        return
    if not screens.at(view, r"(?i)alt|esc", 1225, 68, 22, 12, .78):
        box = (1211, 61, 28, 16)
        if read(box) == read((1210, 62, 31, 15)) == "Alt":
            view.hits.append(Hit("Alt", box, .94))
    labels = ("咖啡工坊", "开启历练", "领取奖励", "解锁训练", "对话")
    present = [h for h in view.hits if not h.icon and h.text in labels
               and abs(h.point[0] - 732) <= 30 and abs(h.point[1] - 375) <= 12]
    if not present:
        rect = (705, 365, 60, 21)
        text = read(rect, .95)
        if text in ("咖啡工坊", "开启历练") and read((706, 367, 58, 18), .95) == text:
            view.hits.append(Hit(text, rect, .95))
        else:
            return
    if not any(h.text.upper() == "F" and h.score >= .88 for h in view.hits):
        key = (623, 368, 15, 16)
        if read(key) == read((622, 368, 16, 16)) == "F":
            view.hits.append(Hit("F", key, .94))


def enrich(view, image, read=None):
    from .vision import Hit

    if menu(view) and not view.find("mail") and envelope(image):
        view.hits.append(Hit("邮箱", (930, 208, 28, 19), 1, "mail"))
    if view.pc and view.size == screens.BASE and read:
        _world_fields(view, read)
    # The 18 px F key is frequently missed by full-frame OCR. Verify the
    # box, stem, both horizontal strokes and their dark negative space.
    if (
        view.pc
        and view.size == screens.BASE
        and not view.guard
        and not any(h.text.upper() == "F" for h in view.hits)
        and screens.at(view, "开启历练|领取奖励|解锁训练|咖啡工坊|对话", 732, 375, 15, 8, 0.95)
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


def estate_fields(view, read):
    """A separator can be misread as a decimal point, the small badge can be missed."""
    from .vision import Hit

    if not estate_header(view):
        return
    for x, y, dx, box in (
        (122, 103, 26, (57, 89, 93, 28)), (265, 103, 19, (222, 89, 65, 28)),
        (1008, 40, 23, (976, 28, 74, 25)), (1105, 40, 23, (1082, 28, 67, 25)),
    ):
        old = screens.at(view, r"[1-9]\d{0,2}(?:[.，]\d{3})+", x, y, dx, 9, .87)
        if old and screens.amount(view, x, y, dx) is None:
            label = old.text.replace(".", ",").replace("，", ",")
            left, top, w, h = box
            if read(box) == read((left + 2, top + 1, w - 3, h - 2)) == label:
                view.hits[view.hits.index(old)] = Hit(label, old.box)
    if not screens.at(view, r"\d(?:/\d)?", 1225, 139, 16, 10, .8):
        box = (1206, 126, 38, 24)
        text = read(box)
        if (text in ("1", "2", "3") and screens.assistance(view)
                and text == read((1211, 127, 29, 23))) or (text in ("1/1", "2/2", "3/3") and not screens.assistance(view)
              and text == read((1209, 127, 34, 22))):
            view.hits.append(Hit(text, box))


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
