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
    slot: int | None = None


BASIC = Move("普攻")
WAIT = Move("等待")


@dataclass
class History:
    last_skill: float = -100
    last_reload: float = -100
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
        self.bounces = 0
        self.strikes = 0
        self.last_basic = -100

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
        if switch:
            reason = "当前生命偏低" if urgent else "轮换存活候补"
            swap = (
                Move("切换角色", reason, slot=switch)
                if switch in (1, 2, 3)
                else Move("切换角色", reason, (1143, switch))
            )
            if urgent:
                return swap
        prev = self.previous
        if c.role not in self.history or c.role != prev.role:
            self.interrupt()
            self.previous = c
            if switch and swap.slot and not c.role and not prev.role:
                return swap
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
        if c.pc and c.role == CYNTHIA and self.bounces:
            # The first jump is longer. Do not queue the second bounce
            # until the first one actually raised the meter.
            gap = now - h.last_skill
            if gap > 2.25 or not c.skill:
                self.bounces = 0
            elif gap < (1.63 if self.bounces == 1 else 1.38):
                return WAIT
            elif c.fluff == prev.fluff == 2:
                return Move("技能", "蓬松度已满，释放强化技能", SKILL)
            elif self.bounces == 1 and c.fluff in (0, 1):
                return Move("技能", "提球后第一次派生攻击", SKILL)
            elif self.bounces == 2 and c.fluff == 1:
                return Move("技能", "蓬松度已上升，第二次派生攻击", SKILL)
            else:
                return WAIT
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
            and (not quenching or c.pc)
            and self.charge(c)
            and not h.spent
            and now - h.last_hold >= 2
        ):
            if c.role == DETECTIVE and c.skill:
                if c.pc and not prev.gravity_full:
                    return WAIT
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

        if (
            c.pc
            and c.role == DETECTIVE
            and self.mode in ("party", "burst")
            and not self.chain
            and c.reload_attack
            and prev.reload_attack
            and now - h.last_reload >= 3
            and now - h.last_skill >= 0.8
        ):
            return Move("普攻长按", "余弹不足，重击补充子弹与重力势能", hold=True)

        if c.pc and c.role == CYNTHIA and c.skill and c.fluff == prev.fluff == 2:
            return Move("技能", "蓬松度已满，释放强化技能", SKILL)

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
            return swap

        if not c.skill:
            return BASIC
        if c.role == DETECTIVE:
            if c.rounds and now - h.last_skill >= 1.2:
                return Move("技能", f"剩余 {c.rounds} 颗子弹", SKILL)
        elif c.role == CINDER:
            if not quenching and c.fuel_ready and now - h.last_skill >= 2.1:
                if c.pc:
                    if self.strikes < 4:
                        return BASIC
                    if now - self.last_basic < 1.03:
                        return WAIT
                    return Move("技能", "四段普攻后接再熔炼", SKILL)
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
        if c.pc and c.role == CINDER and move.name == "普攻":
            self.strikes = self.strikes + 1 if now - self.last_basic < 1.45 else 1
            self.last_basic = now
        else:
            self.strikes = 0
        if c.pc and c.role == CYNTHIA and move.name == "技能":
            self.bounces = 0 if c.fluff == 2 else self.bounces + 1
        else:
            self.bounces = 0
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
            if move.name == "普攻长按" and c.role == DETECTIVE:
                h.last_reload = now
                return
            h.hold_timer = seconds
            h.spent = True
