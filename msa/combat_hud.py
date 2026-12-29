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
    fluff: float | None = None
    pc: bool = False
    # Tinsley readings. None means unreadable, never inferred from tap count.
    form: str | None = None
    steel: int | None = None
    heavy: bool = False
    stacks: int | None = None
    target: str | None = None
    smoke_ready: bool | None = None
    gravity: int | None = None
    health: tuple[int, int] | None = None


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


def _shape(patch, *, white=214):
    n = patch.shape[0] // 8
    return (patch.min(2) > white).reshape(8, n, 8, n).mean((1, 3))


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


def _pc_skill(patch, *, white=214):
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
        shape = _shape(patch, white=white)
    matches = sorted(
        (min(np.abs(shape - ref).mean() for ref in forms), role)
        for role, forms in _PC_SKILLS.items()
    )
    (best, role), (other, _) = matches[:2]
    limit = 0.071 if role == CYNTHIA else 0.045
    if role == DETECTIVE and white > 214:  # white core with verified magazine
        limit = .056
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
    return int(sum(filled)) if filled == sorted(filled, reverse=True) else None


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
    # Keep the original 0..2 scale. Quarter fills also occur between jumps.
    r, g, _ = bar[44:48, 16:233].transpose(2, 0, 1)
    lit = (r > 215) & (g > 123)
    # Ignore the glow at the moving tip. A hole or a partially filled
    # segment cannot authorize a follow-up or a full-meter skill.
    parts = lit[:, :216].reshape(4, 4, 54)[:, :, 8:50].mean((0, 2))
    filled = parts > .78
    if ((parts > .12) & ~filled).any() or (filled[1:] & ~filled[:-1]).any():
        return None
    return int(filled.sum()) / 2


def _pc_cynthia_meter(bar):
    # During a jump E can slide 3 px. Require the two orange ends of
    # Cynthia's meter and the sugar cup before searching a wider area.
    r, g, b = bar.transpose(2, 0, 1)
    orange = (r > 125) & (r - g > 50) & (r - b > 50)
    if orange[24:40, 254:276].mean() <= .26:
        return False
    # The full-meter flash turns either end pale yellow on the PC HUD.
    # Keep the cup and both guards mandatory, including during the flash.
    if _pc_fluff(bar) == 2:
        orange |= (r > 223) & (g > 153) & (r - b > 14)
    return orange[40:50, 6:16].mean() > .55 and orange[40:50, 233:243].mean() > .55


def _pc_heat(image, shift, *, require_chevron=False):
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
    prompt = bool(42 <= arrow.sum() <= 360)
    if require_chevron and prompt:
        # E may still be cooling. A real charge prompt has a white cap,
        # hollow centre and a separate tapering tip, even under fire effects.
        prompt = any(
            arrow[y:y+3, x:x+10].sum() >= 24
            and arrow[y+5:y+8, x+3:x+7].sum() <= 3
            and arrow[y+9:y+13, x+2:x+7].sum() >= 9
            for y in range(2, 8) for x in range(1, 11)
        )
    return full, prompt


def _quench_gold(bar):
    r, g, b = bar.transpose(2, 0, 1)
    gold = (r > 191) & (g > 150) & (r - b > 67)
    # Both ends of the weapon light up during quench, even with a cold sword.
    if gold[37:51, :36].mean() < .30 or gold[37:51, 233:246].mean() < .30:
        return None
    return gold


def _pc_fuel_trough(bar, start):
    r, g, b = bar[40:45, start:232].transpose(2, 0, 1)
    return ((r < 125) & (r - g > 30) & (r - b > 30)).mean() >= .75


def _pc_fuel_strip(bar):
    # A draining bar can identify the shifted E glyph. A shorter gold
    # segment also needs a dark red tail. Skill readiness is checked separately.
    r, g, b = bar[40:45].transpose(2, 0, 1)
    fuel = (r > 176) & (g > 103) & (r - b > 65)
    if fuel[:, 20:40].mean() <= .65 or fuel[:, 233:246].mean() >= .55:
        return False
    return fuel[:, 51:141].mean() > .95 or (
        fuel[:, 51:94].mean() > .85 and _pc_fuel_trough(bar, 141)
    )


