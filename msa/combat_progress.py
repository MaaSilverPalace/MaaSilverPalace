"""Per-fight HUD evidence. No screen reads or device inputs happen here."""

from __future__ import annotations

from enum import Enum, auto

from .combat_read import Hud, living_hud, restored_pair
from .flow import Manual


class HudUpdate(Enum):
    ACTIVE = auto()
    ROLLBACK = auto()
    RECHECK = auto()
    RECOVERED = auto()
    JUMP = auto()


class FightProgress:
    """Keep trusted progress separate from observations awaiting confirmation."""

    def __init__(self, start: float, *, pc: bool, weekly: bool):
        self.start = self.last_seen = self.last_change = self.last_full = start
        self.pc = pc
        self.weekly = weekly
        self.kills = -1
        self.boss_width: int | None = None
        self.boss_sample: tuple[int, float] | None = None
        self.remaining = 601 if weekly else 301
        self.last_confirmed: float | None = None
        self.pending_jump: tuple[int, float] | None = None
        self.restored: tuple[Hud, float] | None = None
        self.resumed_at: float | None = None
        self.layout_only = False
        self.rollback = False
        self.finish_total: int | None = None
        self.can_search = False
        self.searching = False
        self.loading = 0.0
        self.squad_started = False
        self.cancelled = False
        self.tutorials: set[str] = set()

    def missing_too_long(self, now: float) -> bool:
        gap = now - (self.resumed_at if self.resumed_at is not None else self.last_seen)
        if self.searching:
            if gap >= 35:
                raise Manual("战斗控件消失后未能核实历练奖励，已停止移动，不会重开")
            return False
        if self.kills < 0 or (self.pc and self.weekly):
            return gap > 42
        # Recent, independent evidence of this fight can extend the wait for
        # an animation, but never authorize an input or reset last_seen.
        grace = self.last_confirmed is not None and now - self.last_confirmed <= 4
        return gap > (18 if grace or (self.pc and self.can_search) else 10)

    def observe_boss(self, width: int | None, now: float):
        """Only new lows across two fresh observations count as progress."""
        previous = self.boss_sample
        self.boss_sample = None if width is None else (width, now)
        if (width is None or previous is None or now - previous[1] > 1.5
                or abs(width - previous[0]) > 5):
            return
        confirmed = max(width, previous[0])
        if self.boss_width is None:
            self.boss_width = confirmed
        elif confirmed <= self.boss_width - 8:
            self.boss_width = confirmed
            self.last_change = now

    def check_stall(self, now: float, total: int, mode: str):
        if self.weekly or self.searching or self.kills < 0:
            return
        if total <= 2:
            limit = 100
        elif total - self.kills == 1:
            limit = 60
        else:
            limit = 48 if self.pc and mode == "party" else 28
        if now - self.last_change > limit:
            raise Manual(f"击败数停在 {self.kills}/{total}，已停止操作")

    def interrupt(self):
        self.pending_jump = self.restored = None
        self.boss_sample = None

    def window_resumed(self, now: float, *, layout_only=False):
        self.interrupt()
        self.finish_total = None
        # Keep the real last_seen for countdown verification and the original
        # fight deadline. Time without a usable window is not a stalled attack.
        self.last_change += now - (self.resumed_at if self.resumed_at is not None else self.last_seen)
        # A later cut-in must not hide a real window pause before recovery.
        self.layout_only = layout_only and (self.resumed_at is None or self.layout_only)
        self.resumed_at = now

    def needs_full_read(self, now: float, *, has_view: bool, missing: bool) -> bool:
        return (
            self.searching
            or (self.pc and has_view and self.can_search and missing)
            or (now - self.last_seen >= 0.65 and now - self.last_full >= 0.85)
        )

    def observe(self, hud: Hud, now: float) -> HudUpdate:
        """Only ACTIVE and RECOVERED commit a new kill count and countdown."""
        gap = now - self.last_seen
        # Don't store a single misread 02:53 as the reference for a 02:58
        # clock. Reuse the same elapsed-time bound and recovery pair below.
        fast_drop = (self.pc and not self.weekly and self.kills >= 0 and not self.rollback
                     and gap < 4 and self.remaining - hud.seconds > gap + 3)
        if hud.kills < self.kills or hud.seconds > self.remaining + 1 or fast_drop:
            if self.weekly or self.rollback or not living_hud(hud):
                raise Manual("战斗进度或倒计时回退，停止输入")
            self.rollback = True
            self.interrupt()
            return HudUpdate.ROLLBACK

        recovering = self.kills >= 0 and (
            self.resumed_at is not None or (not self.weekly and (gap >= 4 or self.rollback))
        )
        if recovering:
            if not restored_pair(self.restored, hud, now):
                # Kills may advance while a cut-in hides the controls. One
                # plausible read only extends the bounded wait for a fresh pair.
                if living_hud(hud) and 0 <= self.remaining - hud.seconds <= gap + 3:
                    self.last_confirmed = now
                self.restored = (hud, now)
                return HudUpdate.RECHECK
            if self.remaining - hud.seconds > gap + 3:
                raise Manual("恢复时倒计时变化异常，停止输入")
            self.rollback = False
        self.restored = self.last_confirmed = self.resumed_at = None

        # Damage text can briefly make both counter crops read 6/7 at 0/7.
        if (
            self.kills >= 0
            and not recovering
            and hud.kills > self.kills + 1
            and not (
                self.pending_jump
                and self.pending_jump[0] <= hud.kills
                and now - self.pending_jump[1] <= 1.5
            )
        ):
            self.pending_jump = (hud.kills, now)
            return HudUpdate.JUMP

        self.pending_jump = None
        self.last_seen = now
        if hud.kills > self.kills:
            self.last_change = now
            self.kills = hud.kills
        self.remaining = hud.seconds
        return HudUpdate.RECOVERED if recovering else HudUpdate.ACTIVE
