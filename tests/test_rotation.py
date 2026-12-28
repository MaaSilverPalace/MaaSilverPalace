"""Offline decision tests. No ADB, live account, or recorded screenshots required."""

from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from msa.combat_hud import (
    CINDER,
    CYNTHIA,
    DETECTIVE,
    SKILL,
    ULTIMATE,
    Controls,
    _bullets,
    _flame,
    _gravity,
    read_controls,
)
from msa.party import Party
from msa.rotation import BASIC, WAIT, Rotation


def act(r, c, t, seconds=None, **kwargs):
    seconds = 180 - int(t) if seconds is None else seconds
    move = r.choose(c, t, seconds, **kwargs)
    if move != WAIT:
        r.sent(move, c, t, seconds)
    return move


@pytest.mark.parametrize("pc", [False, True])
def test_adaptive_fallback_requires_fresh_evidence_and_discards_previous_combo(pc):
    r = Rotation("adaptive")
    missing = Controls(pc=pc, skill=True, ultimate=True, heat_full=True, attack_prompt=True)
    known = Controls(DETECTIVE, pc=pc, skill=True, rounds=4)
    assert act(r, known, 0) == WAIT
    assert act(r, known, .5).name == "技能"
    assert act(r, missing, 1) == WAIT
    assert not r.chain and not r.feedback and not r.follow_up
    assert act(r, missing, 1.2, switch=2, urgent=True) == BASIC
    r.interrupt()
    assert act(r, missing, 2) == WAIT
    other = replace(missing, role="未适配角色")
    assert act(r, other, 2.1) == WAIT
    assert act(r, other, 2.3, switch=2, urgent=True) == BASIC
    assert act(r, known, 3) == WAIT
    assert act(r, known, 3.5).name == "技能"


def test_detective_ammo_short_combo_and_basic_followup():
    r = Rotation("burst")
    d = Controls(DETECTIVE, skill=True, rounds=6)
    assert act(r, d, 0) == WAIT
    assert [
        act(r, replace(d, rounds=n), t / 2).name for t, n in enumerate([6, 5, 4, 3], 1)
    ] == ["技能", "技能", "技能", "普攻"]
    assert act(r, replace(d, rounds=0), 3) == BASIC
    assert act(r, replace(d, rounds=None), 4) == BASIC
    assert act(r, d, 5).point == SKILL
    # Unchanged ammo inside the readback window waits instead of clearing the combo.
    assert act(r, d, 5.5) == WAIT


def test_detective_waits_for_ammo_readback_within_combo_window():
    r = Rotation("skills")
    d = Controls(DETECTIVE, skill=True, rounds=3)
    assert act(r, d, 0) == WAIT
    assert act(r, d, .5).point == SKILL
    assert act(r, d, .8) == WAIT
    assert act(r, replace(d, rounds=None), 1.1) == WAIT
    move = act(r, replace(d, rounds=2), 1.4)
    assert move.point == SKILL and "第 2 次短按" in move.reason
    # A contradictory reading ends the combo without another skill.
    assert act(r, replace(d, rounds=0), 1.8) == BASIC
    # The deadline ends the combo without re-firing the skill.
    r = Rotation("skills")
    act(r, d, 0)
    act(r, d, .5)
    assert act(r, d, 1.2) == WAIT
    assert act(r, d, 2.1) == BASIC


def test_detective_third_shot_confirmation_preempts_gravity_hold():
    r = Rotation("burst")
    d = Controls(DETECTIVE, skill=True, rounds=3)
    act(r, d, 0)
    assert act(r, d, .5).point == SKILL
    assert act(r, replace(d, rounds=2), .9).point == SKILL
    assert act(r, replace(d, rounds=1), 1.3).point == SKILL
    assert act(r, replace(d, rounds=1), 1.6) == WAIT
    full = replace(d, rounds=0, gravity_full=True)
    follow = act(r, full, 1.9)
    assert follow.name == "普攻" and not follow.hold and "第三段" in follow.reason


def test_detective_follows_third_shot_before_spending_gravity():
    r = Rotation("party")
    d = Controls(DETECTIVE, skill=True, rounds=6)
    act(r, d, 0)
    for i in range(3):
        assert act(r, replace(d, rounds=6 - i), (i + 1) / 2).point == SKILL
    full = replace(d, rounds=3, gravity_full=True)
    follow = act(r, full, 2, switch=157)
    assert follow.name == "普攻" and not follow.hold and "第三段" in follow.reason
    assert act(r, full, 2.5).name == "技能长按"


