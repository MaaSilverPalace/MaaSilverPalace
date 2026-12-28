"""Offline worker restarts use a fresh Runner, the real request graph and one temporary ledger."""

import json
from datetime import datetime, timedelta
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from msa import __main__ as worker
from msa import coffee, combat, game_day, jobs, ledger, screens, warrant, warrant_claim
from msa import pc as pc_client
from msa.adb import DeviceError
from msa.flow import Manual, TaskOptions
from msa.ledger import Ledger
from msa.pipeline import handlers_activity
from msa.practice import Practice
from tests.coffee_replay import peak_result
from tests.combat_replay import panel
from tests.msa_replay import hit
from tests.pipeline_battle_replay import _make_runner as battle_runner
from tests.pipeline_battle_replay import _refill_dialog, _stage_view
from tests.pipeline_daily_replay import mail_view
from tests.pipeline_enter_replay import _android_home, _monthly_card_claim, _pc_city
from tests.pipeline_tools_replay import _make_runner
from tests.pipeline_warrant_replay import _pc_warrant_log
from tests.test_chronicle import log_page
from tests.test_daily_e2e import directory
from tests.test_level_rewards import RailDevice, icon, rail
from tests.test_level_rewards import runner as level_runner
from tests.test_pc_adaptation import refill as pc_refill
from tests.test_pc_adaptation import replay as pc_replay
from tests.test_pc_adaptation import stage as pc_stage
from tests.test_pc_visitors import WHO, inventory
from tests.test_queue_options import GIFT, PEAK, gift_bag, gift_selected, peak_menu


@pytest.fixture(autouse=True)
def worker_root(tmp_path, monkeypatch):
    # The worker passes this folder to the graph and all of its ledger handlers.
    monkeypatch.setattr(worker, "USER", tmp_path)


def review(row, **changes):
    return {"op": "activity", "mode": "check", "serial": row["serial"],
            "mission": row["task"], "token": row["id"], **changes}


def battle_request():
    settings = Practice(mode="party", tier=1, reward="auto", rounds=1,
                        cap=60, refill=True, refill_limit=1)
    return {"op": "run", "tasks": ["battle"], "battle": settings, "intent": settings.fight_intent}


@pytest.mark.parametrize("pc", [False, True])
def test_interrupted_gift_cannot_repeat_but_its_original_receipt_can_finish(tmp_path, pc):
    serial = "pc-cn-test" if pc else "emu-1"
    options = {"recipient": WHO, "reserve": 5} if pc else GIFT
    before = inventory() if pc else gift_bag(10, 1)
    selected = inventory(selected=True) if pc else gift_selected(10, 1, {1: (1, 10)}, "示例礼物", 200)
    after = inventory(today=7, quota=1) if pc else gift_bag(9, 0)
    choose, send = ((86, 583), (1147, 655)) if pc else ((123, 583), (1107, 663))
    request = {"op": "run", "tasks": ["gift", "mail"], "activities": {"gift": options}}
    runner, device, events = _make_runner([before], serial=serial, is_pc=pc)
    book = Ledger(serial, runner.emit, tmp_path)

    def disconnect(*point):
        device.taps.append(point)
        if point == choose:
            device.frames = [selected]
            return
        assert point == send and runner.claim_started
        assert book.latest("gift")["state"] == "pending"
        raise DeviceError("模拟提交后断开")

    device.tap = disconnect
    assert worker._run_request(runner, request) == "failed", events[-3:]
    pending = book.latest("gift")
    assert pending["state"] == "pending" and device.taps == [choose, send]
    assert not any(e.get("task") == "mail" for k, e in events if k == "task")

    runner, device, events = _make_runner([before], serial=serial, is_pc=pc)
    assert worker._run_request(runner, request) == "manual", events[-3:]
    # A new request may select a gift. No fresh selection was verified, so no send.
    assert device.taps == [choose] and book.latest("gift") == pending

    # An independent, free check is not an acknowledgement of the earlier gift.
    runner, device, events = _make_runner([mail_view(empty=True, pc=pc)], serial=serial, is_pc=pc)
    assert worker._run_request(runner, {"op": "run", "tasks": ["mail"]}) == "done", events[-3:]
    assert not device.taps and book.latest("gift") == pending

    runner, device, _ = _make_runner([after], serial=serial, is_pc=pc)
    assert worker._run_request(runner, review(pending, token="other-id")) == "manual"
    assert book.latest("gift") == pending and not device.taps
    assert worker._run_request(runner, review(pending)) == "done"
    saved = book.latest("gift")
    assert saved["id"] == pending["id"] and saved["state"] == "complete"
    assert saved["after"]["today"] == pending["before"]["today"] - 1
    assert not device.taps


