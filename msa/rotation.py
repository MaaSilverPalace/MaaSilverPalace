"""Per-fight role decisions. Only commit a move once the device has accepted it."""

from __future__ import annotations

from dataclasses import dataclass

from . import roles
from .combat_hud import Controls
from .combat_modes import SAVED_MODES, saved_mode
from .roles import BASIC, SKILL, ULTIMATE, WAIT, Move

__all__ = ["BASIC", "SKILL", "ULTIMATE", "WAIT", "History", "Move", "Rotation"]


@dataclass
class History:
    last_skill: float = -100
    last_reload: float = -100
    last_hold: float = -100
    hold_health: tuple[int, int] | None = None
    hold_kills: int | None = None
    jump_until: float = -100
    hold_timer: int | None = None
    last_ultimate: float = -100
    ultimate_timer: int = 1000
    locked: bool = False
    spent: bool = False
    smoke_spent: bool = False

    def leave_field(self):
        """A confirmed swap clears in-flight actions but preserves cooldowns."""
        self.hold_health = None
        self.hold_kills = None
        self.jump_until = -100


class Rotation:
    """Never transfer a combo across characters or assume a tap actually landed."""

    def __init__(self, mode, trace: list | None = None):
        self.mode = saved_mode(mode)
        if self.mode not in SAVED_MODES:
            raise ValueError("未知战斗策略")
        self.trace = trace
        self.history = {role: History() for role in roles.history_names()}
        self.last_wait = ""
        self.kills = None
        self.ultimate_role = ""
        self.interrupt()

    @property
    def previous_role(self) -> str | None:
        # No frame since interruption is different from a verified HUD whose
        # character is unknown (""). Only the latter can confirm a fallback.
        return self.previous.role if self.previous is not None else None

    def interrupt(self):
        self.previous: Controls | None = None
        self.chain = 0
        self.ammo_before = None
        self.feedback = None
        self.bounces = 0
        self.bounce_fluff = None
        self.follow_up = ""
        self.memo = {}

    def wait(self, reason=""):
        self.last_wait = reason
        return WAIT

    def choose(self, c, now, seconds, switch=None, urgent=False, kills=None):
        """Two consecutive role observations, then at most one action per frame."""
        self.last_wait = ""
        if self.feedback is not None and self.kills != kills:
            self.interrupt()
        prev, flicker = self.previous, self.memo.pop("flicker", None)
        self.kills = kills
        move = self._choose(c, now, seconds, switch, urgent)
        # Alternating ready/unknown icons can otherwise wait forever. Preserve
        # only this streak across role rechecks, never across a lost HUD.
        if (move == WAIT and self.mode == "adaptive" and c.pc and prev and prev.pc
                and kills is not None and seconds > 0 and c.health and prev.health
                and c.health[1] == prev.health[1] and bool(c.role) != bool(prev.role)
                and (c.role or prev.role) in roles.PC_ADAPTIVE):
            key = c.role or prev.role, kills
            _, since, changes = flicker if flicker and flicker[0] == key else (key, now, 0)
            self.memo["flicker"] = key, since, changes + 1
            # Leave two seconds for a charge to resolve. A visible role
            # always gets its next frame to confirm the actual move.
            if not c.role and changes >= 3 and now - since >= 2:
                move = BASIC
        self._record(move, c, now, seconds, switch, urgent)
        return move

    def _record(self, move, c, now, seconds, switch, urgent):
        if self.trace is None:
            return
        self.trace.append(
            {
                "role": c.role,
                "platform": roles.platform(c.pc),
                "mode": self.mode,
                "elapsed": round(now, 3),
                "seconds": seconds,
                "resources": {
                    "health": c.health,
                    "skill": c.skill,
                    "ultimate": c.ultimate,
                    "rounds": c.rounds,
                    "gravity": c.gravity,
                    "gravity_full": c.gravity_full,
                    "fuel_ready": c.fuel_ready,
                    "heat_full": c.heat_full,
                    "smoke_ready": c.smoke_ready,
                    "attack_prompt": c.attack_prompt,
                    "reload_attack": c.reload_attack,
                    "fluff": c.fluff,
                    "reactor": c.reactor,
                    "form": c.form,
                    "steel": c.steel,
                    "heavy": c.heavy,
                    "stacks": c.stacks,
                    "target": c.target,
                },
                "switch": switch,
                "urgent": bool(urgent),
                "kills": self.kills,
                "action": move.name,
                "reason": self.last_wait if move == WAIT else move.reason,
                "point": move.point,
                "hold": move.hold,
                "slot": move.slot,
                "sent": False,
            }
        )

    def _choose(self, c, now, seconds, switch=None, urgent=False):
        if self.mode == "basic":
            return BASIC
        strategy = roles.tactics_for(c)
        if self.mode != "party":
            switch = None
        if switch:
            reason = "当前生命偏低" if urgent else "轮换存活候补"
            swap = (
                Move("切换角色", reason, slot=switch)
                if switch in (1, 2, 3, 4)
                else Move("切换角色", reason, (1143, switch))
            )
            if urgent:
                return swap
        prev = self.previous
        if strategy is None or prev is None or c.role != prev.role:
            self.interrupt()
            self.previous = c
            if c.role:
                for role, history in self.history.items():
                    if role != c.role:
                        history.leave_field()
            # A swap candidate already has two independent portrait readings.
            if switch and not c.role and (prev is None or not prev.role):
                return swap
            if strategy is None and (prev is None or prev.role != c.role):
                return self.wait("角色未匹配，复核后仅短按普攻")
            if strategy is not None:
                h = self.history[c.role]
                if strategy.entry_ready(self, c, h, now, seconds):
                    return self.wait("进入战斗后等待角色确认")
            return BASIC
        self.previous = c
        # Animation gaps discard frame evidence, but only two sightings of a
        # different character cancel the previous on-field ultimate.
        if self.ultimate_role != c.role:
            self.ultimate_role = ""
        h = self.history[c.role]
        strategy.observe(self, c, prev, h, now, seconds)
        # A bright button that never went dim must not be pressed on repeat.
        if (
            c.ultimate is False
            and prev.ultimate is False
            and now - h.last_ultimate >= 1.5
        ):
            h.locked = False
        if strategy.charge_spent(c) and strategy.charge_spent(prev):
            h.spent = False
        move = strategy.after_hold(self, c, prev, h, now)
        if move is not None:
            return move
        quenching = strategy.quenching(self, c, h, seconds)
        skill = strategy.short_skill(self, c, h, now)
        # One opener only. A persistent skill icon must never starve the ultimate.
        if (
            c.ultimate is True
            and not h.locked
            and not quenching
            and now - h.last_ultimate >= 4
            and strategy.enabled(c, roles.ULTIMATE_ACTION)
            and strategy.allow_ultimate(self, c, prev, h, now, seconds)
        ):
            if prev.ultimate is not True or now - h.last_hold < 0.55:
                return self.wait("等待绝技就绪确认")
            if skill and prev.skill and not self.chain and not self.bounces and now - h.last_skill >= 3:
                return skill
            if now - h.last_skill < strategy.recovery:
                return self.wait("绝技前等待技能后摇")
            return Move("绝技", "绝技连续两帧就绪", ULTIMATE)

        if self.follow_up:
            if now - h.last_ultimate < .9:
                return self.wait("绝技演出中")
            if self.follow_up == "skill":
                if skill and not quenching:
                    return skill
                # During quench the normal flame bar cannot verify the enhanced skill.
                if not (quenching and c.pc and strategy.charge(c)):
                    return BASIC
            elif not self.bounces:
                if now - h.last_skill < strategy.recovery:
                    return self.wait("等待技能后摇结束")
                return BASIC

        move = strategy.jump_followups(self, c, prev, h, now, seconds, quenching)
        if move is not None:
            return move

        if now - h.last_ultimate < 0.9 or now - h.last_hold < 0.55:
            return self.wait("等待上一动作后摇")
        if strategy.after_skill_blocked(self, h, now):
            return self.wait("等待技能后摇结束")

        move = strategy.before_charge(self, c, prev, h, now, seconds, quenching)
        if move is not None:
            return move

        if (
            (not quenching or c.pc)
            and strategy.charge(c)
            and not h.spent
            and now - h.last_hold >= 2
        ):
            move = strategy.hold(self, c, prev, h, now, seconds, quenching)
            if move is not None:
                return move

        move = strategy.tactic(self, c, prev, h, now, seconds, quenching)
        if move is not None:
            return move

        # Let a new role open once. At a combo boundary a stable reserve
        # must not be starved by a continuously available skill.
        if not quenching:
            if switch and (not skill or h.last_skill >= 0):
                return swap
            if skill:
                return skill
        return BASIC

    def sent(self, move, c, now, seconds):
        self.feedback = None
        if self.trace:
            self.trace[-1]["sent"] = True
        if move.name == "切换角色":
            for history in self.history.values():
                history.leave_field()
            self.interrupt()
            return
        strategy = roles.tactics_for(c)
        if strategy is None or c.role not in self.history:
            return
        h = self.history[c.role]
        if move.name == "绝技":
            self.follow_up = "skill"
            self.ultimate_role = c.role
        elif self.follow_up == "skill" and move.name == "技能":
            self.follow_up = "basic"
        else:
            self.follow_up = ""
        strategy.sent(self, move, c, now, seconds)
        if move.name == "技能":
            h.last_skill = now
        elif move.name == "绝技":
            h.locked = True
            h.last_ultimate = now
            h.ultimate_timer = seconds
        elif move.hold:
            h.last_hold = now
            if strategy.reload_hold(c, move):
                h.last_reload = now
                return
            h.hold_timer = seconds
            h.spent = True
