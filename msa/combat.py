"""Budgeted drills, from entry to reward reconciliation."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, replace
from datetime import datetime

from . import energy, farming, game_day, pc_hud, pc_weekly, profiling, rewards, roles
from . import screens as s
from .combat_hud import Controls, mascot_attack, read_controls
from .dungeons import GROUPS, energy_cost
from .flow import GUIDE_PAGES, Manual
from .ledger import Ledger, exclusive, needs_review
from .party import Party
from .practice import LANDMARKS, local_view
from .rotation import WAIT, Rotation
from .states import State, identify
from .viewport import upscaled_from
from .vision import USER, as_bgr

BUTTONS = ("battle_exit", "battle_attack")


class Defeated(Manual):
    """Verified end of a lost run. Never start another round automatically."""


def read(runner):
    view = runner.vision.read(runner.device.screenshot())
    runner.report(identify(view))
    return view


def line(vision, image, box, *, threshold=0.85):
    from maa.pipeline import JOCR, JRecognitionType

    hits = vision.recognize(
        JRecognitionType.OCR,
        JOCR(only_rec=True, threshold=threshold),
        as_bgr(image.crop(box)),
    )
    return (
        re.sub(r"\s+", "", hits[0].text)
        if len(hits) == 1 and hits[0].score >= threshold
        else ""
    )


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
    )
    # Like a standard attack, the mascot can be present with both other
    # buttons cooling down. Still require exit, shield, dash, objective,
    # clock and HP. Role-specific actions need separate positive checks.
    if standard or mascot_attack(image):
        return True
    controls = read_controls(image)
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
        meter = line(vision, crop, (0, 0, *crop.size))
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
    if line(vision, fraction, (124, 5, 152, 24), threshold=0.95) != f"{total}/{total}":
        return False
    if line(vision, white, (0, 0, *white.size)) == f"击败所有敌人：{total}/{total}":
        return True
    label = image.crop((95, 214, 254, 240)).convert("L")
    for floor, gain in ((128, 4.8), (90, 4)):
        contrasted = label.point(lambda p, f=floor, g=gain: (p - f) * g)
        if (
            line(vision, contrasted, (0, 0, *label.size))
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
    for box in boxes:
        life = line(vision, image, box)
        hp = re.fullmatch(r"(\d{1,4})/([1-9]\d{2,3})", life)
        if not hp or int(hp[1]) > int(hp[2]):
            continue
        if not small or life in seen:
            return life
        seen.add(life)
    return seen.pop() if len(seen) == 1 else ""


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
    text = line(vision, image, (96, 213, 264, 243))
    m = s.GOAL.fullmatch(text)
    if not m:
        wider = line(vision, image, (85, 205, 278, 250))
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
                trimmed = s.GOAL.fullmatch(line(vision, image, (96, 213, 250, 243)))
                if trimmed and trimmed.groups() == trailing.groups():
                    return int(trimmed[1]), int(trimmed[2])
            # A narrow read can recover a missing slash but could truncate
            # double digits. Require exactly the same two digits in the wide ROI.
            if fading_finish(vision, image, text, expected_total):
                return expected_total, expected_total
            if not missing and not upscaled_from(image):
                return None
            compact = line(vision, image, (93, 212, 254, 240))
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
        narrow = s.GOAL.fullmatch(line(vision, image, (93, 212, 254, 240)))
        if (
            not narrow
            or int(narrow[1]) != kills
            or int(narrow[2]) > 30
            or line(vision, image, (214, 214, 250, 239)) != f"{narrow[1]}/{narrow[2]}"
        ):
            return None
        total = int(narrow[2])
    return kills, total


def countdown(vision, image, weekly=False):
    pattern = s.WEEKLY_CLOCK if weekly else s.CLOCK
    clock = pattern.search(line(vision, image, (582, 132, 709, 160)))
    if not clock:
        clock = pattern.fullmatch(line(vision, image, (598, 133, 699, 158)))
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
    view = local_view(vision, image, BUTTONS)
    exit_icon = mark(view, "battle_exit")
    attack = mark(view, "battle_attack")
    alternate = not (exit_icon and attack) and alternate_controls(
        image, verified_exit=bool(exit_icon)
    )
    if not exit_icon and not alternate and not weekly and expected_total in (0,1):
        # Against the Harpy the gold door blends into the arena sky.
        # Verify a live boss name, controls, objective, timer and HP instead.
        alternate = alternate_controls(image, verified_exit=True) and (
            line(vision, image, (596, 25, 687, 49)) in {"鹰身女妖","鷹身女妖"}
            or line(vision, image, (592, 21, 693, 53)) in {"鹰身女妖","鷹身女妖"}
        )
    if not exit_icon and not alternate:
        return None
    if weekly:
        if not re.fullmatch(
            r'击败[“"]生与死[”"]', line(vision, image, (96, 213, 214, 242))
        ):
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
    def button(fr):
        if (
            fr.guard
            or identify(fr).key != "battle_assist"
            or not s.at(fr, "模式切[换換]", 273, 181)
            or not s.at(
                fr,
                r"是否开启辅助化解[？?]即使暂不开启，后续也可在设置中自行更改",
                640,
                347,
                30,
                10,
                0.93,
            )
            or not s.at(fr, "确认", 782, 515, 12, 9)
        ):
            return None
        return s.at(fr, "取消", 495, 515, 12, 9, 0.95)

    if not button(view):
        raise Manual("战斗设置提示未核实，请手动处理")
    runner.wait(0.18)
    cancel = button(read(runner))
    if not cancel:
        raise Manual("战斗设置提示已变化，未操作")
    runner.wait(0)
    runner.device.tap(*cancel.point)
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
        and current.attack == earlier.attack
        and current.kills == earlier.kills
        and current.total == earlier.total
        and 0 <= earlier.seconds - current.seconds <= 2
        and current.hp.partition("/")[2] == earlier.hp.partition("/")[2]
        and living_hud(earlier)
        and living_hud(current)
    )


def fight(runner, settings):
    start = runner.clock()
    last_seen = last_change = start
    last_full = start
    next_frame = start
    prev = -1
    pending_jump = None
    finishing = False
    restored = None
    rollback = False
    last_confirmed = None
    loading = 0
    runner.battle_total = 0
    runner.weekly_arena = False
    runner.weekly_offer_id = None
    weekly = s.GROUP_BY_NAME.get(runner.battle_name) == "cases"
    remaining = 601 if weekly else 301
    cancelled = False
    tutorials = set()
    squad_started = False
    counts = {"普攻": 0, "技能": 0, "绝技": 0}
    rotation = Rotation(settings.mode)
    active_since = None
    last_role = ""
    party = Party()
    pc = getattr(runner.device, "is_pc", False) is True
    if settings.mode == "basic":
        runner.log("实战普攻 · 仅短按普攻。自动蓄力可选「角色蓄力」或「多角色轮换」")
    else:
        guidance = (
            "仅短按"
            if settings.mode == "skills"
            else f"按角色蓄力 {settings.burst_ms} 毫秒"
        )
        runner.log("角色识别 · " + "、".join(roles.supported_names(pc)) + " · " + guidance)
        runner.log("战斗优先级 · 技能 → 绝技 → 技能 → 普攻，资源不足时跳过")
    input_limit = max(300, settings.seconds * 2)
    profiling.combat_reset()
    while (
        runner.clock() - start < settings.seconds and sum(counts.values()) < input_limit
    ):
        runner.wait(max(0, next_frame - runner.clock()))
        tick = runner.clock()
        profiling.combat_frame_mark(
            tick, backend=getattr(runner.vision, "backend", "")
        )
        image = runner.device.screenshot()
        view_out = {} if pc else None
        hud = scan(
            runner.vision,
            image,
            weekly=weekly,
            expected_total=runner.battle_total,
            previous=prev,
            **({"stage": runner.battle_name} if weekly and pc else {}),
            view_out=view_out,
        )
        frame_view = view_out.get("view") if view_out is not None else None
        now = runner.clock()
        if now - start >= settings.seconds:
            break
        if hud and runner.battle_total and runner.battle_total != hud.total:
            hud = None
        if hud:
            runner.battle_total = hud.total
        fading = bool(pc and hud and hud.kills == hud.total and not hud.seconds)
        if fading and not finishing:
            finishing = True
            rotation.interrupt()
            party.interrupt()
            next_frame = now + 0.09
            continue
        finishing = fading
        if hud and hud.kills == hud.total:
            runner.report(
                State(
                    "battle_finished",
                    runner.battle_name + " · 已击败全部敌人",
                    "wait",
                    f"{hud.total}/{hud.total}",
                )
            )
            profiling.combat_flush(backend=getattr(runner.vision, "backend", ""))
            return counts
        gap = now - last_seen
        # A long animation can outlast the normal 10 s timeout. Only
        # recent, independent proof of this same fight allows more waiting.
        grace = last_confirmed is not None and now - last_confirmed <= 4
        if gap > (42 if prev < 0 or (pc and weekly) else 18 if grace else 10):
            detail = f" · 上次击败 {prev}/{runner.battle_total}" if prev >= 0 else ""
            raise Manual(f"战斗标志持续消失{detail}，已停止操作，不重新进本")
        if (
            not weekly
            and prev >= 0
            and now - last_change
            > (
                100
                if runner.battle_total <= 2
                else 60
                if runner.battle_total - prev == 1
                else 48
                if pc and settings.mode == "party"
                else 28
            )
        ):
            raise Manual(f"击败数停在 {prev}/{runner.battle_total}，已停止操作")
        if not hud or now - tick > 0.8:
            party.interrupt()
            rotation.interrupt()
            pending_jump = None
            restored = None
            if now - last_seen >= 0.65 and now - last_full >= 0.85:
                profiling.bump("combat.recheck_branch")
                if frame_view is not None:
                    # pc_hud.scan already read this exact frame. Reuse that
                    # View for anomaly classification only; never for input.
                    fr = frame_view
                    profiling.bump("combat.full_read_reused")
                else:
                    fr = runner.vision.read(image)
                state = identify(fr)
                last_full = runner.clock()
                if (pc and prev < 0 and state.key == "item_received"
                        and getattr(runner, "refill_result_pending", False) is True):
                    runner.report(state)
                    energy.dismiss_refill_result(runner, fr)
                    last_seen = runner.clock()
                    continue
                if prev < 0 and state.key == "world_loading" and state.progress:
                    # A slow transfer can last longer than the normal HUD
                    # timeout. Only advancing, positively recognised loading
                    # frames extend it. Keep the overall session limit.
                    percent = float(state.progress.rstrip("%"))
                    if loading < percent <= 100:
                        loading = percent
                        last_seen = runner.clock()
                    runner.report(state)
                    continue
                if (
                    weekly
                    and pc
                    and prev >= 0
                    and runner.battle_total == 1
                    and pc_hud.completed_trial(fr)
                ):
                    runner.wait(.25)
                    if pc_hud.completed_trial(read(runner)):
                        runner.weekly_arena = True
                        runner.report(State("weekly_complete", "历练完成，正在定位周奖励", "wait"))
                        profiling.combat_flush(backend=getattr(runner.vision, "backend", ""))
                        return counts
                    continue
                if (
                    weekly
                    and prev >= 0
                    and state.key in ("weekly_claim", "battle_success")
                ):
                    runner.report(state)
                    profiling.combat_flush(backend=getattr(runner.vision, "backend", ""))
                    return counts
                if (
                    state.key == "battle_goal"
                    and runner.battle_total
                    and s.goal_meter(fr) == (runner.battle_total, runner.battle_total)
                ):
                    runner.report(state)
                    profiling.combat_flush(backend=getattr(runner.vision, "backend", ""))
                    return counts
                if state.key == "battle_defeat":
                    # The title fades in before the four labels and the
                    # no-cost exit. Never act on the title by itself.
                    runner.report(state)
                    if s.defeat(fr) or weekly and s.weekly_exit(fr):
                        raise Defeated("战斗失败")
                    if now - last_seen < 8 and not s.overlay(fr):
                        runner.wait(.3)
                        continue
                    raise Manual("战斗结束，未确认免费复苏按钮")
                if state.key == "battle_squad" and not squad_started and prev < 0:
                    from .combat_nav import stable_tap

                    runner.report(state)
                    stable_tap(runner, fr, s.squad_button, "沿用当前队伍开始战斗")
                    squad_started = True
                    last_seen = runner.clock()
                    continue
                if state.key == "battle_tip":
                    from .combat_nav import stable_tap

                    step = s.tip_step(fr)
                    if not step or step in tutorials:
                        raise Manual("战斗教学未正常翻页，未重复点击")
                    runner.report(state)

                    def verified_tip(v, expected=step):
                        return s.combat_tip(v) if s.tip_step(v) == expected else None

                    stable_tap(runner, fr, verified_tip, "战斗教学 · " + step)
                    tutorials.add(step)
                    last_change = last_seen = runner.clock()
                    continue
                if state.key == "battle_assist" and not cancelled:
                    runner.report(state)
                    cancel_assist(runner, fr)
                    cancelled = True
                    last_seen = runner.clock()
                elif (
                    state.key == "home" and not weekly and prev >= 0 and not rollback
                    and not s.overlay(fr)
                    and not any(h.text in ("开启历练", "领取奖励", "对话", "咖啡工坊", "F")
                                for h in fr.hits)
                ):
                    # One stray world view can interrupt a live HUD. Keep the
                    # original timeout and require the same two-frame recovery
                    # as a contradictory counter. A second home stops input.
                    rollback = True
                    runner.report(State("battle_wait", "疑似离开战斗，暂停输入并复核", "wait"))
                elif state.key not in (
                    "unknown",
                    "battle_hud",
                    "battle_goal",
                    "black",
                    "world_loading",
                    "battle_stage",
                ):
                    runner.report(state)
                    raise Manual(state.summary + "，已停止战斗输入")
                elif (
                    not weekly
                    and prev >= 0
                    and gap >= 4
                    and same_encounter(
                        runner.vision,
                        image,
                        fr,
                        prev,
                        runner.battle_total,
                        remaining,
                        gap,
                    )
                ):
                    last_confirmed = now
                    runner.report(
                        State(
                            "battle_recover",
                            "本局仍在进行，等待战斗按钮恢复",
                            "wait",
                            f"{prev}/{runner.battle_total}",
                            "暂停输入",
                        )
                    )
                elif now - last_seen > 1.0:
                    runner.report(
                        State(
                            "battle_wait",
                            "等待战斗画面稳定",
                            "wait",
                            f"{prev}/{runner.battle_total}" if prev >= 0 else "",
                        )
                    )
            runner.wait(0.08)
            continue
        if hud.kills < prev or hud.seconds > remaining + 1:
            if weekly or rollback or not living_hud(hud):
                raise Manual("战斗进度或倒计时回退，停止输入")
            # Discard an isolated contradictory read. Do not replace the
            # previous trusted progress or the clock with these values.
            rollback = True
            pending_jump = restored = None
            party.interrupt()
            rotation.interrupt()
            runner.log(
                f"暂停输入，复核击败数和倒计时 · {prev}/{hud.total}、{remaining} 秒"
                f" → {hud.kills}/{hud.total}、{hud.seconds} 秒"
            )
            runner.wait(0.12)
            continue
        recovering = not weekly and prev >= 0 and (gap >= 4 or rollback)
        if recovering:
            if not restored_pair(restored, hud, now):
                # Kills can advance while a cut-in hides the controls. A
                # fresh full HUD may extend the bounded wait, never a tap.
                if living_hud(hud) and 0 <= remaining - hud.seconds <= gap + 3:
                    last_confirmed = now
                restored = (hud, now)
                runner.report(
                    State(
                        "battle_recheck",
                        "正在复核本局进度和生命",
                        "wait",
                        f"{hud.kills}/{hud.total}",
                    )
                )
                runner.wait(0.12)
                continue
            if remaining - hud.seconds > gap + 3:
                raise Manual("恢复时倒计时变化异常，停止输入")
            # Retain per-character cooldowns, clear stale switch attempts and
            # combos. Restart with a basic attack, never the last requested move.
            party = Party(last_switch=now - active_since, next_slot=party.next_slot)
            rotation.interrupt()
            rollback = False
            last_role = ""
            runner.log(f"本局已恢复 · 核对两帧后继续 · 中断 {gap:.1f} 秒")
        restored = last_confirmed = None
        # A damage number over the counter can make both crops read 6/7
        # for a single frame at 0/7. Never advance on a lone multi-kill jump.
        if (
            prev >= 0
            and not recovering
            and hud.kills > prev + 1
            and not (
                pending_jump
                and pending_jump[0] <= hud.kills
                and now - pending_jump[1] <= 1.5
            )
        ):
            pending_jump = (hud.kills, now)
            party.interrupt()
            rotation.interrupt()
            runner.report(
                State(
                    "battle_wait", "正在复核击败数变化", "wait", f"{prev}/{hud.total}"
                )
            )
            runner.wait(0.08)
            continue
        pending_jump = None
        last_seen = now
        if hud.kills > prev:
            last_change = now
            prev = hud.kills
            runner.log(
                f"{runner.battle_name} · 已击败 {prev}/{hud.total} · 剩余 {hud.seconds} 秒"
            )
        remaining = hud.seconds
        runner.report(
            State(
                "battle_active",
                runner.battle_name + " · " + runner.battle_tier,
                "wait",
                f"{prev}/{hud.total}",
                "生命 " + hud.hp if hud.hp else "",
                f"剩余 {remaining} 秒",
            )
        )
        # Do not charge the initial loading screen against the first rotation.
        if active_since is None:
            active_since = now
        elapsed = now - active_since
        status = party.observe(hud.hp, elapsed)
        if status == "timeout":
            raise Manual("未能确认下一名角色上场，已停止战斗输入")
        if status == "wait":
            rotation.interrupt()
            runner.report(State("battle_switch", "等待下一名角色上场", "wait"))
            runner.wait(0.16)
            continue
        if status == "changed":
            rotation.interrupt()
            last_role = ""
            runner.log("已识别新上场角色 · 生命 " + hud.hp + " · 重新判断技能")
        if settings.mode == "basic":
            controls = Controls()
        elif pc:
            from .combat_hud import pc_controls

            controls = pc_controls(image)
        else:
            controls = read_controls(image)
        if settings.mode != "basic" and controls.role == rotation.previous.role:
            label = controls.role or "未匹配手法，保留普攻"
            if label != last_role:
                last_role = label
                runner.log("战斗角色 · " + last_role)
        switch = (
            party.candidate(image, hud.hp, elapsed, reactor=controls.reactor, pc=pc)
            if settings.mode == "party"
            else None
        )
        urgent = bool(switch and int(hud.hp.split("/")[0]) * 10 <= party.maximum * 3)
        move = rotation.choose(controls, elapsed, hud.seconds, switch, urgent, kills=prev)
        if move == WAIT:
            next_frame = runner.clock() + 0.1
            continue
        name, point = move.name, move.point or hud.attack
        runner.wait(0)
        frame_age = runner.clock() - tick
        profiling.combat_input_gate(
            frame_age, backend=getattr(runner.vision, "backend", "")
        )
        if frame_age > 0.8 or runner.clock() - start >= settings.seconds:
            party.interrupt()
            rotation.interrupt()
            continue
        duration = settings.burst_ms if move.hold else settings.hold_ms
        if pc:
            runner.device.combat_action(move, duration)
        elif move.hold:
            runner.device.gesture(*point, *point, duration)
        else:
            runner.device.short_press(*point, settings.hold_ms)
        rotation.sent(move, controls, elapsed, hud.seconds)
        if name == "切换角色":
            party.sent(switch, elapsed)
            reason = (
                "低生命"
                if urgent
                else ("反应釜高亮" if controls.reactor else "定时轮换")
            )
            target = f"{switch} 号位" if pc else f"第 {1 if switch == 157 else 2} 名候补"
            runner.log(f"{reason} · 尝试切换到{target} · 当前生命 {hud.hp}")
        elif move.reason:
            detail = f" {duration} 毫秒" if move.hold else ""
            runner.log(f"{controls.role} · {move.reason} · 已发送{name}{detail}")
        counts[name] = counts.get(name, 0) + 1
        if pc and name == "普攻" and (counts[name] == 1 or counts[name] % 20 == 0):
            runner.log(f"本局已发送普攻 {counts[name]} 次 · 击败 {prev}/{hud.total}")
        # Leave time for the charged skill to resolve before a tap or swap.
        recovery = 0.7 if name == "技能长按" else 0.06
        interval = settings.interval_ms / 1000
        if pc and controls.role == roles.CINDER and name == "普攻":
            interval = max(interval, .65)
        next_frame = max(tick + interval, runner.clock() + recovery)
    profiling.combat_flush(backend=getattr(runner.vision, "backend", ""))
    raise Manual("已到本局操作上限，停止战斗输入")


def stage(runner):
    view = read(runner)
    hit = s.entrance(view, runner.battle_tier, runner.battle_name)
    have = s.energy(view)
    if not hit or identify(view).key != "battle_stage" or not have:
        raise Manual(f"未确认「{runner.battle_name}」的难度、标价和精力")
    if energy_cost(runner.battle_name) == 60:
        left = s.weekly_left(view)
        if left == 0:
            raise farming.LimitReached("本周可收取奖励次数已用完，未进本")
        if runner.weekly_left is not None and runner.weekly_left != left:
            raise Manual("本周奖励次数发生变化，未进本")
        runner.weekly_left = left
    current, maximum = map(int, have.split("/"))
    if current < 0 or maximum != 240 or current > maximum:
        raise Manual("精力不足或读数异常，不进入、不补充")
    return hit.point, have


def _recent(row):
    try:
        now = datetime.now()
        paid = datetime.fromisoformat(row.get("claim_at", row["at"]))
        recorded = datetime.fromisoformat(row["at"])
        return paid <= recorded <= now and (now - paid).total_seconds() <= 180
    except (ValueError, TypeError, KeyError):
        return False


def _same_day(row):
    submitted = datetime.fromisoformat(row.get("claim_at", row["at"]))
    now = datetime.now()
    return submitted <= now and game_day.start(submitted) == game_day.start(now)


def archive(book, row):
    if not row.get("claim") or (row.get("matched") is not False and _same_day(row)):
        raise Manual("请先核对上次结算，未归档")
    book.save(row, "expired", "手动归档 · 领奖扣费未核实，保留原周期限制")


def reconcile(runner, book, row, first=None):
    weekly = row["before"].get("weekly")
    claimed = row.get("claim")
    if claimed and not _same_day(row):
        raise Manual("领奖时间异常或已跨游戏日，无法用当前余额核实旧扣费")

    def check(view=None):
        if view is None:
            view = read(runner)
        if (
            view.guard
            or s.overlay(view)
            or view.scene not in ("training", "battle_stage")
            or runner.last_state.mode == "wait"
        ):
            raise Manual("请打开历练目录或难度页核对精力")
        if weekly is not None and (
            s.GROUP_BY_NAME.get(s.stage_name(view)) != "cases"
            or s.stage_name(view) != row["task"]["name"].rpartition("·")[0] or s.weekly_left(view) is None
        ):
            raise Manual("请打开对应重案回顾难度页，同时核对周奖励次数和精力")
        return s.energy(view), s.weekly_left(view) if weekly is not None else None

    after, left = check(first)
    before = row["before"]["have"]
    runner.wait(0.28)
    later = check()
    if (
        (weekly is None or getattr(runner.device, "is_pc", False) is True)
        and row.get("receipt")
        and claimed
        and after
        and later[0]
    ):
        # The directory can still show the pre-claim balance on its first
        # render. Observe only. Never return to the prompt or resubmit here.
        stale = energy.balance(before)
        for _ in range(4):
            if ((after, left) == later and energy.balance(after) < stale
                    and (weekly is None or weekly == left + 1)):
                break
            if energy.balance(later[0]) > stale + 1:
                break
            after, left = later
            runner.wait(0.4)
            later = check()
            if not later[0]:
                break
    if (
        not after
        or (after, left) != later
        or after.split("/")[1] != before.split("/")[1]
    ):
        raise Manual("精力读数不稳定，未更新记录")
    delta = int(before.split("/")[0]) - int(after.split("/")[0])
    cost = row["before"]["cost"]
    if (
        weekly is None
        and claimed
        and row.get("receipt")
        and delta in (-1, 0)
        and _recent(row)
    ):
        # Preserve the verified receipt and its original timestamp. A cached
        # balance must not close the entry or permit another submission.
        raise Manual(
            "已确认结算，精力扣减尚未显示。不会再次领奖"
        )
    matched = bool(
        row.get("receipt") is True
        and claimed
        and rewards.COST.get(claimed) == cost
        and (claimed == "weekly") == (weekly is not None)
        and cost - 1 <= delta <= cost
    )
    if weekly is not None:
        matched = matched and claimed == "weekly" and weekly == left + 1
    note = "结算已核实" if matched else "仅核对余额，未确认领奖"
    if weekly is not None:
        note += f" · 周奖励 {weekly} → {left}"
    state = "complete"
    if claimed and not matched:
        state = "verified" if row.get("receipt") else "pending"
        note += " · 扣费待复核"
    book.save(
        row,
        state,
        f"{note} · {before} → {after}",
        after={"have": after, **({"weekly": left} if weekly is not None else {})},
        matched=matched,
    )
    if claimed and not matched:
        raise Manual(
            "已记录余额，奖励或扣费仍待核实。可在历练目录或难度页再次核对，不会重新领奖"
        )
    if weekly is not None and not claimed and weekly != left:
        raise Manual("周奖励次数发生变化，未确认结算，已停止")
    return after


def once(runner, settings, root):
    from .combat_nav import locate

    runner.refill_result_pending = False
    if getattr(runner.vision, "pc", False) is True:
        orb_stage = getattr(runner, "expected_name", None) in pc_weekly.ORB_STAGES
        if not runner.serial or (not orb_stage and "battle_prize" not in runner.vision.templates):
            raise Manual("请先在 PC 识别调试中校准历练奖励标记")
    elif not runner.serial or not all(
        k in runner.vision.templates for k in (*BUTTONS, "battle_prize")
    ):
        raise Manual("请先校准场内退出、普攻和奖励标记")
    with exclusive(root):
        book = Ledger(runner.serial, runner.emit, root)
        previous = book.latest("battle")
        if previous and needs_review(previous):
            if previous.get("claim") or previous.get("receipt"):
                raise Manual("本次已提交领奖，未重复执行")
            book.end_interrupted({"battle"})
        old = book.latest("refill")
        if old and old["state"] in ("pending", "verified"):
            raise Manual("本次已提交稳定剂使用请求，不重复使用")
        # A second window may have settled a fight since the start of this queue.
        daily_stage = getattr(runner, "daily_stage", None)
        if daily_stage is not None:
            from . import daily

            daily.authorize(runner, settings, book)
            queue = None
            runner.battle_name = daily_stage
        elif getattr(runner, "single_stage", None) is not None:
            from . import daily

            daily.authorize_single(runner, settings, book)
            queue = None
            runner.battle_name = runner.single_stage
        else:
            queue = farming.read_plan(book, runner.farm_revision)
            runner.battle_name = next(iter(queue)) if queue else s.DRILL
        if getattr(runner, "expected_name", runner.battle_name) != runner.battle_name:
            raise Manual("计划进度已变化，未改打其他副本")
        if queue:
            target = queue[runner.battle_name]
            if target.apply(settings) != settings:
                raise Manual("副本难度或策略已变化，请重新确认")
            runner.log(f"刷本计划 · {runner.battle_name}还可完成 {target.remaining} 局")
        weekly = energy_cost(runner.battle_name) == 60
        runner.weekly_left = None
        if weekly:
            if not getattr(runner, "allow_weekly", False):
                raise Manual("本次未确认使用周奖励次数，未进入重案回顾")
            if runner.battle_budget < 60:
                raise energy.Insufficient("重案回顾需要 60 精力，剩余预算不足")
            settings = replace(settings, reward="double")  # 周本补充门槛也是 60 点
        locate(runner, settings.tier, settings=settings)
        pt, have = stage(runner)
        runner.wait(0.26)
        fresh, balance = stage(runner)
        if fresh == pt and energy.gained_one(have, balance):
            runner.log("进本前精力增加 1 点，重新确认难度和余额")
            have = balance
            runner.wait(0.26)
            fresh, balance = stage(runner)
        if balance != have or max(abs(x - y) for x, y in zip(pt, fresh)) > 5:
            raise Manual("难度页或精力发生变化，未进本")
        remaining = getattr(runner, "battle_budget", energy.budget(settings))
        if energy.may_restore(runner, settings, energy.balance(have), remaining):
            have = energy.restore(runner, book, have, settings)
            fresh, balance = stage(runner)
            if balance != have or max(abs(x - y) for x, y in zip(pt, fresh)) > 5:
                raise Manual("补充后入场位置或精力未核实，未进本")
        selected = energy.choose(settings, energy.balance(have), remaining, weekly)
        if selected is None:
            raise energy.Insufficient(
                f"精力 {have} · 预留 {settings.reserve} · {energy.budget_label(settings, remaining)}，不足一局，未进入"
            )
        cost = rewards.COST[selected]
        runner.same_next = bool(
            getattr(runner, "same_next", False)
            and energy.choose(
                settings, energy.balance(have) - cost, remaining - cost, weekly
            )
        )
        settings = replace(settings, reward=selected)
        if weekly:
            # A refill may have been authorized at the gate. It is never
            # authorized on the weekly payout dialog.
            settings = replace(settings, refill=False, refill_limit=1)
        runner.round_cost = cost
        task = s.battle_task(runner.battle_tier, runner.battle_name)
        runner.log(
            f"{task['name']} · 精力 {have} · 本局{rewards.LABEL[selected]} {cost} 点"
        )
        row = book.preview(
            "battle",
            task,
            {
                "item": task["name"],
                "have": have,
                "cost": cost,
                **({"weekly": runner.weekly_left} if weekly else {}),
            },
            f"{task['name']} · 精力 {have} · 预计领奖消耗 {cost} · 限一次",
            asdict(settings),
            replay=True,
        )
        runner.wait(0)
        if daily_stage is not None:
            daily.same_day(runner)
        row = book.boundary(row, runner, fresh, "单次进入历练，禁止重复提交")
        runner.report(
            State("battle_start", "等待历练倒计时", "wait", amount="精力 " + have)
        )
        return finish_round(runner, book, row, settings)


def finish_round(runner, book, row, settings):
    from .combat_nav import follow

    task = row["task"]
    selected = settings.reward
    if (
        row["state"] != "pending"
        or row.get("claim")
        or book.latest("battle") != row
        or task != s.battle_task(runner.battle_tier, runner.battle_name)
        or row["before"]["cost"] != rewards.COST[selected]
    ):
        raise Manual("进场记录不匹配，未操作")
    try:
        counts = fight(runner, settings)
    except Defeated:
        book.save(row, "failed", "战斗失败，未领奖", defeated=True)
        exit_defeat(runner)
        raise Defeated(f"{task['name']} · 战斗失败，未领奖") from None
    progress = f"{runner.battle_total}/{runner.battle_total}"
    note = (
        task["name"]
        + " · 击败 "
        + progress
        + " · "
        + " · ".join(f"{k} {n}" for k, n in counts.items() if n)
    )
    row = book.save(
        row, "verified", note + " · 正在定位奖励", progress=progress, inputs=counts
    )
    if selected != "weekly":
        follow(runner)
    elif getattr(runner, "weekly_arena", False) and pc_weekly.approach(runner):
        runner.weekly_offer_id = row["id"]
    pending = rewards.submit(runner, book, row, settings)
    receipt = rewards.finish(runner, book, pending)
    cost = pending["before"]["cost"]
    message = f"{note} · 已领{rewards.LABEL[selected]} · 消耗 {cost} 精力"
    if getattr(runner.device, "is_pc", False) is True:
        # On PC, verify the debit before the next round can pick another target.
        after = return_to_balance(runner, book, receipt, same_stage=runner.same_next)
        return message + f" · 余额 {after}", after
    # The result screen, not another trip to the stage menu, ends this run.
    # The remaining amount only estimates whether another run is possible.
    # once() always checks the live balance and reserve before entering.
    estimate = max(0, energy.balance(pending["before"]["have"]) - cost)
    book.save(receipt, "complete", message, settlement="result")
    return message, f"{estimate}/240"


def return_to_balance(runner, book, receipt, *, same_stage=False):
    from .combat_nav import open_gate, select_stage, stable_tap, training, wait_for

    view = wait_for(
        runner, {"home", "menu", "growth", *GUIDE_PAGES, *GROUPS, "battle_stage"}, 55
    )
    if receipt.get("claim") == "weekly":
        name = receipt["task"]["name"].rpartition("·")[0]
        if name != runner.battle_name or s.GROUP_BY_NAME.get(name) != "cases":
            raise Manual("重案回顾记录不符，未继续挑战")
        if view.scene != "battle_stage":
            # The two weekly cards open the balance page without entering combat.
            original = runner.task
            try:
                runner.task = "battle_balance"
                page = view if view.scene == "training" else training(runner)
                view = select_stage(runner, page, name)
            finally:
                runner.task = original
        return reconcile(runner, book, receipt, view)
    # The results screen does not show the remaining energy. For a repeat,
    # read it on the local difficulty page and leave that page open.
    if same_stage and view.pc:
        # The city HUD appears before the F legend on the first few frames.
        for _ in range(4):
            if view.scene != "home" or open_gate(view) or s.overlay(view):
                break
            runner.wait(.32)
            view = read(runner)
        if view.guard or s.overlay(view):
            raise Manual("返回沙漏时出现弹窗，未继续挑战")
    if same_stage and open_gate(view):
        stable_tap(runner, view, open_gate, "原地开启历练")
        view = wait_for(runner, {"battle_stage"}, 15)
    if same_stage and view.scene == "battle_stage":
        if s.stage_name(view) != runner.battle_name:
            raise Manual("原地入口与本局副本不符，未继续挑战")
        runner.log(f"同关连刷 · 已回到「{runner.battle_name}」难度页")
        return reconcile(runner, book, receipt, view)
    if view.scene in ("battle_stage", "training"):
        return reconcile(runner, book, receipt, view)
    # Opening the guide for the post-run balance is a distinct navigation.
    original = runner.task
    try:
        runner.task = "battle_balance"
        if runner.last_state.key != "battle_stage":
            training(runner)
    finally:
        runner.task = original
    return reconcile(runner, book, receipt)


def review(runner, book, row, token):
    """An explicit receipt review never enters, chooses a tier or submits a claim."""
    view = read(runner)
    # The results fade can precede both the exit button and the item text.
    deadline = runner.clock() + 6
    while (
        runner.last_state.key in ("unknown", "black", "world_loading")
        and runner.clock() < deadline
    ):
        runner.wait(0.45)
        view = read(runner)
    if view.scene in ("training", "battle_stage"):
        return reconcile(runner, book, row, view)
    if row.get("matched") is False:
        raise Manual("上次扣费未核实，请打开历练目录或难度页，仅核对余额")
    # The process can end after the two loot reads and before the exit tap,
    # or after leaving the result but before the balance is visible. Only a
    # current, explicitly selected receipt may trigger either navigation.
    saved = row["state"] == "verified" and row.get("receipt") is True
    single = (
        token
        and token == row["id"]
        and book.serial == runner.serial
        and book.latest("battle") == row
        and row.get("claim") == "single"
        and row["before"].get("cost") == 30
        and row["before"].get("weekly") is None
        and row.get("options", {}).get("reward") == "single"
        and _recent(row)
        and re.fullmatch(r"([1-9]\d?)/\1", row.get("progress", ""))
    )
    if runner.last_state.key != "battle_success":
        if (
            single
            and saved
            and runner.last_state.mode == "ready"
            and view.scene in ("home", "guide", "tutorial")
            and not s.overlay(view)
            and not view.dark
        ):
            runner.log("已有单倍结算凭据 · 仅前往历练目录核对余额")
            return return_to_balance(runner, book, row)
        raise Manual("请打开历练目录或难度页核对精力")
    if (
        not single
        or not (
            (row["state"] == "pending" and not row.get("receipt"))
            or (saved and row.get("loot"))
        )
        or not s.victory(view)
        or any(h.text == "双倍" for h in view.hits)
    ):
        raise Manual("未确认对应的单倍结算，请手动退出历练并在历练目录核对余额")
    runner.log("核对上次单倍结算 · 仅在掉落清单一致后退出历练并复查余额")
    receipt = rewards.finish(runner, book, row, review=True)
    return return_to_balance(runner, book, receipt)


def exit_defeat(runner):
    from .combat_nav import stable_tap, wait_for

    weekly = energy_cost(runner.battle_name) == 60
    stable_tap(
        runner,
        read(runner),
        s.weekly_exit if weekly else s.defeat,
        "退出重案回顾" if weekly else "复苏并返回城市",
    )
    return wait_for(runner, {"home", "menu", "battle_stage", "growth", *GROUPS}, 55)


def validate(settings, intent):
    from .practice import Practice

    if not isinstance(settings, Practice) or settings.mode not in (
        "basic",
        "skills",
        "burst",
        "party",
    ):
        raise ValueError("自动战斗需要实战策略")
    Practice.parse(asdict(settings))
    if energy.budget(settings) < energy.minimum(settings):
        raise ValueError("请核对预留和消耗上限，无法领取一局奖励")
    if intent != settings.fight_intent:
        raise ValueError("本次战斗的奖励档位尚未确认")


def run_battles(runner, settings, root=USER):
    single = getattr(runner, "single_stage", None)
    try:
        book = Ledger(runner.serial, runner.emit, root)
        if single is not None:
            farming.stage_allowance(book, runner.farm_revision, single)
            targets = None
        else:
            targets = farming.read_plan(book, runner.farm_revision)
    except farming.LimitReached as exc:
        return "quota", str(exc)
    queue = {name: goal.remaining for name, goal in (targets or {}).items()}
    route = [single] if single is not None else farming.sequence(queue, settings.rounds)
    approved = getattr(runner, "farm_targets", None)
    if (
        route
        and hasattr(runner, "farm_targets")
        and approved is None
        and not getattr(runner, "accept_saved_plan", False)
        and any(name != s.DRILL for name in route)
    ):
        raise Manual("请重新打开新版助手并确认刷本顺序")
    if approved is not None and approved != route:
        raise Manual("刷本计划或进度已变更，请重新确认")
    if route:
        settings = replace(settings, rounds=len(route))
    unit = energy.minimum(settings)
    start = energy.budget(settings, sum(energy_cost(name) == 60 for name in route))
    runner.battle_budget = start
    limit = min(settings.rounds, start // unit)
    last = ""
    for number in range(1, limit + 1):
        runner.wait(0)
        runner.round_number = number
        runner.expected_name = route[number - 1] if route else s.DRILL
        runner.repeat_stage = number > 1 and runner.expected_name == runner.battle_name
        runner.same_next = number < limit and (
            not route or route[number] == runner.expected_name
        )
        current_settings = (
            targets[runner.expected_name].apply(settings) if targets else settings
        )
        runner.round_cost = 0
        runner.emit(
            "task",
            task="battle",
            status="running",
            message=(
                f"{runner.expected_name} · {s.TIERS[current_settings.tier]}"
                f" · {energy.budget_label(current_settings, runner.battle_budget)}"
            ),
        )
        try:
            last, after = once(runner, current_settings, root)
        except Defeated as exc:
            return "failed", f"{exc} · 已停止后续战斗"
        except farming.LimitReached as exc:
            return (
                "done" if number > 1 else "quota"
            ), f"已完成 {number - 1} 局 · {exc}"
        except energy.Insufficient as exc:
            return (
                "done" if number > 1 else "limited"
            ), f"已完成 {number - 1} 局 · {exc}"
        price = runner.round_cost
        if price not in (30, 60) or price > runner.battle_budget:
            raise Manual("未核实本局标价，停止下一局")
        runner.battle_budget -= price
        runner.log(last)
        if number == limit:
            break
        if (
            route
            and route[number] != runner.battle_name
            and getattr(runner, "last_state", None)
            and runner.last_state.key == "battle_stage"
        ):
            from .combat_nav import close_difficulty

            close_difficulty(runner)
        current = energy.balance(after)
        if runner.battle_budget < unit:
            return (
                "done",
                f"已完成 {number} 局 · 消耗 {start - runner.battle_budget} 精力，已达预算上限",
            )
        if not energy.choose(
            settings, current, runner.battle_budget
        ) and not energy.may_restore(runner, settings, current, runner.battle_budget):
            return "done", f"已完成 {number} 局 · 预计剩余精力 {after}，已达到预留限制"
    return (
        "done",
        f"已完成 {limit} 局 · 合计 {start - runner.battle_budget} 精力 · {last}",
    )


def location_tier(runner, settings, root):
    """Only an explicit, current plan can replace a different open PC difficulty."""
    queue = farming.read_plan(Ledger(runner.serial, runner.emit, root), runner.farm_revision)
    runner.expected_name = next(iter(queue)) if queue else None
    runner.battle_name = runner.expected_name or s.DRILL
    runner.repeat_stage = False
    if queue:
        settings = queue[runner.battle_name].apply(settings)
    return settings.tier


def operate(runner, settings, intent, root=USER):
    if settings.mode not in ("basic", "skills", "burst", "party"):
        raise Manual("请先选择实战策略")
    if intent in ("locate", "refill"):
        from .combat_nav import locate, refill

        if intent == "locate":
            return "done", locate(runner, location_tier(runner, settings, root))
        return "done", refill(runner)
    raise Manual("仅支持定位或补充预览")