def _pc_smoke(bar):
    """Only a quench bar with a visibly empty tail can re-arm the skill."""
    gold = _quench_gold(bar)
    if gold is None:
        return None
    g = bar[:, :, 1]
    tail = bar[40:45, 213:232]
    if (tail.max(2) < 125).mean() > .7:
        return False
    # Check each section, including the last tenth. A normal full fuel bar
    # or a stray flash over the prompt alone is not an enhanced skill.
    if gold[40:45, 52:232].reshape(5, 10, 18).mean((0, 2)).min() < .75:
        return None
    # The E keycap around (799, 657) shakes slightly. Require its vertical
    # stroke, the ends of all three arms and the gaps between them.
    for x in range(282, 287):
        for y in range(41, 46):
            key = g[y:y+9, x:x+5]
            if ((key[:, 0] > 150).sum() >= 7
                    and key[:2, 4].max() > 140 and key[3:6, 3].max() > 140
                    and key[7:, 4].max() > 140 and (key[:, 2] < 85).sum() >= 5):
                return True
    return None


def _pc_ammo_pattern(bar):
    # _pc_rounds alone reads a flat black background as zero ammo. Verify
    # the six diagonals against the gaps before searching for a moving pistol.
    rounds = _pc_rounds(bar)
    if rounds is None:
        # During the fifth hit, two adjacent empty slots turn blue together
        # before they turn white. This identifies the moving pistol layout
        # only. _pc_rounds still reports no count until the animation ends.
        y = np.arange(-2, 1)[:, None]
        x = np.arange(26, 98, 12) - y
        strokes = bar[34 + y, x]
        gaps = bar[34 + y, x + 6]
        blue = ((strokes[:, :, 2] > 205)
                & (strokes[:, :, 2] - strokes[:, :, 0] > 100)
                & (strokes[:, :, 2] - gaps[:, :, 2] > 65)).all(0)
        pair = np.flatnonzero(blue)
        if len(pair) != 2 or pair[1] != pair[0] + 1:
            return False
        light = strokes.min(2)
        return ((light[:, :pair[0]] >= 186).all() and (light[:, pair[1] + 1:] <= 64).all()
                and (np.abs(light - gaps.min(2))[:, ~blue] > 15).all())
    # Use the same diagonals as the count. A single dark pixel behind the
    # translucent gap can otherwise hide an entire slot while the icon moves.
    y = np.arange(-2, 3)[:, None]
    x = np.arange(26, 98, 12) - y
    centers = bar[34 + y, x].min(2)
    gaps = bar[34 + y, x + 6].min(2)
    contrast = (centers - gaps) * np.where(np.arange(6) < rounds, 1, -1)
    median = np.median(contrast, axis=0)
    # Grass behind the transparent meter sometimes shades two gaps. Accept
    # the centre line only if all six diagonals still have visible contrast.
    # On a white floor both the diagonal strokes and the gaps brighten.
    # Require positive contrast in every slot, including the empty ones.
    threshold = 9 if np.median(gaps) > 175 else 25
    return ((median.min() > 6 and (median > threshold).sum() >= 5)
            or (median.min() >= 18 and contrast[2].min() > 25))


def _pc_skill_shift(image, role, *, bloom=False):
    # Only the E glyph moves. Keep the original layout for Q and the mouse.
    # The pistol shifted up to 3px horizontally in the PC wolf trial.
    rows = (1,) if role == DETECTIVE else (1, 0, 2)
    for shift in (0, 40):
        patch = np.asarray(image.crop((1185 + shift, 569, 1223 + shift, 603)))
        if patch.min(2).max() < 173:
            continue
        # Bloom fills the small gaps of a lit E. Isolate the white core
        # only for a confirmed meter, with the same separation margin.
        for white in ((214, 227) if bloom else (214,)):
            for y in rows:
                for x in (3, 2, 4, 1, 5, 0, 6):
                    if _pc_skill(patch[y:y+32, x:x+32], white=white) == role:
                        return shift
    return None


def _pc_gravity_full(bar):
    r, g, b = bar[44:48, 20:231].transpose(2, 0, 1)
    lit = (b > 214) & (r > 125) & (g > 128) & (b - r > 6) & (b - g > 7)
    return bool(lit.mean() > 0.7 and lit[:, -18:].mean() > 0.65)


