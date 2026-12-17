"""Read reserve portraits in the normalized combat HUD, after verifying the battle."""

from __future__ import annotations

import re
from dataclasses import dataclass


def reserves(image):
    import numpy as np

    if image.size != (1280, 720):
        return ()
    result = []
    # The active character is on the field. Only the two reserve slots are controls.
    for y in (157, 237):
        region = np.asarray(image.crop((1118, y - 22, 1170, y + 32)).convert("RGB"))
        portrait = region[:44]
        color = portrait.max(2) - portrait.min(2)
        bar = (region[49:].min(2) > 200).sum(axis=1)
        if (
            color.mean() >= 21
            and (color > 22).mean() > 0.35
            and (portrait.min(2) > 200).mean() > 0.035
            and (bar >= 16).sum() >= 2
        ):
            result.append(y)
    return tuple(result)


@dataclass
class Party:
    maximum: int = 0
    down: float | None = None
    confirming: int = 0
    last_switch: float = 0
    next_slot: int = 157
    seen: tuple = ()
    requested: float | None = None
    reactor_seen: bool = False

    def interrupt(self):
        self.seen = ()
        self.confirming = 0
        self.reactor_seen = False

    def observe(self, hp, elapsed):
        """Return wait, ready, changed or timeout. Do not carry a combo across a switch."""
        match = re.fullmatch(r"(\d{1,4})/([1-9]\d{2,3})", hp)
        if (self.down is not None and elapsed - self.down > 9) or (
            self.requested is not None and elapsed - self.requested > 9
        ):
            return "timeout"
        if not match or int(match[1]) > int(match[2]):
            self.interrupt()
            return (
                "wait"
                if self.down is not None or self.requested is not None
                else "ready"
            )
        life, maximum = map(int, match.groups())
        if life == 0:
            if self.down is None:
                self.down = elapsed
            self.interrupt()
            return "wait"
        if self.down is not None or (self.maximum and maximum != self.maximum):
            if self.confirming != maximum:
                self.confirming = maximum
                return "wait"
            self.maximum = maximum
            self.down = self.requested = None
            self.interrupt()
            self.last_switch = elapsed
            return "changed"
        self.maximum = maximum
        self.confirming = 0
        if self.requested is not None:
            if elapsed - self.requested < 1.35:
                return "wait"
            # Identical max HP or a rejected button. No immediate retries.
            self.requested = None
        return "ready"

    def candidate(self, image, hp, elapsed, *, reactor=False):
        if not hp or self.down is not None or self.requested is not None:
            self.seen = ()
            self.reactor_seen = False
            return None
        slots = reserves(image)
        stable = [y for y in slots if y in self.seen]
        self.seen = slots
        charged = self.reactor_seen and reactor
        self.reactor_seen = reactor
        if not stable or not self.maximum:
            return None
        low = int(hp.split("/")[0]) * 10 <= self.maximum * 3
        if elapsed - self.last_switch < (4 if low or charged else 11):
            return None
        return self.next_slot if self.next_slot in stable else stable[0]

    def sent(self, y, elapsed):
        self.next_slot = 237 if y == 157 else 157
        self.requested = self.last_switch = elapsed
        self.interrupt()
