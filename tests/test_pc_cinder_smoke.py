"""Replay the PC quench bar independently of character rotation decisions."""

import pytest
from PIL import Image

from msa.combat_hud import CINDER, DETECTIVE, Controls, pc_controls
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
    assert not read(a).role
    c = pc_controls(Image.fromarray(a), adaptive=True)
    assert c.role == CINDER and c.smoke_ready
    a[647:656, 515:551] = 0
    assert not pc_controls(Image.fromarray(a), adaptive=True).role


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
        assert read(a) == Controls()
        assert pc_controls(Image.fromarray(a), adaptive=True) == Controls(
            CINDER, pc=True, smoke_ready=False
        )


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
    assert pc_controls(Image.fromarray(a), adaptive=True) == Controls()


def test_wolf_sweep_rearms_after_two_disabled_frames_then_two_full_frames():
    from tests.test_cinder_quench import quench as start_quench

    rot = start_quench()
    # Frames 025–030, followed by two simulated full-bar frames.
    obscured = spent_sweep()
    obscured[650:655, 728:747] = (234, 211, 72)
    frames = (quench(), quench(dx=1), quench(), obscured,
              spent_sweep(), spent_sweep(1, 0), quench(), quench(dx=-1))
    moves = [play(rot, pc_controls(Image.fromarray(a), adaptive=True),
                  2 + i * .625, seconds=178 - i // 2)
             for i, a in enumerate(frames)]
    assert [i for i, move in enumerate(moves) if move.name == "技能"] == [1, 7]
    assert all(move.name in ("等待", "普攻", "技能") and not move.hold for move in moves)
