"""Offline checks for gifts, café runs and task-local failures."""

from dataclasses import replace

import pytest

from msa import coffee, gifting
from msa.flow import Manual
from msa.ledger import Ledger
from msa.pipeline import handlers_activity as activities
from msa.pipeline import run_pipeline
from msa.pipeline.context import PipelineSession
from msa.vision import View
from tests.test_coffee import BASE, h, menu, peak_result
from tests.test_gift_profile import GUEST, bag, locked
from tests.test_pipeline_tools_activity import _make_runner

PEAK = {"stage": "peak", "claimReward": True, "autoPeak": True, "reserve": 20}
GIFT = {"recipient": GUEST, "reserve": 0, "slot": 1, "fillDaily": True}


def gift_bag(today, left, selected=False):
    view = bag(GUEST, selected=selected)
    view.hits = [
        replace(hit, text=f"今日可赠送：{today}") if hit.text.startswith("今日可赠送")
        else replace(hit, text=str(left)) if hit.icon == "gift_limit"
        else replace(hit, text="+100") if hit.icon == "gain"
        else hit
        for hit in view.hits if hit.icon != "gift_choice"
    ]
    return view


@pytest.mark.parametrize("today,left", [(12, 3), (1, 3), (5, 1), (0, 3), (9, 0)])
def test_queue_gifts_use_first_slot_and_both_live_limits(tmp_path, today, left):
    runner, device, events = _make_runner([gift_bag(today, left)])
    sent = 0

    def tap(x, y):
        nonlocal sent
        device.taps.append((x, y))
        assert (x, y) in ((123, 583), (1107, 663))
        if x == 1107:
            sent += 1
        device.frames = [gift_bag(today - sent, left - sent, x == 123)]

    device.tap = tap
    result = run_pipeline(runner, {"op": "run", "tasks": ["gift"], "activities": {"gift": GIFT}}, root=tmp_path)
    assert result == "done", events[-4:]
    assert device.taps == [(123, 583), (1107, 663)] * min(today, left)
    ids = {e["item"]["id"] for k, e in events if k == "action" and e["item"]["state"] == "complete"}
    assert len(ids) == min(today, left)


def test_gift_wrong_position_and_implausible_daily_count():
    with pytest.raises(Manual):
        gifting.selected(gift_bag(12, 3, True), 2)
    with pytest.raises(Manual):
        gifting.selected(gift_bag(13, 3, True), 1)
    with pytest.raises(ValueError):
        gifting.config(dict(GIFT, slot=15))


def peak_menu(locked=False):
    return View(BASE, [
        h("咖啡工坊", 163, 44), h("日常营业", 181, 92), h("峰值营业", 383, 91),
        h("峰值营业", 788, 193), h("历史最高营收额", 774, 302), h("营业奖励", 746, 447),
        h("需要通关经典模式" if locked else "开始营业", 1015, 623),
        h("关闭", 1185, 42, "close"),
    ])


@pytest.mark.parametrize("blocked,first", [("gift", locked()), ("coffee", peak_menu(True))])
def test_lock_fails_one_task_then_starts_the_next(tmp_path, monkeypatch, blocked, first):
    runner, device, events = _make_runner([first])
    # Navigation is tested separately. Exercise the real graph and failure branch.
    monkeypatch.setattr(runner, "return_home", lambda *args: None)
    monkeypatch.setattr(coffee, "exit_menu", lambda *_: None)
    calls = []
    following = "gift" if blocked == "coffee" else "coffee"
    original = activities._execute_once

    def execute(session, kind, task, options):
        calls.append(kind)
        if kind == following:
            return "ok"
        return original(session, kind, task, options)

    monkeypatch.setattr(activities, "_execute_once", execute)
    result = run_pipeline(runner, {
        "op": "run", "tasks": [blocked, following],
        "activities": {"gift": GIFT, "coffee": PEAK},
    }, root=tmp_path)
    assert result == "failed", events[-5:]
    assert calls == [blocked, following]
    assert any(k == "notice" for k, e in events)
    assert [(e["task"], e["status"]) for k, e in events if k == "task" and e["status"] != "running"][-2:] == [
        (blocked, "failed"), (following, "done")
    ]
    assert not device.taps


