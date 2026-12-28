"""PC-only adaptive tactics and confirmation of skill and ammo feedback."""

from __future__ import annotations

from dataclasses import dataclass, replace

from .role_tactics import (
    BASIC,
    CHARGE,
    DETECTIVE,
    SKILL,
    SKILL_ACTION,
    CinderTactics,
    DetectiveTactics,
    Move,
)


@dataclass
class CastCheck:
    """Resources just before an accepted E. A hit alone cannot prove failure."""

    health: tuple[int, int]
    rounds: int
    gravity: int
    kills: int
    seconds: int
    last_seconds: int | None = None

    def unchanged(self, c):
        return (c.pc and c.role == DETECTIVE and c.skill and c.rounds == self.rounds
                and c.gravity == self.gravity and c.gravity_full == (self.gravity == 100))

    def hit(self, c, kills, seconds, limit):
        if self.last_seconds is not None and seconds > self.last_seconds:
            return False
        self.last_seconds = seconds
        return (self.unchanged(c) and self.kills == kills and 0 <= self.seconds - seconds <= limit
                and c.health is not None and c.health[1] == self.health[1] and 0 < c.health[0] < self.health[0])


@dataclass
class AmmoFeedback:
    """One accepted PC input. An early observation never sends the next one."""

    started: float
    before: int
    expected: int
    impact: int | None = None
    first: float | None = None
    confirmed: bool = False
    cast: CastCheck | None = None
    restart: bool = False

    def matches(self, c):
        # At zero ammo the pistol can be disabled. Only A can follow that shot.
        return (c.pc and c.role == DETECTIVE and c.rounds == self.expected
                and (c.skill or (self.expected == 0 and c.reload_attack)))

    def settling(self, c, age):
        # E3 spends the bullet immediately, but the gravity bar reached its
        # new level at +0.89/+0.94 s in the PC trial. An early E can be lost
        # or waste a bullet just as the beam becomes available.
        return (self.impact is not None and age < 1 and not c.gravity_full
                and (c.gravity is None or c.gravity < self.impact))

    def preview(self, c, now):
        """True requests a fresh capture. A preview cannot authorize input."""
        if self.cast and not self.cast.unchanged(c):
            self.cast = None
        age = now - self.started
        if not 0 <= age <= 1.5:
            return False
        refund = self.expected > self.before
        if not c.role and (refund or (self.expected == 0 and age < .8)):
            # A flash can obscure the pistol at zero or during a late refund,
            # even with bullets left. Discard partial evidence and require
            # two clear readings. A different identified role always exits.
            self.first = None
            return True
        if self.first is not None:
            return False
        if self.matches(c):
            if not self.settling(c, age):
                self.first = now
            return True
        # Shot cost appears almost immediately. The fifth attack refunds on
        # impact, often after 0.8 s, so keep watching throughout its window.
        return (c.pc and c.role == DETECTIVE and c.rounds in (None, self.before)
                and (c.skill or (c.rounds == 0 and c.reload_attack))
                and (refund or age < .8))

    def observe(self, c, now):
        # Always verify the second reading on a fresh, fully checked combat HUD.
        # A prompt first sighting can survive a slow OCR pass, not a missing
        # or contradictory frame.
        self.confirmed = False
        if not self.matches(c) or self.settling(c, now - self.started):
            self.first = None
        elif self.first is not None:
            self.confirmed = 0 <= now - self.first <= .8
            if self.confirmed:
                # A full gravity bar must still be verified on consecutive
                # normal HUD reads before a long E can replace the restart.
                self.first = now
        elif now - self.started <= 1.5:
            self.first = now


