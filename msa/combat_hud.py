"""Read this team's controls only after the combat HUD and timer have passed validation."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .screens import BASE

DETECTIVE = "侦探"
CINDER = "灰姑娘"
CYNTHIA = "馨西亚二世"
SKILL = (895, 453)
ULTIMATE = (893, 609)


@dataclass(frozen=True)
class Controls:
    role: str = ""
    skill: bool = False
    # False requires evidence of a dim, spent button. None is inconclusive.
    ultimate: bool | None = None
    rounds: int | None = None
    gravity_full: bool = False
    fuel_ready: bool = False
    heat_full: bool = False
    attack_prompt: bool = False
    reactor: bool = False


# Fraction of bright pixels (0–9) in each cell of the attack, skill and
# ultimate symbols. HP, element colour and portrait order cannot identify a role.
_SHAPES = {
    DETECTIVE: (
        "00000013 00000150 00022400 01025400 01155100 00510000 03111000 00000000",
        "00000000 01500010 11013650 00035431 01572000 03630000 15200000 04200000",
        "00000000 00011000 01192220 02183010 03055020 05423230 00220210 00000000",
    ),
    CINDER: (
        "00000014 10000340 20002240 20024300 20251000 01510000 15100000 31022210",
        "00000000 00101120 01304441 00003530 00033130 01531120 03124400 00000000",
        "00000000 00002000 00207100 00246500 00211620 00002800 00012100 00000000",
    ),
    CYNTHIA: (
        "00345100 00177300 01177200 01664310 11899710 58713874 66200454 21000011",
        "00000000 00000000 17476400 04798710 06776800 18867923 14565740 05010000",
        "00000000 00133000 00203400 00141410 01152420 02101440 02134330 00010000",
    ),
}


def _glyph(layout):
    return np.array([int(c) for c in layout if c.isdigit()]).reshape(8, 8) / 9


# The mascot cluster stays on the attack button after the chevron disappears
# and the ultimate darkens. Its white area changes when the glow fades.
_MASCOT_FORMS = (
    _glyph("00144210 54755700 35765861 65899993 56899775 76756745 55678461 03677311"),
    _glyph("00044100 33741600 03742650 14777883 05789650 15644620 00678410 00021001"),
    _glyph("00033100 33741600 03641550 14766772 05688550 15632620 00677410 00021001"),
)


@lru_cache(maxsize=9)
def _prototype(role, key):
    return _glyph(_SHAPES[role][key])


def _patch(image, center, radius):
    x, y = center
    return np.asarray(
        image.crop((x - radius, y - radius, x + radius, y + radius)).convert("RGB"),
        dtype=np.int16,
    )


def _shape(patch):
    n = patch.shape[0] // 8
    return (patch.min(2) > 214).reshape(8, n, 8, n).mean((1, 3))


def _distance(shape, role, key):
    return np.abs(shape - _prototype(role, key)).mean()


def _mascot(shape):
    return any(np.abs(shape - form).mean() < 0.052 for form in _MASCOT_FORMS)


def mascot_attack(image):
    """Only a basic-attack marker. It never authorizes a skill or hold."""
    return image.size == BASE and _mascot(_shape(_patch(image, (1020, 540), 40)))


def _role(attack):
    distances = sorted((_distance(attack, role, 0), role) for role in _SHAPES)
    (best, role), (second, _) = distances[:2]
    return role if best < 0.059 and second - best > 0.024 else ""


def _ultimate(patch, role):
    # A white countdown printed over the darkened icon is not a ready signal.
    inner = patch[14:66, 14:66]
    r, g, b = inner.transpose(2, 0, 1)
    white = int((inner.min(2) > 215).sum())
    if role == CINDER:
        color = (r > 140) & (r - g > 55) & (g - b > 15)
    elif role == DETECTIVE:
        color = (b > 160) & (b - r > 20) & (b - g > 25) & (r - g > 24)
    else:
        color = (b > 155) & (b - r > 15) & (b - g > 10) & (abs(g - r) < 22)
    if (
        color.sum() > 1150
        and 350 < white < 1100
        and _distance(_shape(patch), role, 2) < 0.055
    ):
        return True
    if white < 260 and color.sum() < 900 and np.median(inner) < 145:
        return False
    return None


def _bullets(bar):
    # Six slots fill left to right. A hole in the middle is ambiguous.
    strip = bar[28:41].min(2) > 205
    counts = [int(strip[:, x - 6 : x + 6].sum()) for x in range(15, 91, 15)]
    if any(10 < n < 24 or n > 96 for n in counts):
        return None
    filled = [n >= 24 for n in counts]
    return sum(filled) if filled == sorted(filled, reverse=True) else None


def _gravity(bar):
    r, g, b = bar[49:53, 10:270].transpose(2, 0, 1)
    full = (b > 218) & (g > 128) & (r > 120) & (b - r > 25)
    return bool(full.mean() > 0.84 and full[:, -18:].mean() > 0.8)


def _charged_skill(image, bar, skill_shape):
    # The detective's full meter pulses almost white. The lit skill ring
    # also changes its outline, but the pistol and the V above it remain.
    r, g, b = bar[49:53, 10:270].transpose(2, 0, 1)
    lit = (b > 218) & (g > 128) & (r > 120) & (b - r > 9) & (b - g > 10)
    if lit.mean() < .60 or lit[:, -18:].mean() < .60:
        return False
    pistol = _prototype(DETECTIVE, 1)
    if skill_shape.mean() > .43 or np.minimum(skill_shape,pistol).sum() < .82 * pistol.sum():
        return False
    # The skill chevron bobs vertically even with a completely full meter.
    region = np.asarray(image.crop((880, 397, 909, 433)).convert("RGB")).min(2) > 210
    for offset in range(17):
        arrow = region[offset : offset + 20]
        if (
            arrow[7:12, 6:11].sum() >= 9
            and arrow[7:12, 17:22].sum() >= 9
            and arrow[12:18, 11:17].sum() >= 15
            and arrow[6:10, 12:17].sum() <= 9
        ):
            return True
    return False


def _flame(bar):
    # The horizontal strip (80) supplies the skill. The nine lit swords
    # above it track heat (120); the centre sword lights up last.
    r, g, b = bar.transpose(2, 0, 1)
    fuel = (r > 176) & (g > 103) & (r - b > 65)
    # Leave a small margin above 25/80 to avoid counting the moving tip.
    ready = fuel[44:48, 45:120].mean() > 0.92
    lit = (r > 227) & (g > 126) & (r - b > 45)
    swords = [
        lit[5:42, x - 5 : x + 6].sum()
        for x in (42, 70, 99, 118, 148, 176, 196, 224, 252)
    ]
    return bool(ready), bool(swords[4] > 145 and min(swords) > 20)


def pc_controls(image):
    """Read the PC E and Q glyphs, which are separate from the attack input."""
    if image.size != BASE:
        return Controls()
    for shift in (0,40):
        controls = _pc_buttons(image,shift)
        if controls.role:
            return controls
    return Controls()


def _pc_buttons(image, x):
    skill = _shape(np.asarray(image.crop((1188+x, 570, 1220+x, 602))))
    ultimate = np.asarray(
        image.crop((1109+x, 628, 1151+x, 670)).resize((80, 80)), dtype=np.int16
    )
    candidates = [
        role for role in _SHAPES
        if _distance(skill, role, 1) < 0.067
    ]
    if len(candidates) != 1:
        return Controls()
    role = candidates[0]
    ready = _ultimate(ultimate, role)
    if role == CINDER:
        fuel = np.asarray(image.crop((565, 650, 640, 655)), dtype=np.int16)
        r, g, b = fuel.transpose(2, 0, 1)
        enough = ((r > 176) & (g > 103) & (r - b > 65)).mean() > .92
        return Controls(role, True, ready, fuel_ready=bool(enough))
    return Controls(role, True, ready)


def read_controls(image):
    if image.size != BASE:
        return Controls()
    attack = _shape(_patch(image, (1020, 540), 40))
    role = _role(attack)
    skill_shape = _shape(_patch(image, SKILL, 32))
    bar = np.asarray(image.crop((500, 590, 781, 651)).convert("RGB"), dtype=np.int16)
    arrow = np.asarray(image.crop((1001, 461, 1038, 495)).convert("RGB")).min(2) > 190
    prompt = 115 < arrow.sum() < 1050 and arrow[9:29, 12:25].sum() > 48
    if (
        not role
        and _mascot(attack)
        and (
            _distance(skill_shape, CYNTHIA, 1) < 0.05
            or _ultimate(_patch(image, ULTIMATE, 40), CYNTHIA) is True
        )
    ):
        role = CYNTHIA
    if not role and prompt and _distance(skill_shape, CINDER, 1) < 0.05:
        # With the animated ring, check the core glyph, skill and heat together.
        glyph = _prototype(CINDER, 0)
        if (
            attack.mean() < 0.37
            and np.minimum(attack, glyph).sum() >= 0.82 * glyph.sum()
            and _flame(bar)[1]
        ):
            role = CINDER
    if not role:
        return Controls()
    skill = _distance(skill_shape, role, 1) < 0.065
    ultimate = _ultimate(_patch(image, ULTIMATE, 40), role)
    r, g, b = _patch(image, (446, 641), 15).transpose(2, 0, 1)
    reactor = bool(((r > 120) & (g > 76) & (b < 100) & (r - b > 67)).sum() > 255)
    if role == DETECTIVE:
        charged = _charged_skill(image, bar, skill_shape)
        return Controls(
            role,
            bool(skill or charged),
            ultimate,
            rounds=_bullets(bar),
            gravity_full=_gravity(bar) or charged,
            reactor=reactor,
        )
    fuel, heat = _flame(bar) if role == CINDER else (False, False)
    return Controls(
        role,
        bool(skill),
        ultimate,
        fuel_ready=fuel,
        heat_full=heat,
        attack_prompt=bool(prompt),
        reactor=reactor,
    )