def test_refill_input_persists_through_worker_failure_and_read_only_recovery(tmp_path):
    low = _stage_view(energy_text="20/240")
    low.refill_plus = (1097, 41)
    dialog = _refill_dialog("消耗1稳定剂补充60精力", "20/240", "2")
    dialog.stabilizer_selected = True
    runner, dev = battle_runner([low])
    book = Ledger(runner.serial, runner.emit, tmp_path)

    def disconnect(x, y):
        dev.taps.append((x, y))
        if (x, y) == (1097, 41):
            dev.frames = [dialog]
            return
        assert (x, y) == (782, 544) and runner.battle_pending
        assert book.latest("refill")["state"] == "pending"
        raise DeviceError("模拟提交后断开")

    dev.tap = disconnect
    assert worker._run_request(runner, battle_request()) == "failed", dev.events[-3:]
    pending = book.latest("refill")
    assert pending["state"] == "pending" and dev.taps == [(1097, 41), (782, 544)]
    runner, dev = battle_runner([low])
    assert worker._run_request(runner, battle_request()) == "manual"
    # The plus opens a new preview; the missing selector cannot authorize a second use.
    assert book.latest("refill") == pending and dev.taps == [("tap", 1097, 41)]
    runner, dev = battle_runner([low])
    assert worker._run_request(runner, review(pending)) == "manual"
    assert book.latest("refill") == pending and not dev.taps
    runner, dev = battle_runner([
        _stage_view(energy_text="80/240+"), panel(), _stage_view(energy_text="81/240+")
    ])
    assert worker._run_request(runner, review(pending)) == "done", dev.events[-3:]
    saved = book.latest("refill")
    assert saved["id"] == pending["id"] and saved["matched"] and saved["state"] == "complete"
    assert saved["after"]["have"] == "81/240" and not dev.taps


def test_level_award_fresh_worker_ignores_pending_and_never_reuses_popup(tmp_path):
    from tests.test_level_rewards import book_view

    class LostReceipt(RailDevice):
        def tap(self, x, y):
            super().tap(x, y)
            if (x, y) == rail.CLAIM:
                raise DeviceError("模拟回执弹出时断开")

    device = LostReceipt(tmp_path)
    request = {"op": "run", "tasks": ["warrant"]}
    assert worker._run_request(level_runner(device), request) == "failed", device.events[-3:]
    pending = device.book.latest("level")
    assert pending["state"] == "pending" and device.inputs == [rail.CLAIM]
    assert worker._run_request(level_runner(device), request) == "manual", device.events[-3:]
    assert device.book.latest("level") == pending and device.inputs == [rail.CLAIM]
    device.frames = [book_view(False)]
    assert worker._run_request(level_runner(device), request) == "done", device.events[-3:]
    assert device.book.latest("level") == pending and device.inputs == [rail.CLAIM]


def peak_page(balance):
    view = peak_menu()
    coffee.add_fields(view, lambda rect: {
        1002: f"{balance}/300", 1135: "2", 1072: "1599PT", 965: "开始营业"
    }[rect[0]])
    return view


