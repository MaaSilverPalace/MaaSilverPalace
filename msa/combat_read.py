"""Read-only combat HUD parsing and verification helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import pc_hud
from . import screens as s
from .combat_hud import mascot_attack
from .flow import Manual
from .practice import LANDMARKS
from .states import identify
from .ui_stability import near, stable_pair
from .viewport import upscaled_from

BUTTONS = ("battle_exit", "battle_attack")


def _line(*args, **kwargs):
    from . import combat

    return combat.line(*args, **kwargs)


def _local_view(*args, **kwargs):
    from . import combat

    return combat.local_view(*args, **kwargs)


def _read_controls(*args, **kwargs):
    from . import combat

    return combat.read_controls(*args, **kwargs)


def read(runner, image=None):
    if image is None:
        image = runner.device.screenshot()
    view = runner.vision.read(image)
    runner.report(identify(view))
    return view


def mark(view, key):
    h = view.single(key)
    if (
        h
        and h.score >= 0.90
        and max(abs(a - b) for a, b in zip(h.point, LANDMARKS[key])) <= 5
    ):
        return h.point
    return None


@dataclass(frozen=True)
class Hud:
    kills: int
    seconds: int = 0
    attack: tuple[int, int] | None = None
    hp: str = ""
    total: int = 10


def alternate_controls(image, *, verified_exit=False):
    """Characters can change the attack glyph. Check independent fixed HUD regions."""
    import numpy as np

    if image.size != s.BASE:
        return False

    def grid(x, y, size, gold=False):
        half = size // 2
        crop = np.asarray(
            image.crop((x - half, y - half, x + half, y + half)).convert("RGB"),
            dtype=np.int16,
        )
        if gold:
            r, g, b = crop.transpose(2, 0, 1)
            mask = (r > 200) & (g > 178) & (b < 208) & (r - b > 48) & (r - g < 38)
        else:
            mask = crop.min(2) > 212
        return mask.reshape(4, size // 4, 4, size // 4).sum((1, 3)).ravel()

    # A bright screen or a grey dialog must never count as a button. Compare
    # the lit quadrants and the negative space of all four symbols separately.
    door = grid(91, 50, 32, True)
    if not verified_exit and not (
        205 <= door.sum() <= 580
        and min(door[6], door[10]) >= 34
        and door[12] + door[13] < 26
        and door[15] < 34
    ):
        return False
    shield = grid(1143, 456, 64)
    if not (
        675 <= shield.sum() <= 1230
        and shield[6] > 136
        and shield[10] > 117
        and shield[5] < 66
        and shield[12] + shield[15] < 40
    ):
        return False
    dash = grid(1143, 611, 64)
    if not (
        585 <= dash.sum() <= 1100
        and dash[6] > 104
        and dash[9] > 55
        and dash[0] + dash[4] + dash[11] < 50
    ):
        return False
    skill = grid(*LANDMARKS["battle_attack"], 80)
    standard = bool(
        (
            370 <= skill.sum() <= 1270
            and min(skill[3], skill[6], skill[9]) > 52
            and skill[1] + skill[11] < 48
        )
        or (
            1700 <= skill.sum() <= 2750
            and min(skill[1], skill[2], skill[8], skill[12], skill[15]) > 83
            and min(skill[5], skill[9], skill[10]) > 195
            and skill[0] + skill[3] + skill[7] < 66
        )
        or (
            # Any other character or transformed attack icon: with exit, shield,
            # dash, objective, timer and HP all verified, accept a centered
            # non-saturated white glyph on the attack button.
            260 <= skill.sum() <= 3000
            and skill[5] + skill[6] + skill[9] + skill[10] >= 120
            and min(skill[0], skill[3], skill[12], skill[15]) < 160
        )
    )
    # Like a standard attack, the mascot can be present with both other
    # buttons cooling down. Still require exit, shield, dash, objective,
    # clock and HP. Role-specific actions need separate positive checks.
    if standard or mascot_attack(image):
        return True
    controls = _read_controls(image)
    return controls.skill and controls.heat_full and controls.attack_prompt


def small_goal(vision, image, text, compact):
    """Recover an active, single-digit meter. Never infer a slash or victory."""
    if not upscaled_from(image):
        return None
    missing = re.fullmatch(r"击败所有敌人[：:]?(\d+)", text)
    if missing and (len(missing[1]) != 2 or compact):
        return None

    if not compact and not missing:
        return None
    # Use the exact complete objective and the independently read fraction.
    # A second, tighter crop avoids the bright border of the enemy gauge.
    digits = missing[1] if missing else compact[1] + compact[2]
    for box in ((216, 216, 248, 236), (217, 217, 245, 236)):
        crop = image.crop(box).convert("L").point(lambda p: (p - 128) * 4.8)
        meter = _line(vision, crop, (0, 0, *crop.size))
        match = re.fullmatch(r"(\d)/([1-9])", meter)
        if match and match[1] + match[2] == digits and match[1] < match[2]:
            return compact or s.GOAL.fullmatch(text[: missing.start(1)] + meter)
    return None


def fading_finish(vision, image, text, total):
    """A fading last objective must independently confirm the known enemy total."""
    if not 1 <= total <= 9 or image.size != s.BASE:
        return False
    if not re.fullmatch(rf"击败所有敌人[：:]?{total}1?{total}", text):
        return False
    import numpy as np
    from PIL import Image

    # The game dims the full line after the final hit. Suppress coloured effects
    # and require the actual slash in both the fraction and the complete label.
    label = image.crop((93, 212, 254, 240)).convert("RGB")
    white = Image.fromarray(np.asarray(label).min(2))
    fraction = white.point(lambda p: (p - 135) * 4)
    if _line(vision, fraction, (124, 5, 152, 24), threshold=0.95) != f"{total}/{total}":
        return False
    if _line(vision, white, (0, 0, *white.size)) == f"击败所有敌人：{total}/{total}":
        return True
    label = image.crop((95, 214, 254, 240)).convert("L")
    for floor, gain in ((128, 4.8), (90, 4)):
        contrasted = label.point(lambda p, f=floor, g=gain: (p - f) * g)
        if (
            _line(vision, contrasted, (0, 0, *label.size))
            == f"击败所有敌人：{total}/{total}"
        ):
            return True
    return False


def health_text(vision, image, alternate):
    small = upscaled_from(image)
    if small:
        # The right bar border can become a trailing 1. Prefer a tight crop
        # and require agreement when two plausible readings differ.
        boxes = [
            (610, 650, 671, 668),
            (602, 650, 679, 669),
            (606, 653, 674, 666),
            (604, 652, 676, 668),
            (609, 653, 672, 666),
            (600, 651, 676, 668),
        ]
    else:
        boxes = [(600, 651, 676, 668), (604, 652, 676, 668)]
        if alternate:
            boxes.extend(
                [(606, 653, 674, 666), (602, 650, 679, 669), (609, 653, 672, 666)]
            )
    seen = set()
    single = ""
    for box in boxes:
        life = _line(vision, image, box)
        hp = s.health(life, allow_zero=True)
        if not hp:
            continue
        # A bar edge can look like a fifth digit. Confirm those across crops.
        if life in seen:
            if not small and hp[1] >= 10000 and life.endswith("1"):
                # The two normal boxes share their right edge. During a skill
                # animation both can read the same border stroke as a final 1.
                wide = _line(vision, image, (602, 650, 679, 669))
                if wide == life:
                    return life
                if (wide + "1" == life and s.health(wide, allow_zero=True)
                        and _line(vision, image, (602, 650, 672, 669)) == wide):
                    return wide
                return ""
            return life
        if hp[1] < 10000:
            if not small:
                return life
            single = life
        seen.add(life)
    return single if len(seen) == 1 else ""


def same_meter(image, text, compact, previous, total):
    """Verify unchanged progress when OCR drops the slash in both objective reads."""
    if not (
        0 <= previous < total <= 9
        and text == compact
        and re.fullmatch(rf"击败所有敌人[：:]?{previous}{total}", text)
        and upscaled_from(image)
    ):
        return False
    import numpy as np

    # Check the 16-pixel diagonal against both dark outlines. This fallback
    # cannot establish a total, advance progress, or signal the end of combat.
    patch = (
        np.asarray(image.crop((225, 219, 237, 235)).convert("RGB")).min(2).astype(int)
    )
    rows = np.arange(16)
    x = np.rint(7.55 - rows * 0.27).astype(int)
    ridge = patch[rows, x]
    contrast = ridge - np.maximum(patch[rows, x - 2], patch[rows, x + 2])
    lit = (ridge > 133) & (contrast > 30)
    return bool(
        lit.sum() >= 13
        and lit[:5].sum() >= 3
        and lit[-5:].sum() >= 3
        and ridge.mean() > 145
        and contrast.mean() > 65
    )


def objective(vision, image, previous, expected_total):
    # Tight crop keeps the red emblem out of OCR. Never guess digits in the goal.
    text = _line(vision, image, (96, 213, 264, 243))
    m = s.GOAL.fullmatch(text)
    if not m:
        wider = _line(vision, image, (85, 205, 278, 250))
        m = s.GOAL.search(wider)
        missing = re.fullmatch(r"击败所有敌人[：:]?(\d{2})", text)
        if (
            not m
            or m.start() > 1
            or m.end() != len(wider)
            or (missing and m[1] + m[2] != missing[1])
        ):
            # Bright arena architecture behind single-digit totals (e.g. 0/1)
            # can append a stray non-digit glyph on the right edge of wide ROIs.
            # Accept only when wide, tight, and compact ROIs agree on the exact
            # fraction and no trailing digits exist.
            trailing = re.fullmatch(r"击败所有敌人[：:]?(\d{1,2})/([1-9]\d?)[^\d\s]+", text)
            if (
                trailing
                and m
                and m.start() <= 1
                and m.groups() == trailing.groups()
                and not re.search(r"\d", wider[m.end() :])
            ):
                trimmed = s.GOAL.fullmatch(_line(vision, image, (96, 213, 250, 243)))
                if trimmed and trimmed.groups() == trailing.groups():
                    return int(trimmed[1]), int(trimmed[2])
            # A narrow read can recover a missing slash but could truncate
            # double digits. Require exactly the same two digits in the wide ROI.
            if fading_finish(vision, image, text, expected_total):
                return expected_total, expected_total
            if not missing and not upscaled_from(image):
                return None
            compact = _line(vision, image, (93, 212, 254, 240))
            if same_meter(image, text, compact, previous, expected_total):
                return previous, expected_total
            m = s.GOAL.fullmatch(compact)
            if not missing or not m or m[1] + m[2] != missing[1]:
                m = small_goal(vision, image, text, m)
                if not m:
                    return None
    kills, total = map(int, m.groups())
    if total > 30:
        # The enemy HP gauge can add a second 7 to 0/7 in the wide read.
        # Recheck the compact text area. Never truncate the number by hand.
        narrow = s.GOAL.fullmatch(_line(vision, image, (93, 212, 254, 240)))
        if (
            not narrow
            or int(narrow[1]) != kills
            or int(narrow[2]) > 30
            or _line(vision, image, (214, 214, 250, 239)) != f"{narrow[1]}/{narrow[2]}"
        ):
            return None
        total = int(narrow[2])
    return kills, total


def countdown(vision, image, weekly=False):
    pattern = s.WEEKLY_CLOCK if weekly else s.CLOCK
    clock = pattern.search(_line(vision, image, (582, 132, 709, 160)))
    if not clock:
        clock = pattern.fullmatch(_line(vision, image, (598, 133, 699, 158)))
    if clock:
        seconds = 60 * int(clock[1]) + int(clock[2])
        if 0 < seconds <= (600 if weekly else 300):
            return seconds
    return None


def scan(
    vision, image, weekly=False, *, expected_total=0, previous=-1, stage="", view_out=None
):
    if image.size != s.BASE:
        return None
    if getattr(vision, "pc", False) is True:
        from .pc_hud import scan as pc_scan

        return pc_scan(
            vision,
            image,
            expected_total,
            weekly=weekly,
            stage=stage,
            view_out=view_out,
        )
    view = _local_view(vision, image, BUTTONS)
    exit_icon = mark(view, "battle_exit")
    attack = mark(view, "battle_attack")
    alternate = not (exit_icon and attack) and alternate_controls(
        image, verified_exit=bool(exit_icon)
    )
    if not exit_icon and not alternate and not weekly and expected_total in (0,1):
        # Against the Harpy the gold door blends into the arena sky.
        # Verify a live boss name, controls, objective, timer and HP instead.
        alternate = alternate_controls(image, verified_exit=True) and (
            _line(vision, image, (596, 25, 687, 49)) in {"鹰身女妖","鷹身女妖"}
            or _line(vision, image, (592, 21, 693, 53)) in {"鹰身女妖","鷹身女妖"}
        )
    if not exit_icon and not alternate:
        return None
    if weekly:
        if not pc_hud.weekly_goal(view, stage, _line(vision, image, (96, 213, 214, 242))):
            return None
        kills, total = 0, 1
    else:
        goal = objective(vision, image, previous, expected_total)
        if not goal:
            return None
        kills, total = goal
    if kills > total:
        return None
    if kills == total:
        return Hud(kills, total=total)
    if not attack and not alternate:
        return None
    seconds = countdown(vision, image, weekly)
    if seconds is None:
        return None
    # With a nonstandard attack glyph require a valid health fraction. Retry
    # tighter crops if scaling merged the border or separator with a digit.
    valid_life = health_text(vision, image, alternate)
    if alternate and not valid_life:
        return None
    return Hud(kills, seconds, attack or LANDMARKS["battle_attack"], valid_life, total)


def cancel_assist(runner, view):
    # This prompt pauses the game. Only the twice-verified negative button is allowed.
    def observe(index):
        fr = read(runner) if index else view
        if (fr.pc != view.pc or fr.size != s.BASE or fr.guard
                or any(re.search("消耗|购买|支付|领取|补充|兑换|花费|付费", h.text)
                       for h in fr.hits if not h.icon)):
            raise Manual("战斗设置提示已变化，未操作")
        if fr.dark or fr.transition or not fr.hits:
            return None
        if (identify(fr).key != "battle_assist"
                or not s.at(fr, r"是否开启辅助化解[？?]即使暂不开启，后续也可在设置中自行更改",
                            640, 347, 30, 10, .93)):
            raise Manual("战斗设置提示未核实，请手动处理")
        if not s.at(fr, "模式切[换換]", 273, 181) or not s.at(fr, "确认", 782, 515, 12, 9):
            return None
        return s.at(fr, "取消", 495, 515, 12, 9, 0.95)

    pair = stable_pair(runner.wait, observe, lambda a, b: near(a.point, b.point, 5), interval=.18)
    if not pair:
        raise Manual("战斗设置提示未核实，请手动处理")
    runner.wait(0)
    runner.device.tap(*pair[1].point)
    runner.log("已取消辅助化解提示，保留原设置")


def same_encounter(vision, image, view, progress, total, remaining, gap):
    """Evidence for waiting only. Never use this read to issue an input."""
    if view.pc:
        return pc_hud.same_encounter(
            vision, image, view, progress, total, remaining, gap
        )
    if (
        view.scene not in {"battle_hud", "battle_goal"}
        or s.overlay(view)
        or not mark(view, "battle_exit")
    ):
        return False
    meter = s.goal_meter(view) or objective(vision, image, progress, total)
    if meter != (progress, total):
        return False
    left = countdown(vision, image)
    return (
        left is not None
        and -1 <= remaining - left <= gap + 3
        and bool(health_text(vision, image, True))
    )


def living_hud(hud):
    return bool(hud.attack and s.health(hud.hp))


def restored_pair(first, current, now):
    """Require two matching living HUDs after a long interruption."""
    if not first:
        return False
    earlier, when = first
    return (
        0 < now - when <= 1.5
        and living_hud(earlier)
        and living_hud(current)
        and near(current.attack, earlier.attack, 5)
        and current.kills == earlier.kills
        and current.total == earlier.total
        and 0 <= earlier.seconds - current.seconds <= 2
        and current.hp.partition("/")[2] == earlier.hp.partition("/")[2]
    )
