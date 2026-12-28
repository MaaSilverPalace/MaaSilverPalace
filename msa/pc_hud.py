"""Read PC key legends in the same normalized space as the daily and combat flows."""

import re
from functools import cache

from . import screens
from .viewport import PCFrame
from .vision import Hit

CHAT = r"(?i)(?:…|\.{3})?enter"
# For a navigation label paired with an independently read interaction key.
PROMPT_SCORE = .84
KEY_SUFFIX = r"[A-Za-z0-9]{0,10}"
_DIALOG = re.compile(r"提示|确定|返回登录|退出历练|重新挑战|消耗精力[：:]?\d*")
_PROMPT_BLOCKED = re.compile("购买|支付|补充|消耗|放弃|是否|确认|取消|重试|充值|花费|付费")


def indoor_sprint(view):
    """Both complete keyboard legends are visible in the office lobby."""
    return bool(
        screens.at(view, r"(?i)冲刺shift", 1210, 634, 32, 10, .90)
        and screens.at(view, r"(?i)缓行ctrl", 1214, 662, 32, 10, .90)
    )


def indoor_mouse(view):
    """Paired mouse captions, shifted one row down when sprint is hidden."""
    return any(
        screens.at(view, "抓取", 1223, grab_y, 22, 10, .92)
        and screens.at(view, "观察", 1223, look_y, 22, 10, .92)
        for grab_y, look_y in ((578, 606), (606, 635))
    )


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


def office_conflict(view):
    """A different, legible action cannot be overwritten by a small text crop."""
    for h in view.hits:
        if (h.icon or h.score < .92 or not 695 <= h.point[0] <= 772
                or not re.fullmatch(r"[\u4e00-\u9fff]{2,8}", h.text)):
            continue
        y = h.point[1]
        if abs(y - 350) <= 10 and "互动" not in h.text:
            return True
        if min(abs(y - 375), abs(y - 400)) <= 10 and "对话" not in h.text:
            return True
    return False


def office_rows(view):
    """The two lobby options stay aligned even when OCR joins an icon to a label."""
    interact = screens.at(view, "互动", 721, 350, 20, 8, PROMPT_SCORE)
    talk = screens.at(view, "对话", 721, 400, 20, 8, PROMPT_SCORE)
    return bool(interact and talk and abs(interact.point[0] - talk.point[0]) <= 22
                and abs(talk.point[1] - interact.point[1] - 50) <= 8)


def prompt_keys(view):
    return [h for h in view.hits if not h.icon and h.text.upper() == "F" and h.score >= .88
            and 595 <= h.point[0] <= 655 and 320 <= h.point[1] <= 425]


def office_key(view):
    """Never act while the F legend and the highlighted row disagree."""
    keys = prompt_keys(view)
    if len(keys) != 1 or office_conflict(view):
        return None
    focus = view.find("office_focus")
    if focus and (len(focus) != 1 or abs(focus[0].point[1] - keys[0].point[1]) > 10):
        return None
    return keys[0]


