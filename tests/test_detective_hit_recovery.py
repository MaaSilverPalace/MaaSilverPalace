"""PC adaptive detective: damage during a short skill is not proof of a miss."""

from dataclasses import replace

import pytest

from msa.combat_hud import CINDER, DETECTIVE, Controls
from msa.rotation import SKILL, WAIT, Rotation

READY = Controls(DETECTIVE, pc=True, skill=True, rounds=5, gravity=30, health=(7247, 9085))
HIT = replace(READY, health=(6729, 9085))


def play(rot, c, t, seconds, kills=0):
    move = rot.choose(c, t, seconds, kills=kills)
    if move != WAIT:
        rot.sent(move, c, t, seconds)
    return move


def opener(c=READY, *, mode="adaptive", kills=0, rot=None):
    rot = rot or Rotation(mode)
    play(rot, c, 26.172, 152, kills)
    assert play(rot, c, 26.828, 152, kills).name == "技能"
    return rot


def third_shot():
    # Trial 9, frames 000–005. Include the intermediate ammo readings that
    # the live fast path saw between fully scanned frames.
    rot = Rotation("adaptive")
    full = replace(READY, rounds=6, gravity=0, health=(9085, 9085))
    assert play(rot, full, 0, 179) == WAIT
    assert play(rot, replace(full, ultimate=True), .688, 178) == WAIT
    assert play(rot, replace(full, ultimate=True), 1.328, 177).name == "技能"
    for t, end, seconds, rounds, gravity, q, name in (
        (1.7, 2.188, 176, 5, 0, None, "技能"),
        (2.45, 2.922, 176, 4, 10, True, "普攻"),
        (3.78, 4.500, 174, 6, 30, None, "技能"),
    ):
        c = replace(full, rounds=rounds, gravity=gravity, ultimate=q)
        assert play(rot, c, t, seconds) == WAIT
        assert play(rot, c, end, seconds).name == name
    return rot


def assert_restart(move):
    assert move.name == "技能" and move.point == SKILL and not move.hold
    assert "受击" in move.reason


def test_wolf_005_failed_third_shot_yields_to_two_confirmed_q_frames():
    rot = third_shot()
    hit = replace(HIT, rounds=6, health=(8808, 9085), ultimate=True)
    assert play(rot, hit, 5.782, 173) == WAIT
    assert play(rot, hit, 6.360, 172).name == "绝技"


def test_wolf_030_q_stayed_bright_after_008_so_restart_without_recasting_q():
    rot = Rotation("adaptive")
    q = replace(READY, ultimate=True, rounds=1, health=(8808, 9085))
    play(rot, q, 6.360, 172)
    assert play(rot, q, 7.047, 172).name == "绝技"
    rot.interrupt()  # the cut-in interrupted the combo, not the ultimate lock
    opener(replace(READY, ultimate=True), rot=rot)
    hit = replace(HIT, ultimate=True)
    assert play(rot, hit, 28.063, 150) == WAIT
    assert_restart(play(rot, hit, 28.672, 150))
    spent = replace(hit, rounds=4, gravity=40)
    assert play(rot, spent, 28.95, 149) == WAIT
    assert play(rot, spent, 29.35, 149).name == "技能"


def test_third_shot_recovery_is_a_new_opener_and_requires_fresh_ammo_feedback():
    rot = third_shot()
    hit = replace(HIT, rounds=6, health=(8808, 9085))
    assert play(rot, hit, 5.782, 173) == WAIT
    assert_restart(play(rot, replace(hit, ultimate=True), 6.36, 172))
    spent = replace(hit, rounds=5, gravity=40)
    assert play(rot, spent, 6.6, 172) == WAIT
    assert play(rot, spent, 7.0, 171).name == "技能"
    # One more spent round now leads to the fifth normal attack.
    second = replace(spent, rounds=4, gravity=60)
    assert play(rot, second, 7.3, 171) == WAIT
    assert play(rot, second, 7.7, 171).name == "普攻"


def test_recovery_is_bounded_even_if_the_restarted_shot_is_interrupted():
    rot = opener()
    assert play(rot, HIT, 28.063, 150) == WAIT
    assert_restart(play(rot, HIT, 28.672, 150))
    again = replace(HIT, health=(6107, 9085))
    assert play(rot, again, 29.9, 149) == WAIT
    assert play(rot, again, 30.5, 148).name in ("普攻", "等待")


