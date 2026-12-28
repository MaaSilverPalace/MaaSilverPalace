"""Shared role capabilities and per-role decisions for the current combat frame."""

from __future__ import annotations

from dataclasses import dataclass

SKILL = (895, 453)
ULTIMATE = (893, 609)

DETECTIVE = "侦探"
CINDER = "灰姑娘"
CYNTHIA = "馨西亚二世"
TINSLEY = "汀思黎"

ANDROID = "android"
PC = "pc"

RECOGNIZE = "recognize"
SKILL_ACTION = "skill"
ULTIMATE_ACTION = "ultimate"
CHARGE = "charge"
FULL = frozenset({RECOGNIZE, SKILL_ACTION, ULTIMATE_ACTION, CHARGE})


@dataclass(frozen=True)
class Move:
    name: str
    reason: str = ""
    point: tuple[int, int] | None = None  # None uses this frame's verified attack.
    hold: bool = False
    slot: int | None = None


BASIC = Move("普攻")
WAIT = Move("等待")


@dataclass(frozen=True)
class RoleSpec:
    """A playable role and the separately verified capabilities per platform."""

    name: str
    key: str
    recovery: float
    capabilities: tuple[tuple[str, frozenset[str]], ...] = ()

    def supports(self, platform: str, action: str = RECOGNIZE) -> bool:
        for name, actions in self.capabilities:
            if name == platform:
                return action in actions
        return False

    def platforms(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.capabilities)


def platform(pc: bool) -> str:
    return PC if pc else ANDROID


class Tactics:
    """Base role strategy. Returning ``None`` continues generic rotation rules."""

    def __init__(self, role: RoleSpec):
        self.spec = role

    @property
    def recovery(self) -> float:
        return self.spec.recovery

    def enabled(self, c, action: str) -> bool:
        return self.spec.supports(platform(c.pc), action)

    def short_skill(self, rot, c, h, now):
        return None

    def charge(self, c) -> bool:
        return False

    def charge_spent(self, c) -> bool:
        return not self.charge(c)

    def after_hold(self, rot, c, prev, h, now):
        return None

    def quenching(self, rot, c, h, seconds) -> bool:
        return False

    def allow_ultimate(self, rot, c, prev, h, now, seconds) -> bool:
        """Role-specific timing veto; capability is checked separately."""
        return True

    def entry_ready(self, rot, c, h, now, seconds) -> bool:
        return (
            self.enabled(c, ULTIMATE_ACTION)
            and c.ultimate is True
            and not h.locked
            and self.allow_ultimate(rot, c, rot.previous, h, now, seconds)
        ) or self.short_skill(rot, c, h, now) is not None

    def after_skill_blocked(self, rot, h, now) -> bool:
        return False

    def observe(self, rot, c, prev, h, now, seconds) -> None:
        pass

    def jump_followups(self, rot, c, prev, h, now, seconds, quenching):
        return None

    def before_charge(self, rot, c, prev, h, now, seconds, quenching):
        return None

    def hold(self, rot, c, prev, h, now, seconds, quenching):
        return None

    def tactic(self, rot, c, prev, h, now, seconds, quenching):
        return None

    def reload_hold(self, c, move) -> bool:
        return False

    def sent(self, rot, move, c, now, seconds) -> None:
        pass