def world_anchor(view):
    """Accept either the expanded shortcut bar or the compact movement HUD."""
    if (
        not view.pc
        or view.size != screens.BASE
        or view.dark
        or view.transition
        or view.in_menu
        or screens.overlay(view)
        or screens.unexpected_charge(view)
        or view.find("battle_exit")
        or any(
            screens.GOAL.fullmatch(h.text)
            or screens.CLOCK.fullmatch(h.text)
            or _DIALOG.fullmatch(h.text)
            for h in view.hits
            if not h.icon and h.score >= 0.60
        )
    ):
        return None
    # The panel itself is sufficient when its two rows, border and key agree.
    # This works with either toolbar layout even if all corner text is lost.
    focus = view.single("office_focus")
    if focus and office_rows(view) and office_key(view):
        return focus
    if compass := view.single("world_map"):
        return compass
    if gate := view.single("gate_landmark"):
        return gate
    # Accept both the joined and split OCR forms of the key legends.
    wheel = screens.at(view, r"(?i)功能轮盘(?:tab)?", 1201, 690, 38, 11, 0.88)
    walk = screens.at(view, r"(?i)(?:缓行|奔跑)(?:ctrl)?", 1214, 662, 38, 11, 0.88)
    chat = screens.at(view, CHAT, 84, 687, 27, 13, 0.88)
    bar = screens.at(view, r"(?i)alt|esc", 1225, 68, 22, 12, 0.78)
    # Light paving washes out the mount and jump captions together. The
    # joined Shift/Ctrl keycaps and Alt must independently anchor their rows.
    faded = (bar and bar.score >= .90 and walk and walk.score >= .90
             and walk.text.lower().endswith("ctrl")
             and screens.at(view, r"(?i)[\u4e00-\u9fff]{1,2}shift", 1212, 634, 26, 9, .92)
             and screens.at(view, "观察", 1220, 550, 22, 9, .92))
    # Count rows, not the spelling of their keycaps. On pale paving,
    # Enter and Shift can both be garbled while the captions still match.
    moves = sum(
        bool(screens.at(view, name + KEY_SUFFIX, 1210, y, 40, 11,
                        .70 if (faded or chat and bar) and y in (578, 606) else .80))
        for name, y in (
            ("抓取", 522),
            ("观察", 550),
            ("召唤马匹", 578),
            ("跳跃", 606),
            ("冲刺", 634),
        )
    )
    # The expanded office bar moves Alt to the left of the shortcuts. On
    # reflective floors the entire lower-right block may be unreadable.
    shortcut = bar or screens.at(view, "(?i)alt", 722, 68, 18, 10, .88)
    if shortcut:
        expanded = sum(
            bool(screens.at(view, f"(?i)F{i}", x, 68, 14, 10, .82))
            for i, x in enumerate((889, 945, 1001), 1)
        ) >= 2
        if expanded and (chat or office_rows(view)):
            return shortcut
        if chat and office_rows(view) and (
            walk or wheel or indoor_mouse(view)
            or screens.at(view, r"(?i)(?:缓行)?ctrl", 1220, 662, 34, 10, .85)
        ):
            return shortcut
    if moves >= 2 and (chat or bar):
        outdoor = screens.at(view, "功能轮盘" + KEY_SUFFIX, 1201, 690, 38, 11, .84)
        movement = screens.at(view, "(?:缓行|奔跑)" + KEY_SUFFIX, 1214, 662, 38, 11, .84)
        if outdoor and movement or moves >= 3 and (outdoor or movement):
            return outdoor or movement

    # Against a glowing gate the captions can merge with their keycaps.
    # Require both distant anchors plus three independent caption/key rows.
    if (wheel and walk and chat and bar
            and screens.at(view, "(?i)Shift", 1225, 634, 17, 9, .85)
            and screens.at(view, "(?i)Ctrl", 1227, 662, 17, 9, .90)):
        if (screens.at(view, "(?i)Tab", 1226, 690, 17, 9, .90)
                and screens.at(view, "冲刺", 1196, 634, 16, 9, .90)):
            return wheel
        mount = screens.at(view, "召[\u4e00-\u9fff]马匹", 1203, 578, 16, 8, .70)
        if (screens.at(view, "观察", 1216, 550, 20, 9, .92)
                and screens.at(view, "(?i)V", 1235, 578, 10, 8, .60 if mount else .78)):
            return wheel

    # The F prompt survives glare on the courtyard. It can replace a faded
    # mount row when Alt and the joined sprint/walk captions are still clear.
    if (
        screens.at(view, "F", 630, 375, 12, 8, .88)
        and screens.at(view, "(?i)alt", 1225, 68, 22, 12, .90)
        and screens.at(view, "(?i)(?:冲刺)?shif?t", 1212, 634, 32, 10, .85)
        and (label := screens.at(view, "开启历练|领取奖励", 732, 375, 24, 11, PROMPT_SCORE))
        and prompt(view, label.text)
    ):
        if walk and walk.score >= .90 and walk.text.lower().endswith("ctrl"):
            return walk
        if wheel and (screens.at(view, "召唤马匹[Vv]", 1210, 578, 40, 10, .88)
                      or chat and screens.at(view, "(?i)缓行ctrl", 1214, 662, 38, 11, .80)):
            return wheel

    # Indoors the horse and jump actions disappear. In the café sprint is
    # hidden too. Require an intact pair of controls in the same layout.
    if wheel and walk and chat and bar:
        # On pale floors the mouse legend for 抓取 is illegible. The full
        # Shift and Ctrl captions next to 观察 identify this layout instead.
        if indoor_sprint(view) and screens.at(view, "观察", 1223, 606, 22, 10, .92):
            return wheel
        if indoor_mouse(view):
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
        x, y, width, height = anchor.box
        # The caption stays put while OCR joins or separates the keycap.
        # Compare just the label across frames, not the optional Tab suffix.
        if anchor.text.startswith("功能轮盘"):
            width = min(width, 54)
        view.hits.append(Hit("Esc", (x, y, width, height), anchor.score, "menu"))


