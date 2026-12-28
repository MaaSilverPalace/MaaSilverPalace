"""PC detective E-icon shake and magazine readback from the wolf fight."""

import pytest
from PIL import Image

from msa.combat_hud import CINDER, DETECTIVE, pc_controls
from msa.rotation import BASIC, WAIT, Rotation
from tests.test_pc_rotation import frame, play


def detective(dx, rounds, layout=40):
    a = frame(DETECTIVE, shift=layout + dx)
    # Six diagonal slots, including the dark blue empty strokes and the
    # contrasting gaps seen at one and two rounds in the PC recording.
    a[639:650, 531:616] = (107, 103, 97)
    for i, x in enumerate(range(541, 613, 12)):
        for dy in range(-3, 4):
            a[644 + dy, x - dy - 2:x - dy + 3] = (
                (237, 254, 255) if i < rounds else (12, 9, 32)
            )
    return a


def read(a):
    return pc_controls(Image.fromarray(a))


@pytest.mark.parametrize("layout", [0, 40])
@pytest.mark.parametrize(("dx", "rounds"), [(-3, 0), (2, 1), (-2, 4), (3, 6)])
def test_shifted_e_needs_six_visible_slots(layout, dx, rounds):
    a = detective(dx, rounds, layout)
    c = read(a)
    assert c.role == DETECTIVE and c.rounds == rounds
    assert c.reload_attack == (rounds <= 1)


@pytest.mark.parametrize("blank", [0, 12, 245])
def test_flat_background_is_not_a_magazine(blank):
    a = detective(-3, 0)
    a[639:650, 531:616] = blank
    assert not read(a).role


def test_stationary_pistol_with_missing_magazine_does_not_reload():
    a = frame(DETECTIVE, shift=40)
    c = read(a)
    assert c.role == DETECTIVE and c.rounds is None and not c.reload_attack
    rot = Rotation("adaptive")
    assert all(play(rot, c, t) in (WAIT, BASIC) for t in (0, .55, 1.25))


def test_grass_shading_the_outer_rows_still_needs_six_visible_diagonals():
    a = detective(-3, 3)
    for i, contrast in enumerate((19, 38, 24), start=3):
        for dy in (-2, -1, 1, 2):
            a[644 + dy, 547 + i * 12 - dy] = 9 + contrast
    assert read(a).rounds == 3
    # A single clear row above a completely lost stroke cannot rescue it.
    for dy in (-2, -1, 1, 2):
        a[644 + dy, 547 + 3 * 12 - dy] = 9
    assert not read(a).role


def test_magazine_cannot_identify_a_distant_or_dimmed_pistol():
    assert not read(detective(6, 4)).role
    a = detective(-3, 4)
    a[570:602, 1225:1257] //= 2
    assert not read(a).role


@pytest.mark.parametrize("layout", [0, 40])
def test_full_gravity_bloom_needs_magazine_and_a_distinct_white_pistol(layout):
    a = detective(0, 6, layout)
    icon = a[570:602, 1188+layout:1220+layout]
    icon[icon == 33] = 220
    assert read(a).role == DETECTIVE and not read(a).gravity_full
    a[654:658, 535:746] = [220, 208, 244]
    c = read(a)
    assert c.role == DETECTIVE and c.rounds == 6 and c.gravity_full
    a[639:650, 531:616] = 0
    assert not read(a).role


def test_bright_floor_and_pistol_flash_do_not_authorize_blind_skills():
    a = detective(-3, 5)
    for x, gap, stroke in zip(range(541, 613, 12), (158, 219, 217, 216, 210, 204),
                              (242, 229, 235, 241, 228, 6), strict=True):
        for dy in range(-2, 3):
            a[644 + dy, x - dy] = stroke
            a[644 + dy, x - dy + 6] = gap
    assert read(a).rounds == 5
    a[570:602, 1225:1263] = 255
    assert not read(a).role
    a[654:658, 533:749] = [220, 208, 244]
    c = read(a)
    assert c.role == DETECTIVE and c.rounds == 5
    assert not c.skill and c.ultimate is None and not c.reload_attack
    rot = Rotation("adaptive")
    assert all(play(rot, c, t) in (WAIT, BASIC) for t in (0, .55, 1.25))


def test_incomplete_or_contradictory_strokes_never_authorize_a_shifted_skill():
    a = detective(3, 2)
    a[639:650, 606:609] = (28, 26, 45)  # 17 levels of contrast on a shaded gap
    assert read(a).rounds == 2
    a[639:650, 596:609] = (12, 9, 32)  # no contrast for the last dark slot
    assert not read(a).role
    a = detective(3, 2)
    a[641:648, 586:593] = 240  # a lit slot after an empty one
    assert not read(a).role