class DetectiveTactics(Tactics):
    """Three-shot ammo chain, low-ammo reload and gravity hold."""

    def short_skill(self, rot, c, h, now):
        if not self.enabled(c, SKILL_ACTION) or not c.skill:
            return None
        if (
            c.rounds == rot.memo.get("d_stall_rounds")
            and now < rot.memo.get("d_stall_until", -100)
        ):
            return None
        gap = now - h.last_skill
        if c.rounds and gap >= 1.2:
            return Move("技能", f"剩余 {c.rounds} 颗子弹", SKILL)
        return None

    def charge(self, c) -> bool:
        return self.enabled(c, CHARGE) and c.gravity_full

    def before_charge(self, rot, c, prev, h, now, seconds, quenching):
        if rot.chain == 3:
            if now - h.last_skill <= 1.5:
                if c.rounds is not None and c.rounds == rot.ammo_before - 1:
                    return Move("普攻", "第三段已消耗子弹，短按接蓄力攻击")
                if c.rounds is None or c.rounds == rot.ammo_before:
                    return rot.wait("等待第三段弹数变化确认")
            return BASIC
        return None

    def hold(self, rot, c, prev, h, now, seconds, quenching):
        if not c.skill:
            return None
        if c.pc and not prev.gravity_full:
            return rot.wait("等待重力势能满格确认")
        return Move("技能长按", "重力势能已满", SKILL, True)

    def tactic(self, rot, c, prev, h, now, seconds, quenching):
        if rot.chain:
            # A single remaining round cannot fuel another short skill even
            # after consumption; do not stall waiting for a follow-up shot.
            if rot.ammo_before == 1 and not c.reload_attack:
                if c.rounds == 1 and now - h.last_skill >= 0.4:
                    count = (
                        rot.memo.get("d_stall_count", 0) + 1
                        if rot.memo.get("d_stall_rounds") == 1
                        else 1
                    )
                    rot.memo["d_stall_rounds"] = 1
                    rot.memo["d_stall_count"] = count
                    if count >= 2:
                        rot.memo["d_stall_until"] = now + 2.5
                return None
            # Read back the ammo. Do not advance a three-hit chain by tap count
            # alone. Give the shot a brief readback window inside the 1.5s combo
            # deadline: an unchanged or unreadable bar waits instead of firing
            # a basic attack and clearing the combo. Only one round consumed
            # with ammo left and the skill available continues the chain.
            if now - h.last_skill <= 1.5 and c.skill:
                if c.rounds and c.rounds == rot.ammo_before - 1:
                    return Move("技能", f"弹位减少，继续第 {rot.chain + 1} 次短按", SKILL)
                if c.rounds is None or c.rounds == rot.ammo_before:
                    return rot.wait("等待弹数变化确认")
            if c.rounds and c.rounds == rot.ammo_before:
                # Two consecutive skills without ammo consumption -> back off
                # briefly so basic attacks or party switches can run.
                count = (
                    rot.memo.get("d_stall_count", 0) + 1
                    if rot.memo.get("d_stall_rounds") == c.rounds
                    else 1
                )
                rot.memo["d_stall_rounds"] = c.rounds
                rot.memo["d_stall_count"] = count
                if count >= 2:
                    rot.memo["d_stall_until"] = now + 2.5
                return BASIC
            return BASIC
        return None

    def reload_hold(self, c, move) -> bool:
        return move.name == "普攻长按" and c.role == DETECTIVE

    def sent(self, rot, move, c, now, seconds) -> None:
        if move.name == "技能":
            if c.rounds != rot.memo.get("d_stall_rounds"):
                rot.memo.pop("d_stall_rounds", None)
                rot.memo.pop("d_stall_count", None)
                rot.memo.pop("d_stall_until", None)
            rot.chain += 1
            rot.ammo_before = c.rounds
        else:
            rot.chain = 0
            rot.ammo_before = None


class CinderTactics(Tactics):
    """Sweep on fuel, heat+prompt hold and the 12 second quench protection."""

    def short_skill(self, rot, c, h, now):
        if not self.enabled(c, SKILL_ACTION) or not c.skill:
            return None
        gap = now - h.last_skill
        if c.fuel_ready and gap >= 2.1:
            return Move("技能", "复仇之火足够，短按扫射", SKILL)
        return None

    def charge(self, c) -> bool:
        return self.enabled(c, CHARGE) and c.heat_full and c.attack_prompt

    def quenching(self, rot, c, h, seconds) -> bool:
        # The second press of Cinderella's ultimate would end the 12s state.
        # Use the in-game clock, which stops during some cinematics.
        return c.role == CINDER and 0 <= h.ultimate_timer - seconds <= 12

    def after_skill_blocked(self, rot, h, now) -> bool:
        return now - h.last_skill < self.spec.recovery

    def hold(self, rot, c, prev, h, now, seconds, quenching):
        if not self.charge(prev):
            # Give the prompt one more frame before starting quench.
            return rot.wait("等待热能剑与蓄力提示稳定")
        return Move("普攻长按", "热能剑与蓄力提示均已亮起", hold=True)


@dataclass
class _SugarCheck:
    retry: bool
    lit_at: float | None = None
    before_hit: tuple[int, int] | None = None