@pytest.mark.parametrize("have,expected", [(26, 6), (25, 4), (22, 2)])
def test_peak_partial_score_and_reserve(tmp_path, have, expected):
    runner, device, _ = _make_runner([])
    book = Ledger(runner.serial, runner.emit, tmp_path)
    plan = book.preview("coffee", coffee.REPLAY,
                        {"item": "峰值营业", "have": have, "cost": 2}, "preview", PEAK, replay=True)
    row = book.save(plan, "pending", "score", score=1599)
    frames = []
    for count in range(3, expected // 2 - 1, -1):
        view = peak_result(f"{count}/3", count * 2, have)
        view.hits.append(h("减少份数", 503, 352, "peak_minus"))
        frames.extend([view] * 2)
    device.frames = frames + [menu(coffee.STAGES["intro"], have=have-expected)] * 3
    coffee.claim_reward(runner, book, row)
    assert device.taps == [(503, 352)] * (3 - expected // 2) + [(922, 663)]
    assert book.latest("coffee")["after"] == {"have": have - expected, "rewardCost": expected}


@pytest.mark.parametrize("balance,selected,reserve,claimed", [
    (45, 22, 0, 22), (46, 22, 0, 22), (46, 23, 0, 23),
    (45, 22, 4, 20), (45, 7, 0, 7),
])
def test_android_peak_uses_displayed_selection(tmp_path, balance, selected, reserve, claimed):
    frames = []
    for count in range(selected, claimed - 1, -1):
        view = peak_result(f"{count}/50", count * 2, balance)
        view.hits.append(h("减少份数", 503, 352, "peak_minus"))
        frames.extend([view] * 2)
    left = balance - 2 * claimed
    runner, device, _ = _make_runner(frames + [menu(coffee.STAGES["intro"], have=left)] * 3)
    book = Ledger(runner.serial, runner.emit, tmp_path)
    plan = book.preview("coffee", coffee.REPLAY, {"item": "峰值营业", "have": 44, "cost": 2},
                        "preview", dict(PEAK, reserve=reserve), replay=True)
    row = book.save(plan, "pending", "score", score=25152)
    coffee.claim_reward(runner, book, row)
    assert book.latest("coffee")["after"] == {"have": left, "rewardCost": claimed * 2}
    with pytest.raises(Manual):
        coffee.claim_reward(runner, book, row)
    assert device.taps == [(503, 352)] * (selected - claimed) + [(922, 663)]


@pytest.mark.parametrize("counter,cost", [("22/49", 44), ("22/50", 42), ("23/50", 46)])
def test_android_peak_still_checks_score_price_and_balance(counter, cost):
    runner, device, _ = _make_runner([peak_result(counter, cost, 45)] * 2)
    row = {"before": {"have": 44}, "options": dict(PEAK, reserve=0), "score": 25152}
    with pytest.raises(Manual):
        coffee._peak_selection(runner, row)
    assert not device.taps


def test_peak_queue_stops_with_one_point_above_reserve(tmp_path, monkeypatch):
    runner, _, _ = _make_runner([peak_menu()])
    session = PipelineSession(runner, {"op": "run"}, root=tmp_path)
    balances = iter([(121, 100), (23, 98), (21, 2)])

    def run(runner, book, task, mode, options, row):
        after, cost = next(balances)
        preview = book.preview("coffee", task, {"have": after + cost}, "preview", options, replay=True)
        book.save(preview, "verified", "ok", rewardClaimed=True, after={"have": after, "rewardCost": cost})

    monkeypatch.setattr(coffee, "run", run)
    message = activities._run_selection(session, "coffee", coffee.REPLAY, PEAK)
    assert "3 局" in message and "200,000" in message and "剩余 21" in message


def test_clear_pass_skips_completed_stages_without_claims(tmp_path, monkeypatch):
    runner, device, events = _make_runner([menu(coffee.STAGES["intro"])])
    seen = []

    def prepare(runner, stage):
        seen.append(stage.id)
        device.frames = [menu(stage, record=f"{stage.goal}PT")]

    monkeypatch.setattr(coffee, "prepare", prepare)
    result = run_pipeline(runner, {
        "op": "activity", "mode": "run", "clearCoffee": True,
        "mission": coffee.REPLAY, "activityOptions": {},
    }, root=tmp_path)
    assert result == "done", events[-5:]
    assert any("完成 0 关" in e.get("message", "") for k, e in events)
    assert seen == [key for key in coffee.STAGES if key != "peak"]
    assert not device.taps