def _pc_gravity(bar):
    """Estimate progress for recovery. The full-bar check remains independent."""
    columns = np.median(bar[44:48, 18:234], axis=0)
    lit = (columns.min(1) > 130) & (columns[:, 2] > 212)
    dark = columns.max(1) < 52
    width = int(lit.sum())
    # An empty gravity track remains blue-grey after a cast. A black mask
    # during a hit cannot count as a spent bar and re-arm the beam.
    if width < 11 and ((columns[:, 2] - columns[:, 1] >= 3) & dark).mean() < .7:
        return None
    # A filled head and a dark tail, with space for the moving luminous tip.
    if ((lit | dark).sum() < 205 or (~lit[:max(0, width - 8)]).sum() > 4
            or (~dark[width + 11:]).sum() > 4):
        return None
    # At the cap the 5 px glowing tip is clipped by the right edge.
    if width >= 211:
        return 100
    # Measured at 720p: 10 points ends near column 27, 60 near 133.
    return max(0, round((width - 5.5) / 10.65) * 5)


# Keep disabled glyphs out of _PC_SKILLS. A match can verify resource
# consumption, but must never make an action button ready.
def _dim_glyph(layout):
    glyph = _glyph(layout)
    edges = glyph - glyph.mean()
    return glyph, edges / np.linalg.norm(edges)


_EMPTY_PISTOL = _dim_glyph(
    "00000000 03422022 21001332 10124132 13332101 04320110 15100001 34100110"
)
# Local edges after the enhanced sweep, aligned across wolf frames 029–030.
_SPENT_SWEEP = _dim_glyph(
    "00100000 01302131 12202432 00003221 00123131 02321131 23134401 00010021"
)


def _pc_empty_pistol(image, bar):
    # Require all six blue-black diagonals, each distinct from its own gap.
    dy = np.array([-3, 0, 3])[:, None]
    x = np.arange(26, 98, 12) - dy
    strokes = bar[34 + dy, x]
    gaps = bar[34 + dy, x + 6]
    dark = strokes.min(2)
    blue = strokes[:, :, 2] - strokes[:, :, 0]
    if not ((dark <= 60) & (blue >= 12) & (gaps.min(2) - dark > 30)).all():
        return False
    return _pc_dim_skill_shift(image, _EMPTY_PISTOL) is not None


def _pc_spent_sweep(image, bar):
    # By the time E darkens the first fifth can already be refilling. The
    # rest must still show the dark red trough, not a black mask or a gap.
    if not _pc_fuel_trough(bar, 88):
        return False
    shift = _pc_dim_skill_shift(image, _SPENT_SWEEP)
    # Two cold readings also re-arm the sword. Never hide a lit sword by
    # reporting this restricted, consumption-only reading.
    return shift is not None and not _pc_heat(image, shift)[0]


def _pc_dim_skill_shift(image, template):
    from PIL import Image, ImageFilter

    # The grey outline has little contrast against the arena behind it.
    # Subtract the local background before matching across the same ±3 px.
    glyph, pattern = template
    for shift in (0, 40):
        value = np.asarray(image.crop((1185 + shift, 570, 1223 + shift, 602))).min(2)
        if value.max() >= 173:
            continue
        # A flat or blurred button can have low absolute error. Require
        # crisp edges and the same spatial pattern through the red flash.
        signed = value.astype(np.int16)
        sharpness = sum(np.abs(np.diff(signed, n=2, axis=i)).mean() for i in (0, 1))
        if sharpness < 13.5:
            continue
        background = Image.fromarray(value).filter(ImageFilter.GaussianBlur(2))
        edges = signed - np.asarray(background) > 8
        for dx in range(7):
            shape = edges[:, dx:dx+32].reshape(8, 4, 8, 4).mean((1, 3))
            if np.abs(shape - glyph).mean() >= .055:
                continue
            centered = shape - shape.mean()
            norm = np.linalg.norm(centered)
            if norm and (centered * pattern).sum() >= .89 * norm:
                return shift
    return None


_QUENCH_ICON = _glyph(
    "00000000 10014510 41016531 00112420 13565730 15366420 34432310 12310000"
)