class CynthiaTactics(Tactics):
    """Sugar hold and PC jump follow-ups that follow fluff tiers."""

    RETRY_HOLD = Move("普攻长按", "糖杯与蓄力提示持续亮起，复核后补按一次", hold=True)
    # A second bounce can still add fluff 2.94s after E. The follow-up
    # input window closes earlier than the landing animation.
    LANDING = 3.25
    HOLD_SETTLE = 1.7

    def entry_ready(self, rot, c, h, now, seconds):
        recovery = 3 if h.hold_health else self.HOLD_SETTLE
        if c.pc and (now < h.jump_until or (h.spent and 0 <= now - h.last_hold < recovery)):
            return True
        return super().entry_ready(rot, c, h, now, seconds)

    def after_hold(self, rot, c, prev, h, now):
        check = rot.memo.get("sugar_check")
        gap = now - h.last_hold
        if not c.pc or not h.spent or gap > 3:
            rot.memo.pop("sugar_check", None)
            h.hold_health = None
            return None
        if check is None and not h.hold_health and gap >= self.HOLD_SETTLE:
            return None
        # Keep the original health bar through the confirmation frame. A
        # changed target or a different maximum invalidates the whole retry.
        before_hit = check.before_hit if check else None
        before = before_hit or h.hold_health
        if ((check or h.hold_health) and h.hold_kills != rot.kills) or (before and any(
            life and (life[1] != before[1] or life[0] <= 0 or (before_hit and life[0] >= before[0]))
            for life in (prev.health, c.health)
        )):
            rot.memo.pop("sugar_check", None)
            h.hold_health = None
            return rot.wait("目标或生命变化，取消蓄力补按")
        if before and (c.health is None or (check is None and prev.health is None)):
            if check:
                check.lit_at = None
            return rot.wait("复核蓄力后的生命")
        # Being hit can hide the HUD and discard the animation check.
        # Rebuild it from two new full-cup reads *after* the hit, never
        # from a stale key prompt or a switch to a different health bar.
        if (check is None and h.hold_health
                and 1 <= gap < 3 and max(h.last_skill, h.last_ultimate) < h.last_hold
                and self.charge(c) and self.charge(prev)
                and all(life[0] < h.hold_health[0] for life in (prev.health, c.health))):
            rot.memo["sugar_check"] = check = _SugarCheck(retry=False, before_hit=h.hold_health)
            h.hold_health = None
        if check is None:
            # A brief HUD gap can erase the follow-up without ending the
            # actual hold. Keep E and Q out of this same animation window.
            return rot.wait("等待糖杯消耗确认") if gap < self.HOLD_SETTLE else None
        # On PC a successful hold took up to 1.52s to empty the cup. An E
        # after 1s could cancel it. Protect the animation before checking
        # for two fresh full-cup readings. Interrupts discard the check.
        # Preserve a confirmed full-meter finisher once the hold can resolve.
        finisher = c.skill and self.enabled(c, SKILL_ACTION) and c.fluff == prev.fluff == 2
        if gap >= self.HOLD_SETTLE and (check.retry or finisher):
            del rot.memo["sugar_check"]
            h.hold_health = None
            return None
        if gap >= self.HOLD_SETTLE and self.charge(c):
            if gap >= 2 and check.lit_at is not None and 0 < now - check.lit_at <= .8:
                return self.RETRY_HOLD
            check.lit_at = now
        else:
            check.lit_at = None
        return rot.wait("等待糖杯消耗确认")

    def allow_ultimate(self, rot, c, prev, h, now, seconds):
        # An airborne Q can be ignored by the game and cost the entire combo.
        return not c.pc or now >= h.jump_until

    def short_skill(self, rot, c, h, now):
        if not self.enabled(c, SKILL_ACTION) or not c.skill:
            return None
        if c.pc and c.ultimate and not h.locked and c.fluff != 2 and self.enabled(c, ULTIMATE_ACTION):
            return None
        gap = now - h.last_skill
        if gap >= 5:
            return Move("技能", "短按提球，保留跳跃时间", SKILL)
        return None

    def charge(self, c) -> bool:
        return self.enabled(c, CHARGE) and c.attack_prompt

    def after_skill_blocked(self, rot, h, now) -> bool:
        return now - h.last_skill < self.spec.recovery

    def jump_followups(self, rot, c, prev, h, now, seconds, quenching):
        if not (c.pc and self.enabled(c, SKILL_ACTION)):
            return None
        # The first jump is longer. Do not queue the second bounce
        # until the first one actually raised the meter.
        gap = now - h.last_skill
        # A basic attack or a missing HUD cancels the combo, but neither
        # proves that the jump has ended. A late-lit Q or cup still waits.
        if now < h.jump_until and (not rot.bounces or gap > 2.25 or not c.skill) and (
            (c.ultimate and not h.locked and self.enabled(c, ULTIMATE_ACTION))
            or (self.charge(c) and not h.spent)
        ):
            return rot.wait("跳跃派生结束，等待落地后再蓄力或释放绝技")
        if not rot.bounces:
            return None
        if gap > 2.25 or not c.skill:
            rot.bounces = 0
            rot.bounce_fluff = None
            return None
        if gap < (1.63 if rot.bounces == 1 else 1.38):
            return rot.wait("等待跳跃派生时机")
        if c.fluff == prev.fluff == 2:
            return Move("技能", "蓬松度已满，释放强化技能", SKILL)
        if rot.bounces == 1 and c.fluff is not None and 0 <= c.fluff < 2:
            return Move("技能", "提球后第一次派生攻击", SKILL)
        if (
            rot.bounces == 2
            and c.fluff is not None and c.fluff < 2
            and rot.bounce_fluff is not None
            and c.fluff > rot.bounce_fluff
        ):
            return Move("技能", "蓬松度已上升，第二次派生攻击", SKILL)
        return rot.wait("等待蓬松度变化")

    def hold(self, rot, c, prev, h, now, seconds, quenching):
        # Sugar regenerates at 2.5/s, up to 100. A flickering chevron
        # cannot authorize a second hold on its own.
        if h.hold_timer is None or h.hold_timer - seconds >= 40:
            # Recheck a newly lit arrow before jumping or rotating away.
            if not self.charge(prev):
                return rot.wait("等待蓄力提示稳定")
            return Move("普攻长按", "普攻出现蓄力提示", hold=True)
        return None

    def tactic(self, rot, c, prev, h, now, seconds, quenching):
        if c.pc and c.skill and self.enabled(c, SKILL_ACTION) and c.fluff == prev.fluff == 2:
            return Move("技能", "蓬松度已满，释放强化技能", SKILL)
        return None

    def sent(self, rot, move, c, now, seconds) -> None:
        if c.pc and move.hold:
            rot.memo["sugar_check"] = _SugarCheck(retry=move == self.RETRY_HOLD)
            rot.history[c.role].hold_health = None if move == self.RETRY_HOLD else c.health
            rot.history[c.role].hold_kills = rot.kills
        if c.pc and move.name == "技能":
            rot.history[c.role].jump_until = now if c.fluff == 2 else now + self.LANDING
            if c.fluff == 2:
                rot.bounces = 0
                rot.bounce_fluff = None
            else:
                rot.bounces += 1
                # Record the tier observed before this action; the next
                # follow-up must see the meter actually change from it.
                rot.bounce_fluff = c.fluff
        else:
            rot.bounces = 0
            rot.bounce_fluff = None


