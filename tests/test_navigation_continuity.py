"""Replay transitions with normalized positions, without device access."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from msa import entry, leisure, screens
from msa.flow import Manual
from msa.pipeline import run_pipeline
from msa.states import identify
from msa.vision import View
from tests.pipeline_daily_replay import (
    _make_runner,
    activity_view,
    hit,
    mail_view,
    pc_esc_menu_view,
)
from tests.test_daily_e2e import difficulty
from tests.test_leisure import city
from tests.test_pc_adaptation import cafe_pages, stage


def control(pc, key, shift=0):
    if key == "mail_all":
        view = mail_view(pc=pc)
        target = view.single(key)
        x, y, w, h = target.box
        view.hits[view.hits.index(target)] = replace(target, box=(x + shift, y, w, h))
    else:
        view = activity_view("开幕签到", pc=pc)
        view.hits.append(hit("待领取", 696 + shift, 629))
    return view


@pytest.mark.parametrize("navigation", [True, False])
def test_pc_occlusion_discards_both_hits_before_submitting(navigation):
    from msa import jobs
    from msa.ui_stability import reset_observations
    from msa.viewport import ScreenDevice

    frames = [control(True, "mail_all", dx) for dx in (0, 1, 3, 5)]
    runner, dev, _, _ = _make_runner(frames, is_pc=True)
    runner.device = ScreenDevice(dev)
    seen = []

    def visible(x, y):
        seen.append((x, y))
        if len(seen) == 1:
            reset_observations()
            return False
        return True

    dev.ensure_visible = visible
    runner.task = "mail"
    if navigation:
        runner.press(runner.observe(), "mail_all", "领取")
    else:
        _, point = jobs.stable(runner, lambda f: ("mail", f.single("mail_all").point))
        runner.device.tap(*point)
    assert seen == [frames[i].single("mail_all").point for i in (1, 3)]
    assert dev.captures == 4 and dev.inputs == seen[1:]


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("key", ["mail_all", "sign_take"])
def test_free_control_reacquires_after_animation_and_uses_latest_position_once(pc, key):
    first, last = control(pc, key), control(pc, key, 4)
    gap = View(screens.BASE, [], pc=pc)
    frames = [gap, control(pc, key, -11), replace(gap, dark=True),
              control(pc, key, 1), last]
    runner, dev, _, _ = _make_runner(frames, is_pc=pc)
    runner.task = "mail" if key == "mail_all" else "sign"
    assert runner.press(first, key, "免费领取") is last
    assert dev.captures == 5
    with pytest.raises(Manual, match="不重复"):
        runner.press(last, key, "免费领取")
    assert dev.inputs == [last.single(key).point]


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("risk", ["moving", "paid", "slot", "event", "empty"])
def test_free_claim_never_retargets_another_card_or_unstable_control(pc, risk):
    key = "mail_all" if risk in {"moving", "empty"} else "sign_take"
    first = control(pc, key, -10)
    if risk == "moving":
        frames = [control(pc, key, shift) for shift in (10, -10, 10, -10, 10)]
    else:
        other = control(pc, key, -10)
        if risk == "paid":
            other.hits.append(hit("付费补签", 690, 397))
        elif risk == "slot":
            other = control(pc, key, 136)
        elif risk == "event":
            other = activity_view("十四日推演", "今日可领", pc=pc)
        else:
            other = mail_view(pc=pc, empty=True)
        frames = [other, first, first]
    runner, dev, _, _ = _make_runner(frames, is_pc=pc)
    with pytest.raises(Manual):
        runner.press(first, key, "领取")
    assert not dev.inputs and not runner.claim_started


@pytest.mark.parametrize("pc", [False, True])
def test_weak_cost_signal_must_clear_for_two_frames_before_free_sign(pc):
    event = control(pc, "sign_take")
    uncertain = replace(event, hits=[*event.hits, replace(hit("付费补签", 668, 520), score=.56)])
    runner, dev, _, _ = _make_runner([uncertain, event, control(pc, "sign_take", 3)], is_pc=pc)
    runner.press(event, "sign_take", "今日签到")
    assert dev.inputs == [(699, 629)] and dev.captures == 3


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("case", ["recovered", "popup", "lost", "submitted"])
def test_handoff_can_reacquire_home_after_last_seen_loading_frame(pc, case):
    home = pc_esc_menu_view() if pc else View(screens.BASE, [replace(hit("菜单", 1188, 47), icon="menu")])
    gap = View(screens.BASE, [], pc=pc, dark=True)
    overlay = replace(home, hits=home.hits + [hit("确认购买", 640, 370)])
    frames = [gap, home, overlay if case == "popup" else gap, home, home]
    if case == "lost":
        frames = [gap] * 6
    runner, dev, _, _ = _make_runner(frames, is_pc=pc)
    runner.task = "mail"
    runner.claim_started = case == "submitted"
    runner.report(identify(gap))
    assert runner._daily_handoff() == (case == "recovered")
    assert not dev.inputs
    if case == "recovered":
        assert dev.captures == 5
    if case == "submitted":
        assert not dev.captures


def test_different_pages_sharing_escape_cannot_authorize_return():
    city_page, tasks, _ = cafe_pages()
    runner, dev, _, _ = _make_runner([tasks, tasks], is_pc=True)
    with pytest.raises(Manual):
        entry.unwind(runner, city_page)
    assert not dev.inputs


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("outcome", ["ready", "gap", "changed", "other_price", "wrong_tier",
                                     "entry_sent", "claim_sent"])
def test_pre_entry_failure_hands_off_only_an_uncommitted_matching_difficulty(pc, outcome):
    panel = stage(90) if pc else difficulty(90)
    second = replace(panel, hits=panel.hits.copy())
    if outcome == "changed":
        price = next(h for h in second.hits if h.text == "消耗：30")
        second.hits[second.hits.index(price)] = replace(price, text="消耗：60")
    if outcome == "other_price":
        second.hits.append(hit("消耗：.60", 928, 506))
    home = pc_esc_menu_view() if pc else View(screens.BASE, [replace(hit("菜单", 1188, 47), icon="menu")])
    frames = [panel, panel, second, home]
    if outcome == "gap":
        frames[:0] = [View(screens.BASE, [], pc=pc), replace(panel, dark=True)]
    runner, dev, _, _ = _make_runner(frames, is_pc=pc)
    runner.task = "battle"
    runner.battle_name = screens.stage_name(panel)
    if outcome == "wrong_tier":
        runner.battle_tier = "六阶" if screens.tier(panel) != "六阶" else "一阶"
    runner.battle_pending = outcome == "entry_sent"
    runner.claim_started = outcome == "claim_sent"
    runner.report(identify(panel))
    assert runner._daily_handoff() == (outcome in {"ready", "gap"})
    expected = "back" if pc else (1185, 42)
    assert dev.inputs == ([expected] if outcome in {"ready", "gap"} else [])
    if runner.battle_pending or runner.claim_started:
        assert not dev.captures


def test_read_schedule_survives_failed_return_but_prevents_shutdown(tmp_path, monkeypatch):
    from msa import coffee, energy_clock

    home = View(screens.BASE, [replace(hit("菜单", 1188, 47), icon="menu")])
    runner, dev, events, _ = _make_runner([home])
    dev.close_game = Mock()
    monkeypatch.setattr(energy_clock, "report", lambda _: True)
    monkeypatch.setattr(coffee, "route_to_shop", lambda *_, **kwargs: setattr(dev, "frames", [city(300)]))
    monkeypatch.setattr(runner, "return_home", Mock(side_effect=Manual("返回时发现未知提示")))
    status = run_pipeline(runner, {"op": "run", "tasks": ["enter"], "reportSchedule": True,
                                   "closeAfterRun": True}, root=tmp_path)
    assert status == "manual"
    assert any(k == "schedule" and "300/300" in e["message"] for k, e in events)
    dev.close_game.assert_not_called()


def test_leisure_balance_natural_tick_is_resampled():
    runner, dev, _, _ = _make_runner([city(299), city(300), city(300)])
    assert "300/300" in leisure.read_clock(runner)
    assert dev.captures == 3 and not dev.inputs