def test_detective_long_only_at_full_gravity_and_no_repeated_holds():
    d = Controls(DETECTIVE, skill=True, rounds=3)
    r = Rotation("burst")
    act(r, d, 0)
    assert act(r, d, 0.4).name == "技能"
    full = replace(d, gravity_full=True, rounds=2)
    a = act(r, full, 0.9)
    assert a.hold and a.point == SKILL
    assert act(r, full, 1.2) == WAIT
    assert not act(r, full, 5).hold
    act(r, d, 5.5)
    act(r, d, 6)
    assert act(r, full, 7).hold


def test_cinder_sweep_heat_and_quench():
    r = Rotation("party")
    c = Controls(CINDER, skill=True)
    assert act(r, c, 0) == act(r, c, 0.5) == BASIC
    assert act(r, replace(c, fuel_ready=True), 1).point == SKILL
    assert act(r, c, 1.6) == WAIT
    assert act(r, replace(c, heat_full=True), 2.2) == BASIC
    hot = replace(c, heat_full=True, attack_prompt=True)
    assert act(r, hot, 3) == WAIT
    charged = act(r, hot, 3.5)
    assert charged.hold and charged.point is None
    ult = replace(c, ultimate=True)
    act(r, ult, 5)
    assert act(r, ult, 5.5, seconds=174).point == ULTIMATE
    # Cold frames can re-arm the detector, but neither the finisher nor a
    # routine switch should be sent while the 12s state is still running.
    act(r, replace(c, ultimate=False), 8)
    act(r, replace(c, ultimate=False), 9)
    act(r, ult, 10)
    assert act(r, ult, 40, seconds=163, switch=157) == BASIC
    assert act(r, ult, 41, seconds=162, switch=157) == BASIC
    assert act(r, ult, 42, seconds=161).point == ULTIMATE
    assert act(r, ult, 43, seconds=160, switch=237, urgent=True).point == (1143, 237)


def test_cinder_quench_protection_survives_paused_clock_and_unclear_frames():
    r = Rotation("party")
    ult = Controls(CINDER, ultimate=True)
    dim = Controls(CINDER, ultimate=False)
    assert act(r, ult, 0, seconds=180) == WAIT
    assert act(r, ult, 1, seconds=179).point == ULTIMATE
    # Unclear frame does not drop the protection or re-authorize the ultimate.
    assert act(r, Controls(), 2, seconds=178) == BASIC
    assert act(r, ult, 3, seconds=177) == BASIC
    assert act(r, ult, 4, seconds=176) == BASIC
    # Release the lit latch with two dark frames, still well inside 12 seconds.
    assert act(r, dim, 5, seconds=175) == BASIC
    assert act(r, dim, 6, seconds=174) == BASIC
    # Countdown paused at the same second: protection still holds.
    assert act(r, ult, 7, seconds=174, switch=157) == BASIC
    assert act(r, ult, 8, seconds=174, switch=157) == BASIC
    # Exactly 12 seconds of battle clock stays protected; 13 seconds ends it.
    assert act(r, ult, 9, seconds=167) == BASIC
    assert act(r, ult, 10, seconds=166).point == ULTIMATE


def test_cinder_pc_quench_hold_needs_consecutive_prompts_and_android_stays_closed():
    r = Rotation("party")
    pc = Controls(CINDER, pc=True, ultimate=True, skill=True)
    act(r, pc, 0)
    assert act(r, pc, .7, seconds=180).point == ULTIMATE
    hot = Controls(CINDER, pc=True, heat_full=True, attack_prompt=True)
    cool = Controls(CINDER, pc=True, heat_full=True)
    # Still inside quench: a single lit prompt frame is not enough.
    assert act(r, cool, 3, seconds=178) == BASIC
    assert act(r, hot, 3.5, seconds=177) == WAIT
    assert act(r, cool, 4, seconds=177) == BASIC
    assert act(r, hot, 4.5, seconds=176) == WAIT
    assert act(r, hot, 5, seconds=175).name == "普攻长按"
    # Android stays closed during quench even with consecutive prompts.
    a = Rotation("party")
    android = Controls(CINDER, ultimate=True)
    act(a, android, 0, seconds=180)
    assert act(a, android, .7, seconds=179).point == ULTIMATE
    lit = Controls(CINDER, heat_full=True, attack_prompt=True)
    assert act(a, lit, 3, seconds=177) == BASIC
    assert act(a, lit, 3.5, seconds=176) == BASIC