def test_peak_claim_cannot_be_replayed_by_a_new_worker(tmp_path, monkeypatch):
    request = {"op": "run", "tasks": ["coffee"], "activities": {"coffee": PEAK}}
    runner, device, events = _make_runner([peak_page(26)])
    book = Ledger(runner.serial, runner.emit, tmp_path)

    def finish_round(active, ledger, pending, **_):
        # Skip only the timed order minigame, keeping the real claim and debit checks.
        assert not active.claim_started and not pending.get("claimSent")
        scored = ledger.save(pending, "pending", "经营评分", score=1599)
        device.frames = [peak_result("3/3", 6, 26)]
        coffee.claim_reward(active, ledger, scored)

    def disconnect(*point):
        device.taps.append(point)
        if point == (922, 663):
            assert runner.claim_started and book.latest("coffee")["claimSent"]
            raise DeviceError("模拟领奖后断开")

    device.tap = disconnect
    monkeypatch.setattr(coffee, "play", finish_round)
    assert worker._run_request(runner, request) == "failed", events[-3:]
    pending = book.latest("coffee")
    assert (pending["state"], pending["claimCost"]) == ("pending", 6)
    assert len(device.taps) == 2 and device.taps[-1] == (922, 663)

    # A result screen left open by the interrupted request cannot authorize a new round.
    runner, device, _ = _make_runner([peak_result("3/3", 6, 26)])
    assert worker._run_request(runner, request) == "manual"
    assert not device.taps and book.latest("coffee") == pending
    runner, device, _ = _make_runner([peak_page(26)])
    assert worker._run_request(runner, review(pending)) == "manual"
    assert book.latest("coffee") == pending and not device.taps
    runner, device, _ = _make_runner([peak_page(21)])
    assert worker._run_request(runner, review(pending)) == "done"
    saved = book.latest("coffee")
    assert saved["state"] == "complete" and saved["id"] == pending["id"]
    assert saved["after"] == {"have": 21, "rewardCost": 6} and not device.taps


@pytest.mark.parametrize("legacy", [False, True])
def test_pc_battle_receipt_does_not_erase_an_unreconciled_debit(tmp_path, legacy):
    runner, dev = battle_runner([pc_stage(120)], is_pc=True)
    book = Ledger(runner.serial, runner.emit, tmp_path)
    plan = book.preview("battle", screens.battle_task("三阶"), {"have": "120/240", "cost": 30},
                        "preview", {"reward": "single"}, replay=True)
    pending = book.save(plan, "pending", "领取", progress="10/10", claim="single")
    row = book.save(pending, "complete" if legacy else "verified", "结算", receipt=True,
                    **({"matched": False} if legacy else {}))
    assert worker._run_request(runner, battle_request()) == "manual", dev.events[-3:]
    assert not dev.taps and book.latest("battle") == row
    runner, dev = battle_runner([pc_stage(91)], is_pc=True)
    assert worker._run_request(runner, review(row)) == "done", dev.events[-3:]
    saved = book.latest("battle")
    assert saved["state"] == "complete" and saved["id"] == pending["id"]
    assert saved["matched"] and saved["claim_at"] == pending["claim_at"]
    assert not dev.taps


def test_recent_android_receipt_can_exit_to_balance_without_reclaiming(tmp_path, monkeypatch):
    victory = panel(("历练成功", 639, 190), ("获得", 639, 226), ("再来一次", 851, 663),
                    ("退出历练", 427, 663), ("2300", 632, 467), ("150", 756, 466),
                    ("消耗：30", 851, 620))
    runner, dev = battle_runner([panel(), victory])
    book = Ledger(runner.serial, runner.emit, tmp_path)
    plan = book.preview("battle", screens.battle_task("二阶", "燃烧实验"),
                        {"have": "120/240", "cost": 30}, "preview", {"reward": "single"})
    pending = book.save(plan, "pending", "领取", progress="7/7", claim="single")
    loot = {"潜质突破材料 · 燃烧": 2, "盎司": 2300, "声望": 150}
    row = book.save(pending, "verified", "结算", receipt=True, loot=loot)

    def exit_only(x, y):
        assert (x, y) == (427, 663)
        dev.taps.append((x, y))
        dev.frames = [directory()]

    dev.tap = exit_only
    monkeypatch.setattr(combat, "line", lambda *_: "2")
    assert worker._run_request(runner, review(row)) == "done", dev.events[-3:]
    saved = book.latest("battle")
    assert saved["matched"] and saved["after"]["have"] == "90/240" and saved["loot"] == loot
    assert worker._run_request(runner, review(row)) == "manual"
    assert book.latest("battle") == saved and dev.taps == [(427, 663)]