class TinsleyTactics(Tactics):
    """Axe form gathers steel/heavy bullets, gun form fires them one confirmed shot at a time.

    All timings here are provisional until continuous frames are verified on
    both platforms; the registry keeps Tinsley's capabilities closed until then.
    """

    STEEL_FULL = 3
    STACK_READY = 12
    SWITCH_WAIT = 1.2
    SHOT_WAIT = 1.2

    def short_skill(self, rot, c, h, now):
        # Form switching is decided by this strategy after confirmation.
        return None

    def charge(self, c) -> bool:
        return False

    def observe(self, rot, c, prev, h, now, seconds) -> None:
        memo = rot.memo
        if c.form not in ("axe", "gun"):
            # A blurred frame breaks consecutive confirmation, but is not
            # evidence that a pending switch or shot has landed.
            memo["t_full_sig"] = None
            memo["t_stacks"] = None
            memo["t_stacks_ok"] = False
            return
        if c.form != memo.get("t_form"):
            if memo.get("t_form") is not None:
                memo["t_shot_at"] = None
                memo["t_shot_sig"] = None
                memo["t_shot_hold"] = None
                memo["t_switch_at"] = None
                memo["t_full_sig"] = None
                memo["t_switch_block"] = None
            if c.form == "gun":
                memo["t_shots"] = 0
                memo["t_burst_done"] = False
            memo["t_form"] = c.form
        wave = rot.kills
        if (
            wave is not None
            and memo.get("t_wave") is not None
            and wave != memo["t_wave"]
        ):
            # New wave: discard the old target's break record.
            memo["t_stacks"] = None
            memo["t_stacks_ok"] = False
        if wave is not None:
            memo["t_wave"] = wave
        target = c.target
        if target is None:
            memo["t_stacks"] = None
            memo["t_stacks_ok"] = False
        else:
            if memo.get("t_target") is not None and target != memo["t_target"]:
                # Switched targets: do not carry the old stack count over.
                memo["t_stacks"] = None
                memo["t_stacks_ok"] = False
            memo["t_target"] = target
            if c.stacks is None:
                memo["t_stacks"] = None
                memo["t_stacks_ok"] = False
            else:
                memo["t_stacks_ok"] = bool(
                    memo.get("t_stacks") == c.stacks and c.stacks >= self.STACK_READY
                )
                memo["t_stacks"] = c.stacks

    def allow_ultimate(self, rot, c, prev, h, now, seconds) -> bool:
        memo = rot.memo
        if c.form not in ("axe", "gun"):
            return False
        if c.form == "gun":
            # Never steal a confirmed steel or heavy shot.
            if c.steel is None or c.steel > 0 or c.heavy:
                return False
            # Wait until the last shot's marker change is confirmed.
            if memo.get("t_shot_at") is not None:
                return False
        if c.stacks is not None and c.target is not None:
            return bool(memo.get("t_stacks_ok"))
        # Stacks unreadable: completing this burst is the candidate moment.
        return bool(memo.get("t_burst_done"))

    def tactic(self, rot, c, prev, h, now, seconds, quenching):
        if not self.enabled(c, SKILL_ACTION):
            return None
        if c.form is None:
            return rot.wait("等待确认当前形态")
        if c.form == "axe":
            return self._axe(rot, c, now)
        if c.form == "gun":
            return self._gun(rot, c, now)
        return rot.wait("等待确认当前形态")

    def _axe(self, rot, c, now):
        memo = rot.memo
        sig = (c.steel, bool(c.heavy))
        if memo.get("t_switch_at") is not None:
            if now - memo["t_switch_at"] <= self.SWITCH_WAIT:
                return rot.wait("等待技能切换形态确认")
            # Press timed out: block repeats until resources change or the
            # skill dims and comes back. Never rapid-press the skill.
            memo["t_switch_at"] = None
            memo["t_switch_block"] = sig
            memo["t_full_sig"] = None
            return rot.wait("未确认形态切换，重新识别")
        block = memo.get("t_switch_block")
        if block is not None:
            if sig != block or not c.skill:
                memo.pop("t_switch_block", None)
            else:
                memo["t_full_sig"] = None
                return None
        if c.steel == self.STEEL_FULL and c.heavy and c.skill:
            if memo.get("t_full_sig") == sig:
                memo["t_full_sig"] = None
                return Move("技能", "钢弹已满且重弹就绪，短按切换形态", SKILL)
            memo["t_full_sig"] = sig
            return rot.wait("确认钢弹已满且重弹就绪")
        memo["t_full_sig"] = None
        return BASIC

    def _gun(self, rot, c, now):
        memo = rot.memo
        if c.steel is None:
            return rot.wait("等待钢弹读数")
        sig = (c.steel, bool(c.heavy))
        pending_at = memo.get("t_shot_at")
        if pending_at is not None:
            if sig != memo.get("t_shot_sig"):
                memo["t_shot_at"] = None
                if c.steel == 0 and not c.heavy:
                    memo["t_burst_done"] = True
                    return rot.wait("本轮炮击完成，等待绝技时机")
            elif now - pending_at > self.SHOT_WAIT:
                # Markers stayed identical: stop chasing and re-identify.
                memo["t_shot_at"] = None
                memo["t_shot_hold"] = sig
                memo["t_burst_done"] = False
                return rot.wait("弹位连续不变，停止追击并重新识别")
            else:
                return rot.wait("等待钢弹或重弹标记变化")
        hold = memo.get("t_shot_hold")
        if hold is not None:
            if sig == hold:
                return rot.wait("弹位未变化，等待重新识别")
            memo.pop("t_shot_hold", None)
        if c.steel > 0:
            return Move("普攻", "枪炮形态逐次消耗钢弹")
        if c.heavy:
            return Move("普攻", "钢弹耗尽，完成重弹射击")
        if memo.get("t_shots", 0) > 0:
            memo["t_burst_done"] = True
        return None

    def sent(self, rot, move, c, now, seconds) -> None:
        memo = rot.memo
        if move.name == "绝技":
            memo["t_burst_done"] = False
            memo["t_shot_at"] = None
            memo["t_shot_hold"] = None
            memo["t_switch_at"] = None
            memo["t_switch_block"] = None
            memo["t_full_sig"] = None
            memo["t_stacks_ok"] = False
            memo["t_shots"] = 0
            return
        if c.form == "axe" and move.name == "技能":
            memo["t_switch_at"] = now
            memo["t_switch_block"] = None
            memo["t_full_sig"] = None
            memo["t_shots"] = 0
            memo["t_burst_done"] = False
            return
        if (
            c.form == "gun"
            and move.name == "普攻"
            and ((c.steel or 0) > 0 or c.heavy)
        ):
            # Only a real gun shot waits for ammo/heavy marker feedback; the
            # generic empty-state basic fallback never creates a phantom shot.
            memo["t_shot_at"] = now
            memo["t_shot_sig"] = (c.steel, bool(c.heavy))
            memo["t_shots"] = memo.get("t_shots", 0) + 1