class AdaptiveDetective(DetectiveTactics):
    """PC EEAE. Advance only on a confirmed spend or a two-round refund."""

    LINK = Move("普攻", "第二段已消耗子弹，接第五段普攻回弹")
    THIRD = Move("技能", "已回弹 2 发，接第三段", SKILL)
    RESTART = Move("技能", "第三段后仍有余弹，继续第二轮", SKILL)
    FINISH = Move("普攻", "第三段已消耗子弹，短按接蓄力攻击")
    RECOVER = Move("技能长按", "受击后两帧确认势能未消耗，补放一次", SKILL, True)
    RESUME = Move("技能", "受击后弹量与势能未变，重新起手", SKILL)

    def charge_spent(self, c):
        # An obscured bar cannot re-arm a long E, even across an interruption.
        return not c.gravity_full and c.gravity is not None and c.gravity < 100

    def entry_ready(self, rot, c, h, now, seconds):
        return (c.reload_attack or c.gravity_full
                or super().entry_ready(rot, c, h, now, seconds))

    def observe(self, rot, c, prev, h, now, seconds):
        rot.memo["stable_health"] = c.health if prev.health == c.health else None
        rot.memo["ready"] = c.rounds == prev.rounds and (
            (c.skill and prev.skill) or (c.rounds == 0 and c.reload_attack and prev.reload_attack)
        )
        if feedback := rot.feedback:
            feedback.observe(c, now)
            feedback.restart = False
            if check := feedback.cast:
                age = now - feedback.started
                if not (0 <= age <= 2.5 and check.hit(c, rot.kills, seconds, 3)):
                    feedback.cast = None
                elif age > 1.5 and prev.health == c.health and self.enabled(c, SKILL_ACTION):
                    # The old link has expired. Only a new opener (or a
                    # confirmed Q) is valid, never another E2/E3 or refund.
                    feedback.restart = True
        if (check := rot.memo.get("beam_check")) and not (
            h.spent and 0 <= now - h.last_hold <= 3.5
            and self.charge(c) and check.hit(c, rot.kills, seconds, 4)
        ):
            rot.memo.pop("beam_check")

    def allow_ultimate(self, rot, c, prev, h, now, seconds):
        if rot.feedback and rot.feedback.restart:
            return prev.ultimate is True
        # A missed link falls back through tactic() and clears the chain.
        return "beam_check" not in rot.memo and not rot.chain and not (
            self.charge(c) and c.skill and not h.spent and now - h.last_hold >= 2
        )

    def short_skill(self, rot, c, h, now):
        if (not self.enabled(c, SKILL_ACTION) or not c.skill or not c.rounds
                or c.rounds < 2 or not rot.memo.get("ready", True)):
            return None
        if (c.ultimate and not h.locked
                and h.last_hold > max(h.last_skill, h.last_reload, h.last_ultimate)):
            return None
        if h.last_reload > h.last_skill:
            return Move("技能", f"补弹后剩余 {c.rounds} 颗子弹", SKILL)
        return super().short_skill(rot, c, h, now)

    def before_charge(self, rot, c, prev, h, now, seconds, quenching):
        if rot.feedback and rot.feedback.restart:
            return self.RESUME
        # A hold immediately following the linked A can be taken as E3 by
        # the PC client. Finish the confirmed refund and see the spend first.
        if rot.feedback and rot.feedback.expected > rot.feedback.before:
            if rot.feedback.confirmed:
                return self.THIRD
            if (now - rot.feedback.started <= 1.5
                    and c.rounds in (None, rot.feedback.before, rot.feedback.expected)):
                return rot.wait("等待第五段普攻回弹")
            return BASIC
        if "beam_check" in rot.memo:
            if (now - h.last_hold >= 2 and prev.health == c.health and prev.rounds == c.rounds
                    and prev.skill and prev.gravity == 100 and prev.gravity_full):
                return self.RECOVER
            return rot.wait("复核受击后的重力势能")
        if rot.chain != 3:
            return None
        if not rot.feedback.confirmed:
            if now - h.last_skill <= 1.5 and c.rounds in (None, rot.ammo_before, rot.ammo_before - 1):
                return rot.wait("复核第三段余弹")
            return BASIC
        if c.rounds < 2 and not (self.charge(c) and not h.spent and now - h.last_hold >= 2):
            return self.FINISH
        return None

    def tactic(self, rot, c, prev, h, now, seconds, quenching):
        if rot.chain == 3:
            return BASIC if rot.memo.get("second") else self.RESTART
        if not rot.chain:
            if c.reload_attack and now - h.last_reload < 1.5:
                return rot.wait("等待蓄力攻击回弹")
            if c.skill and c.rounds is not None and not rot.memo["ready"]:
                return rot.wait("复核起手弹数")
            if (self.enabled(c, CHARGE) and c.reload_attack and prev.reload_attack
                    and c.rounds in (0, 1) and rot.memo["ready"]
                    and now - h.last_reload >= 3 and now - h.last_skill >= .8):
                return Move("普攻长按", "余弹不足，重击补充子弹与重力势能", hold=True)
            return None
        if rot.feedback.confirmed:
            if rot.chain == 2:
                return self.LINK
            return Move("技能", "弹位减少，继续第 2 次短按", SKILL)
        if now - h.last_skill <= 1.5 and c.rounds in (None, rot.ammo_before, rot.ammo_before - 1):
            return rot.wait("复核剩余弹数与技能")
        if c.rounds == rot.ammo_before:
            # Preserve the normal repeated-miss backoff.
            return super().tactic(rot, c, prev, h, now, seconds, quenching)
        return BASIC

    def sent(self, rot, move, c, now, seconds):
        rot.memo.pop("beam_check", None)
        if move == self.LINK:
            rot.feedback = AmmoFeedback(now, c.rounds, c.rounds + 2)
            return
        check = None
        if (rot.memo.get("stable_health") and rot.kills is not None and c.skill
                and c.gravity is not None and c.rounds is not None):
            check = CastCheck(c.health, c.rounds, c.gravity, rot.kills, seconds)
        if (check and move.name == "技能长按" and move != self.RECOVER
                and c.gravity == 100 and self.charge(c)):
            rot.memo["beam_check"] = check
        if move.name == "技能":
            impact = None
            if move == self.THIRD and c.rounds >= 3 and c.gravity is not None:
                impact = min(100, c.gravity + 30)
            rot.feedback = AmmoFeedback(now, c.rounds, c.rounds - 1, impact)
            if (check and move != self.RESUME and rot.chain != 1 and c.rounds >= 2
                    and not c.gravity_full and c.gravity < 100):
                rot.feedback.cast = check
        if move == self.RESUME:
            rot.memo.pop("second", None)
            rot.chain = 0
        elif move == self.RESTART:
            rot.memo["second"] = True
            rot.chain = 0
        elif move.name != "技能":
            rot.memo.pop("second", None)
        if move == self.FINISH:
            rot.history[c.role].last_reload = now
        if move.name == "绝技":
            rot.follow_up = ""
        super().sent(rot, move, c, now, seconds)


