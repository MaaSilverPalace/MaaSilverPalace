"""Replay the observed PC decline and exit controls without a client."""

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from msa import daily, energy, rewards, screens, vision
from msa.flow import Manual
from msa.practice import Practice
from tests.test_pc_adaptation import replay, stage
from tests.test_pc_layout import hit, page
from tests.test_pc_settlement import pc_offer
from tools.pc_probe_battle import confirm_exit, decline_reward, play_trials


def offer(dx=0, *, have=60):
    view = pc_offer()
    view.hits[3] = hit("放弃奖励", 525 + dx, 507)
    view.hits.append(hit(f"{have}/240", 1193, 39))
    return view


def exit_prompt(dx=0):
    return page(("将放弃奖励并退出当前历练，是否确认？", 636, 351),
                ("取消", 525, 425), ("确认", 754 + dx, 425))


def test_decline_after_gap_reads_latest_positions_and_exits_once():
    runner, taps = replay(offer(), page(), offer(-1), offer(3),
                          replace(exit_prompt(), transition=True), exit_prompt(-2),
                          page(), exit_prompt(1), exit_prompt(3),
                          exit_prompt(), page(), stage(), stage())
    decline_reward(runner)
    assert taps == [(528, 507), (757, 425)]


def test_no_decline_on_wrong_price():
    changed = offer()
    changed.hits[2] = hit("消耗x60获取奖励", 534, 318)
    runner, taps = replay(offer(), *[changed]*5)
    with pytest.raises(Manual):
        decline_reward(runner)
    assert not taps


def test_exit_never_confirms_another_prompt():
    changed = exit_prompt()
    changed.hits[0] = hit("是否确认领取奖励？", 636, 351)
    runner, taps = replay(exit_prompt(), *[changed]*5)
    with pytest.raises(Manual):
        confirm_exit(runner)
    assert not taps


def test_unstable_exit_button_never_uses_a_stale_position():
    runner, taps = replay(*([exit_prompt(-5), exit_prompt(5)] * 3))
    with pytest.raises(Manual):
        confirm_exit(runner)
    assert not taps


def test_stuck_exit_prompt_never_repeats_decline_or_confirmation():
    runner, taps = replay(offer(), offer(2), *([exit_prompt()] * 16))
    with pytest.raises(Manual, match="未核实返回画面"):
        decline_reward(runner)
    assert taps == [(527, 507), (754, 425)]


def test_balance_conflict_across_gap_never_declines_or_claims():
    runner, taps = replay(offer(), page(), offer(have=59), offer(have=59))
    with pytest.raises(Manual, match="精力读数冲突"):
        decline_reward(runner)
    assert not taps


def test_natural_tick_requires_new_pair_before_decline():
    runner, taps = replay(offer(), offer(1, have=61), offer(4, have=61),
                          exit_prompt(), exit_prompt(), stage(), stage())
    decline_reward(runner)
    assert taps == [(529, 507), (754, 425)]


@pytest.mark.parametrize("failure", [None, "wrong_stage", "refill", "already_claimed", "revision"])
def test_trial_handoff_requires_cancelled_exit_and_preserves_plan(tmp_path, monkeypatch, failure):
    name, serial = "逃犯的计谋", "pc-cn-test"
    plan = tmp_path / "battle-plans.json"
    saved = json.dumps({serial: {"Revision": "original", "Goals": [{"Name": "实战锻炼"}]}})
    plan.write_text(saved, encoding="utf-8")
    monkeypatch.setattr(vision, "USER", tmp_path)
    original = daily.STAGES, rewards.submit, energy.restore
    book = Mock()
    returned, inputs = [], []

    def run_request(runner, request):
        returned.append(getattr(runner, "pc_returned_stage", ""))
        assert request["battle"] == Practice(mode="skills", tier=0, cap=30, refill=False)
        if failure == "refill":
            energy.restore(runner, book, "10/240", request["battle"])
            pytest.fail("trial accepted a refill")
        row = dict(task=screens.battle_task("三阶", name), state="verified", progress="3/3")
        if failure == "already_claimed":
            row["claim"] = "single"
        book.latest.return_value = row
        rewards.submit(runner, book, row, request["battle"])
        pytest.fail("trial returned to the normal payout path")

    def handle(data):
        assert data["intent"] == "stage_single" and data["farmTargets"] == [name]
        assert not data["allowWeekly"] and data["farmRevision"] == "original"
        target = stage(have=60)
        if failure != "wrong_stage":
            target.hits[:2] = [hit(name, 113, 43), hit(name + "·三阶", 1035, 80)]
        runner, taps = replay(offer(), offer(2), exit_prompt(), exit_prompt(), target, target)
        inputs.append(taps)
        runner.single_stage = runner.battle_name = data["singleStage"]
        runner.farm_targets = data["farmTargets"]
        runner.farm_revision = "changed" if failure == "revision" and len(inputs) == 2 else "original"
        runner.battle_tier = "三阶"
        try:
            return worker._run_request(runner, dict(data, battle=Practice.parse(data["battle"])))
        except Manual:
            return "manual"

    worker = SimpleNamespace(handle=handle, _run_request=run_request, wait=lambda: None)
    if failure:
        with pytest.raises(RuntimeError, match="停止后续实测"):
            play_trials(worker, serial, name, 3, Mock())
    else:
        play_trials(worker, serial, name, 3, Mock())
    completed = 3 if not failure else int(failure == "revision")
    assert returned == (["", name, name] if not failure else [""])
    assert book.save.call_count == completed
    assert all(call.args[1] == "cancelled" for call in book.save.call_args_list)
    decline_only = [(527, 507), (754, 425)]
    expected = [decline_only] * completed
    if failure:
        expected.append(decline_only if failure == "wrong_stage" else [])
    assert inputs == expected
    assert plan.read_text(encoding="utf-8") == saved
    assert (daily.STAGES, rewards.submit, energy.restore) == original
    assert worker._run_request is run_request
