"""Read PC key legends in the same normalized space as the daily and combat flows."""

import re

from . import screens
from .vision import Hit


def hotkeys(view):
    return {
        h.text.upper()
        for h in view.hits
        if not h.icon
        and h.score >= 0.90
        and h.point[0] > 780
        and h.point[1] > 480
        and h.text.upper() in ("Q", "E", "R", "SPACE", "SHIFT")
    }


def world_anchor(view):
    """The city collapses the shortcut bar to Alt and hides the combat skills."""
    if (
        not view.pc
        or view.size != screens.BASE
        or view.dark
        or view.transition
        or view.in_menu
        or screens.overlay(view)
        or view.find("battle_exit")
        or any(
            screens.GOAL.fullmatch(h.text)
            or screens.CLOCK.fullmatch(h.text)
            or re.fullmatch("提示|确定|返回登录|退出历练|重新挑战", h.text)
            for h in view.hits
            if not h.icon and h.score >= 0.60
        )
    ):
        return None
    # Accept both the joined and split OCR forms of the key legends.
    wheel = screens.at(view, r"(?i)功能轮盘(?:tab)?", 1201, 690, 38, 11, 0.88)
    walk = screens.at(view, r"(?i)(?:缓行|奔跑)(?:ctrl)?", 1214, 662, 38, 11, 0.88)
    moves = sum(
        bool(screens.at(view, name, 1210, y, 40, 11, 0.88))
        for name, y in (
            ("抓取", 522),
            ("观察", 550),
            ("召唤马匹[Vv]?", 578),
            (r"(?i)跳跃(?:space)?", 606),
            (r"(?i)冲刺(?:shift)?", 634),
        )
    )
    chat = screens.at(view, r"(?i)(?:…|\.{3})?enter", 84, 687, 27, 13, 0.88)
    bar = screens.at(view, r"(?i)alt|esc", 1225, 68, 22, 12, 0.78)
    if (wheel or walk) and moves >= 3 and (chat or bar):
        return wheel or walk

    # Indoors the horse and jump actions disappear. In the café sprint is
    # hidden too. Require an intact pair of controls in the same layout.
    if wheel and walk and chat and bar:
        for grab_y, look_y in ((578, 606), (606, 635)):
            if screens.at(view, "抓取", 1223, grab_y, 22, 10, 0.92) and screens.at(
                view, "观察", 1223, look_y, 22, 10, 0.92
            ):
                return wheel

    # In the field the game may show the expanded shortcut and skill bars.
    if not {"E", "Q"} <= hotkeys(view):
        return None
    top = [h for h in view.hits if h.score >= 0.88 and not h.icon and h.point[1] < 135]
    shortcuts = {h.text for h in top if re.fullmatch(r"F[1-9]", h.text)}
    escape = [h for h in top if h.text.casefold() == "esc"]
    if len(escape) == 1 and (len(shortcuts) >= 2 or view.single("home_anchor")):
        return escape[0]
    return None


def enrich(view):
    if not view.find("menu") and (anchor := world_anchor(view)):
        # The box is evidence for a second frame. Opening this menu is a key
        # press and must never tap the hint itself.
        view.hits.append(Hit("Esc", anchor.box, anchor.score, "menu"))


def interaction(view, label):
    if view.pc and view.single("menu") and not view.in_menu:
        return prompt(view, label)


def prompt(view, label):
    """Identify the F legend without depending on the world classification."""
    if (
        not getattr(view, "pc", False)
        or view.guard
        or any(
            re.search("购买|支付|补充|消耗|放弃|是否|确认|取消|重试", h.text)
            for h in view.hits
            if not h.icon and h.score >= 0.6
        )
    ):
        return None
    hits = [
        h
        for h in view.hits
        if not h.icon
        and h.text == label
        and h.score >= 0.95
        and 650 < h.point[0] < 1050
        and 235 < h.point[1] < 510
    ]
    if len(hits) != 1:
        return None
    x, y = hits[0].point
    prompts = [
        h
        for h in view.hits
        if h.text.upper() == "F"
        and h.score >= 0.88
        and 25 < x - h.point[0] < 180
        and abs(y - h.point[1]) < 15
    ]
    return hits[0] if len(prompts) == 1 else None


