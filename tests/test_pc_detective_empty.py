"""Disabled PC pistol after the second shot emptied the magazine."""

import numpy as np
import pytest
from PIL import Image, ImageFilter

from msa.combat_hud import CINDER, CYNTHIA, DETECTIVE, Controls, pc_controls
from tests.test_pc_detective_hud import detective, read
from tests.test_pc_rotation import frame

# Coarse edge densities from successive wolf trial frames 079–081.
FRAMES = (
    "00000100 02412022 31001422 20124231 13322111 04310100 15100011 34100110",
    "00000000 03422022 31002342 00134132 23232101 04320110 26100001 35110110",
    "00000000 02322022 21001232 00124122 02332112 04320110 03210001 34100110",
)


def empty(layout=40, dx=0, coverage=FRAMES[1]):
    a = detective(0, 0, layout)
    x = 1188 + layout
    a[570:602, x-3:x+35] = 82
    for y, row in enumerate(coverage.split()):
        for col, density in enumerate(row):
            for i in range(round(int(density) * 16 / 9)):
                a[570 + y * 4 + i // 4, x + dx + col * 4 + i % 4] = 120
    return a


@pytest.mark.parametrize("layout", [0, 40])
def test_empty_magazine_retains_identity_only_in_adaptive_mode(layout, monkeypatch):
    # Even a lit Q must not be inferred from a disabled pistol.
    monkeypatch.setattr("msa.combat_hud._ultimate", lambda *_: True)
    for dx, coverage in zip((0, 0, -3), FRAMES):
        a = empty(layout, dx, coverage)
        assert pc_controls(Image.fromarray(a)) == Controls()
        assert read(a) == Controls(DETECTIVE, pc=True, rounds=0, reload_attack=True)


def test_red_flash_and_recovery_do_not_interrupt_the_zero_ammo_link():
    from msa.rotation import Rotation
    from tests.test_pc_rotation import play

    rot = Rotation("adaptive")
    for i, n in enumerate((2, 2, 1, 1)):
        play(rot, read(detective(0, n)), .25 * i)
    # Edge densities for the red flash and the partially shifted grey icon.
    red = read(empty(coverage="00010100 03321021 31002321 00124021 03232111 14220100 14100000 34100110"))
    grey = read(empty(dx=3, coverage="00010000 04421131 20003341 10135131 13321211 04220110 25100010 44210110"))
    assert red == grey == Controls(DETECTIVE, pc=True, rounds=0, reload_attack=True)
    assert rot.feedback.preview(red, 1.)
    link = play(rot, grey, 1.46)
    assert link.name == "普攻" and not link.hold
    ready = read(detective(0, 2))
    assert rot.feedback.preview(ready, 2.31)
    assert play(rot, ready, 2.76).reason == "已回弹 2 发，接第三段"


def test_disabled_pistol_preserves_visible_partial_gravity_but_never_enables_e():
    a = empty()
    a[654:658, 533:749] = (19, 18, 25)
    a[654:658, 533:602] = (220, 208, 244)
    assert read(a) == Controls(DETECTIVE, pc=True, rounds=0, reload_attack=True, gravity=30)


@pytest.mark.parametrize("coverage", [
    "00000100 03432022 31001342 30134222 13342211 14220110 27100011 34100200",
    "00010000 03311021 31001211 00124121 02222101 03220110 14100000 32100100",
    "00010000 03421031 21003341 10134121 13231211 04210110 15200010 54110200",
])
def test_dim_pistol_requires_sharp_edges_and_the_same_spatial_pattern(coverage):
    a = empty(coverage=coverage)
    assert read(a) == Controls(DETECTIVE, pc=True, rounds=0, reload_attack=True)
    icon = a[570:602, 1225:1263]
    original = icon.copy()
    # Synthetic strokes have harder edges than the shaded in-game icon.
    icon[:] = np.asarray(Image.fromarray(original).filter(ImageFilter.GaussianBlur(.8)))
    assert not read(a).role
    icon[:] = original[:, ::-1]
    assert not read(a).role


@pytest.mark.parametrize("slot", range(6))
def test_one_missing_diagonal_rejects_empty_magazine(slot):
    a = empty()
    x = 541 + slot * 12
    a[641:648, x-5:x+6] = (108, 102, 97)
    assert read(a) == Controls()


@pytest.mark.parametrize("case", ["one_round", "flat", "black", "vertical", "full_gravity"])
def test_empty_pistol_needs_matching_resources(case):
    a = empty()
    if case == "one_round":
        a[639:650, 531:616] = detective(0, 1)[639:650, 531:616]
    elif case == "flat":
        a[639:650, 531:616] = (12, 9, 32)
    elif case == "black":
        a[639:650, 546:559] = 0
    elif case == "vertical":
        a[639:650, 536:547] = 103
        a[641:648, 539:544] = (12, 9, 32)
    else:
        a[654:658, 535:746] = (220, 208, 244)
    assert read(a) == Controls()


@pytest.mark.parametrize("case", [CINDER, CYNTHIA, "blank", "blur", "noise"])
def test_six_dark_slots_alone_cannot_identify_a_pistol(case):
    a = empty()
    icon = a[570:602, 1225:1263]
    if case in (CINDER, CYNTHIA):
        icon[:] = 82 + (frame(case, 40)[570:602, 1225:1263] > 200) * 38
    elif case == "blank":
        icon[:] = 82
    elif case == "blur":
        icon[:] = np.asarray(Image.fromarray(icon).filter(ImageFilter.GaussianBlur(1)))
    else:
        icon[:] = np.random.default_rng(22).integers(70, 120, icon.shape)
    assert read(a) == Controls()
