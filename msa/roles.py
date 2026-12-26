"""Single role registry and per-role tactics.

Generic frame validity, mode permissions, emergency switching and input sending
stay in :mod:`msa.rotation`. Each role only decides its own moves from this
frame's resources, the previous move and the feedback seen since then.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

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


# Order is the support list shown at the start of a fight. A role without
# verified samples on a platform is never recognized there, so its exclusive
# moves stay closed instead of reusing another role's resource readings.
ROLES = (
    RoleSpec(DETECTIVE, "detective", .4, ((ANDROID, FULL), (PC, FULL))),
    RoleSpec(CINDER, "cinder", 1.1, ((ANDROID, FULL), (PC, FULL))),
    RoleSpec(CYNTHIA, "cynthia", 2.3, ((ANDROID, FULL), (PC, FULL))),
    # Tinsley is registered up front; icons, readings and timing still need
    # verified continuous frames on each platform before capabilities open.
    RoleSpec(TINSLEY, "tinsley", .4, ()),
)
BY_NAME = {spec.name: spec for spec in ROLES}


def platform(pc: bool) -> str:
    return PC if pc else ANDROID


def spec(role: str) -> RoleSpec | None:
    return BY_NAME.get(role)


def recognized(role: str, pc: bool) -> bool:
    found = BY_NAME.get(role)
    return bool(found and found.supports(platform(pc), RECOGNIZE))


def supported_names(pc: bool) -> tuple[str, ...]:
    pl = platform(pc)
    return tuple(item.name for item in ROLES if item.supports(pl, RECOGNIZE))


def history_names() -> tuple[str, ...]:
    return tuple(item.name for item in ROLES)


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
        if (
            c.pc
            and rot.mode in ("party", "burst")
            and not rot.chain
            and self.enabled(c, CHARGE)
            and c.reload_attack
            and prev.reload_attack
            and now - h.last_reload >= 3
            and now - h.last_skill >= 0.8
        ):
            return Move("普攻长按", "余弹不足，重击补充子弹与重力势能", hold=True)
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
        if check := rot.memo.get("beam_check"):
            if not (h.spent and 0 <= now - h.last_hold <= 3.5
                    and self.charge(c) and check.hit(c, rot.kills, seconds, 4)):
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
        refund = rot.feedback.expected > rot.feedback.before
        if rot.feedback.confirmed:
            if refund:
                return self.THIRD
            if rot.chain == 2:
                return self.LINK
            return Move("技能", "弹位减少，继续第 2 次短按", SKILL)
        if refund:
            if (now - rot.feedback.started <= 1.5
                    and c.rounds in (None, rot.feedback.before, rot.feedback.expected)):
                return rot.wait("等待第五段普攻回弹")
            return BASIC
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


class CynthiaTactics(Tactics):
    """Sugar hold and PC jump follow-ups that follow fluff tiers."""

    def short_skill(self, rot, c, h, now):
        if not self.enabled(c, SKILL_ACTION) or not c.skill:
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
        if not (c.pc and rot.bounces and self.enabled(c, SKILL_ACTION)):
            return None
        # The first jump is longer. Do not queue the second bounce
        # until the first one actually raised the meter.
        gap = now - h.last_skill
        if gap > 2.25 or not c.skill:
            rot.bounces = 0
            rot.bounce_fluff = None
            return None
        if gap < (1.63 if rot.bounces == 1 else 1.38):
            return rot.wait("等待跳跃派生时机")
        if c.fluff == prev.fluff == 2:
            return Move("技能", "蓬松度已满，释放强化技能", SKILL)
        if rot.bounces == 1 and c.fluff in (0, 1):
            return Move("技能", "提球后第一次派生攻击", SKILL)
        if (
            rot.bounces == 2
            and c.fluff == 1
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
        if c.pc and move.name == "技能":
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


TACTICS = {
    DETECTIVE: DetectiveTactics,
    CINDER: CinderTactics,
    CYNTHIA: CynthiaTactics,
    TINSLEY: TinsleyTactics,
}


PC_ADAPTIVE = {DETECTIVE: AdaptiveDetective, CINDER: AdaptiveCinder}


def tactics_for(c, mode=None):
    """Return this platform's strategy, or None when the role is unknown there."""
    role = spec(c.role)
    if role is None or not role.supports(platform(c.pc), RECOGNIZE):
        return None
    factory = TACTICS.get(role.name)
    if mode == "adaptive":
        if not factory or not any(role.supports(platform(c.pc), action)
                                  for action in (SKILL_ACTION, ULTIMATE_ACTION, CHARGE)):
            return None
        if c.pc:
            factory = PC_ADAPTIVE.get(role.name, factory)
    return factory(role) if factory else Tactics(role)
