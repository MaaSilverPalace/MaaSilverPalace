"""Per-fight role decisions. Only commit a move once the device has accepted it."""

from __future__ import annotations

from dataclasses import dataclass

from .combat_hud import CINDER, CYNTHIA, DETECTIVE, SKILL, ULTIMATE, Controls


@dataclass(frozen=True)
class Move:
    name: str
    reason: str = ""
    point: tuple[int, int] | None = None  # None uses this frame's verified attack.
    hold: bool = False


BASIC = Move("普攻")
WAIT = Move("等待")


@dataclass
class History:
    last_skill: float = -100
    last_hold: float = -100
    hold_timer: int | None = None
    last_ultimate: float = -100
    ultimate_timer: int = 1000
    locked: bool = False
    spent: bool = False


class Rotation:
    """Never transfer a combo across characters or assume a tap actually landed."""

    def __init__(self, mode):
        self.mode = mode
        self.history = {role: History() for role in (CINDER, CYNTHIA, DETECTIVE)}
        self.interrupt()

    def interrupt(self):
        self.previous = Controls()
        self.chain = 0
        self.ammo_before = None

    @staticmethod
    def charge(c):
        if c.role == DETECTIVE:
            return c.gravity_full
        if c.role == CINDER:
            return c.heat_full and c.attack_prompt
        return c.role == CYNTHIA and c.attack_prompt

    def choose(self, c: Controls, now, seconds, switch=None, urgent=False):
        """Two consecutive role observations, then at most one action per frame."""
        if self.mode == "basic":
            return BASIC
        if self.mode != "party":
            switch = None
        if switch and urgent:
            return Move("切换角色", "当前生命偏低", (1143, switch))
        prev = self.previous
        if c.role not in self.history or c.role != prev.role:
            self.interrupt()
            self.previous = c
            return BASIC
        self.previous = c
        h = self.history[c.role]
        # A bright button that never went dim must not be pressed on repeat.
        if (
            c.ultimate is False
            and prev.ultimate is False
            and now - h.last_ultimate >= 1.5
        ):
            h.locked = False
        if not self.charge(c) and not self.charge(prev):
            h.spent = False
        # The second press of Cinderella's ultimate would end the 12s state.
        # Use the in-game clock, which stops during some cinematics.
        quenching = c.role == CINDER and 0 <= h.ultimate_timer - seconds <= 12
        if (
            now - h.last_ultimate < 0.9
            or now - h.last_hold < 0.55
            or (c.role == CINDER and now - h.last_skill < 1.1)
            or (c.role == CYNTHIA and now - h.last_skill < 2.3)
        ):
            return WAIT

        # A short attack immediately after the third shot triggers a charged
        # strike. Preserve that follow-up even when the shot filled gravity.
        if c.role == DETECTIVE and self.chain == 3:
            if (
                now - h.last_skill <= 1.5
                and c.rounds is not None
                and c.rounds == self.ammo_before - 1
            ):
                return Move("普攻", "第三段已消耗子弹，短按接蓄力攻击")
            return BASIC

        if (
            self.mode in ("party", "burst")
            and not quenching
            and self.charge(c)
            and not h.spent
            and now - h.last_hold >= 2
        ):
            if c.role == DETECTIVE and c.skill:
                return Move("技能长按", "重力势能已满", SKILL, True)
            if c.role == CINDER:
                if not self.charge(prev):
                    # Give the prompt one more frame before starting quench.
                    return WAIT
                return Move("普攻长按", "热能剑与蓄力提示均已亮起", hold=True)
            # Sugar regenerates at 2.5/s, up to 100. A flickering chevron
            # cannot authorize a second hold on its own.
            if c.role == CYNTHIA and (
                h.hold_timer is None or h.hold_timer - seconds >= 40
            ):
                # Recheck a newly lit arrow before jumping or rotating away.
                if not self.charge(prev):
                    return WAIT
                return Move("普攻长按", "普攻出现蓄力提示", hold=True)

        if c.role == DETECTIVE and self.chain:
            # Read back the ammo. Do not advance a three-hit chain by tap count alone.
            if (
                not c.skill
                or not c.rounds
                or now - h.last_skill > 1.5
                or c.rounds != self.ammo_before - 1
            ):
                return BASIC
            return Move("技能", f"弹位减少，继续第 {self.chain + 1} 次短按", SKILL)

        if (
            c.ultimate is True
            and prev.ultimate is True
            and not h.locked
            and not quenching
            and now - h.last_ultimate >= 4
        ):
            return Move("绝技", "绝技连续两帧就绪", ULTIMATE)

        if switch and not quenching:
            return Move("切换角色", "轮换存活候补", (1143, switch))

        if not c.skill:
            return BASIC
        if c.role == DETECTIVE:
            if c.rounds and now - h.last_skill >= 1.2:
                return Move("技能", f"剩余 {c.rounds} 颗子弹", SKILL)
        elif c.role == CINDER:
            if not quenching and c.fuel_ready and now - h.last_skill >= 2.1:
                return Move("技能", "复仇之火足够，短按扫射", SKILL)
            # The skill resource changes in this state. Do not treat the normal
            # flame gauge as proof of a full enhanced skill.
        elif c.role == CYNTHIA and now - h.last_skill >= 5.0:
            return Move("技能", "短按提球，保留跳跃时间", SKILL)
        return BASIC

    def sent(self, move, c, now, seconds):
        if move.name == "切换角色":
            self.interrupt()
            return
        if c.role not in self.history:
            return
        h = self.history[c.role]
        if move.name == "技能" and c.role == DETECTIVE:
            self.chain += 1
            self.ammo_before = c.rounds
        else:
            self.chain = 0
            self.ammo_before = None
        if move.name == "技能":
            h.last_skill = now
        elif move.name == "绝技":
            h.locked = True
            h.last_ultimate = now
            h.ultimate_timer = seconds
        elif move.hold:
            h.last_hold = now
            h.hold_timer = seconds
            h.spent = True
