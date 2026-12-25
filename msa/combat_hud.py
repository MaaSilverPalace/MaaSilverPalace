"""Read this team's controls only after the combat HUD and timer have passed validation."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .roles import CINDER, CYNTHIA, DETECTIVE, SKILL, TINSLEY, ULTIMATE
from .screens import BASE

__all__ = [
    "CINDER",
    "CYNTHIA",
    "DETECTIVE",
    "SKILL",
    "TINSLEY",
    "ULTIMATE",
    "Controls",
    "mascot_attack",
    "pc_controls",
    "read_controls",
]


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
    reload_attack: bool = False
    fluff: int | None = None
    pc: bool = False
    # Tinsley readings. None means unreadable, never inferred from tap count.
    form: str | None = None
    steel: int | None = None
    heavy: bool = False
    stacks: int | None = None
    target: str | None = None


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
    if lit.mean() < 0.60 or lit[:, -18:].mean() < 0.60:
        return False
    pistol = _prototype(DETECTIVE, 1)
    if (
        skill_shape.mean() > 0.43
        or np.minimum(skill_shape, pistol).sum() < 0.82 * pistol.sum()
    ):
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


# The PC glyphs occupy 32 pixels, with a smaller and differently aligned
# silhouette than the touch icons. Store only cell coverage, never game frames.
_PC_SKILLS = {
    DETECTIVE: (
        _glyph(
            "00000000 02422121 00002751 00024231 02251001 04320000 16100000 24000000"
        ),
        _glyph(
            "00000000 02312131 00002862 00126231 02473101 04330100 17100000 24000000"
        ),
    ),
    CINDER: (
        _glyph(
            "00000000 00202251 01103562 00003421 00033140 02321140 12135400 00010000"
        ),
        _glyph(
            "00000000 00102131 00102441 00002221 00022020 01321120 12024300 00010000"
        ),
        _glyph(
            "00000000 00101120 00101310 00001100 00011020 01120020 01013300 00000000"
        ),
    ),
    CYNTHIA: (
        _glyph(
            "00000000 01000000 24688510 07698710 19584910 48869923 34447931 22232100"
        ),
        _glyph(
            "00000000 00000000 12177310 05698600 09474900 18848813 22233830 10121000"
        ),
    ),
}


def _pc_skill(patch):
    # Fire effects tint even a lit E glyph orange. Normalize only a high
    # contrast icon. A dim cooldown or an empty button stays unrecognized.
    value = patch.min(2)
    if value.max() < 238:
        low, high = np.percentile(value, (35, 99.5))
        if high < 173 or high - low < 86:
            return ""
        bright = value > low + 0.74 * (high - low)
        shape = bright.reshape(8, 4, 8, 4).mean((1, 3))
    else:
        shape = _shape(patch)
    matches = sorted(
        (min(np.abs(shape - ref).mean() for ref in forms), role)
        for role, forms in _PC_SKILLS.items()
    )
    (best, role), (other, _) = matches[:2]
    limit = 0.071 if role == CYNTHIA else 0.045
    return role if best < limit and other - best > 0.022 else ""


def _pc_rounds(bar):
    # Sample the stroke through each diagonal, not its bright surroundings.
    levels = [
        np.median([bar[34 + dy, x - dy].min() for dy in (-2, -1, 0, 1, 2)])
        for x in range(26, 98, 12)
    ]
    if any(64 < n < 186 for n in levels):
        return None
    filled = [n >= 186 for n in levels]
    return sum(filled) if filled == sorted(filled, reverse=True) else None


def _pc_sugar(bar):
    # HOLD stays visible on an empty cup. Check the lit top of the cup and
    # both halves of the active left-button legend, which fades after release.
    cup = bar[41:47, 257:269]
    r, g, b = cup.transpose(2, 0, 1)
    mouse = bar[40:54, 302:312]
    return bool(
        ((r > 214) & (g > 114) & (r - b > 27)).mean() > 0.55
        and (mouse[:6, :4].min(2) > 136).sum() >= 12
        and (mouse[7:13, 2:9].max(2) < 78).sum() >= 25
    )


def _pc_fluff(bar):
    # The warm segmented strip grows by half per successful bounce.
    r, g, _ = bar[44:48, 16:233].transpose(2, 0, 1)
    lit = (r > 215) & (g > 123)
    left, right = lit[:, :92].mean(), lit[:, -92:].mean()
    if left > 0.8 and right > 0.8:
        return 2
    if left > 0.8 and right < 0.12:
        return 1
    return 0 if max(left, right) < 0.12 else None


def _pc_heat(image, shift):
    # The orange bar also glows during quench. Require the centre sword,
    # surrounding blades AND the separate left-click prompt above the ring.
    r, g, b = np.asarray(image.crop((0, 608, 743, 648)), dtype=np.int16).transpose(
        2, 0, 1
    )
    lit = (r > 219) & (g > 110) & (r - b > 46)
    swords = [
        lit[:, x - 5 : x + 6].sum() for x in (555, 579, 601, 617, 664, 686, 707, 730)
    ]
    full = bool(lit[:, 641:652].sum() > 141 and sum(n > 14 for n in swords) >= 6)
    x = 1078 + shift
    arrow = np.asarray(image.crop((x - 10, 545, x + 11, 576))).min(2) > 193
    return full, bool(42 <= arrow.sum() <= 360)


def pc_controls(image):
    """Decode the PC skill layout and character-specific resources."""
    if image.size != BASE:
        return Controls()
    for x in (0, 40):
        skill = np.asarray(image.crop((1188 + x, 570, 1220 + x, 602)))
        role = _pc_skill(skill)
        if role:
            break
    else:
        return Controls()
    ultimate = np.asarray(
        image.crop((1109 + x, 628, 1151 + x, 670)).resize((80, 80)), dtype=np.int16
    )
    ready = _ultimate(ultimate, role)
    bar = np.asarray(image.crop((515, 610, 840, 668)), dtype=np.int16)
    if role == CYNTHIA:
        return Controls(
            role,
            True,
            ready,
            attack_prompt=_pc_sugar(bar),
            fluff=_pc_fluff(bar),
            pc=True,
        )
    if role == DETECTIVE:
        rounds = _pc_rounds(bar)
        r, g, b = bar[44:48, 20:231].transpose(2, 0, 1)
        lit = (b > 214) & (r > 125) & (g > 128) & (b - r > 6) & (b - g > 7)
        full = bool(lit.mean() > 0.7 and lit[:, -18:].mean() > 0.65)
        return Controls(
            role,
            True,
            ready,
            rounds=rounds,
            gravity_full=full,
            reload_attack=rounds in (0, 1) and not full,
            pc=True,
        )
    r, g, b = bar[40:45, 51:94].transpose(2, 0, 1)
    fuel = ((r > 176) & (g > 103) & (r - b > 65)).mean() > 0.92
    heat, prompt = _pc_heat(image, x)
    return Controls(
        role,
        True,
        ready,
        fuel_ready=bool(fuel),
        heat_full=heat,
        attack_prompt=prompt,
        pc=True,
    )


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
    if not role and prompt:
        # With the animated ring, check the core glyph and heat together so
        # Cinder stays recognized even while her skill icon is on cooldown.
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