@pytest.mark.parametrize("pc,unmatched", [(False, False), (False, True), (True, False)])
def test_overdue_victory_preserves_only_an_independent_android_result(tmp_path, pc, unmatched):
    runner, dev = battle_runner([pc_stage(90) if pc else _stage_view(energy_text="90/240+")], is_pc=pc)
    book = Ledger(runner.serial, runner.emit, tmp_path)
    plan = book.preview("battle", screens.BATTLE, {"have": "120/240", "cost": 30},
                        "preview", {"reward": "single"}, replay=True)
    old = (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")
    pending = book.save(plan, "pending", "领取", progress="10/10", claim="single", claim_at=old)
    row = book.save(pending, "verified", "结算", receipt=True, **({"matched": False} if unmatched else {}))
    assert worker._run_request(runner, review(row, token="unrelated")) == "manual"
    assert book.latest("battle") == row and not dev.taps
    proven = not pc and not unmatched
    assert worker._run_request(runner, review(row)) == ("done" if proven else "manual")
    saved = book.latest("battle")
    assert saved["state"] == ("complete" if proven else "expired")
    assert saved.get("settlement") == ("result" if proven else None)
    assert saved["id"] == row["id"] and saved["claim_at"] == old
    assert "after" not in saved and not saved.get("matched") and not dev.taps


@pytest.fixture
def midday(monkeypatch):
    # Test recovery ticks separately from the 04:00 server reset.
    now = game_day.start() + timedelta(hours=8)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is None else now.astimezone(tz)

    monkeypatch.setattr(ledger, "datetime", Clock)
    return now


def debit_example(kind):
    if kind == "gift":
        before = {"person": GIFT["recipient"], "today": 10, "limit": 1, "cost": 1}
        return jobs.GIFT_TASK, gift_bag(9, 0), before, GIFT, {}
    if kind == "coffee":
        before = {"item": "峰值营业", "cost": 2, "have": 26, "score": 1000}
        claim = {"score": 1599, "claimSent": True, "claimCost": 6, "claimBalance": 26}
        return coffee.REPLAY, peak_page(21), before, PEAK, claim
    if kind == "refill":
        before = {"item": "稳定剂", "have": "20/240", "cost": 1, "held": 2, "crystals": 1000}
        return screens.REFILL, _stage_view(energy_text="81/240+"), before, {}, {"exchangeSent": True}
    assert kind == "battle"
    before = {"have": "120/240", "cost": 30}
    claim = {"claim": "single", "progress": "10/10"}
    return screens.BATTLE, _stage_view(energy_text="90/240+"), before, {"reward": "single"}, claim


@pytest.mark.parametrize("kind,minutes", [("coffee", 48), ("refill", 12)])
def test_one_natural_tick_is_still_possible_before_the_second_interval(tmp_path, midday, kind, minutes):
    task, frame, before, options, fields = debit_example(kind)
    runner, dev, _ = _make_runner([frame])
    book = Ledger(runner.serial, runner.emit, tmp_path)
    plan = book.preview(kind, task, before, "preview", options, replay=True)
    submitted = midday - timedelta(minutes=minutes) + timedelta(seconds=1)
    pending = book.save(plan, "pending", "submitted", submitted_at=submitted.isoformat(), **fields)
    assert worker._run_request(runner, review(pending)) == "done"
    saved = book.latest(kind)
    assert saved["id"] == pending["id"] and saved["state"] == "complete"
    assert saved["after"]["have"] == (21 if kind == "coffee" else "81/240") and not dev.taps


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("kind,age", [
    ("gift", timedelta(days=2)),
    ("coffee", timedelta(minutes=48)),
    ("refill", timedelta(minutes=12)),
    ("battle", timedelta(days=2)),
])
def test_only_an_explicit_review_can_retire_stale_debits(tmp_path, midday, kind, age, legacy):
    # Even a coincidentally matching current balance must not credit an old debit.
    task, frame, before, options, fields = debit_example(kind)
    runner, dev, _ = _make_runner([frame])
    book = Ledger(runner.serial, runner.emit, tmp_path)
    plan = book.preview(kind, task, before, "preview", options, replay=True)
    pending = book.save(plan, "pending", "submitted", **fields)
    old = (midday - age).isoformat(timespec="seconds")
    stamp = "claim_at" if kind == "battle" else "submitted_at"
    if legacy:
        # Original logs had only the event timestamp.
        pending.pop(stamp)
        pending["at"] = old
    else:
        # A recent interrupted-focus entry did not renew the original submission.
        pending[stamp] = old
    book.path.write_text(json.dumps(pending) + "\n", encoding="utf-8")
    other, other_dev, _ = _make_runner([frame], serial="another-device")
    assert worker._run_request(other, review(pending, serial=other.serial)) == "manual"
    assert not other_dev.taps
    for token in ("unrelated", None):
        assert worker._run_request(runner, review(pending, token=token)) == "manual"
        assert book.latest(kind) == pending and not dev.taps
    assert worker._run_request(runner, review(pending)) == "manual"
    expired = book.latest(kind)
    assert expired["state"] == "expired" and expired["id"] == pending["id"]
    assert "after" not in expired and not dev.taps
    fresh = book.preview(kind, task, before, "preview", options, replay=True)
    assert fresh["id"] != pending["id"]
    assert worker._run_request(runner, review(pending)) == "manual"
    assert book.latest(kind) == fresh and not dev.taps


def test_a_verified_gift_keeps_its_receipt_past_the_day_boundary(tmp_path):
    runner, dev, _ = _make_runner([gift_bag(10, 3)])
    book = Ledger(runner.serial, runner.emit, tmp_path)
    before = {"person": GIFT["recipient"], "today": 10, "limit": 1, "cost": 1}
    plan = book.preview("gift", jobs.GIFT_TASK, before, "preview", GIFT, replay=True)
    pending = book.save(plan, "pending", "submitted",
                        submitted_at=(datetime.now() - timedelta(days=2)).isoformat())
    row = book.save(pending, "verified", "received", after={"today": 9, "limit": 0})
    assert worker._run_request(runner, review(row)) == "done"
    latest = book.latest("gift")
    assert latest["state"] == "complete" and latest["id"] == row["id"]
    assert latest["after"] == row["after"] and not dev.taps


@pytest.mark.parametrize("pc", [False, True])
def test_bulk_authorization_uses_the_current_buttons_after_an_interrupted_daily_row(tmp_path, pc):
    serial = "pc-cn-test" if pc else "emu-1"
    frame = _pc_warrant_log() if pc else log_page(claimed=(1,))
    receipt = _pc_warrant_log(claimed=(0,)) if pc else log_page(claimed=(0, 1))
    if not pc:
        for page in (frame, receipt):
            page.hits.append(icon("warrant_close", 1185, 42))
    frame.hits.append(hit("一键收取", *((937, 658) if pc else (818, 664))))
    request = {"op": "run", "tasks": ["warrant"]}
    runner, device, events = _make_runner([frame], serial=serial, is_pc=pc)
    runner.options = TaskOptions.parse({"claim_warrant": True, "warrant_tabs": ["day"]})
    book = Ledger(serial, runner.emit, tmp_path)

    def disconnect(*point):
        device.taps.append(point)
        assert book.latest("warrant")["state"] == "pending"
        raise DeviceError("模拟已点单行但尚未回执")

    device.tap = disconnect
    assert worker._run_request(runner, request) == "failed", events[-3:]
    pending = book.latest("warrant")
    assert pending["state"] == "pending" and device.taps == [(1126, 287) if pc else (1054, 273)]

    runner, device, events = _make_runner([frame], serial=serial, is_pc=pc)
    runner.options = TaskOptions.parse({"claim_warrant": True, "warrant_tabs": list(warrant.TABS)})
    def bulk(*point):
        device.taps.append(point)
        device.frames = [receipt]

    device.tap = bulk
    result = worker._run_request(runner, request)
    assert result == "done", events[-3:]
    assert device.taps == [(937, 658) if pc else (818, 664)]
    assert book.latest("warrant") == pending
    runner, device, events = _make_runner([receipt], serial=serial, is_pc=pc)
    assert worker._run_request(runner, review(pending)) == "done", events[-3:]
    saved = book.latest("warrant")
    assert saved["state"] == "complete" and saved["id"] == pending["id"] and not device.taps


def season_pending(book, previous_day):
    task = {"tab": "warrant", "name": "通关3次咖啡工坊", "progress": "3/3"}
    before = {"tab": "season", "window": "season", "item": task["name"],
              "level": "5", "xp": "600/1000", "weekly": "3600/12000"}
    plan = book.preview("warrant", task, before, "本期纪事", {})
    pending = book.save(plan, "pending", "正在领取纪事奖励")
    # Pin the two adjacent seconds around the server's daily boundary.
    pending["at"] = (game_day.start() - timedelta(seconds=int(previous_day))).isoformat()
    book.path.write_text(json.dumps(pending) + "\n", encoding="utf-8")
    return pending


def desktop_review(row, mode, pc):
    # Same payload as desktop/Worker.ReviewRequest. The period is inferred from
    # the original row, never from a client-provided tab or date.
    return review(row, mode=mode, pc=pc, fastCapture=False,
                  timing={"page_seconds": 12, "poll_ms": 650, "post_tap_ms": 700})


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("previous_day", [False, True])
def test_season_archive_requires_an_older_game_day(tmp_path, pc, previous_day):
    serial = "pc-cn-test" if pc else "emu-1"
    runner, device, events = _make_runner([panel()], serial=serial, is_pc=pc)
    runner.options = TaskOptions.parse({"claim_warrant": True, "warrant_tabs": list(warrant.TABS)})
    book = Ledger(serial, runner.emit, tmp_path)
    pending = season_pending(book, previous_day)
    assert warrant_claim.pending_tab(runner, tmp_path) == "season"
    request = desktop_review(pending, "archive", pc)
    wrong_task = {**pending["task"], "progress": "2/3"}
    for change in ({"token": None}, {"token": "different"}, {"mission": wrong_task}):
        assert worker._run_request(runner, {**request, **change}) == "manual"
        assert book.latest("warrant") == pending and not device.taps
    result = worker._run_request(runner, request)
    if not previous_day:
        assert result == "manual" and book.latest("warrant") == pending
        assert warrant_claim.pending_tab(runner, tmp_path) == "season" and not device.taps
        return
    assert result == "done", events[-3:]
    expired = book.latest("warrant")
    assert expired["state"] == "expired" and expired["id"] == pending["id"]
    assert "after" not in expired and warrant_claim.pending_tab(runner, tmp_path) is None
    assert worker._run_request(runner, request) == "manual"
    assert book.latest("warrant") == expired and not device.taps


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("mode", ["check", "archive"])
def test_desktop_review_reaches_the_graph_from_handle(tmp_path, monkeypatch, pc, mode):
    serial, other = (("pc-cn-" + "1" * 16, "pc-cn-" + "2" * 16) if pc
                     else ("127.0.0.1:16416", "127.0.0.1:16448"))
    # Exercise the actual handle -> track -> Runner -> graph route. These two
    # receipts require no screenshots or game input, so the fake provides none.
    device = SimpleNamespace(is_pc=pc, info=lambda: {"version": "test"}, foreground=lambda: True,
                             prepare=Mock(), close_focus_reader=Mock())
    factory = Mock(return_value=device)
    monkeypatch.setattr(pc_client, "PCDevice", factory)
    monkeypatch.setattr(worker, "Android", factory)
    monkeypatch.setattr(worker, "Vision", lambda **_: SimpleNamespace(pc=pc, backend="fake", fallback=None))
    monkeypatch.setattr(worker, "Journal", partial(worker.Journal, path=tmp_path / "observations.jsonl"))
    monkeypatch.setattr(worker, "emit", Mock())
    run = Mock(wraps=worker._run_request)
    monkeypatch.setattr(worker, "_run_request", run)
    book = Ledger(serial, worker.emit, tmp_path)
    if mode == "archive":
        row = season_pending(book, previous_day=True)
    else:
        task, _, before, options, _ = debit_example("gift")
        plan = book.preview("gift", task, before, "preview", options, replay=True)
        row = book.save(plan, "verified", "received", after={"today": 9, "limit": 0})
    request = desktop_review(row, mode, pc)
    for broken in ({**request, "token": ""}, {**request, "mission": {}},
                   {key: value for key, value in request.items() if key != "serial"}):
        with pytest.raises(ValueError, match="任务中心"):
            worker.handle(broken)
    factory.assert_not_called()
    run.assert_not_called()
    for change in ({"serial": other}, {"token": "0" * 32}):
        assert worker.handle({**request, **change}) == "manual"
        assert book.latest(row["kind"]) == row
    run.reset_mock()
    assert worker.handle(request) == "done"
    run.assert_called_once()
    active, submitted = run.call_args.args
    assert active.serial == serial and submitted == request
    saved = book.latest(row["kind"])
    assert saved["id"] == row["id"] and saved["state"] == ("expired" if mode == "archive" else "complete")
    assert all(not call.args[1] for call in device.prepare.call_args_list)


@pytest.mark.parametrize("balance,held,crystals,ok", [
    (80, 1, 1000, True), (81, 1, 1000, True), (82, 1, 1000, False),
    (80, 2, 1000, False), (80, 1, 999, False),
])
def test_pc_refill_review_opens_only_inventory_and_cancels(tmp_path, balance, held, crystals, ok):
    page = pc_stage(80)
    selector = pc_refill(balance, held, crystals)
    runner, inputs = pc_replay(page, page, selector, selector, pc_stage(balance))
    book = Ledger(runner.serial, runner.emit, tmp_path)
    task, _, before, options, flags = debit_example("refill")
    pending = book.save(book.preview("refill", task, before, "preview", options), "pending", "", **flags)
    assert worker._run_request(runner, review(pending)) == ("done" if ok else "manual")
    assert inputs == [(1159, 41), (525, 508)]
    if ok:
        assert book.latest("refill")["after"] == {"held": 1, "crystals": 1000, "have": f"{balance}/240"}
    else:
        assert book.latest("refill") == pending


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("case", ["cold", "disabled", "omitted", "ordinary", "unconfirmed"])
def test_desktop_clear_coffee_shares_opted_in_startup(tmp_path, monkeypatch, pc, case):
    home = _pc_city() if pc else _android_home()
    frames = iter([_monthly_card_claim(pc=pc)] * 2 if case == "unconfirmed" else [])
    photo = Image.new("RGB", home.size, "#777777")
    device = SimpleNamespace(
        is_pc=pc, info=lambda: {"version": "test"}, focus=False, exit_reason=lambda: None,
        screenshot=Mock(return_value=photo), tap=Mock(), close_focus_reader=Mock(),
    )
    device.foreground = lambda: device.focus
    device.launch = Mock(side_effect=lambda: setattr(device, "focus", True))
    device.prepare = Mock(side_effect=lambda _vision, launch: setattr(device, "focus", launch))
    monkeypatch.setattr(pc_client, "PCDevice", lambda *_: device)
    monkeypatch.setattr(worker, "Android", lambda *_: device)
    vision = SimpleNamespace(pc=pc, backend="fake", fallback=None, read=lambda _: next(frames, home))
    monkeypatch.setattr(worker, "Vision", lambda **_: vision)
    monkeypatch.setattr(worker, "Journal", partial(worker.Journal, path=tmp_path / "observations.jsonl"))
    monkeypatch.setattr(worker, "emit", Mock())
    monkeypatch.setattr(worker, "wait", lambda *_: None)
    execute = Mock()
    monkeypatch.setattr(handlers_activity, "_execute_once", execute)
    request = {
        "op": "activity", "mode": "run", "pc": pc, "timeout": 43, "restartAfterUpdate": False,
        "serial": "pc-cn-test" if pc else "127.0.0.1:16416", "mission": coffee.REPLAY,
        "fastCapture": False, "clearCoffee": case != "ordinary", "activityOptions": {},
    }
    if case != "omitted":
        request["autoLaunch"] = case != "disabled"
    expected = case in ("cold", "unconfirmed")
    assert worker.handle(request) == ("done" if case == "cold" else "manual")
    if pc:
        assert device.startup_timeout == 43
        assert device.prepare.call_args.args[1] is expected
    assert device.launch.call_count == int(expected and not pc)
    assert device.tap.call_count == int(case == "unconfirmed")
    assert execute.call_count == (len(coffee.STAGES) - 1 if expected else 0)
    for call in execute.call_args_list:
        assert not call.args[0].runner.restart_after_update
        assert call.args[3]["clearOnly"] and not call.args[3]["claimReward"]


def test_interrupted_coffee_clear_reports_only_finished_stages(monkeypatch):
    runner, device, events = _make_runner([peak_menu()])
    runner.enter = Mock()
    execute = Mock(side_effect=[None, Manual("关卡变化")])
    monkeypatch.setattr(handlers_activity, "_execute_once", execute)
    request = {"op": "activity", "mode": "run", "clearCoffee": True,
               "mission": coffee.REPLAY, "activityOptions": {}}
    assert worker._run_request(runner, request) == "manual"
    assert execute.call_count == 2 and not device.taps
    assert any(k == "error" and "本次已完成 1 关 · 后续已停止 · 关卡变化" in e["message"]
               for k, e in events)


def test_clear_coffee_rejects_claim_options_instead_of_running_a_paid_stage(tmp_path):
    runner, dev, _ = _make_runner([peak_menu()])
    with pytest.raises(ValueError, match="普通关卡"):
        worker._run_request(runner, {"op": "activity", "mode": "run", "clearCoffee": True,
                                     "mission": coffee.REPLAY, "activityOptions": PEAK})
    assert not dev.taps and not Ledger(runner.serial, runner.emit, tmp_path).latest("coffee")
