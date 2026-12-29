"""Read reserve portraits in the normalized combat HUD, after verifying the battle."""

from __future__ import annotations

from dataclasses import dataclass

from . import screens


def reserves(image):
    import numpy as np

    if image.size != (1280, 720):
        return ()
    result = []
    # The active character is on the field. Up to three reserve slots can appear.
    for y in (157, 237, 317):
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


def pc_reserves(image):
    """Require a lit portrait and its matching numbered keycap in the PC wheel."""
    import numpy as np

    if image.size != (1280, 720):
        return ()
    result = []
    for slot, x, y, key_x, key_y, strokes in (
        (1, 132, 536, 123, 553, ((6, 3), (6, 6), (7, 8), (7, 10))),
        (2, 81, 609, 72, 625, ((7, 4), (6, 6), (5, 8), (6, 10))),
        (3, 150, 657, 141, 675, ((8, 3), (7, 5), (9, 7), (8, 9))),
        (4, 198, 588, 189, 606, ((7, 3), (7, 5), (8, 6), (5, 9), (8, 10))),
    ):
        portrait = np.asarray(image.crop((x - 15, y - 15, x + 15, y + 15)))
        color = (portrait.max(2) - portrait.min(2)).mean()
        if color <= (13 if slot == 4 else 20) or (portrait.min(2) > 180).sum() <= 15:
            continue
        # The wheel can settle one pixel to the right. Move the digit and
        # its negative space together, never mix strokes from two positions.
        strip = np.asarray(image.crop((key_x - 7, key_y - 7, key_x + 9, key_y + 7)).convert("L"))
        for dx in (0, 1):
            cap = strip[:, dx:dx + 15]
            if (cap < 82).sum() <= 82 or sum(cap[j, i] > 115 for i, j in strokes) < len(strokes) - 1:
                continue
            if slot == 4:
                background = ((4, 3), (9, 4), (3, 7), (11, 9), (6, 11), (10, 6))
                if sum(cap[j, i] < 90 for i, j in background) < 5:
                    continue
            result.append(slot)
            break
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
        health = screens.health(hp, allow_zero=True)
        if (self.down is not None and elapsed - self.down > 9) or (
            self.requested is not None and elapsed - self.requested > 9
        ):
            return "timeout"
        if not health:
            self.interrupt()
            return (
                "wait"
                if self.down is not None or self.requested is not None
                else "ready"
            )
        life, maximum = health
        if life == 0:
            if self.down is None:
                self.down = elapsed
            self.interrupt()
            return "wait"
        if self.down is not None or (self.maximum and maximum != self.maximum):
            if self.confirming != maximum:
                self.interrupt()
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

    def candidate(self, image, hp, elapsed, *, reactor=False, pc=False):
        if not hp or self.down is not None or self.requested is not None:
            self.seen = ()
            self.reactor_seen = False
            return None
        slots = pc_reserves(image) if pc else reserves(image)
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
        if y in (1, 2, 3, 4):  # Three- and four-member PC teams use fixed slots.
            self.next_slot = y % (4 if y == 4 or 4 in self.seen else 3) + 1
        else:
            order = (157, 237, 317) if y == 317 or 317 in self.seen else (157, 237)
            self.next_slot = order[(order.index(y) + 1) % len(order)] if y in order else 157
        self.requested = self.last_switch = elapsed
        self.interrupt()