def interaction(view, label):
    if view.pc and view.single("menu") and not view.in_menu:
        return prompt(view, label)


def prompt(view, label):
    """Match the highlighted field caption or a unique text and key pair."""
    if (
        not getattr(view, "pc", False)
        or view.dark or view.transition
        or view.guard
        or any(
            _DIALOG.fullmatch(h.text)
            or _PROMPT_BLOCKED.search(h.text)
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
        and h.score >= PROMPT_SCORE
        and 650 < h.point[0] < 1050
        and 235 < h.point[1] < 510
    ]
    visual = view.single("field_action")
    if visual and (visual.text != label or any(
        not h.icon and h.score >= PROMPT_SCORE and h.text != label
        and 696 < h.point[0] < 785 and abs(h.point[1] - 375) <= 12
        and re.fullmatch(r"[\u4e00-\u9fff]{2,}", h.text) for h in view.hits
    )):
        return None
    if len(hits) > 1 or not (hits or visual):
        return None
    if visual and hits and (abs(hits[0].point[0] - visual.point[0]) > 36
                            or abs(hits[0].point[1] - visual.point[1]) >= 15):
        return None
    # Overlay detection exempts only the exact OCR hit paired with this row.
    target = hits[0] if hits else visual
    x, y = target.point
    if any(not h.icon and h.score >= .88 and h.text.upper() != "F"
           and re.fullmatch("[A-Za-z0-9]{1,10}", h.text)
           and abs(h.point[0] - 630) <= 16 and abs(h.point[1] - y) < 15 for h in view.hits):
        return None
    prompts = [
        h
        for h in view.hits
        if h.text.upper() == "F"
        and h.score >= 0.88
        and 25 < x - h.point[0] < 180
        and abs(y - h.point[1]) < 15
    ]
    return target if len(prompts) == 1 or (visual and not prompts) else None


def completed_trial(view):
    """PC boss arenas can retain only the completed objective and the Esc legend."""
    return (
        view.pc and not view.guard and not view.dark and not view.transition
        and not view.in_menu and not screens.overlay(view)
        and not any(
            screens.WEEKLY_CLOCK.fullmatch(h.text) or screens.GOAL.fullmatch(h.text)
            or _DIALOG.fullmatch(h.text)
            or _PROMPT_BLOCKED.search(h.text)
            or re.search("挑战失败|战斗失败|点击|击败", h.text)
            for h in view.hits if not h.icon and h.score >= .60
        )
        # The checkmark may be merged into the left edge of the objective.
        # The white bloom can wash out this caption at arm's length. Require
        # an additional independent F + reward pair for the lower threshold.
        and (view.single("trial_complete") is not None or (
            screens.at(view, "历练完成", 74, 180, 14, 8,
                       .78 if screens.world_reward_label(view) else .85) is not None
            and screens.at(view, "(?i)esc", 46, 60, 8, 6, .70) is not None
        ))
    )


def weekly_goal(view, stage, text):
    """A weekly boss objective has no kill counter. Do not accept a normal wave."""
    match = re.fullmatch(r'击败[“"]([\u4e00-\u9fff·]{2,14})[”"]', text)
    if not match:
        return False
    if stage in ("", "永恒与瞬息"):
        return match[1] == "生与死"
    # The PC objective is legible even when the boss name above the HP bar fades.
    return stage == "告别与焚毁" and match[1] == "灰姑娘"


def _clear(view):
    return (
        view.pc and view.size == screens.BASE and not view.dark and not view.transition
        and not view.in_menu and not screens.overlay(view)
    )


def _controls(vision, image):
    from .combat import line

    # The mouse and Shift keycaps can bleed into either caption during effects.
    # Both words must be present in the same layout on this frame.
    for x in (40, 0):
        if not any(
            line(vision, image, (left + x, top, right + x, bottom)) == "化解"
            for left, top, right, bottom in (
                (1188, 385, 1222, 404), (1186, 386, 1220, 404), (1192, 385, 1222, 403)
            )
        ):
            continue
        if any(
            line(vision, image, (left + x, top, right + x, bottom)) == "闪避"
            for left, top, right, bottom in (
                (1165, 412, 1205, 433), (1167, 412, 1199, 432), (1169, 413, 1202, 432)
            )
        ):
            return True
    return False


def _objective(vision, image, expected_total=0, weekly_stage=None):
    from .combat import line

    if weekly_stage is not None:
        title = line(vision, image, (50, 167, 183, 194))
        return (0, 1) if weekly_goal(None, weekly_stage, title) else None
    readings = []
    for box in ((50, 167, 183, 194), (51, 168, 181, 191)):
        text = line(vision, image, box)
        if goal := screens.GOAL.fullmatch(text):
            return tuple(map(int, goal.groups()))
        if partial := re.fullmatch(r".{1,2}所有敌人[：:](\d{1,2}/[1-9]\d?)", text):
            readings.append(partial[1])
    # Skill effects wash out the first two characters. Narrow reads can
    # verify a known objective but must never establish a new total.
    if 0 < expected_total < 10 and readings:
        count = readings[0]
        kills, total = map(int, count.split("/"))
        if len(set(readings)) != 1 or total != expected_total:
            return None
        compact = line(vision, image, (79, 168, 172, 193), threshold=.90)
        if (kills < total and re.fullmatch(r"所有敌人[：:]" + count, compact)
                and line(vision, image, (144, 171, 170, 190), threshold=.90) == count):
            return kills, total
    if 0 < expected_total < 10:
        # The timer fades before the last objective. Confirm the exact
        # fraction on both strips before reporting a possible finish.
        done = f"{expected_total}/{expected_total}"
        if (all(value == done for value in readings)
                and re.fullmatch(r"所有敌人[：:]" + done,
                                 line(vision, image, (79, 168, 172, 193), threshold=.85))
                and line(vision, image, (144, 171, 170, 190), threshold=.95) == done
                and line(vision, image, (143, 168, 172, 193), threshold=.95) == done):
            return expected_total, expected_total
    title = line(vision, image, (51, 169, 143, 192))
    count = line(vision, image, (143, 169, 184, 191))
    if goal := screens.GOAL.fullmatch(title + count):
        return tuple(map(int, goal.groups()))


def _clock(vision, image, weekly=False):
    from .combat import line

    timer = screens.WEEKLY_CLOCK if weekly else screens.CLOCK
    for box in ((619, 108, 679, 129), (621, 110, 679, 128), (617, 109, 680, 129)):
        if clock := timer.fullmatch(line(vision, image, box)):
            return int(clock[1]) * 60 + int(clock[2])


def _health(vision, image):
    from .combat import line

    # The top and bottom edges of the bar can be read as an extra digit.
    # Read the digit strip first, widening only when it is inconclusive.
    previous = None
    for box in (
        (602, 665, 677, 675), (604, 665, 679, 676),
        (604, 662, 676, 679), (605, 663, 675, 678), (606, 663, 674, 677),
        (604, 664, 678, 677), (604, 665, 676, 678),
    ):
        hp = line(vision, image, box, threshold=0.84).replace("|", "/")
        if not screens.health(hp):
            continue
        if hp == previous:
            return hp
        if previous:
            return None
        previous = hp


def same_encounter(vision, image, view, progress, total, remaining, gap):
    """Allow bounded waiting only. Never carry an old HP or hit target forward."""
    if not (
        _clear(view) and 0 <= progress < total <= 30
        and screens.at(view, "(?i)esc", 46, 60, 8, 6, .70)
        and _objective(vision, image, total) == (progress, total)
    ):
        return False
    seconds = _clock(vision, image)
    return bool(
        seconds and 0 < seconds <= 300 and -1 <= remaining - seconds <= gap + 3
        and _health(vision, image)
    )


def arena_ended(vision, image, view):
    """Passive check only. A cut-in alone can hide every combat control."""
    if (not _clear(view) or view.guard or view.find("battle_exit")
            or not screens.at(view, "(?i)alt", 1225, 68, 22, 12, .82)
            or any(screens.health(h.text, allow_zero=True) or screens.CLOCK.fullmatch(h.text)
                   or h.text in ("化解", "闪避", "Esc", "战斗失败", "复苏", "重试")
                   for h in view.hits if not h.icon and h.score >= .60)):
        return False
    return not (_clock(vision, image) or _controls(vision, image) or _health(vision, image))


def boss_health_width(image):
    """Progress evidence only. Never infer a kill or authorize input from a bar."""
    import numpy as np

    if getattr(image, "size", None) != screens.BASE:
        return None
    # In a single-enemy PC arena the white health strip sits between two
    # fine rails. Check both rails and a contiguous fill, not general glare.
    bar = np.asarray(image.crop((448, 46, 832, 59)).convert("RGB"), dtype=np.int16)
    grey = bar.min(2)
    if (np.mean(grey[2] > grey[0] + 25) < .65
            or np.mean(grey[10] > grey[12] + 15) < .55):
        return None
    lit = (grey[4:9] > 171).sum(0) >= 4
    width = int(lit.sum())
    if (width < 8 or not lit[:width-3].all() or lit[width+3:].any()
            or (width < 371 and (bar[4:9, width+4:].max(2) < 145).mean() < .84)):
        return None
    return width


def visible_timer(image):
    """Brightness gate for observation only. It cannot authorize input."""
    import numpy as np

    if image.size != screens.BASE:
        return False
    # A modal dims the timer. Require separate bright strokes spanning at
    # least two character widths in the 54 px clock, not a glint or a flash.
    timer = np.asarray(image.crop((622, 112, 676, 125)).convert("L"))
    strokes = np.flatnonzero((timer >= 210).sum(axis=0) >= 2)
    return len(strokes) >= 4 and strokes[-1] - strokes[0] >= 14 and np.diff(strokes).max() >= 2


def _frame_reader(vision, image):
    # A full scene scan may follow a failed local check on this same capture.
    # Cache even inconclusive readings, never across screenshots.
    @cache
    def read(probe, *args):
        return probe(vision, image, *args)

    return read


def _live_hud(vision, image, expected_total, read=None, *, weekly=False, stage=""):
    """Check the active PC arena before paying for a full scene read."""
    from .combat import Hud, line

    if (weekly and (expected_total != 1 or not stage)) or not visible_timer(image):
        return None
    read = read or _frame_reader(vision, image)
    seconds = read(_clock, weekly)
    if not seconds or seconds > (600 if weekly else 300):
        return None
    if not any(line(vision, image, rect, threshold=.70).lower() == "esc"
               for rect in ((34, 54, 63, 70), (32, 54, 64, 70))):
        return None
    goal = read(_objective, expected_total, stage if weekly else None)
    if not goal:
        return None
    kills, total = goal
    if not (0 <= kills < total <= 30 and expected_total in (0, total)):
        return None
    if read(_controls) and (hp := read(_health)):
        return Hud(kills, seconds, (640, 360), hp, total)


def scan(vision, image, expected_total, *, weekly=False, stage="", view_out=None):
    """PC overlays use a smaller, centred HP bar and a split objective.

    When ``view_out`` is a dict it receives the full-screen ``View`` already
    read for this frame, so callers can classify the same frame without a
    second full-screen recognition.
    """
    read = _frame_reader(vision, image)
    if view_out is not None and (hud := _live_hud(
            vision, image, expected_total, read, weekly=weekly, stage=stage)):
        return hud
    if isinstance(image, PCFrame):
        image = image.full()
    view = vision.read(image)
    if view_out is not None:
        view_out["view"] = view
    from .combat import Hud

    if not _clear(view):
        return None
    if not read(_controls):
        return battle(view, expected_total=expected_total, weekly=weekly, stage=stage)
    goal = read(_objective, expected_total, stage if weekly else None)
    if not goal:
        if weekly:
            return battle(view, expected_total=expected_total, weekly=True, stage=stage)
        return None
    kills, total = goal
    if not (0 < total <= 30 and kills <= total and expected_total in (0, total)):
        return None
    seconds = read(_clock, weekly)
    if seconds is None:
        # The PC timer vanishes before the objective fades. This observation
        # cannot establish a new encounter or authorize any combat input.
        if expected_total == total == kills:
            return Hud(kills, total=total)
        return None
    if 0 < seconds <= (600 if weekly else 300) and (hp := read(_health)):
        return Hud(kills, seconds, (640, 360), hp, total)
    return None


def battle(view, *, expected_total=0, weekly=False, stage=""):
    from .combat import Hud

    if not _clear(view):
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
        if 400 < x < 850 and y > 570 and screens.health(h.text):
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
