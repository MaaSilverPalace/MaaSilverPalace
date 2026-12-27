"""Replay the PC tier screen without starting a game or accepting a reward."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from msa import combat, energy, farming, pc_hud
from msa.flow import Manual
from msa.practice import Practice
from tests.combat_replay import Replay
from tests.combat_replay import stage as android_stage
from tests.test_pc_adaptation import replay, stage
from tests.test_pc_layout import city, hit, page

NAME = "证人的裁决"
SETTINGS = Practice(mode="skills", tier=4, cap=30)


def gate(dx=0, have=75, *, name=NAME, tier="四阶", price=30):
    view = stage(have)
    view.hits[:2] = [hit(name, 113, 43), hit(f"{name}·{tier}", 1035, 80)]
    view.hits[4:6] = [hit("进入历练", 1112 + dx, 657), hit(f"消耗：{price}", 1113, 621)]
    if have is None:
        view.hits.pop()
    view.unlocked_tier = 4
    return view


def trial(monkeypatch, *frames):
    runner, taps = replay(gate(), *frames)
    runner.vision.templates = {"battle_prize"}
    runner.expected_name = NAME
    monkeypatch.setattr(farming, "read_plan", lambda *_: {NAME: farming.Target(1, 4, "skills")})
    runner.battle_budget = 30
    runner.device.screenshot = Mock(wraps=runner.device.screenshot)
    finish = Mock(return_value=("entered", ""))
    monkeypatch.setattr(combat, "finish_round", finish)
    return runner, taps, finish


@pytest.mark.parametrize("opening", [
    [],
    [gate(), gate(have=None)],
    [gate(), page(), replace(gate(), transition=True)],
    [gate(-10), gate(11)],
])
def test_waits_for_two_new_frames_then_enters_once_at_latest_location(
    tmp_path, monkeypatch, opening
):
    runner, taps, finish = trial(monkeypatch, *opening, gate(-1), gate(3))
    assert combat.once(runner, SETTINGS, tmp_path) == ("entered", "")
    assert taps == [(1115, 657)]
    assert runner.device.screenshot.call_count == len(opening) + 3
    finish.assert_called_once()


def test_tick_with_drift_rechecks_new_balance_and_avoids_refill(tmp_path, monkeypatch):
    restore = Mock(side_effect=AssertionError("unexpected refill"))
    monkeypatch.setattr(energy, "restore", restore)
    runner, taps, finish = trial(
        monkeypatch, gate(0, 29), gate(2, 30), gate(have=None), gate(2, 30), gate(4, 30)
    )
    combat.once(runner, replace(SETTINGS, refill=True), tmp_path)
    assert taps == [(1116, 657)]
    assert finish.call_args.args[2]["before"]["have"] == "30/240"
    restore.assert_not_called()


def test_refill_discards_previous_position_and_rechecks_receipt(tmp_path, monkeypatch):
    restore = Mock(return_value="80/240")
    monkeypatch.setattr(energy, "restore", restore)
    runner, taps, finish = trial(
        monkeypatch, gate(-7, 20), gate(-6, 20), gate(0, 80),
        gate(have=None), gate(5, 80), gate(7, 80)
    )
    combat.once(runner, replace(SETTINGS, refill=True), tmp_path)
    restore.assert_called_once()
    assert taps == [(1119, 657)]
    assert finish.call_args.args[2]["before"]["have"] == "80/240"


def test_refill_balance_conflict_cannot_retry_or_enter(tmp_path, monkeypatch):
    restore = Mock(return_value="80/240")
    monkeypatch.setattr(energy, "restore", restore)
    runner, taps, finish = trial(
        monkeypatch, gate(0, 20), gate(1, 20), gate(have=None), gate(0, 79), gate(1, 79)
    )
    with pytest.raises(Manual, match="精力"):
        combat.once(runner, replace(SETTINGS, refill=True), tmp_path)
    restore.assert_called_once()
    assert not taps
    finish.assert_not_called()


@pytest.mark.parametrize("frames", [
    [gate(-5), gate(6)] * 3,
    [gate(), gate(have=None)] * 3,
    [gate(), gate(name="实战锻炼"), gate(), gate()],
    [gate(), gate(tier="三阶"), gate(), gate()],
    [gate(), gate(have=None, price=60), gate(), gate()],
    [gate(), page(), gate(have=74), gate(have=74)],
    [gate(), gate(have=76), gate(have=77), gate(have=77)],
    [gate(), gate(have=241), gate(), gate()],
    [gate(), replace(gate(), hits=gate().hits + [hit("40/240+", 1122, 39)]), gate(), gate()],
    [gate(), replace(gate(), hits=gate().hits + [hit("消耗：60", 1114, 621)]), gate(), gate()],
    [gate(), replace(gate(), hits=gate(tier="三阶").hits[1:]), gate(), gate()],
    [gate(), replace(gate(), hits=gate().hits + [hit("确认", 640, 500)]), gate(), gate()],
])
def test_unstable_or_conflicting_stage_never_submits(tmp_path, monkeypatch, frames):
    runner, taps, finish = trial(monkeypatch, *frames)
    with pytest.raises(Manual):
        combat.once(runner, SETTINGS, tmp_path)
    assert not taps
    finish.assert_not_called()


def test_known_page_change_cannot_resume_from_a_later_gate(tmp_path, monkeypatch):
    world = city()
    pc_hud.enrich(world)
    runner, taps, finish = trial(monkeypatch, gate(), world, gate(), gate())
    with pytest.raises(Manual, match="离开"):
        combat.once(runner, SETTINGS, tmp_path)
    assert not taps
    finish.assert_not_called()


def test_weekly_count_conflict_is_remembered_across_blanks():
    runner, taps = replay(stage(90, weekly=True), page(), stage(90, weekly=True, left=2))
    runner.battle_name, runner.battle_tier, runner.weekly_left = "永恒与瞬息", "三阶", None
    with pytest.raises(Manual, match="本周奖励次数"):
        combat.stage(runner)
    assert not taps


def test_android_also_rechecks_after_a_missing_balance_and_uses_latest_point(
    tmp_path, monkeypatch
):
    first = android_stage()
    first.unlocked_tier = 1
    missing = replace(first, hits=first.hits[:-1])
    last = android_stage()
    last.hits[4] = hit("进入历练", 1042, 662)
    series = Replay(first, first, missing, first, last)
    finish = Mock(return_value=("entered", ""))
    monkeypatch.setattr(combat, "finish_round", finish)
    combat.once(series.runner(), replace(SETTINGS, tier=1), tmp_path)
    assert series.actions == [("tap", 1042, 662)]
    finish.assert_called_once()