def test_cinder_never_charges_inside_quench_even_if_prompt_stays_visible():
    r = Rotation("party")
    c = Controls(CINDER, ultimate=True)
    act(r, c, 0)
    assert act(r, c, 1).point == ULTIMATE
    hot = replace(c, heat_full=True, attack_prompt=True, skill=True, fuel_ready=True)
    assert act(r, hot, 2) == act(r, hot, 9, switch=237) == BASIC
    assert act(r, hot, 13) == BASIC
    assert act(r, hot, 14).name == "普攻长按"


@pytest.mark.parametrize(
    "attack",
    [
        "00044100 33741600 03742650 14777883 05789650 15644620 00678410 00021001",
        "00033100 33741600 03641550 14766772 05688550 15632620 00677410 00021001",
    ],
)
def test_cynthia_mascot_outlasts_the_arrow_and_allows_only_verified_moves(attack):
    from msa.combat_hud import mascot_attack

    frame = np.zeros((720, 1280, 3), dtype=np.uint8)

    def glyph(x, y, side, layout):
        for k, digit in enumerate(layout.replace(" ", "")):
            xx = x + (k % 8 - 4) * side
            yy = y + (k // 8 - 4) * side
            block = frame[yy : yy + side, xx : xx + side]
            block[np.arange(side**2).reshape(side, side) < int(digit) * side**2 / 9] = (
                250
            )

    glyph(1020, 540, 10, attack)
    assert mascot_attack(Image.fromarray(frame))
    frame[470:489, 1013:1026] = 250
    assert not read_controls(Image.fromarray(frame)).role
    glyph(
        895,
        453,
        8,
        "00000000 00000000 17476400 04798710 06776800 18967924 14564740 05010000",
    )
    c = read_controls(Image.fromarray(frame))
    assert c.role == CYNTHIA and c.attack_prompt and c.skill
    r = Rotation("party")
    assert act(r, c, 0) == WAIT
    assert act(r, c, 0.5).hold
    frame[470:489, 1013:1026] = 0
    dim = read_controls(Image.fromarray(frame))
    assert dim.role == CYNTHIA and not dim.attack_prompt and dim.ultimate is False
    assert act(r, dim, 2).point == SKILL
    assert act(r, dim, 5) == BASIC
    frame[421:485, 863:927] = 0
    assert mascot_attack(Image.fromarray(frame))
    assert not read_controls(Image.fromarray(frame)).role


def test_cynthia_needs_a_fresh_prompt_and_sugar_recovery_across_switches():
    r = Rotation("party")
    ready = Controls(CYNTHIA, attack_prompt=True)
    act(r, ready, 0)
    assert act(r, ready, 1).hold
    act(r, Controls(CYNTHIA), 3)
    act(r, Controls(CYNTHIA), 4)
    act(r, Controls(DETECTIVE), 6)
    act(r, ready, 11)
    assert not act(r, ready, 50, seconds=140).hold
    assert act(r, ready, 51, seconds=139).hold


def test_cynthia_pc_half_stuck_does_not_repeat_followup_without_growth():
    r = Rotation("party")
    half = Controls(CYNTHIA, skill=True, pc=True, fluff=1)
    assert act(r, half, 0) == WAIT
    assert act(r, half, .6).name == "技能"  # jump, recorded tier half
    assert act(r, half, 1.9) == WAIT
    first = act(r, half, 2.4)
    assert first.name == "技能" and "第一次派生" in first.reason
    # The meter was already half before the follow-up and stays half.
    # Neither a second follow-up nor an enhanced skill may be authorized.
    stuck = act(r, half, 3.9)
    assert stuck == WAIT
    assert act(r, replace(half, fluff=None), 4.3) == WAIT
    # Once the follow-up window expires the round is abandoned.
    assert act(r, half, 4.7) == BASIC
    assert not r.bounces


def test_cynthia_pc_missing_fluff_never_fabricates_growth():
    r = Rotation("party")
    zero = Controls(CYNTHIA, skill=True, pc=True, fluff=0)
    act(r, zero, 0)
    act(r, zero, .6)  # jump with empty meter
    first = act(r, zero, 2.4)
    assert "第一次派生" in first.reason
    unknown = replace(zero, fluff=None)
    assert act(r, unknown, 3.9) == WAIT
    # Half appears after a missing reading; the recorded tier was empty, so
    # the growth is confirmed and the second follow-up is allowed.
    assert "第二次派生" in act(r, replace(zero, fluff=1), 4.5).reason


def test_cynthia_pc_full_needs_two_consecutive_frames():
    r = Rotation("party")
    ready = Controls(CYNTHIA, skill=True, pc=True, fluff=1)
    act(r, ready, 0)
    act(r, ready, .6)
    act(r, ready, 2.4)  # first follow-up while half
    full = replace(ready, fluff=2)
    assert act(r, full, 3.9) == WAIT
    assert "强化技能" in act(r, full, 4.1).reason


@pytest.mark.parametrize("mode, switch", [("party", 157), ("burst", None)])
def test_cynthia_checks_new_arrow_before_switch_or_jump(mode, switch):
    r = Rotation(mode)
    dim = Controls(CYNTHIA, skill=True, ultimate=False)
    lit = replace(dim, attack_prompt=True)
    assert act(r, dim, 0) == WAIT
    assert act(r, lit, 0.5, switch=switch) == WAIT
    move = act(r, lit, 0.65, switch=switch)
    assert move.name == "普攻长按" and move.hold


def test_cynthia_fleeting_arrow_does_not_charge_or_delay_emergency_switch():
    r = Rotation("party")
    dim = Controls(CYNTHIA, skill=True)
    lit = replace(dim, attack_prompt=True)
    assert act(r, dim, 0) == WAIT
    assert act(r, lit, 1) == WAIT
    assert act(r, dim, 1.15).point == SKILL
    assert act(r, lit, 5, switch=237, urgent=True).point == (1143, 237)


def test_cynthia_attack_hold_never_holds_the_jump_button():
    r = Rotation("party")
    c = Controls(CYNTHIA, skill=True, attack_prompt=True)
    act(r, c, 0)
    m = act(r, c, 0.5)
    assert m.hold and m.point is None
    m = act(r, c, 1.4)
    assert not m.hold and m.point == SKILL
    assert act(r, c, 2) == WAIT
    assert act(r, c, 3) == WAIT
    assert act(r, c, 4) == BASIC
    assert act(r, c, 7).point == SKILL


@pytest.mark.parametrize("role", [CINDER, DETECTIVE, CYNTHIA])
def test_ultimate_requires_ready_spent_ready_per_role(role):
    r = Rotation("skills")
    ready = Controls(role, ultimate=True)
    off = replace(ready, ultimate=False)
    assert act(r, ready, 0) == WAIT
    assert act(r, ready, 0.5).point == ULTIMATE
    r.interrupt()
    assert act(r, ready, 4) == BASIC
    assert act(r, ready, 20) == BASIC
    act(r, off, 21)
    act(r, ready, 22)
    assert act(r, ready, 23) == BASIC
    act(r, off, 24)
    act(r, off, 25)
    assert act(r, ready, 26) == WAIT
    assert act(r, ready, 27).point == ULTIMATE


def test_same_health_role_change_cannot_inherit_a_combo():
    r = Rotation("burst")
    d = Controls(DETECTIVE, skill=True, rounds=5)
    act(r, d, 0)
    assert act(r, d, 0.5).point == SKILL
    c = Controls(CINDER, skill=True, heat_full=True, attack_prompt=True)
    assert act(r, c, 0.9) == BASIC
    assert act(r, Controls(), 1.4) == BASIC
    assert act(r, c, 1.9) == BASIC
    assert act(r, c, 2.4).name == "普攻长按"


def test_modes_never_increase_authority():
    c = Controls(DETECTIVE, skill=True, gravity_full=True, rounds=2, ultimate=True)
    r = Rotation("basic")
    assert all(act(r, c, t, switch=157, urgent=True) == BASIC for t in range(7))
    r = Rotation("skills")
    assert all(not act(r, c, t, switch=157, urgent=True).hold for t in range(7))
    r = Rotation("burst")
    assert act(r, c, 0) == WAIT
    assert act(r, c, 1, switch=157, urgent=True).point == SKILL
    assert act(r, c, 1.5).point == ULTIMATE


@pytest.mark.parametrize("pc", [True, False])
@pytest.mark.parametrize("role", [DETECTIVE, CINDER, CYNTHIA])
@pytest.mark.parametrize("mode", ["skills", "burst", "party"])
def test_ready_skill_then_ultimate_preempt_routine_switch(pc, role, mode):
    r = Rotation(mode)
    dim = Controls(role, ultimate=False, pc=pc)
    ready = replace(
        dim, skill=True, ultimate=True, rounds=3, gravity_full=True,
        fuel_ready=True, heat_full=True, attack_prompt=True, fluff=2,
    )
    assert act(r, dim, 0) == BASIC
    assert act(r, ready, 1, switch=2 if pc else 157) == WAIT
    assert act(r, ready, 1.15, switch=2 if pc else 157).point == SKILL
    assert act(r, ready, 1.4) == WAIT
    assert act(r, ready, 3.6, switch=2 if pc else 157).point == ULTIMATE
    assert act(r, ready, 3.9) == WAIT
    if role != CINDER:
        assert act(r, ready, 6.3).point == SKILL
        assert act(r, ready, 8.7) == BASIC


def test_ultimate_interrupts_combo_but_not_an_emergency():
    r = Rotation("party")
    c = Controls(DETECTIVE, skill=True, rounds=6)
    act(r, c, 0)
    assert act(r, c, 0.4).point == SKILL
    ready = replace(c, rounds=5, ultimate=True)
    assert act(r, ready, 0.8) == WAIT
    assert act(r, ready, 0.95).point == ULTIMATE
    assert not r.chain
    r = Rotation("party")
    assert act(r, ready, 0) == WAIT
    assert act(r, ready, 0.2, switch=157, urgent=True).name == "切换角色"


def test_android_party_rotates_past_unknown_role_with_stable_reserve(monkeypatch):
    monkeypatch.setattr("msa.party.reserves", lambda image: (237,))
    party = Party()
    rotation = Rotation("party")
    hp = "9200/10000"
    party.observe(hp, 0)
    assert party.candidate(None, hp, 10.5) is None
    assert act(rotation, Controls(), 10.5) == BASIC
    target = party.candidate(None, hp, 11)
    assert target == 237
    move = act(rotation, Controls(), 11, switch=target)
    assert move.name == "切换角色" and move.point == (1143, 237)
    assert act(Rotation("skills"), Controls(), 11, switch=target) == BASIC


def test_reactor_needs_two_frames_and_living_portrait(monkeypatch):
    monkeypatch.setattr("msa.party.reserves", lambda image: (157,))
    party = Party()
    hp = "900/1000"
    party.observe(hp, 0)
    assert party.candidate(None, hp, 4, reactor=True) is None
    party.interrupt()
    assert party.candidate(None, hp, 4.5, reactor=True) is None
    assert party.candidate(None, hp, 5, reactor=True) == 157
    party.sent(157, 5)
    assert party.observe("", 5.5) == "wait"
    assert party.observe("", 15) == "timeout"


def test_local_resource_readers():
    bar = np.zeros((61, 281, 3), dtype=np.int16)
    for i in range(6):
        assert _bullets(bar) == i
        bar[30:36, 12 + i * 15 : 20 + i * 15] = 250
    assert _bullets(bar) == 6
    bar[30:36, 27:35] = 0
    assert _bullets(bar) is None
    bar[49:53, 10:235] = [179, 162, 245]
    assert not _gravity(bar)
    bar[49:53, 235:270] = [179, 162, 245]
    assert _gravity(bar)
    bar[:] = 0
    bar[44:48, 45:120] = [245, 170, 68]
    assert _flame(bar) == (True, False)
    for x in (42, 70, 99, 118, 176, 196, 224, 252):
        bar[8:38, x : x + 3] = [255, 175, 42]
    assert _flame(bar) == (True, False)
    bar[8:38, 145:151] = [255, 175, 42]
    assert _flame(bar) == (True, True)


def test_blank_tinted_and_bright_effects_do_not_identify_a_role():
    for color in ["white", "black", "#ee6437", "#893cd9", "#8b8fc2"]:
        assert read_controls(Image.new("RGB", (1280, 720), color)) == Controls()
    assert read_controls(Image.new("RGB", (640, 360))) == Controls()