@pytest.mark.parametrize(("rounds", "slot", "dx"), [(2, 3, -3), (1, 4, 2)])
def test_a_dark_background_pixel_cannot_hide_a_whole_gap(rounds, slot, dx):
    a = detective(dx, rounds)
    x = 547 + slot * 12
    a[644, x] = (12, 9, 32)
    c = read(a)
    assert c.role == DETECTIVE and c.rounds == rounds
    for dy in (-1, 1):
        a[644 + dy, x - dy] = (12, 9, 32)
    assert not read(a).role


def test_horizontal_shake_keeps_one_confirmed_shot_per_ammo_change():
    rot = Rotation("adaptive")
    samples = [(-2, 4), (3, 4), (2, 4), (-3, 3), (2, 3), (-2, 3)]
    actions = [play(rot, read(detective(dx, n)), i * .3).name
               for i, (dx, n) in enumerate(samples)]
    assert actions == ["等待", "技能", "等待", "等待", "技能", "等待"]


def refilling(slots):
    a = detective(-2, 3)
    for slot in slots:
        x = 541 + slot * 12
        for dy in range(-3, 4):
            a[644 + dy, x-dy-2:x-dy+3] = (68, 105, 239)
    return read(a)


def test_blue_refund_animation_preserves_identity_but_never_counts_as_ammo():
    # Wolf trial: both new bullets appeared blue under a shifted E before
    # turning white. Only the next two clear frames prove the refund.
    rot = Rotation("adaptive")
    for i, n in enumerate((5, 5, 4, 4, 3, 3)):
        play(rot, read(detective(0, n)), i * .3)
    blue = refilling((3, 4))
    assert blue.role == DETECTIVE and blue.rounds is None
    assert rot.feedback.preview(blue, 2.23)
    assert rot.feedback.first is None
    ready = read(detective(1, 5))
    assert rot.feedback.preview(ready, 2.4)
    assert play(rot, ready, 2.85).reason == "已回弹 2 发，接第三段"


@pytest.mark.parametrize("slots", [(3,), (3, 5), (4, 5), (3, 4, 5)])
def test_incoherent_blue_slots_do_not_identify_a_moving_pistol(slots):
    assert not refilling(slots).role


def test_wolf_hunt_shift_after_second_shot_preserves_short_attack_link():
    # Frames 16–23 of the first PC detective trial: elapsed seconds, ammo, E offset.
    samples = [
        (15.594, 3, 0), (16.203, 3, 0), (16.781, 3, 0), (17.375, 2, 0),
        (18.063, 2, 0), (18.672, 2, 3), (19.297, 1, 0), (19.859, 1, 0),
    ]
    rot = Rotation("adaptive")
    sent = []
    for t, n, dx in samples:
        move = play(rot, read(detective(dx, n)), t)
        if move != WAIT:
            sent.append((t, move.name, move.hold))
    assert sent == [(16.203, "技能", False), (18.063, "技能", False), (19.859, "普攻", False)]


@pytest.mark.parametrize(("width", "points"), [
    (0, 0), (27, 10), (49, 20), (69, 30), (133, 60), (196, 90), (213, 100),
])
def test_detective_gravity_readback_tracks_the_lit_head(width, points):
    a = detective(0, 4)
    a[654:658, 533:749] = (19, 18, 25)
    a[654:658, 533:533 + width] = (220, 208, 244)
    c = read(a)
    assert c.gravity == points
    assert c.gravity_full == (points == 100)


@pytest.mark.parametrize("background", [0, 18, 48])
def test_occluded_gravity_is_not_a_spent_bar(background):
    a = detective(0, 4)
    a[654:658, 533:749] = background
    assert read(a).gravity is None


def test_split_gravity_streak_is_not_an_impact():
    a = detective(0, 4)
    a[654:658, 535:574] = (220, 208, 244)
    a[654:658, 636:700] = (220, 208, 244)
    assert read(a).gravity is None


@pytest.mark.parametrize("other", ["blank", "missing_e", "cinder"])
def test_lost_identity_discards_previous_shot_even_if_ammo_change_matches(other):
    rot = Rotation("adaptive")
    assert play(rot, read(detective(-2, 4)), 0) == WAIT
    assert play(rot, read(detective(3, 4)), .2).name == "技能"
    gap = detective(3, 3)
    if other == "blank":
        gap[639:650, 531:616] = 0
    elif other == "missing_e":
        gap[570:602, 1225:1264] = 0
    else:
        gap = frame(CINDER, shift=40)
    c = read(gap)
    assert c.role == (CINDER if other == "cinder" else "")
    assert play(rot, c, .4) in (WAIT, BASIC)
    assert play(rot, read(detective(-3, 3)), .6) in (WAIT, BASIC)
    assert play(rot, read(detective(2, 3)), .8) in (WAIT, BASIC)
