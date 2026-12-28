"""PC sugar holds from the observed wolf and hero fights."""

from dataclasses import replace

import pytest

from msa.combat_hud import CYNTHIA, DETECTIVE, Controls
from msa.rotation import BASIC, WAIT, Rotation
from tests.test_rotation import act


FULL = Controls(CYNTHIA, pc=True, skill=True, attack_prompt=True, fluff=1.5)
EMPTY = replace(FULL, attack_prompt=False)


def begin(mode="adaptive"):
    rotation = Rotation(mode)
    assert act(rotation, FULL, -.25) == WAIT
    assert act(rotation, FULL, 0).name == "普攻长按"
    return rotation


@pytest.mark.parametrize("mode", ["adaptive", "party"])
def test_sugar_empties_after_the_next_normal_input_slot(mode):
    rotation = begin(mode)
    # The first hero hold still looked full at 1s, then dimmed at 1.52s.
    assert act(rotation, FULL, 1) == WAIT
    assert act(rotation, EMPTY, 1.52) == WAIT
    assert act(rotation, EMPTY, 1.79).name == "技能"
    assert not rotation.history[CYNTHIA].spent


def test_stuck_full_cup_allows_only_one_confirmed_retry_before_skills():
    rotation = begin()
    ready = replace(FULL, ultimate=True)
    for t in (1, 1.53, 1.79):
        assert act(rotation, ready, t) == WAIT
    retry = act(rotation, ready, 2.08)
    assert retry.hold and retry.name == "普攻长按" and retry.point is None
    assert act(rotation, ready, 3.1) == WAIT
    assert act(rotation, ready, 3.82).name == "绝技"
    # Replay the persistent full indicator beyond a whole sugar cycle.
    for n in range(8, 121):
        assert not act(rotation, ready, n / 2).hold


def test_single_missing_prompt_discards_the_old_pair_then_allows_confirmation():
    rotation = begin()
    assert act(rotation, FULL, 1.8) == WAIT
    assert act(rotation, EMPTY, 2.05) == WAIT
    assert act(rotation, FULL, 2.3) == WAIT
    assert act(rotation, FULL, 2.55).hold
    assert act(rotation, EMPTY, 3.75) == WAIT
    assert act(rotation, EMPTY, 4.05).name == "技能"


def test_cup_lighting_on_second_bounce_cannot_trigger_an_airborne_hold():
    rotation = Rotation("adaptive")
    empty = replace(EMPTY, fluff=0)
    assert act(rotation, empty, 0) == WAIT
    assert act(rotation, empty, .3).name == "技能"
    assert "第一次派生" in act(rotation, empty, 2.1).reason
    assert "第二次派生" in act(rotation, replace(EMPTY, fluff=1), 3.7).reason
    for t in (5.4, 5.9, 6.14, 6.75):
        assert act(rotation, FULL, t) == WAIT
    assert act(rotation, FULL, 7.1).hold


@pytest.mark.parametrize("late_action", ["绝技", "普攻长按"])
@pytest.mark.parametrize("interrupted", [False, True])
def test_late_prompt_waits_for_landing_after_basic_or_occlusion(late_action, interrupted):
    rotation = Rotation("adaptive")
    dark = replace(EMPTY, fluff=1, ultimate=False)
    assert act(rotation, dark, 0) == WAIT
    assert act(rotation, dark, .3).name == "技能"
    assert "第一次派生" in act(rotation, dark, 2.1).reason
    if interrupted:
        rotation.interrupt()
    else:
        assert act(rotation, dark, 4.41) == BASIC
    assert not rotation.bounces
    lit = replace(dark, ultimate=late_action == "绝技", attack_prompt=late_action == "普攻长按")
    for t in (4.70, 5, 5.32):
        assert act(rotation, lit, t) == WAIT
    assert act(rotation, lit, 5.41).name == late_action


@pytest.mark.parametrize("explicit", [True, False])
def test_leaving_the_field_clears_the_old_jump_not_the_skill_cooldown(explicit):
    rotation = Rotation("party")
    assert act(rotation, EMPTY, 0) == WAIT
    assert act(rotation, EMPTY, .3).name == "技能"
    if explicit:
        assert act(rotation, EMPTY, .9, switch=3, urgent=True).slot == 3
    else:
        act(rotation, Controls(DETECTIVE, pc=True), .9)
    lit = replace(EMPTY, ultimate=True)
    assert act(rotation, lit, 2.1) == WAIT
    assert act(rotation, lit, 2.4) == WAIT
    assert act(rotation, lit, 2.7).name == "绝技"


def test_finisher_takes_priority_only_after_recovery_and_two_full_readings():
    rotation = begin()
    finisher = replace(FULL, fluff=2)
    assert act(rotation, finisher, 1.05) == WAIT
    assert act(rotation, FULL, 1.50) == WAIT
    assert act(rotation, finisher, 1.81) == WAIT
    assert "强化技能" in act(rotation, finisher, 2.06).reason


