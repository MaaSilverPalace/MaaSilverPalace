"""Budgeted drills, from entry to reward reconciliation."""

from __future__ import annotations

import re
from contextlib import nullcontext
from dataclasses import asdict, replace

from . import energy, farming, pc_hud, pc_weekly, profiling, rewards, roles
from . import screens as s
from .combat_hud import Controls, read_controls
from .combat_modes import COMBAT_MODES
from .combat_read import (
    BUTTONS,
    Hud,
    alternate_controls,
    cancel_assist,
    countdown,
    fading_finish,
    health_text,
    living_hud,
    mark,
    objective,
    read,
    restored_pair,
    same_encounter,
    same_meter,
    scan,
    small_goal,
)
from .combat_settlement import (
    _recent,
    _same_day,
    archive,
    exit_defeat,
    location_tier,
    reconcile,
    return_to_balance,
    review,
)
from .dungeons import energy_cost
from .flow import Manual
from .ledger import Ledger, exclusive, needs_review
from .party import Party
from .practice import local_view
from .rotation import WAIT, Rotation
from .states import State, identify
from .ui_stability import near, stable_pair
from .viewport import PCFrame, ScreenDevice, StaleFrame
from .vision import USER, as_bgr

__all__ = [
    "BUTTONS",
    "Defeated",
    "Hud",
    "_recent",
    "_same_day",
    "alternate_controls",
    "archive",
    "cancel_assist",
    "check_stage_labels",
    "countdown",
    "exit_defeat",
    "fading_finish",
    "fight",
    "finish_round",
    "health_text",
    "line",
    "living_hud",
    "local_view",
    "location_tier",
    "mark",
    "objective",
    "once",
    "operate",
    "read",
    "reconcile",
    "restored_pair",
    "return_to_balance",
    "review",
    "run_battles",
    "same_encounter",
    "same_meter",
    "scan",
    "small_goal",
    "stage",
    "validate",
]


class Defeated(Manual):
    """Verified end of a lost run. Never start another round automatically."""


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


