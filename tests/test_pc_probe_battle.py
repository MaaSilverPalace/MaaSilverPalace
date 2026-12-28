"""Replay the observed PC decline and exit controls without a client."""

import json
from dataclasses import asdict, replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from msa import daily, energy, rewards, screens, vision
from msa.combat_modes import COMBAT_MODES
from msa.dungeons import GROUPS, energy_cost
from msa.flow import Manual
from msa.ledger import Ledger
from msa.pipeline.context import Stopped
from msa.practice import Practice
from tests.test_pc_adaptation import replay, stage
from tests.test_pc_layout import hit, page
from tests.test_pc_settlement import pc_offer
from tools.pc_probe import parser
from tools.pc_probe_battle import (
    TRIAL_STAGES,
    confirm_exit,
    decline_reward,
    play_trials,
    resume_trial,
    trial_settings,
)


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


def _victory(runner, name):
    task = screens.battle_task("三阶", name)
    return {
        "serial": runner.serial, "task": task, "state": "verified", "progress": "1/1",
        "before": {"item": task["name"], "cost": 30},
        "options": {"refill": False, "reward": "single", "rounds": 1, "cap": 30},
    }


def test_resume_verified_trial_only_closes_record_after_return(monkeypatch):
    name = "逃犯的计谋"
    returned = stage()
    returned.hits[:2] = [hit(name, 113, 43), hit(name + "·三阶", 1035, 80)]
    runner, taps = replay(offer(), offer(3), exit_prompt(), exit_prompt(2), returned, returned)
    book = Mock()
    row = book.latest.return_value = _victory(runner, name)
    follow = Mock()
    monkeypatch.setattr("msa.combat_nav.follow", follow)
    resume_trial(runner, book, name)
    follow.assert_called_once_with(runner)
    assert runner.reward_search.verified_win
    assert runner.battle_name == name and runner.battle_tier == "三阶"
    assert taps == [(528, 507), (756, 425)]
    assert book.save.call_args.args[:2] == (row, "cancelled")


@pytest.mark.parametrize("change", [
    {"serial": "other"}, {"claim": True}, {"receipt": True}, {"state": "pending"},
    {"progress": "0/1"}, {"task": screens.battle_task("三阶", "狼王的狩猎")},
    {"options": {"refill": True}}, {"before": {"cost": 60}},
])
def test_resume_rejects_another_task_or_spending_terms_before_motion(monkeypatch, change):
    runner, taps = replay()
    book = Mock()
    name = "逃犯的计谋"
    book.latest.return_value = _victory(runner, name) | change
    follow = Mock()
    monkeypatch.setattr("msa.combat_nav.follow", follow)
    with pytest.raises(Manual):
        resume_trial(runner, book, name)
    follow.assert_not_called()
    book.save.assert_not_called()
    assert not taps


REVISION = "6fc42847-71cb-47f8-b9e9-41906cc82721"


def save_plan(root, serial, *, enabled=True, mode="burst"):
    goal = {"Category": "行装整顿", "Name": "狼王的狩猎", "Limit": 3, "Marks": [], "Tier": 2, "Mode": mode}
    plan = {"Revision": REVISION, "Enabled": enabled, "Daily": False, "Since": "2025-01-01", "Goals": [goal]}
    raw = json.dumps({serial: plan})
    (root / "battle-plans.json").write_text(raw, encoding="utf-8")
    return raw


def test_trial_allows_each_ordinary_card_and_rejects_weekly_before_running():
    cli = parser()
    assert cli.parse_args(["trial"]).stage == "证人的裁决"
    normal = {stage for group in ("daily", "potential", "equipment", "technique")
              for stage in GROUPS[group]["stages"]}
    assert set(TRIAL_STAGES) == normal
    for name in normal:
        assert energy_cost(name) == 30
        for command in ("trial", "resume-trial"):
            assert cli.parse_args([command, "--stage", name]).stage == name
    worker = Mock()
    for name in (*GROUPS["cases"]["stages"], "未知历练"):
        with pytest.raises(ValueError, match="普通本"):
            play_trials(worker, "pc-cn-test", name, 1, Mock())
    worker.handle.assert_not_called()