def weekly_goal(view, stage, text):
    """A weekly boss objective has no kill counter. Do not accept a normal wave."""
    match = re.fullmatch(r'击败[“"]([\u4e00-\u9fff·]{2,14})[”"]', text)
    if not match:
        return False
    if stage in ("", "永恒与瞬息"):
        return match[1] == "生与死"
    # A second boss needs a matching, independently visible name on its HP bar.
    return bool(stage == "告别与焚毁" and match[1] != "生与死"
                and screens.at(view, re.escape(match[1]), 640, 40, 94, 26, .94))


def scan(vision, image, expected_total, *, weekly=False, stage=""):
    """PC overlays use a smaller, centred HP bar and a split objective."""
    from .combat import Hud, line

    view = vision.read(image)
    if not view.pc or view.guard or view.dark or screens.overlay(view) or view.in_menu:
        return None
    if not any(
        line(vision, image, (1188 + x, 385, 1222 + x, 404)) == "化解"
        and line(vision, image, (1165 + x, 412, 1205 + x, 433)) == "闪避"
        for x in (0, 40)
    ):
        return battle(view, expected_total=expected_total, weekly=weekly, stage=stage)
    text = line(vision, image, (50, 167, 183, 194))
    if weekly:
        if not weekly_goal(view, stage, text):
            return battle(view, expected_total=expected_total, weekly=True, stage=stage)
        kills, total = 0, 1
    else:
        goal = screens.GOAL.fullmatch(text)
        if not goal:
            title = line(vision, image, (51, 169, 143, 192))
            count = line(vision, image, (143, 169, 184, 191))
            goal = screens.GOAL.fullmatch(title + count)
        if not goal:
            return None
        kills, total = map(int, goal.groups())
    timer = screens.WEEKLY_CLOCK if weekly else screens.CLOCK
    clock = timer.fullmatch(line(vision, image, (619, 108, 679, 129)))
    if not clock:
        # The PC timer vanishes before the objective fades. This observation
        # cannot establish a new encounter or authorize any combat input.
        if 0 < expected_total == total == kills <= 30:
            return Hud(kills, total=total)
        return None
    seconds = int(clock[1]) * 60 + int(clock[2])
    if not (
        0 < total <= 30
        and kills <= total
        and expected_total in (0, total)
        and 0 < seconds <= (600 if weekly else 300)
    ):
        return None
    # The shield and the end of the bar can be mistaken for extra digits.
    # Never let an isolated OCR reading trigger a character change.
    values = set()
    for box in ((604, 662, 676, 679), (605, 663, 675, 678), (606, 663, 674, 677)):
        hp = line(vision, image, box, threshold=0.84).replace("|", "/")
        match = re.fullmatch(r"([1-9]\d{0,3})/([1-9]\d{2,3})", hp)
        if not match or int(match[1]) > int(match[2]):
            continue
        if hp in values:
            return Hud(kills, seconds, (640, 360), hp, total)
        values.add(hp)
    return None


def battle(view, *, expected_total=0, weekly=False, stage=""):
    from .combat import Hud

    if not view.pc or view.size != screens.BASE or view.dark or view.transition or screens.overlay(view) or view.in_menu:
        return None
    if not {"Q", "E"} <= hotkeys(view):
        return None
    objectives, clocks, health = [], [], []
    timer = screens.WEEKLY_CLOCK if weekly else screens.CLOCK
    for h in view.hits:
        if h.score < 0.90 or h.icon:
            continue
        x, y = h.point
        if x < 425 and 95 < y < 415:
            if weekly and weekly_goal(view, stage, h.text):
                objectives.append((0, 1))
            elif goal := screens.GOAL.fullmatch(h.text):
                if weekly:
                    return None
                objectives.append(tuple(map(int, goal.groups())))
        if (
            500 < x < 780
            and 25 < y < 190
            and (clock := timer.fullmatch(h.text))
        ):
            clocks.append(int(clock[1]) * 60 + int(clock[2]))
        if (
            400 < x < 850
            and y > 570
            and (hp := re.fullmatch(r"([1-9]\d{0,3})/([1-9]\d{2,3})", h.text))
            and int(hp[1]) <= int(hp[2])
        ):
            health.append(h.text)
    if len(objectives) != 1 or len(clocks) != 1 or len(health) != 1:
        return None
    kills, total = objectives[0]
    if (
        kills > total
        or total > 30
        or not 0 < clocks[0] <= (600 if weekly else 300)
        or expected_total
        and expected_total != total
    ):
        return None
    return Hud(kills, clocks[0], (640, 360), health[0], total)
