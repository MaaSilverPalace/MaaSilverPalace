"""Offline PC sword feedback from Knight III and the eight spent holds."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from msa import combat, combat_hud
from msa.combat_hud import CINDER, DETECTIVE, Controls
from msa.practice import Practice
from msa.rotation import BASIC, WAIT, Rotation

HOT = Controls(CINDER, pc=True, heat_full=True, attack_prompt=True, health=(7973, 9028))
HIT = replace(HOT, health=(7829, 9028), skill=True, smoke_ready=True)
COLD = replace(HOT, heat_full=False, attack_prompt=False)


def play(rot, c, t, seconds, kills=0, **options):
    move = rot.choose(c, t, seconds, kills=kills, **options)
    if move != WAIT:
        rot.sent(move, c, t, seconds)
    return move


def sword(mode="adaptive", first=HOT):
    rot = Rotation(mode)
    assert play(rot, first, 13.016, 168) == WAIT
    assert play(rot, HOT, 13.219, 168).hold
    return rot


@pytest.mark.parametrize("mode", ["adaptive", "party"])
def test_knight_blink_then_two_hits_recovers_once_after_life_stabilizes(mode):
    rot = sword(mode)
    # Frames 26–29. E becomes bright during recovery. Neither a tap nor
    # a sweep may interrupt the hold while its outcome is still uncertain.
    assert play(rot, replace(HOT, attack_prompt=False), 14.141, 167) == WAIT
    assert play(rot, replace(HIT, health=(7901, 9028)), 14.813, 167) == WAIT
    assert play(rot, HIT, 15.453, 166) == WAIT
    move = play(rot, HIT, 16.110, 166)
    assert move.hold and move.name == "普攻长按" and "受击" in move.reason
    for t in (17.1, 18.2, 18.8, 19.3):
        assert not play(rot, replace(HIT, health=(7290, 9028)), t, 164).hold
    # A new, independently verified full bar can start a new action.
    for t in (20, 20.45):
        assert not play(rot, COLD, t, 163).hold
    assert play(rot, HOT, 21, 162) == WAIT
    assert play(rot, HOT, 21.3, 162).hold


@pytest.mark.parametrize("change", [
    {"heat_full": False}, {"health": None}, {"health": (7829, 9010)},
    {"health": (0, 9028)}, {"role": ""}, {"role": DETECTIVE},
])
def test_spend_inconclusive_life_or_role_change_invalidates_recovery(change):
    rot = sword()
    assert not play(rot, replace(HIT, **change), 14.141, 167).hold
    assert not play(rot, HIT, 15.453, 166).hold
    assert not play(rot, HIT, 16.110, 166).hold


@pytest.mark.parametrize(("second", "t", "seconds", "kills"), [
    (HIT, 16.110, 167, 0), (HIT, 16.110, 162, 0), (HIT, 16.110, 166, 1),
    (HIT, 16.9, 165, 0), (replace(HIT, attack_prompt=False), 16.110, 166, 0),
    (replace(HIT, health=(7290, 9028)), 16.110, 166, 0),
])
def test_recheck_requires_same_encounter_prompt_and_recent_damage(second, t, seconds, kills):
    rot = sword()
    assert play(rot, HIT, 15.453, 166) == WAIT
    assert not play(rot, second, t, seconds, kills).hold


def test_prompt_flicker_discards_progress_but_keeps_original_deadline():
    rot = sword()
    for t, lit in ((14.8, True), (15.3, False), (15.6, True)):
        assert play(rot, replace(HIT, attack_prompt=lit), t, 166) == WAIT
    assert play(rot, HIT, 16, 166).hold


def test_no_hit_or_unstable_initial_health_never_arms_another_hold():
    for first, after in ((HOT, HOT), (HIT, HIT)):
        rot = sword(first=first)
        for t in (14.141, 14.813, 15.453, 16.110, 18):
            assert not play(rot, after, t, 166).hold


def test_emergency_swap_interrupts_the_hold_without_replaying_it():
    rot = sword("party")
    assert play(rot, HIT, 15.453, 166) == WAIT
    assert play(rot, HIT, 16.11, 166, switch=3, urgent=True).slot == 3
    for t in (16.3, 16.6):
        assert not play(rot, HIT, t, 166).hold


@pytest.mark.parametrize("interval", [300, 600])
@pytest.mark.parametrize("status", ["ready", "flicker", "cold", "ended"])
def test_pc_sword_can_be_seen_during_normal_attack_delay(monkeypatch, interval, status):
    clock = [0.]
    reads, actions = [], []
    runner = Mock(battle_name="骑士的决斗", battle_tier="三阶")
    runner.device.is_pc = True
    runner.clock = lambda: clock[0]
    runner.wait = lambda seconds=0: clock.__setitem__(0, clock[0] + seconds)
    runner.device.combat_action.side_effect = lambda move, ms: actions.append((clock[0], move))
    active = combat.Hud(0, 168, (640, 360), "7973/9028", 1)

    def scan(*args, **kwargs):
        end = len(actions) >= 2 or (status == "ended" and clock[0] >= .2)
        return replace(active, kills=1) if end else active

    def controls(_):
        reads.append(clock[0])
        if len(reads) == 1 or status == "cold" or (status == "flicker" and clock[0] >= .25):
            return COLD
        return HOT

    monkeypatch.setattr(combat, "scan", scan)
    monkeypatch.setattr(combat_hud, "pc_controls", controls)
    combat.fight(runner, Practice(mode="adaptive", interval_ms=interval))
    assert actions[0][1] == BASIC and reads[1] < .3
    if status == "ended":
        assert len(actions) == 1
    else:
        gap = actions[1][0] - actions[0][0]
        if status == "ready":
            assert interval / 1000 <= gap < .65 and actions[1][1].hold
        else:
            assert gap >= .65 and actions[1][1] == BASIC