def fight(runner, settings):
    from .combat_nav import (
        REWARD_POLL,
        RewardSearch,
        confirm_field_reward,
        reward_field,
    )

    start = runner.clock()
    last_seen = last_change = start
    last_full = start
    next_frame = start
    next_input = start
    prev = -1
    pending_jump = None
    finish_total = None
    restored = None
    rollback = False
    last_confirmed = None
    loading = 0
    runner.battle_total = 0
    runner.reward_search = RewardSearch()
    can_search = False
    searching = False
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
    adaptive_pc = pc and settings.mode == "adaptive"
    if settings.mode == "basic":
        runner.log("实战普攻 · 仅短按普攻。自动蓄力可选「角色蓄力」「多角色轮换」或「角色适配」")
    else:
        guidance = (
            "仅短按"
            if settings.mode == "skills"
            else f"按角色蓄力 {settings.burst_ms} 毫秒"
        )
        runner.log("角色识别 · " + "、".join(roles.supported_names(pc)) + " · " + guidance)
        if settings.mode == "adaptive":
            runner.log("角色适配 · 按当前角色和资源选择连招，未匹配时仅短按普攻")
        else:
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
        # Once a supported role is on screen, the normal live HUD checks and
        # its meters all read crops. An inconclusive scan expands this frame.
        local_hud = adaptive_pc and not weekly and rotation.previous.role in roles.PC_ADAPTIVE
        image = runner.device.screenshot(pc_crops=True) if local_hud else runner.device.screenshot()
        feedback = rotation.feedback if local_hud else None
        sampled = None
        if feedback is not None:
            from .combat_hud import pc_controls

            # Inspect only the changing meter while waiting for a shot to land.
            # Even a perfect match must go around the loop for a new capture
            # and the normal target, clock, life, control and freshness checks.
            seen = runner.clock()
            if seen - tick <= .8 and pc_hud.visible_timer(image):
                sampled = pc_controls(image, adaptive=True)
                if finish_total is None and feedback.preview(sampled, seen - active_since):
                    next_frame = seen + .04
                    continue
        view_out = {} if pc else None
        hud = scan(
            runner.vision,
            image,
            weekly=weekly,
            expected_total=runner.battle_total,
            previous=prev,
            **({"stage": runner.battle_name} if weekly else {}),
            view_out=view_out,
        )
        frame_view = view_out.get("view") if view_out is not None else None
        now = runner.clock()
        if isinstance(image, PCFrame) and (not hud or frame_view is not None or now - tick > .8):
            image = image.full()
        if now - start >= settings.seconds:
            break
        if hud and runner.battle_total and runner.battle_total != hud.total:
            hud = None
        recheck = (searching or (pc and frame_view is not None and can_search and not hud)
                   or (now - last_seen >= .65 and now - last_full >= .85))
        # A full-screen objective and the narrow OCR crop are two ways to
        # read the same frame. Neither alone can end a fight.
        if (not hud and not weekly and runner.battle_total
                and (recheck or finish_total is not None)):
            if frame_view is None:
                frame_view = runner.vision.read(image)
            if (identify(frame_view).key == "battle_goal"
                    and s.goal_meter(frame_view) == (runner.battle_total, runner.battle_total)):
                hud = Hud(runner.battle_total, total=runner.battle_total)
                now = runner.clock()
        previous_finish, finish_total = finish_total, None
        if hud and hud.kills == hud.total:
            if now - tick > .8:
                hud = None
            elif previous_finish != hud.total:
                finish_total = hud.total
                if prev >= 0 and not weekly:
                    # A living HUD after this candidate needs a new pair.
                    rollback = True
                pending_jump = restored = None
                rotation.interrupt()
                party.interrupt()
                runner.reward_search.reset_pair()
                next_frame = now + .09
                continue
        if hud:
            if searching:
                runner.reward_search.reset_pair()
                searching = False
            runner.battle_total = hud.total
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
        if searching and gap >= 35:
            raise Manual("战斗控件消失后未能核实历练奖励，已停止移动，不会重开")
        if not searching and gap > (42 if prev < 0 or (pc and weekly) else 18 if grace or (pc and can_search) else 10):
            if prev >= 0:
                if isinstance(image, PCFrame):
                    image = image.full()
                fr = frame_view if frame_view is not None else runner.vision.read(image)
                state = identify(fr)
                if state.key == "battle_defeat":
                    runner.report(state)
                    if s.defeat(fr) or (weekly and s.weekly_exit(fr)):
                        raise Defeated("战斗失败")
            detail = f" · 上次击败 {prev}/{runner.battle_total}" if prev >= 0 else ""
            raise Manual(f"战斗标志持续消失{detail}，已停止操作，不重新进本")
        if (
            not weekly
            and not searching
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
            if recheck:
                profiling.bump("combat.recheck_branch")
                if frame_view is not None:
                    # Reuse the full observation for classification and passive
                    # reward checks. Approach always acquires a fresh pair.
                    fr = frame_view
                    profiling.bump("combat.full_read_reused")
                else:
                    fr = runner.vision.read(image)
                state = identify(fr)
                last_full = runner.clock()
                # Look for the field prompt or pin if the final count vanished.
                # A missing HUD on its own never completes a fight.
                ended = (pc and not weekly and can_search and not hud and frame_view is not None
                         and pc_hud.arena_ended(runner.vision, image, fr))
                if can_search and not hud and fr.pc == pc and (ended or reward_field(fr)):
                    confirmed = confirm_field_reward(
                        runner, image, fr, min(start + settings.seconds, last_seen + 35), gap=gap
                    )
                    if confirmed:
                        runner.weekly_arena = weekly
                        runner.report(State(
                            "battle_finished", runner.battle_name + " · 已核实战后奖励",
                            "wait", hint="尚未领取",
                        ))
                        profiling.combat_flush(backend=getattr(runner.vision, "backend", ""))
                        return counts
                    if confirmed is False or ended:
                        # Always route the next capture through scan() before
                        # another camera turn. A live HUD needs a fresh pair.
                        if not searching:
                            runner.report(State("battle_search", "战斗控件已消失，正在寻找历练奖励", "wait"))
                        searching = True
                        rollback = True
                        runner.wait(REWARD_POLL)
                        continue
                if searching:
                    runner.reward_search.reset_pair()
                    searching = False
                if state.key in ("battle_defeat", "battle_stage", "world_loading"):
                    can_search = False
                if (prev < 0 and state.key == "item_received"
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
        # PC weekly arenas have their own objective and orb, never a normal pin.
        can_search = not weekly or (not pc and getattr(runner, "allow_weekly", False))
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
        elif sampled is not None:
            # The very same capture has now passed the full HUD checks.
            controls = sampled
        elif pc:
            from .combat_hud import pc_controls

            controls = pc_controls(image, adaptive=True) if settings.mode == "adaptive" else pc_controls(image)
        else:
            controls = read_controls(image)
        if adaptive_pc:
            controls = replace(controls, health=s.health(hud.hp))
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
        if now < next_input:
            # On fast machines never act early or sleep on the verified image.
            # Discard it and verify a fresh frame when the interval has elapsed.
            next_frame = next_input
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
        input_started = runner.clock()
        device = runner.device
        try:
            deadline = min(tick + .8, start + settings.seconds)
            with (device.combat_deadline(deadline, runner.clock)
                  if isinstance(device, ScreenDevice) else nullcontext()):
                if pc:
                    device.combat_action(move, duration)
                elif move.hold:
                    device.gesture(*point, *point, duration)
                else:
                    device.short_press(*point, settings.hold_ms)
        except StaleFrame:
            party.interrupt()
            rotation.interrupt()
            continue
        rotation.sent(move, controls, elapsed, hud.seconds)
        if name == "切换角色":
            party.sent(switch, elapsed)
            reason = (
                "低生命"
                if urgent
                else ("反应釜高亮" if controls.reactor else "定时轮换")
            )
            slot_index = {157: 1, 237: 2, 317: 3}.get(switch, 2)
            target = f"{switch} 号位" if pc else f"第 {slot_index} 名候补"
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
        if pc and not weekly and rotation.feedback is not None:
            # A pending combo observes the meter during the attack animation.
            # Ordinary basic attacks still use the configured attack interval.
            next_input = input_started + interval
            interval = 0
        if pc and controls.role == roles.CINDER and name == "普攻":
            interval = max(interval, .65)
        next_frame = max(tick + interval, runner.clock() + recovery)
    profiling.combat_flush(backend=getattr(runner.vision, "backend", ""))
    raise Manual("已到本局操作上限，停止战斗输入")


def check_stage_labels(view, name, tier, cost, action="未进本"):
    """Missing fields can recover. A contradictory label vetoes even a partial frame."""
    if s.unexpected_charge(view, allow_cost=True):
        raise Manual(f"难度页出现额外消耗或确认提示，{action}")
    if s.stage_name(view) not in ("", name) or s.tier(view) not in ("", tier):
        raise Manual(f"副本或难度发生变化，{action}")
    # The selected title can still be visible while the left header fades.
    title_x, title_y = (1026, 81) if view.pc else (931, 91)
    listed = s.stage_price(view)
    balances = set()
    for h in view.hits:
        if h.icon or h.score < .85:
            continue
        x, y = h.point
        if (abs(x - title_x) <= 32 and abs(y - title_y) <= 13
                and (title := re.fullmatch(r"(.+?)·?([一二三四五六]阶)", h.text))
                and title[1] in s.GROUP_BY_NAME and title.groups() != (name, tier)):
            raise Manual(f"副本或难度发生变化，{action}")
        # The extra price on a popup can even match the listed cost.
        price = re.fullmatch(r"消耗(?:精力)?[：:×xX]?[.。·]?(\d+)", h.text)
        if price and (price[1] != str(cost) or (listed and not near(h.point, listed.point, 36))):
            raise Manual(f"历练标价发生变化，{action}")
        if 955 <= x <= 1210 and 28 <= y <= 52 and re.fullmatch(r"\d+/\d+[+＋]?", h.text):
            balances.add(h.text.rstrip("+＋"))
    if len(balances) > 1:
        raise Manual(f"难度页精力读数冲突，{action}")


def stage(runner, *, expected=None, first=None):
    """Keep resource checks across gaps, but never reuse a stale tap target."""
    name, tier = runner.battle_name, runner.battle_tier
    cost = energy_cost(name)
    pc = getattr(runner.vision, "pc", False) is True
    left = runner.weekly_left if cost == 60 else None
    gained = False

    def observe(index):
        nonlocal expected, gained, left
        view = first if index == 0 and first is not None else read(runner)
        if view.pc != pc or view.size != s.BASE or s.overlay(view):
            raise Manual("难度页发生变化，未进本")
        check_stage_labels(view, name, tier, cost)
        if view.dark or view.transition:
            return None
        state = identify(view).key
        if state not in ("battle_stage", "unknown"):
            raise Manual("已离开难度页，未进本")
        current_left = s.weekly_left(view)
        if current_left is not None:
            if cost != 60 or (left is not None and left != current_left):
                raise Manual("本周奖励次数发生变化，未进本")
            if current_left == 0:
                raise farming.LimitReached("本周可收取奖励次数已用完，未进本")
            left = current_left

        have = s.energy(view)
        if have:
            energy.balance(have)
            if expected and expected != have:
                if gained or not energy.gained_one(expected, have):
                    raise Manual("进本前精力读数发生变化，未进本")
                runner.log("进本前精力增加 1 点，重新确认难度和余额")
                gained = True
            expected = have
        hit = s.entrance(view, tier, name)
        if state != "battle_stage" or not hit or not have:
            runner.log("难度页识别不全，等待重新确认入口和精力")
            return None
        return hit.point, have

    def matches(first, second):
        if first[1] != second[1]:
            return False
        if not near(first[0], second[0], 5):
            runner.log("入场按钮移动，等待位置稳定")
            return False
        return True

    pair = stable_pair(runner.wait, observe, matches, interval=.26)
    if not pair:
        raise Manual(f"未确认「{name}」的难度、标价和精力")
    runner.weekly_left = left
    return pair[1]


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
            book.end_interrupted({"battle"})
            if needs_review(book.latest("battle")):
                runner.battle_pending = True
                raise Manual("上次已提交领奖，待核对，未重复执行")
        old = book.latest("refill")
        if old and old["state"] in ("pending", "verified"):
            runner.battle_pending = True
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
        fresh, have = stage(runner)
        remaining = getattr(runner, "battle_budget", energy.budget(settings))
        if energy.may_restore(runner, settings, energy.balance(have), remaining):
            runner.refill_stage_frame = None
            have = energy.restore(runner, book, have, settings)
            runner.battle_pending = False
            first, runner.refill_stage_frame = runner.refill_stage_frame, None
            fresh, have = stage(runner, expected=have, first=first)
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
        runner.battle_pending = False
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
        row, "verified", note + " · 正在定位奖励", progress=progress, inputs=counts,
        entered_at=row["at"],
    )
    if selected != "weekly" or (
        getattr(runner, "weekly_arena", False) and not getattr(runner.device, "is_pc", False)
    ):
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
        runner.battle_pending = False
        return message + f" · 余额 {after}", after
    # The result screen, not another trip to the stage menu, ends this run.
    # The remaining amount only estimates whether another run is possible.
    # once() always checks the live balance and reserve before entering.
    estimate = max(0, energy.balance(pending["before"]["have"]) - cost)
    book.save(receipt, "complete", message, settlement="result")
    runner.battle_pending = False
    return message, f"{estimate}/240"


def validate(settings, intent):
    from .practice import Practice

    if not isinstance(settings, Practice) or settings.mode not in COMBAT_MODES:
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


def operate(runner, settings, intent, root=USER):
    if settings.mode not in COMBAT_MODES:
        raise Manual("请先选择实战策略")
    if intent in ("locate", "refill"):
        from .combat_nav import locate, refill

        if intent == "locate":
            return "done", locate(runner, location_tier(runner, settings, root))
        return "done", refill(runner)
    raise Manual("仅支持定位或补充预览")