def test_trial_mode_options_reject_invalid_mode_before_running(tmp_path, monkeypatch):
    monkeypatch.setattr(vision, "USER", tmp_path)
    cli = parser()
    assert cli.parse_args(["trial"]).mode is None
    assert COMBAT_MODES == ("adaptive", "party")
    for mode in COMBAT_MODES:
        assert cli.parse_args(["trial", "--mode", mode]).mode == mode
    for mode in ("basic", "skills", "burst"):
        with pytest.raises(SystemExit) as error:
            cli.parse_args(["trial", "--mode", mode])
        assert error.value.code == 2
    worker = Mock()
    with pytest.raises(ValueError, match="实测仅支持角色适配、多角色轮换"):
        play_trials(worker, "pc-cn-test", "狼王的狩猎", 1, Mock(), mode="basic")
    worker.handle.assert_not_called()


def test_trial_inherits_only_combat_inputs_and_resolves_matching_stage(tmp_path):
    book = Ledger("local", Mock(), tmp_path)
    target = "狼王的狩猎"
    assert trial_settings(book, target) == (Practice(mode="adaptive", cap=30), None)
    saved = Practice(mode="adaptive", seconds=300, hold_ms=80, interval_ms=400, burst_ms=900,
                     presses=5, reward="double", refill=True, refill_limit=-1,
                     reserve=90, tier=4, rounds=4, cap=240)
    path = tmp_path / "settings.json"
    raw = json.dumps({"Practice": asdict(saved)})
    path.write_text(raw, encoding="utf-8-sig")
    expected = Practice(mode="adaptive", seconds=300, hold_ms=80, interval_ms=400, burst_ms=900, cap=30)
    assert trial_settings(book, target) == (expected, None)
    save_plan(tmp_path, "another", mode="party")
    assert trial_settings(book, target) == (replace(expected, mode="party"), REVISION)
    save_plan(tmp_path, book.serial, enabled=False)
    assert trial_settings(book, target) == (expected, REVISION)
    save_plan(tmp_path, book.serial)
    assert trial_settings(book, "逃犯的计谋") == (expected, REVISION)
    assert trial_settings(book, target) == (expected, REVISION)  # Retired burst override.
    assert trial_settings(book, target, "party") == (replace(expected, mode="party"), REVISION)
    assert path.read_text(encoding="utf-8-sig") == raw
    save_plan(tmp_path, book.serial, mode="basic")
    with pytest.raises(ValueError, match="实测仅支持"):
        trial_settings(book, target)