def test_damage_does_not_cancel_confirmed_shots_or_a_real_two_round_refund():
    rot = opener()
    for t, seconds, hp, rounds, gravity, attack in (
        (27.1, 151, 6729, 4, 40, "技能"),
        (27.8, 150, 6107, 3, 60, "普攻"),
        (28.9, 149, 5899, 5, 60, "技能"),
    ):
        c = replace(HIT, health=(hp, 9085), rounds=rounds, gravity=gravity)
        assert play(rot, c, t, seconds) == WAIT
        move = play(rot, c, t + .4, seconds)
        assert move.name == attack and "受击" not in move.reason


@pytest.mark.parametrize("landed", [False, True])
def test_damage_cannot_replay_the_second_shot_or_force_a_missing_refund(landed):
    rot = opener()
    c = replace(READY, rounds=4, gravity=40)
    assert play(rot, c, 27.1, 151) == WAIT
    assert play(rot, c, 27.5, 151).name == "技能"
    if landed:
        c = replace(c, rounds=3, gravity=60)
        assert play(rot, c, 27.8, 150) == WAIT
        assert play(rot, c, 28.2, 150).name == "普攻"
    hit = replace(c, health=HIT.health)
    start = 28.2 if landed else 27.5
    assert play(rot, hit, start + 1.2, 149) == WAIT
    move = play(rot, hit, start + 1.8, 149)
    assert move.name in ("等待", "普攻") and "回弹" not in move.reason


@pytest.mark.parametrize("change", [
    {"health": None}, {"health": (6107, 9085)}, {"health": (6729, 9010)},
    {"health": READY.health}, {"skill": False}, {"role": CINDER},
    {"rounds": None}, {"rounds": 6}, {"gravity": None}, {"gravity": 40},
    {"gravity": 100, "gravity_full": True},
])
def test_disagreement_or_missing_confirmation_prevents_recovery(change):
    rot = opener()
    assert play(rot, HIT, 28.063, 150) == WAIT
    move = play(rot, replace(HIT, **change), 28.672, 150)
    assert move.name in ("等待", "普攻")


def test_one_late_damage_reading_cannot_prove_interruption():
    rot = opener()
    assert play(rot, READY, 28.063, 150) == WAIT
    assert play(rot, HIT, 28.672, 150).name in ("等待", "普攻")


def test_spend_seen_in_a_preview_rules_out_hit_recovery_even_if_ammo_returns():
    rot = opener()
    assert rot.feedback.preview(replace(READY, rounds=4), 27.1)
    assert play(rot, HIT, 28.063, 150) == WAIT
    assert play(rot, HIT, 28.672, 150).name in ("等待", "普攻")


def test_a_new_kill_invalidates_the_pending_second_shot():
    rot = opener()
    spent = replace(READY, rounds=4, gravity=40)
    assert play(rot, spent, 27.1, 151, kills=0) == WAIT
    for t in (27.5, 27.8):
        assert play(rot, spent, t, 151, kills=1).name in ("等待", "普攻")


@pytest.mark.parametrize(("elapsed", "seconds", "kills"), [
    (1.5, 150, 0), (2.51, 150, 0), (1.8, 148, 0),
    (1.8, 153, 0), (1.8, 151, 0), (1.8, 150, 1), (1.8, 150, None),
])
def test_recovery_window_and_encounter_must_still_match(elapsed, seconds, kills):
    rot = opener()
    assert play(rot, HIT, 28.063, 150) == WAIT
    assert play(rot, HIT, 26.828 + elapsed, seconds, kills).name in ("等待", "普攻")


@pytest.mark.parametrize(("snapshot", "kills"), [
    (replace(READY, health=None), 0), (replace(READY, gravity=None), 0), (READY, None),
])
def test_unknown_opening_resources_cannot_establish_a_missed_shot(snapshot, kills):
    rot = opener(snapshot, kills=kills)
    play(rot, HIT, 28.063, 150, kills=kills)
    assert play(rot, HIT, 28.672, 150, kills=kills).name in ("等待", "普攻")


@pytest.mark.parametrize("mode", ["adaptive", "party"])
@pytest.mark.parametrize("pc", [False, True])
def test_both_strategies_recover_after_verified_damage_only_on_pc(mode, pc):
    rot = opener(replace(READY, pc=pc), mode=mode)
    assert play(rot, replace(HIT, pc=pc), 28.063, 150).name in ("等待", "普攻")
    follow = play(rot, replace(HIT, pc=pc), 28.672, 150)
    if pc:
        assert_restart(follow)
    else:
        assert follow.name in ("等待", "普攻")
