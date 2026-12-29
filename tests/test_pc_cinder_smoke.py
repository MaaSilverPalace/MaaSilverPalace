"""Replay the PC quench bar independently of character rotation decisions."""

import pytest
from PIL import Image

from msa.combat_hud import CINDER, DETECTIVE, Controls
from tests.test_pc_rotation import frame, play, read


def quench(*, dx=0, dy=0, role=CINDER):
    image = frame(role, shift=40)
    # Gold guards and full gauge, without a lit heat sword.
    gold = (234, 211, 72)
    image[647:656, 515:551] = gold
    image[647:656, 748:761] = gold
    image[650:655, 567:747] = gold
    x, y = 799 + dx, 653 + dy
    key = image[y:y+9, x:x+5]
    key[:, 0] = key[[0, 8], :] = key[4, :4] = (197, 172, 122)
    return image


def test_smoke_prompt_recovers_from_shift_and_animation_without_rearming():
    dark = quench()
    dark[653:662, 799:804] //= 2
    missing = quench()
    missing[653:662, 799:804] = 0
    spent = quench()
    spent[650:655, 690:747] = (56, 22, 18)
    frames = (quench(dx=-2, dy=1), dark, missing, quench(dx=1, dy=-2), spent, quench())
    observations = [read(a) for a in frames]
    assert all(c.role == CINDER and not c.heat_full for c in observations)
    assert [c.smoke_ready for c in observations] == [True, None, None, True, False, True]


@pytest.mark.parametrize("dx,dy", [(-3, 0), (3, 1), (2, -1)])
def test_adaptive_recovers_moving_e_glyph_only_with_a_verified_quench_bar(dx, dy):
    a = quench()
    icon = a[570:602, 1228:1260].copy()
    a[570:602, 1228:1260] = 0
    a[570+dy:602+dy, 1228+dx:1260+dx] = icon
    c = read(a)
    assert c.role == CINDER and c.smoke_ready
    a[647:656, 515:551] = 0
    assert not read(a).role


@pytest.mark.parametrize("case", ["fuel", "one_guard", "gap", "partial", "glare", "stroke", "role"])
def test_full_gauge_and_e_prompt_are_independently_required(case):
    a = quench(role=DETECTIVE if case == "role" else CINDER)
    if case in ("fuel", "one_guard"):
        a[647:656, 515:551] = 0
        if case == "fuel":
            a[647:656, 748:761] = 0
            assert read(a).fuel_ready
    elif case == "gap":
        a[650:655, 625:655] = 0
    elif case == "partial":
        a[650:655, 738:747] = 0
    elif case == "glare":
        a[650:665, 795:810] = 255
    elif case == "stroke":
        a[653:662, 800:804] = 0
    assert read(a).smoke_ready is None


# Edge densities of the disabled sweep on successive PC wolf frames 029–030.
SPENT = (
    "00100000 01202131 12202432 01002221 00124130 02221131 23134402 10010031",
    "00100000 00302131 02202331 10013221 00133131 02321131 22134401 00010010",
)