def _pc_quench_icon(value):
    # Cheap fixed-contrast check first. The PC icon can shake sideways.
    base = value[2:-2]
    bright = base > 148
    for dx in range(7):
        shape = bright[:, dx:dx+32].reshape(8, 4, 8, 4).mean((1, 3))
        if np.abs(shape - _QUENCH_ICON).mean() < .057:
            return True

    # During a hit the icon also shifts up/down by 2px. Its white strokes
    # occupy about 18% of the search strip. Require contrast, the outline
    # and a correlated density pattern before accepting a shifted icon.
    background, level, peak = np.percentile(base, (50, 82, 97))
    # Cast glare lifts the backing to 148, with the same white strokes at 209.
    contrast = 60 if peak >= 200 else 90
    if not (35 <= background <= 150 and level >= 125 and peak - background >= contrast):
        return False
    # The 82nd percentile can land on the flat white core itself.
    windows = np.lib.stride_tricks.sliding_window_view(value > min(190, level), (32, 32))
    shapes = windows.reshape(5, 7, 8, 4, 8, 4).mean((3, 5))
    errors = np.abs(shapes - _QUENCH_ICON).mean((2, 3))
    if errors.min() >= .061:
        return False
    best = shapes.reshape(-1, 64)[errors.argmin()]
    return np.corrcoef(best, _QUENCH_ICON.ravel())[0, 1] > .91


def _pc_quench_identity(image, bar):
    if _quench_gold(bar) is None:
        return Controls()
    for shift in (0, 40):
        patch = np.asarray(image.crop((1111 + shift, 631, 1149 + shift, 667)))
        if _pc_quench_icon(patch.min(2)):
            break
    else:
        # Q can switch to cooldown digits before E recentres. Use its
        # silhouette for identity only, never to grant a skill here.
        if (shift := _pc_skill_shift(image, CINDER)) is None:
            return Controls()
    heat, prompt = _pc_heat(image, shift, require_chevron=True)
    return Controls(CINDER, pc=True, heat_full=heat, attack_prompt=heat and prompt)


def pc_controls(image):
    """Decode the PC skill layout and character-specific resources."""
    if image.size != BASE:
        return Controls()
    bar = np.asarray(image.crop((515, 610, 840, 668)), dtype=np.int16)
    for x in (0, 40):
        skill = np.asarray(image.crop((1188 + x, 570, 1220 + x, 602)))
        role = _pc_skill(skill)
        if role:
            break
    else:
        smoke = _pc_smoke(bar)
        if smoke is not None:
            role = CINDER
        elif _pc_ammo_pattern(bar):
            role = DETECTIVE
        elif _pc_cynthia_meter(bar):
            role = CYNTHIA
        elif _pc_fuel_strip(bar):
            role = CINDER
        else:
            return _pc_quench_identity(image, bar)
        bloom = role == DETECTIVE or role == CYNTHIA and _pc_fluff(bar) == 2
        x = _pc_skill_shift(image, role, bloom=bloom)
        if x is None:
            if smoke is False and _pc_spent_sweep(image, bar):
                return Controls(CINDER, pc=True, smoke_ready=False)
            if role == DETECTIVE:
                if _pc_gravity_full(bar):
                    # The full meter lights up the pistol. Six distinct
                    # diagonals plus the bar identify it, not a usable E/Q.
                    if rounds := _pc_rounds(bar):
                        return Controls(DETECTIVE, rounds=rounds, pc=True)
                elif _pc_empty_pistol(image, bar):
                    return Controls(DETECTIVE, rounds=0, reload_attack=True, pc=True, gravity=_pc_gravity(bar))
            return _pc_quench_identity(image, bar)
    ultimate = np.asarray(
        image.crop((1109 + x, 628, 1151 + x, 670)).resize((80, 80)), dtype=np.int16
    )
    ready = _ultimate(ultimate, role)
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
        if rounds == 0 and not _pc_ammo_pattern(bar):
            # A black mask behind a stationary E is not an empty magazine.
            rounds = None
        full = _pc_gravity_full(bar)
        return Controls(
            role,
            True,
            ready,
            rounds=rounds,
            gravity_full=full,
            gravity=_pc_gravity(bar),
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
        smoke_ready=_pc_smoke(bar) if role == CINDER else None,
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