@pytest.mark.parametrize("retired", ["skills", "burst"])
def test_legacy_solo_stage_does_not_inherit_party_swaps(tmp_path, retired):
    book = Ledger("local", Mock(), tmp_path)
    settings = {"Practice": asdict(Practice(mode="party"))}
    (tmp_path / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    raw = save_plan(tmp_path, book.serial, mode=retired)
    assert trial_settings(book, "狼王的狩猎") == (Practice(mode="adaptive", cap=30), REVISION)
    assert trial_settings(book, "逃犯的计谋") == (Practice(mode="party", cap=30), REVISION)
    assert (tmp_path / "battle-plans.json").read_text(encoding="utf-8") == raw


def test_trial_defaults_only_missing_mode_and_preserves_existing_choice(tmp_path):
    book = Ledger("local", Mock(), tmp_path)
    saved = asdict(Practice(hold_ms=80))
    del saved["mode"]
    for fields, expected in [(saved, "adaptive"), ({**saved, "mode": "skills"}, "adaptive"),
                             ({**saved, "mode": "burst"}, "adaptive"), ({**saved, "mode": "party"}, "party")]:
        raw = json.dumps({"Practice": fields})
        path = tmp_path / "settings.json"
        path.write_text(raw, encoding="utf-8")
        trial, _ = trial_settings(book, "逃犯的计谋")
        assert trial == Practice(mode=expected, hold_ms=80, cap=30)
        assert path.read_text(encoding="utf-8") == raw
    assert Practice.parse(saved).mode == "lesson"


def test_trial_uses_shared_plan_and_blocks_ambiguous_legacy_plans(tmp_path):
    book = Ledger("pc-cn-test", Mock(), tmp_path)
    target = "狼王的狩猎"
    plans = json.loads(save_plan(tmp_path, book.serial))
    path = tmp_path / "battle-plans.json"
    plans["old"] = dict(plans[book.serial], Enabled=False)
    path.write_text(json.dumps(plans), encoding="utf-8")
    with pytest.raises(ValueError, match="体力计划.*选择"):
        trial_settings(book, target)
    plans["$local"] = plans["old"]
    path.write_text(json.dumps(plans), encoding="utf-8")
    assert trial_settings(book, target) == (Practice(mode="adaptive", cap=30), REVISION)


@pytest.mark.parametrize("raw", [
    "{", "{}", '{"Practice":null}',
    json.dumps({"Practice": asdict(Practice(mode="basic"))}),
    json.dumps({"Practice": asdict(Practice(mode="party", hold_ms=2))}),
])
def test_trial_rejects_broken_or_unsupported_settings(tmp_path, monkeypatch, raw):
    monkeypatch.setattr(vision, "USER", tmp_path)
    (tmp_path / "settings.json").write_text(raw, encoding="utf-8")
    worker = Mock()
    with pytest.raises(ValueError, match="战斗设置无法核实|实测仅支持"):
        play_trials(worker, "local", "狼王的狩猎", 1, Mock())
    worker.handle.assert_not_called()


@pytest.mark.parametrize("mode", [None, "party", "adaptive"])
@pytest.mark.parametrize("failure", [
    None, "wrong_stage", "refill", "already_claimed", "revision", "changed_mode", "stop", "late_manual",
])
def test_trial_handoff_requires_cancelled_exit_and_preserves_plan(tmp_path, monkeypatch, failure, mode):
    options = {} if mode in (None, "adaptive") else {"mode": mode}
    name = "狼王的狩猎" if mode else "逃犯的计谋"
    serial = "pc-cn-test"
    plan = tmp_path / "battle-plans.json"
    saved = save_plan(tmp_path, serial, mode="adaptive")
    monkeypatch.setattr(vision, "USER", tmp_path)
    original = daily.STAGES, rewards.submit, energy.restore
    book = Mock()
    returned, inputs = [], []

    def run_request(runner, request):
        returned.append(getattr(runner, "pc_returned_stage", ""))
        if failure == "stop":
            raise Stopped()
        assert request["battle"] == Practice(mode=mode or "adaptive", tier=0, cap=30, refill=False)
        if failure == "refill":
            energy.restore(runner, book, "10/240", request["battle"])
            pytest.fail("trial accepted a refill")
        row = {"task": screens.battle_task("三阶", name), "state": "verified", "progress": "3/3"}
        if failure == "already_claimed":
            row["claim"] = "single"
        book.latest.return_value = row
        rewards.submit(runner, book, row, request["battle"])
        pytest.fail("trial returned to the normal payout path")

    def handle(data):
        assert data["intent"] == "stage_single" and data["farmTargets"] == [name]
        assert data["options"]["claim_monthly"] is False
        assert not data["allowWeekly"] and data["farmRevision"] == REVISION
        target = stage(have=60)
        if failure != "wrong_stage":
            target.hits[:2] = [hit(name, 113, 43), hit(name + "·三阶", 1035, 80)]
        runner, taps = replay(offer(), offer(2), exit_prompt(), exit_prompt(), target, target)
        inputs.append(taps)
        runner.single_stage = runner.battle_name = data["singleStage"]
        runner.farm_targets = data["farmTargets"]
        runner.farm_revision = "changed" if failure == "revision" and len(inputs) == 2 else REVISION
        runner.battle_tier = "三阶"
        if failure == "changed_mode":
            data["battle"]["mode"] = "adaptive" if mode == "party" else "party"
        try:
            status = worker._run_request(runner, dict(data, battle=Practice.parse(data["battle"])))
            assert status == "done"
            return "manual" if failure == "late_manual" else status
        except Manual:
            assert failure
            return "manual"
        except Stopped:
            return "stopped"

    worker = SimpleNamespace(handle=handle, _run_request=run_request, wait=lambda: None, emit=Mock())
    if failure:
        with pytest.raises(RuntimeError, match="停止后续实测"):
            play_trials(worker, serial, name, 3, Mock(), **options)
    else:
        play_trials(worker, serial, name, 3, Mock(), **options)
    completed = 3 if not failure else int(failure in ("revision", "late_manual"))
    if failure == "changed_mode":
        assert not returned
    else:
        assert returned == (["", name, name] if not failure else [""])
    assert book.save.call_count == completed
    assert all(call.args[1] == "cancelled" for call in book.save.call_args_list)
    decline_only = [(527, 507), (754, 425)]
    expected = [decline_only] * completed
    if failure and failure != "late_manual":
        expected.append(decline_only if failure == "wrong_stage" else [])
    assert inputs == expected
    assert plan.read_text(encoding="utf-8") == saved
    assert (daily.STAGES, rewards.submit, energy.restore) == original
    assert worker._run_request is run_request