def spent_sweep(index=0, dx=-1, layout=40):
    a = quench()
    a[653:662, 799:804] = 0
    a[650:655, 580 + 16 * index:747] = (84, 22, 13)
    a[570:602, 1228:1260] = 0
    x = 1188 + layout
    a[570:602, x-3:x+35] = 65
    for y, row in enumerate(SPENT[index].split()):
        for col, density in enumerate(row):
            for i in range(round(int(density) * 16 / 9)):
                a[570 + y * 4 + i // 4, x + dx + col * 4 + i % 4] = 100
    return a


@pytest.mark.parametrize("layout", [0, 40])
def test_spent_sweep_recovers_only_identity_and_consumption(layout, monkeypatch):
    monkeypatch.setattr("msa.combat_hud._ultimate", lambda *_: True)
    for index, dx in ((0, -3), (1, 3)):
        a = spent_sweep(index, dx, layout)
        assert read(a) == Controls(CINDER, pc=True, smoke_ready=False)


@pytest.mark.parametrize("case", [
    "guard", "mask", "tail", "partial", "blur", "missing", "other", "hot",
])
def test_dim_sweep_needs_both_guards_spent_bar_and_matching_icon(case):
    from PIL import ImageFilter

    a = spent_sweep()
    icon = a[570:602, 1225:1263]
    if case == "guard":
        a[647:656, 748:761] = 0
    elif case == "mask":
        a[650:655, 567:747] = 0
    elif case == "tail":
        a[650:655, 728:747] = (234, 211, 72)
    elif case == "partial":
        a[650:655, 567:705] = (234, 211, 72)
    elif case == "blur":
        icon[:] = Image.fromarray(icon).filter(ImageFilter.GaussianBlur(.8))
    elif case == "missing":
        icon[:] = 0
    elif case == "other":
        icon[:] = 65 + (frame(DETECTIVE, 40)[570:602, 1225:1263] > 200) * 35
    elif case == "hot":
        a[610:640, 545:739] = (246, 185, 52)
    assert read(a) == Controls()


def test_wolf_sweep_rearms_after_two_disabled_frames_then_two_full_frames():
    from tests.test_cinder_quench import quench as start_quench

    rot = start_quench()
    # Frames 025–030, followed by two simulated full-bar frames.
    obscured = spent_sweep()
    obscured[650:655, 728:747] = (234, 211, 72)
    frames = (quench(), quench(dx=1), quench(), obscured,
              spent_sweep(), spent_sweep(1, 0), quench(), quench(dx=-1))
    moves = [play(rot, read(a), 2 + i * .625, seconds=178 - i // 2)
             for i, a in enumerate(frames)]
    assert [i for i, move in enumerate(moves) if move.name == "技能"] == [1, 7]
    assert all(move.name in ("等待", "普攻", "技能") and not move.hold for move in moves)


def cooling_quench(layout, dx):
    # The gauge has partially filled since the last sweep, so it cannot
    # establish consumption. The alternate Q silhouette still identifies her.
    a = spent_sweep(layout=layout)
    a[650:655, 567:705] = (234, 211, 72)
    icon = "00000000 10014510 41016531 00112420 12555720 14366420 34332310 12310000"
    x = 1114 + layout + dx
    for y, row in enumerate(icon.split()):
        for col, density in enumerate(row):
            for i in range(round(int(density) * 16 / 9)):
                a[633 + y*4 + i//4, x + col*4 + i%4] = 230
    return a


@pytest.mark.parametrize("layout,dx", [(0, -2), (40, 3)])
def test_cooling_quench_glyph_confirms_identity_only(layout, dx):
    a = cooling_quench(layout, dx)
    assert read(a) == Controls(CINDER, pc=True)
    a[647:656, 748:761] = 0
    assert not read(a).role


def glowing_quench(layout, dx, background=76):
    a = cooling_quench(layout, dx)
    # The light fringe of Q widens the strokes against a bright arena.
    icon = a[633:665, 1111+layout:1149+layout]
    strokes = icon[:, :, 0] > 200
    icon[~strokes] = background
    fringe = ~strokes[1:] & strokes[:-1]
    fringe[:, ::2] = False
    icon[1:][fringe] = 154
    return a


@pytest.mark.parametrize("layout", [0, 40])
def test_glowing_q_tracks_cooling_sweep_and_holds_once_on_two_clear_arrows(layout):
    from msa.rotation import Rotation

    # PC 022–025. The sword is already hot but the first arrow is obscured.
    rotation = Rotation("adaptive")
    moves = []
    for index, dx in enumerate((1, 0, 1, -1)):
        a = glowing_quench(layout, dx)
        a[613:647, 545:737] = (247, 165, 51)
        x = 1074 + layout
        a[549:562, x:x+10] = 253
        if index:
            a[552:558, x:x+10] = 28
        c = read(a)
        assert c == Controls(CINDER, pc=True, heat_full=True, attack_prompt=index > 0)
        moves.append(play(rotation, c, 1 + index * .65))
    assert [i for i, m in enumerate(moves) if m.hold] == [2]
    assert all(m.name not in ("技能", "绝技") for m in moves)


@pytest.mark.parametrize("case", ["cold", "wrong_icon", "missing_guard", "dark_background"])
def test_glowing_quench_needs_the_glyph_and_guards_independently_of_heat(case):
    a = glowing_quench(40, 3, background=25 if case == "dark_background" else 88)
    if case == "cold":
        assert read(a) == Controls(CINDER, pc=True)
        return
    a[613:647, 545:737] = (247, 165, 51)
    if case == "wrong_icon":
        a[633:665, 1151:1189] = a[633:665, 1151:1189][::-1].copy()
    elif case == "missing_guard":
        a[647:656, 748:761] = 0
    assert read(a) == Controls()


@pytest.mark.parametrize("dy", [-2, 2])
def test_quench_vertical_jitter_confirms_only_identity(dy):
    a = glowing_quench(40, 2, background=102)
    icon = a[633:665, 1151:1189].copy()
    a[631:667, 1151:1189] = 102
    a[633+dy:665+dy, 1151:1189] = icon
    assert read(a) == Controls(CINDER, pc=True)
    a[633+dy:665+dy, 1151:1189] = icon[::-1]
    assert read(a) == Controls()


@pytest.mark.parametrize("background,peak", [(122, 210), (148, 209)])
def test_quench_cast_glare_preserves_only_the_matching_identity(background, peak):
    # Knight 015–022: bright ground under the cooling E and active Q.
    a = glowing_quench(40, 1, background)
    q = a[633:665, 1151:1189]
    q[q > 200] = peak
    assert read(a) == Controls(CINDER, pc=True)
    q[:] = q[::-1].copy()
    assert not read(a).role
    q[:] = q[::-1].copy()
    q[q > 200] = 190
    assert not read(a).role


def test_quench_cooldown_needs_the_shifted_sweep_and_independent_sword_prompt():
    # Knight 057: Q already shows a timer, the E prompt on the meter has faded.
    a = quench()
    a[653:662, 799:804] = 0
    a[650:655, 665:747] = 145
    a[570:602, 1226:1258] = a[570:602, 1228:1260].copy()
    assert read(a) == Controls(CINDER, pc=True)
    a[613:647, 545:737] = (247, 165, 51)
    a[549:562, 1114:1124] = 253
    a[552:558, 1114:1124] = 28
    assert read(a) == Controls(CINDER, pc=True, heat_full=True, attack_prompt=True)
    a[570:602, 1225:1263] = 77
    assert not read(a).role


def test_dim_e_requires_a_separate_sword_and_hollow_hold_arrow():
    from msa.rotation import Rotation

    a = cooling_quench(40, 1)
    a[613:647, 545:737] = (247, 165, 51)
    a[549:562, 1114:1124] = 253
    assert read(a).heat_full and not read(a).attack_prompt
    a[552:558, 1114:1124] = 28
    c = read(a)
    assert c == Controls(CINDER, pc=True, heat_full=True, attack_prompt=True)
    rot = Rotation("adaptive")
    assert play(rot, c, 1).name == "等待"
    assert play(rot, c, 1.22).name == "普攻长按"
    assert not play(rot, c, 2.3).hold
    a[613:647, 545:737] = 0
    assert not read(a).attack_prompt


@pytest.mark.parametrize("dx", [-3, 2, 3])
def test_partial_fuel_confirms_shifted_glyph_without_granting_a_sweep(dx):
    a = frame(CINDER, shift=40)
    icon = a[570:602, 1228:1260].copy()
    a[570:602, 1228:1260] = 0
    a[570:602, 1228+dx:1260+dx] = icon
    a[650:655, 535:605] = (235, 157, 67)
    assert not read(a).role
    a[650:655, 605:747] = (72, 23, 19)
    partial = read(a)
    assert partial.role == CINDER and not partial.fuel_ready
    a[650:655, 605:623] = (235, 157, 67)
    assert read(a).role == CINDER and read(a).fuel_ready
    for left, right, color in ((535, 555, 0), (656, 747, 0), (748, 761, (235, 157, 67))):
        bad = a.copy()
        bad[650:655, left:right] = color
        assert not read(bad).role
    a[570:602, 1228+dx:1260+dx] //= 2
    assert not read(a).role


@pytest.mark.parametrize("end", [746, 682])
def test_draining_fuel_can_confirm_shifted_sweep_but_not_without_a_glyph(end):
    a = frame(CINDER, shift=40)
    a[570:602, 1225:1257] = a[570:602, 1228:1260].copy()
    a[570:602, 1257:1260] = 0
    assert not read(a).role
    a[650:655, 535:end] = (235, 157, 67)
    assert read(a).role == CINDER and read(a).fuel_ready
    a[650:655, 570:632] = 0
    assert not read(a).role
    a[650:655, 535:end] = (235, 157, 67)
    a[570:602, 1225:1260] = 67
    assert not read(a).role