class AdaptiveCinder(CinderTactics):
    """Prefer the charged sword. Quench uses a separate meter for E."""

    QUENCH_SWEEP = Move("技能", "淬火期间烈焰灰烟已满，短按强化扫射", SKILL)

    def entry_ready(self, rot, c, h, now, seconds):
        return (self.charge(c) or c.smoke_ready is True
                or super().entry_ready(rot, c, h, now, seconds))

    def observe(self, rot, c, prev, h, now, seconds):
        rot.memo["sweep_ready"] = prev.skill and prev.fuel_ready
        if c.smoke_ready is False and prev.smoke_ready is False:
            h.smoke_spent = False

    def short_skill(self, rot, c, h, now):
        if c.heat_full or c.smoke_ready is not None or not rot.memo.get("sweep_ready", True):
            return None
        return super().short_skill(rot, c, h, now)

    def charge(self, c):
        # A blinking mouse prompt alone must not re-arm a spent sword.
        return self.enabled(c, CHARGE) and c.heat_full

    def hold(self, rot, c, prev, h, now, seconds, quenching):
        if not c.attack_prompt:
            return None
        if not prev.attack_prompt:
            return rot.wait("等待热能剑与蓄力提示稳定")
        return super().hold(rot, c, prev, h, now, seconds, quenching)

    def tactic(self, rot, c, prev, h, now, seconds, quenching):
        if (not quenching or rot.ultimate_role != c.role or h.smoke_spent
                or not self.enabled(c, SKILL_ACTION)
                or not c.skill or c.smoke_ready is not True):
            return None
        if not prev.skill or prev.smoke_ready is not True:
            return rot.wait("复核烈焰灰烟与强化扫射提示")
        return self.QUENCH_SWEEP

    def sent(self, rot, move, c, now, seconds):
        if move.name == "绝技":
            rot.follow_up = ""
            rot.previous = replace(c, smoke_ready=None, heat_full=False, attack_prompt=False)
            rot.history[c.role].smoke_spent = False
        elif move == self.QUENCH_SWEEP:
            rot.history[c.role].smoke_spent = True