def test_confirmed_consumption_blocks_false_relit_prompt_until_regeneration():
    rotation = begin()
    empty = replace(EMPTY, skill=False)
    full = replace(FULL, skill=False)
    assert act(rotation, empty, 1.45) == WAIT
    assert act(rotation, empty, 1.7) == BASIC
    for t in (1.95, 2.2, 2.6, 3.1, 39):
        assert act(rotation, full, t) == BASIC
    assert act(rotation, full, 40).hold


def test_stale_or_flashing_prompt_expires_without_blocking_the_next_skill():
    rotation = begin()
    for t, frame in ((1.75, FULL), (2.65, FULL), (2.9, EMPTY)):
        assert act(rotation, frame, t) == WAIT
    assert act(rotation, FULL, 3.15).name == "技能"


@pytest.mark.parametrize("impact", ["hit", "change", "static", "consumed", "missing"])
def test_interrupted_hold_needs_fresh_damage_and_two_lit_cup_reads(impact):
    rotation = Rotation("adaptive")
    before = replace(FULL, health=(2623, 3788), fluff=1)
    assert act(rotation, before, -.25) == WAIT
    assert act(rotation, before, 0).hold
    rotation.interrupt()
    # The escapee hit twice and the combat animation hid the HUD.
    first = replace(FULL, health=(2085, 3788))
    after = replace(FULL, health=(1816, 3788))
    if impact == "change":
        first = after = replace(after, health=(1200, 3300))
    if impact == "static":
        first = after = before
    if impact == "consumed":
        first = after = replace(after, attack_prompt=False)
    if impact == "missing":
        first = after = replace(after, health=None)
    assert act(rotation, first, 1.31) == WAIT
    assert not act(rotation, after, 1.88).hold
    assert act(rotation, after, 2.33).hold == (impact == "hit")
    rotation.interrupt()
    for t in (3.7, 4.1, 4.6):
        assert not act(rotation, replace(after, health=(1100, 3788)), t).hold


@pytest.mark.parametrize("health", [None, (2623, 3788)])
def test_brief_hud_gap_cannot_cancel_a_late_sugar_consumption(health):
    rotation = Rotation("adaptive")
    cup = replace(FULL, health=health)
    spent = replace(cup, attack_prompt=False)
    assert act(rotation, cup, -.25) == WAIT
    assert act(rotation, cup, 0).hold
    rotation.interrupt()
    assert act(rotation, cup, .83) == WAIT
    assert act(rotation, cup, 1.05) == WAIT
    assert act(rotation, spent, 1.52) == WAIT
    assert act(rotation, spent, 1.81).name == "技能"


@pytest.mark.parametrize("change", ["maximum", "healed", "down", "kills", "missing"])
def test_recovered_hold_revalidates_impact_until_the_actual_retry(change):
    rotation = Rotation("adaptive")
    before = replace(FULL, health=(2623, 3788))
    hit = replace(FULL, health=(1816, 3788))
    assert act(rotation, before, -.25, kills=0) == WAIT
    assert act(rotation, before, 0, kills=0).hold
    rotation.interrupt()
    assert act(rotation, replace(hit, health=(2085, 3788)), 1.31, kills=0) == WAIT
    assert act(rotation, hit, 1.88, kills=0) == WAIT
    last = {"maximum": (6600, 8900), "healed": before.health, "down": (0, 3788),
            "kills": hit.health, "missing": None}[change]
    assert act(rotation, replace(hit, health=last), 2.33, kills=int(change == "kills")) == WAIT
    assert not act(rotation, hit, 2.58, kills=0).hold
    assert act(rotation, hit, 2.87, kills=0).hold == (change == "missing")


@pytest.mark.parametrize("explicit", [True, False])
def test_hit_on_a_different_role_cannot_rearm_a_sugar_hold(explicit):
    rotation = Rotation("party")
    cup = replace(FULL, health=(2623, 3788))
    assert act(rotation, cup, -.25) == WAIT
    assert act(rotation, cup, 0).hold
    if explicit:
        assert act(rotation, cup, 1, switch=3, urgent=True).slot == 3
    else:
        act(rotation, Controls(DETECTIVE, pc=True), 1)
    for t in (1.31, 1.88, 2.33):
        assert not act(rotation, replace(cup, health=(1816, 3788)), t).hold


@pytest.mark.parametrize("interruption", ["missing", "switch", "reset", "other_role"])
def test_hold_retry_never_survives_an_interruption(interruption):
    rotation = begin("party")
    assert act(rotation, FULL, 1.8) == WAIT
    if interruption == "switch":
        assert act(rotation, FULL, 2, switch=3, urgent=True).slot == 3
    elif interruption == "missing":
        assert act(rotation, Controls(pc=True), 2) == WAIT
    elif interruption == "other_role":
        assert act(rotation, Controls(DETECTIVE, pc=True), 2) == BASIC
    else:
        rotation.interrupt()
    assert act(rotation, FULL, 2.25) == WAIT
    assert act(rotation, FULL, 2.5).name == "技能"
