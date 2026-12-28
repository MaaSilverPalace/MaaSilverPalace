"""Offline wolf hunt replays for an interrupted detective beam."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from msa import combat, combat_hud
from msa.combat_hud import CINDER, DETECTIVE, Controls
from msa.practice import Practice
from msa.rotation import SKILL, WAIT, Rotation

FULL = Controls(
    DETECTIVE, pc=True, skill=True, rounds=1, gravity=100, gravity_full=True,
    health=(5899, 9085),
)
HIT = replace(FULL, health=(4656, 9085))


def play(rot, c, t, seconds, kills=0):
    move = rot.choose(c, t, seconds, kills=kills)
    if move != WAIT:
        rot.sent(move, c, t, seconds)
    if move.name == "技能长按":
        assert move.hold and move.point == SKILL
    return move.name


def beam(mode="adaptive", c=FULL):
    rot = Rotation(mode)
    play(rot, c, 37.157, 141)
    assert play(rot, c, 37.750, 141) == "技能长按"
    return rot


def test_wolf_045_to_047_rechecks_damage_then_recovers_only_once():
    rot = beam()
    # Trial 9, frames 045–047. Damage, identical ammo, no gravity spent.
    assert play(rot, HIT, 39.703, 139) == "等待"
    assert play(rot, HIT, 40.328, 138) == "技能长按"
    # Even another interruption cannot trigger a third hold on the same bar.
    hit_again = replace(HIT, health=(3724, 9085))
    for t, seconds in [(42.313, 136), (42.907, 136), (43.687, 135)]:
        assert play(rot, hit_again, t, seconds) != "技能长按"


def test_wolf_017_damage_does_not_cancel_a_beam_that_spent_gravity():
    # Trial 4, frames 016–018. HP also fell, but the beam fired normally.
    rot = Rotation("adaptive")
    ready = replace(FULL, rounds=3, ultimate=True, health=(8808, 9085))
    spent = replace(ready, gravity=0, gravity_full=False, health=(8656, 9085))
    play(rot, ready, 12.843, 165)
    assert play(rot, ready, 13.390, 165) == "技能长按"
    assert play(rot, spent, 15.390, 163) == "绝技"
    assert play(rot, spent, 21.109, 162) != "技能长按"


def test_recovery_respects_two_second_minimum():
    rot = beam()
    for t in (39.0, 39.65):
        assert play(rot, HIT, t, 139) != "技能长按"
    assert play(rot, HIT, 39.80, 139) == "技能长按"


def test_one_high_hp_read_on_cast_cannot_create_a_fake_hit():
    rot = Rotation("adaptive")
    play(rot, HIT, 37.157, 141)
    assert play(rot, FULL, 37.750, 141) == "技能长按"
    # The initial and final HP agree. Only the cast frame read higher.
    for t, seconds in [(39.703, 139), (40.328, 138), (40.969, 138)]:
        assert play(rot, HIT, t, seconds) != "技能长按"


def test_consecutive_hits_need_a_stable_pair_and_allow_only_one_recovery():
    rot = beam()
    second = replace(HIT, health=(4150, 9085))
    assert play(rot, HIT, 39.703, 139) == "等待"
    assert play(rot, second, 40.328, 138) == "等待"
    assert play(rot, second, 40.969, 138) == "技能长按"
    third = replace(HIT, health=(3724, 9085))
    for t, seconds in [(42.922, 136), (43.547, 135), (44.188, 135)]:
        assert play(rot, third, t, seconds) != "技能长按"


@pytest.mark.parametrize("recovered", [False, True])
@pytest.mark.parametrize("gravity", [None, 0], ids=["obscured", "spent"])
def test_only_confirmed_spend_rearms_a_new_beam(recovered, gravity):
    rot = beam()
    start, seconds = 37.750, 141
    if recovered:
        assert play(rot, HIT, 39.703, 139) == "等待"
        assert play(rot, HIT, 40.328, 138) == "技能长按"
        start, seconds = 40.328, 138
    dim = replace(HIT, gravity=gravity, gravity_full=False, reload_attack=True)
    assert play(rot, dim, start + 1.95, seconds - 2) != "技能长按"
    assert play(rot, dim, start + 2.58, seconds - 3) != "技能长按"
    # The old recovery window has closed. A new cast needs a new bar.
    assert play(rot, HIT, start + 5.2, seconds - 5) != "技能长按"
    move = play(rot, HIT, start + 5.8, seconds - 6)
    assert (move == "技能长按") == (gravity == 0)


@pytest.mark.parametrize("change", [
    {"health": (5899, 9085)}, {"health": None}, {"health": (4656, 9010)},
    {"rounds": 2}, {"rounds": None}, {"skill": False},
    {"gravity": None}, {"gravity": 90, "gravity_full": False},
])
def test_missing_or_conflicting_feedback_does_not_repeat_the_beam(change):
    rot = beam()
    frame = replace(HIT, **change)
    for t, seconds in [(39.703, 139), (40.328, 138)]:
        assert play(rot, frame, t, seconds) != "技能长按"


@pytest.mark.parametrize("change", [
    {"health": (4150, 9085)}, {"rounds": 2}, {"role": CINDER}, {"skill": False},
])
def test_disagreement_on_the_confirming_frame_cancels_recovery(change):
    rot = beam()
    assert play(rot, HIT, 39.703, 139) != "技能长按"
    assert play(rot, replace(HIT, **change), 40.328, 138) != "技能长按"


@pytest.mark.parametrize(("t", "seconds", "kills"), [
    (41.3, 138, 0), (40.328, 136, 0), (40.328, 142, 0), (40.328, 140, 0), (40.328, 138, 1),
])
def test_expired_or_changed_encounter_cannot_confirm_recovery(t, seconds, kills):
    rot = beam()
    assert play(rot, HIT, 39.703, 139) != "技能长按"
    assert play(rot, HIT, t, seconds, kills) != "技能长按"


def test_feedback_does_not_survive_a_role_interruption():
    rot = beam()
    assert play(rot, HIT, 39.703, 139) != "技能长按"
    rot.interrupt()
    for t in (40.328, 40.969):
        assert play(rot, HIT, t, 138) != "技能长按"


@pytest.mark.parametrize("mode", ["adaptive", "party"])
@pytest.mark.parametrize("pc", [True, False])
def test_both_strategies_recover_interrupted_beams_only_on_pc(mode, pc):
    rot = beam(mode, replace(FULL, pc=pc))
    assert play(rot, replace(HIT, pc=pc), 39.703, 139) != "技能长按"
    assert (play(rot, replace(HIT, pc=pc), 40.328, 138) == "技能长按") is pc


@pytest.mark.parametrize(("after", "expected"), [("4656/9085", [45, 47]), ("5899/9085", [45])])
def test_fight_uses_current_hud_health_to_confirm_the_interruption(monkeypatch, after, expected):
    runner = Mock(battle_name="狼王的狩猎", battle_tier="三阶")
    runner.device.is_pc = True
    # Frames 044–047. Only the live HUD supplies health, never the skill strip.
    live = combat.Hud(0, 141, (640, 360), "5899/9085", 1)
    frames = iter([
        (.400, live), (.493, live),
        (.603, replace(live, seconds=139, hp=after)),
        (.525, replace(live, seconds=138, hp=after)),
        (.250, replace(live, seconds=136, kills=1, hp=after)),
        (.250, replace(live, seconds=136, kills=1, hp=after)),
    ])
    clock, index = 0., 43
    holds = []

    def wait(seconds=0):
        nonlocal clock
        clock += seconds

    def scan(*args, **kwargs):
        nonlocal index
        index += 1
        delay, hud = next(frames)
        wait(delay)
        return hud

    def send(move, ms):
        if move.name == "技能长按":
            assert ms == 650
            holds.append(index)
        wait(ms / 1000)

    runner.clock = lambda: clock
    runner.wait = wait
    runner.device.combat_action.side_effect = send
    monkeypatch.setattr(combat, "scan", scan)
    monkeypatch.setattr(combat_hud, "pc_controls", Mock(return_value=replace(FULL, health=None)))
    combat.fight(runner, Practice(mode="adaptive", burst_ms=650))
    assert holds == expected
