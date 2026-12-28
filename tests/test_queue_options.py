"""Offline checks for gifts, café runs and task-local failures."""

from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from msa import coffee, gifting, jobs
from msa.flow import Manual
from msa.ledger import Ledger, exclusive
from msa.pipeline import handlers_activity as activities
from msa.pipeline import run_pipeline
from msa.pipeline.context import PipelineSession
from msa.viewport import BASE
from msa.vision import View
from tests.coffee_replay import h, menu, peak_result
from tests.gift_replay import GUEST, OTHER, bag, detective_identity, locked, week
from tests.gift_replay import TASK as GIFT_TASK
from tests.pipeline_tools_replay import _make_runner
from tests.test_pc_cafe import pc_result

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


def gift_selected(today, left, picks, focused, gain, trust="0/500"):
    """Android gift selection page with per-card selected counts."""
    hits = [
        h("赠送礼物", 163, 44),
        h("默契等级", 1135, 126),
        h("清空选择", 887, 664),
        h("赠送", 1107, 663),
        h(GUEST, 974, 180),
        h(GUEST + "今日可接受", 1118, 440),
        h(f"今日可赠送：{today}", 1138, 510),
        h(str(left), 1107, 474, "gift_limit"),
        h(trust, 1135, 232, "trust"),
        h(f"+{gain}", 1090, 232, "gain"),
        h(focused, 254, 398),
        h("可作为礼物赠送", 254, 436),
    ]
    for card, (count, have) in sorted(picks.items()):
        hits.append(h("已选", 123 + 79 * (card - 1), 583, "gift_mark"))
        hits.append(h(f"{count}/{have}", 138 + 79 * (card - 1), 602, "gift_pick"))
    return View(BASE, hits)


@pytest.mark.parametrize("today,left", [(12, 3), (1, 3), (5, 1), (0, 3), (9, 0)])
def test_queue_gifts_select_remaining_once_and_use_both_live_limits(tmp_path, today, left):
    runner, device, events = _make_runner([gift_bag(today, left)])
    state = {"today": today, "left": left, "count": 0}
    want = min(today, left)

    def tap(x, y):
        device.taps.append((x, y))
        if x == 1107:
            assert y == 663
            sent = state["count"]
            assert sent == want
            state["today"] -= sent
            state["left"] -= sent
            state["count"] = 0
            device.frames = [gift_bag(state["today"], state["left"])]
            return
        assert (x, y) == (123, 583)
        state["count"] += 1
        device.frames = [
            gift_selected(
                state["today"], state["left"],
                {1: (state["count"], 10)}, "示例礼物", 200 * state["count"],
            )
        ]

    device.tap = tap
    result = run_pipeline(runner, {"op": "run", "tasks": ["gift"], "activities": {"gift": GIFT}}, root=tmp_path)
    assert result == "done", events[-4:]
    expected = [(123, 583)] * want + ([(1107, 663)] if want else [])
    assert device.taps == expected
    book = Ledger(runner.serial, runner.emit, tmp_path)
    latest = book.latest("gift")
    if want:
        assert latest["state"] == "complete"
        assert latest["before"]["cost"] == want
        assert latest["after"]["today"] == today - want
        assert latest["after"]["limit"] == left - want
        ids = {e["item"]["id"] for k, e in events if k == "action" and e["item"]["state"] == "complete"}
        assert len(ids) == 1
    else:
        assert latest is None


def test_gift_wrong_position_and_implausible_daily_count():
    with pytest.raises(Manual):
        gifting.selected(gift_bag(12, 3, True), 2)
    with pytest.raises(Manual):
        gifting.selected(gift_bag(13, 3, True), 1)
    with pytest.raises(ValueError):
        gifting.config(dict(GIFT, slot=15))


def _shifted_cards(view, dx, send=0):
    hits = []
    for hit in view.hits:
        offset = dx if hit.icon in {"gift_pick", "gift_mark"} else send if hit.text == "赠送" else 0
        hits.append(replace(hit, box=(hit.box[0] + offset, *hit.box[1:])))
    return replace(view, hits=hits, gift_origin=view.gift_origin + dx)


def test_batch_waits_across_gaps_and_taps_latest_card_and_send_once(tmp_path):
    start = gift_bag(12, 2)
    missing = replace(start, hits=[h for h in start.hits if h.icon != "gift_limit"])
    runner, device, _ = _make_runner([
        start, start, missing, _shifted_cards(start, 1), _shifted_cards(start, 3)
    ])
    first = gift_selected(12, 2, {1: (1, 1)}, "聘书", 1000)
    partial = replace(first, hits=[h for h in first.hits if h.icon != "gift_pick"])
    last = gift_selected(12, 2, {1: (1, 1), 2: (1, 9)}, "永生花束", 1200)
    route = [
        ((126, 583), [first, partial, _shifted_cards(first, 2), _shifted_cards(first, 4)]),
        ((206, 583), [_shifted_cards(last, 3, 1), _shifted_cards(last, 2, 3)]),
        ((1110, 663), [gift_bag(10, 0)]),
    ]

    def tap(x, y):
        expected, frames = route.pop(0)
        assert (x, y) == expected
        device.taps.append((x, y))
        device.frames = frames

    device.tap = tap
    book = Ledger(runner.serial, runner.emit, tmp_path)
    with exclusive(tmp_path):
        gifting.run(runner, book, GIFT_TASK, "run", GIFT, None)
    assert device.taps == [(126, 583), (206, 583), (1110, 663)]
    assert book.latest("gift")["state"] == "verified"


@pytest.mark.parametrize("mode", ["unstable", "missing", "quota"])
def test_batch_never_taps_through_motion_gaps_or_changed_limits(mode):
    start = gift_bag(12, 2)
    other = {
        "unstable": _shifted_cards(start, 10),
        "missing": replace(start, hits=[h for h in start.hits if h.icon != "gift_limit"]),
        "quota": gift_bag(12, 3),
    }[mode]
    runner, device, _ = _make_runner([start] + [start, other] * 6)
    with pytest.raises(Manual):
        gifting._select_batch(runner, GUEST, 1)
    assert not device.taps


def test_android_gift_receipt_waits_for_final_zero_quota_frame(tmp_path):
    incomplete = gift_bag(9, 0)
    incomplete.hits = [
        h for h in incomplete.hits if h.icon not in ("gift_limit", "trust")
    ]
    complete = gift_bag(9, 0)
    runner, _device, _ = _make_runner([incomplete, complete, complete])
    book = Ledger(runner.serial, runner.emit, tmp_path)
    row = {
        "kind": "gift",
        "id": "g1",
        "task": {"tab": "gift", "name": "赠礼", "progress": ""},
        "replay": True,
        "state": "pending",
        "before": {
            "person": GUEST,
            "item": "示例礼物",
            "have": 2,
            "cost": 1,
            "slot": 123,
            "today": 10,
            "limit": 1,
            "trust": "330/2000",
        },
    }
    with exclusive(tmp_path):
        gifting.verify(runner, book, row)
    saved = book.latest("gift")
    assert saved["state"] == "verified"
    assert saved["after"] == {"today": 9, "limit": 0, "trust": "0/500"}


@pytest.mark.parametrize("pipeline", [False, True])
def test_standalone_gift_check_only_finishes_the_original_receipt(tmp_path, pipeline):
    runner, device, _ = _make_runner([gift_bag(9, 0)])
    book = Ledger(runner.serial, runner.emit, tmp_path)
    before = {"person": GUEST, "today": 10, "limit": 1, "cost": 1}
    plan = book.preview("gift", jobs.GIFT_TASK, before, "preview", GIFT, replay=True)
    pending = book.save(plan, "pending", "submitted")
    request = {"op": "activity", "serial": runner.serial, "mode": "check",
               "mission": jobs.GIFT_TASK, "token": "obsolete"}
    if pipeline:
        assert run_pipeline(runner, request, root=tmp_path) == "manual"
    else:
        with pytest.raises(Manual):
            jobs.run(runner, request, tmp_path)
    assert book.latest("gift") == pending
    request["token"] = pending["id"]
    if pipeline:
        assert run_pipeline(runner, request, root=tmp_path) == "done"
    else:
        assert jobs.run(runner, request, tmp_path) == "done"
    assert not device.taps and book.latest("gift")["state"] == "complete"


def test_android_gift_level_up_popup_is_closed_then_receipt_verified(tmp_path):
    from tests.msa_replay import hit

    award = View(
        BASE,
        [hit("已获得", 640, 194), hit("点击空白区域关闭", 640, 664)],
    )
    assert award.scene == "item_received"
    after = gift_bag(9, 0)
    runner, device, _ = _make_runner([award, award, after, after])
    book = Ledger(runner.serial, runner.emit, tmp_path)
    row = {
        "kind": "gift",
        "id": "g2",
        "task": {"tab": "gift", "name": "赠礼", "progress": ""},
        "replay": True,
        "state": "pending",
        "before": {
            "person": GUEST,
            "item": "示例礼物",
            "have": 2,
            "cost": 1,
            "slot": 123,
            "today": 10,
            "limit": 1,
            "trust": "730/2000",
        },
    }
    with exclusive(tmp_path):
        gifting.verify(runner, book, row)
    assert device.taps == [(640, 664)]
    assert book.latest("gift")["state"] == "verified"
    assert book.latest("free")["drops"] == []


def test_android_gift_fill_daily_selects_three_once_and_records_zero_quota(tmp_path):
    runner, device, events = _make_runner([gift_bag(12, 3)])
    cards = {
        1: {"item": "特别顾问聘书", "have": 1, "count": 0},
        2: {"item": "永生花束", "have": 9, "count": 0},
    }

    def tap(x, y):
        device.taps.append((x, y))
        if x == 1107:
            assert y == 663
            sent = sum(card["count"] for card in cards.values())
            assert sent == 3
            for card in cards.values():
                card["count"] = 0
            complete = gift_bag(9, 0)
            incomplete = gift_bag(9, 0)
            incomplete.hits = [
                h for h in incomplete.hits if h.icon not in ("gift_limit", "trust")
            ]
            device.frames = [incomplete, complete, complete]
            return
        card = (x - 123) // 79 + 1
        assert (x, y) == (123 + 79 * (card - 1), 583)
        cards[card]["count"] += 1
        assert cards[card]["count"] <= cards[card]["have"]
        picks = {
            k: (c["count"], c["have"]) for k, c in cards.items() if c["count"]
        }
        gain = sum(
            (1000 if k == 1 else 200) * c["count"] for k, c in cards.items()
        )
        device.frames = [
            gift_selected(12, 3, picks, cards[card]["item"], gain)
        ]

    device.tap = tap
    result = run_pipeline(
        runner,
        {"op": "run", "tasks": ["gift"], "activities": {"gift": GIFT}},
        root=tmp_path,
    )
    assert result == "done"
    assert device.taps == [
        (123, 583), (202, 583), (202, 583), (1107, 663)
    ]
    latest = Ledger(runner.serial, runner.emit, tmp_path).latest("gift")
    assert latest["state"] == "complete"
    assert latest["before"]["cost"] == 3
    assert latest["before"]["items"] == [
        {"slot": 123, "item": "特别顾问聘书", "count": 1, "have": 1},
        {"slot": 202, "item": "永生花束", "count": 2, "have": 9},
    ]
    assert latest["after"]["today"] == 9
    assert latest["after"]["limit"] == 0
    ids = {
        e["item"]["id"]
        for k, e in events
        if k == "action" and e["item"]["state"] == "complete"
    }
    assert len(ids) == 1
    assert any(
        k == "task" and e.get("task") == "gift" and "已送 3 件" in e.get("message", "")
        for k, e in events
    )


def test_batch_preview_rechecks_all_cards_and_submits_once_without_reselecting(tmp_path):
    runner, device, events = _make_runner([gift_bag(12, 3)])
    picks = {1: (1, 1), 2: (2, 9)}
    selected = gift_selected(12, 3, picks, "永生花束", 1400)
    route = [
        ((123, 583), gift_selected(12, 3, {1: (1, 1)}, "特别顾问聘书", 1000)),
        ((202, 583), gift_selected(12, 3, {1: (1, 1), 2: (1, 9)}, "永生花束", 1200)),
        ((202, 583), selected),
        ((1107, 663), gift_bag(9, 0)),
        ((1185, 42), week()),
    ]

    def tap(x, y):
        expected, frame = route.pop(0)
        assert (x, y) == expected
        device.taps.append((x, y))
        device.frames = [frame]

    device.tap = tap
    request = {"op": "activity", "mission": dict(GIFT_TASK, progress="0/5"),
               "mode": "preview", "activityOptions": GIFT, "serial": runner.serial}
    assert run_pipeline(runner, request, root=tmp_path) == "done", events[-4:]
    book = Ledger(runner.serial, runner.emit, tmp_path)
    plan = book.latest("gift")
    assert plan["state"] == "preview" and plan["before"]["cost"] == 3
    execute = dict(request, mode="execute", token=plan["id"])
    conflicting = gift_selected(12, 3, picks, "永生花束", 1400)
    conflicting.hits.append(h(OTHER + "今日可接受", 1118, 440))
    for changed in (
        conflicting,
        gift_selected(12, 3, {1: (1, 2), 2: (2, 9)}, "永生花束", 1400),
        gift_selected(12, 3, {1: (1, 1), 3: (2, 9)}, "永生花束", 1400),
        gift_selected(12, 3, picks, "其他礼物", 1400),
        gift_selected(12, 3, picks, "永生花束", 1300),
        gift_selected(11, 3, picks, "永生花束", 1400),
    ):
        device.frames = [changed]
        assert run_pipeline(runner, execute, root=tmp_path) == "manual"
        assert len(device.taps) == 3 and book.latest("gift")["state"] == "preview"
    device.frames = [selected]
    assert run_pipeline(runner, execute, root=tmp_path) == "done", events[-4:]
    assert book.latest("gift")["state"] == "complete"
    assert run_pipeline(runner, execute, root=tmp_path) == "manual"
    assert not route and device.taps.count((1107, 663)) == 1


@pytest.mark.parametrize("strategy, quality", [
    ("purple", "gift_purple"), ("gold", "gift_gold"), ("favorite", "gift_gold"),
])
def test_batch_keeps_focus_when_preferred_gift_is_right_of_fallback(tmp_path, strategy, quality):
    bag_view = gift_bag(12, 3)
    bag_view.hits += [h("普通", 123, 583, "gift_purple"), h("偏好", 202, 583, quality)]
    runner, device, events = _make_runner([bag_view])
    options = {"recipient": GUEST, "rarity": strategy, "count": 2, "fillDaily": True}
    route = [
        ((202, 583), gift_selected(12, 3, {2: (1, 1)}, "永生花束", 200)),
        ((123, 583), gift_selected(12, 3, {2: (1, 1), 1: (1, 9)}, "特别顾问聘书", 300)),
        ((1107, 663), gift_bag(10, 1)),
        ((1185, 42), week()),
    ]

    def tap(x, y):
        expected, frame = route.pop(0)
        assert (x, y) == expected
        device.frames = [frame]

    device.tap = tap
    request = {"op": "activity", "mission": dict(GIFT_TASK, progress="0/5"),
               "mode": "preview", "activityOptions": options, "serial": runner.serial}
    assert run_pipeline(runner, request, root=tmp_path) == "done", events[-4:]
    book = Ledger(runner.serial, runner.emit, tmp_path)
    plan = book.latest("gift")
    assert plan["options"]["rarity"] == strategy
    assert [i["slot"] for i in plan["before"]["items"]] == [202, 123]
    execute = dict(request, mode="execute", token=plan["id"])
    assert run_pipeline(runner, execute, root=tmp_path) == "done", events[-4:]
    assert not route and book.latest("gift")["state"] == "complete"


def test_batch_rechecks_recipient_after_last_pick(tmp_path):
    runner, device, _ = _make_runner([gift_bag(12, 1)])
    chosen = gift_selected(12, 1, {1: (1, 3)}, "永生花束", 200)
    changed = replace(chosen, hits=[
        replace(hit, text=hit.text.replace(GUEST, OTHER)) for hit in chosen.hits
    ])

    def tap(x, y):
        device.taps.append((x, y))
        device.frames = [chosen, changed]

    device.tap = tap
    book = Ledger(runner.serial, runner.emit, tmp_path)
    with exclusive(tmp_path), pytest.raises(Manual):
        gifting.run(runner, book, GIFT_TASK, "preview", GIFT, None)
    assert device.taps == [(123, 583)] and book.latest("gift") is None


def test_batch_stops_if_previous_card_stock_changes_during_selection(tmp_path):
    runner, device, _ = _make_runner([gift_bag(12, 2)])
    frames = [gift_selected(12, 2, {1: (1, 1)}, "聘书", 1000),
              gift_selected(12, 2, {1: (1, 2), 2: (1, 9)}, "永生花束", 1200)]

    def tap(x, y):
        device.taps.append((x, y))
        device.frames = [frames.pop(0)]

    device.tap = tap
    book = Ledger(runner.serial, runner.emit, tmp_path)
    with exclusive(tmp_path), pytest.raises(Manual, match="库存"):
        gifting.run(runner, book, GIFT_TASK, "preview", GIFT, None)
    assert device.taps == [(123, 583), (202, 583)] and book.latest("gift") is None


def test_gift_bag_of_another_recipient_never_taps_for_target(tmp_path):
    runner, device, _ = _make_runner([gift_bag(8, 3)])
    book = Ledger(runner.serial, runner.emit, tmp_path)
    task = {"tab": "gift", "name": "赠礼", "progress": ""}
    with pytest.raises(Manual, match="指定收礼人"):
        gifting.run(runner, book, task, "run", dict(GIFT, recipient=OTHER), None)
    assert device.taps == []


def test_android_gift_receipt_with_wrong_quota_stops_immediately(tmp_path):
    runner, _device, _ = _make_runner([gift_bag(10, 1)])
    book = Ledger(runner.serial, runner.emit, tmp_path)
    row = {
        "kind": "gift",
        "id": "g3",
        "task": {"tab": "gift", "name": "赠礼", "progress": ""},
        "replay": True,
        "state": "pending",
        "before": {
            "person": GUEST,
            "item": "示例礼物",
            "have": 2,
            "cost": 1,
            "slot": 123,
            "today": 10,
            "limit": 1,
            "trust": "330/2000",
        },
    }
    with exclusive(tmp_path), pytest.raises(Manual, match="未识别到赠礼结果"):
        gifting.verify(runner, book, row)
    assert book.latest("gift") is None


def test_current_detective_skips_gift_and_coffee_can_reopen_menu(tmp_path, monkeypatch):
    home = View(BASE, [h("菜单", 1190, 46, "menu")])
    opened = View(BASE, [h("邮箱", 1019, 187, "mail"), h("角色", 396, 315), h("城中动向", 215, 413)])
    detective = detective_identity()
    city = View(BASE, [h("万能事务", 640, 326), h("内幕交换", 1007, 402), h("知名度", 639, 664)])
    tasks = View(BASE, [h("城中动向", 155, 31), h("万能事务", 163, 55),
                        h("咖啡工坊", 183, 566), h("红藤秘弈", 689, 566)])
    shop = View(BASE, [h("相关活动地点", 123, 128), h("咖啡工坊", 140, 225),
                       h("奖励预览", 840, 507), h("快速移动", 995, 663)])
    runner, device, events = _make_runner([home])
    route = [((1190, 46), opened), ((396, 315), detective), ((1185, 42), home),
             ((1190, 46), opened), ((215, 413), city), ((640, 326), tasks), ((183, 566), shop)]

    def tap(x, y):
        expected, frame = route.pop(0)
        assert (x, y) == expected
        device.taps.append((x, y))
        device.frames = [frame]

    def visit_shop(runner, *args):
        assert coffee.route_to_shop(runner, runner.observe()) is shop
        raise coffee.ScheduleTooLow("行程不足")

    device.tap = tap
    monkeypatch.setattr(coffee, "run", visit_shop)
    result = run_pipeline(runner, {
        "op": "run", "tasks": ["gift", "coffee"],
        "activities": {"gift": dict(GIFT, recipient=""), "coffee": PEAK},
    }, root=tmp_path)
    assert result == "done", events[-6:]
    assert not route and Ledger(runner.serial, runner.emit, tmp_path).latest("gift") is None
    assert any(k == "task" and e.get("status") == "skip" and "侦探" in e.get("message", "")
               for k, e in events)


def peak_menu(locked=False):
    return View(BASE, [
        h("咖啡工坊", 163, 44), h("日常营业", 181, 92), h("峰值营业", 383, 91),
        h("峰值营业", 788, 193), h("历史最高营收额", 774, 302), h("营业奖励", 746, 447),
        h("需要通关经典模式" if locked else "开始营业", 1015, 623),
        h("关闭", 1185, 42, "close"),
    ])


@pytest.mark.parametrize("pipeline", [True, False])
@pytest.mark.parametrize("stage", ["unpaid", "paid", "receipt", "mismatch"])
def test_interrupted_peak_check_uses_recorded_debit_without_reclaiming(tmp_path, pipeline, stage):
    view = peak_menu()
    balance = 26 if stage in {"unpaid", "mismatch"} else 20
    coffee.add_fields(view, lambda rect: {
        1002: f"{balance}/300", 1135: "2", 1072: "1599PT", 965: "开始营业"
    }[rect[0]])
    receipt = View(BASE, [
        h("营业完成", 639, 156), h("获得道具", 640, 267),
        h("6000", 639, 414), h("退出", 427, 664), h("重新挑战", 851, 663),
    ])
    runner, device, _ = _make_runner([receipt] * 4 + [view] if stage == "receipt" else [view])
    book = Ledger(runner.serial, runner.emit, tmp_path)
    before = {"item": "峰值营业", "cost": 2, "have": 26, "score": 1000}
    plan = book.preview("coffee", coffee.REPLAY, before, "preview", PEAK, replay=True)
    paid = {} if stage == "unpaid" else {"claimSent": True, "claimBalance": 26, "claimCost": 6}
    pending = book.save(plan, "pending", "interrupted", score=1599, **paid)
    request = {"op": "activity", "mode": "check", "mission": coffee.REPLAY,
               "serial": runner.serial, "token": pending["id"]}
    if pipeline:
        result = run_pipeline(runner, request, root=tmp_path)
        assert result == ("manual" if stage == "mismatch" else "done")
    elif stage == "mismatch":
        with pytest.raises(Manual, match="行程变化"):
            jobs.run(runner, request, tmp_path)
    else:
        assert jobs.run(runner, request, tmp_path) == "done"
    assert device.taps == ([(427, 664)] if stage == "receipt" else [])
    row = book.latest("coffee")
    if stage == "mismatch":
        assert row == pending
    elif stage == "unpaid":
        assert row["state"] == "complete" and row["settlementSeen"] is False
    else:
        assert row["state"] == "complete" and row["rewardClaimed"]
        assert row["after"] == {"have": 20, "rewardCost": 6}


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
    elapsed = 24 if balance == 46 else 4
    began = (datetime.now() - timedelta(minutes=elapsed)).isoformat()
    row = book.save(plan, "pending", "score", score=25152, entered_at=began)
    coffee.claim_reward(runner, book, row)
    assert book.latest("coffee")["after"] == {"have": left, "rewardCost": claimed * 2}
    with pytest.raises(Manual):
        coffee.claim_reward(runner, book, row)
    assert device.taps == [(503, 352)] * (selected - claimed) + [(922, 663)]


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("minutes,ok", [(5, False), (24, True)])
def test_only_elapsed_regeneration_can_fund_an_extra_portion(tmp_path, pc, minutes, ok):
    from tests.pipeline_enter_replay import _make_runner as make_runner

    view = pc_result(8, "4/4", have=28) if pc else peak_result("4/4", 8, 28)
    runner, device, _ = make_runner([view, view], is_pc=pc)
    book = Ledger(runner.serial, runner.emit, tmp_path)
    plan = book.preview("coffee", coffee.REPLAY, {"item": "峰值营业", "have": 26, "cost": 2},
                        "preview", PEAK, replay=True)
    entered = (datetime.now() - timedelta(minutes=minutes)).isoformat()
    start = book.save(plan, "pending", "start", entered_at=entered)
    row = book.save(start, "pending", "score", score=2000)
    assert row["entered_at"] == entered
    if ok:
        end, _ = coffee._peak_selection(runner, row)
        assert end["rewardCost"] == 8
    else:
        with pytest.raises(Manual, match="行程余额与本局开始时不符"):
            coffee.claim_reward(runner, book, row)
    assert not device.taps and book.latest("coffee") == row


@pytest.mark.parametrize("counter,cost", [("22/49", 44), ("22/50", 42), ("23/50", 46)])
def test_android_peak_still_checks_score_price_and_balance(counter, cost):
    runner, device, _ = _make_runner([peak_result(counter, cost, 45)] * 2)
    row = {"before": {"have": 44}, "options": dict(PEAK, reserve=0), "score": 25152}
    with pytest.raises(Manual):
        coffee._peak_selection(runner, row)
    assert not device.taps


@pytest.mark.parametrize("label", ["26/300+", "２６／３００＋", ""])
def test_android_peak_never_funds_extra_portions_from_a_hundreds_digit(label):
    frame = peak_result("50/50", 100, 126)
    if label:
        frame.hits.append(h(label, 1137, 41))
    runner, device, _ = _make_runner([frame])
    row = {"before": {"have": 26}, "options": PEAK, "score": 25152}
    with pytest.raises(Manual, match="行程"):
        coffee._peak_selection(runner, row)
    assert not device.taps


def test_android_peak_recomputes_reserve_after_a_tick_and_waits_for_balance(tmp_path):
    first = peak_result("3/3", 6, 25)
    first.hits.append(h("减少份数", 503, 352, "peak_minus"))
    latest = peak_result("3/3", 6, 26)
    latest.hits.append(h("２６／３００＋", 1137, 41))
    shifted = replace(latest, hits=[
        h("领取奖励", 924, 663) if hit.text == "领取奖励" else hit for hit in latest.hits
    ])
    after = menu(coffee.STAGES["intro"], have=20)
    missing = replace(after, hits=[h for h in after.hits if h.icon != "schedule"])
    recovered = menu(coffee.STAGES["intro"], have=21)
    runner, device, _ = _make_runner([first, latest, shifted, after, after, missing, recovered, recovered])
    book = Ledger(runner.serial, runner.emit, tmp_path)
    plan = book.preview("coffee", coffee.REPLAY, {"item": "峰值营业", "have": 25, "cost": 2},
                        "preview", PEAK, replay=True)
    row = book.save(plan, "pending", "score", score=1599)
    coffee.claim_reward(runner, book, row)
    assert device.taps == [(924, 663)]
    assert book.latest("coffee")["after"] == {"have": 21, "rewardCost": 6}
    assert "自然恢复" in book.latest("coffee")["message"]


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


@pytest.mark.parametrize("interrupted", [False, True])
def test_clear_pass_skips_completed_stages_without_claims(tmp_path, monkeypatch, interrupted):
    runner, device, events = _make_runner([menu(coffee.STAGES["intro"])])
    if interrupted:
        book = Ledger(runner.serial, runner.emit, tmp_path)
        old = book.preview("coffee", coffee.REPLAY, {"have": 26}, "preview", PEAK, replay=True)
        pending = book.save(old, "pending", "营业中断", claimSent=True)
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
    if interrupted:
        assert book.latest("coffee") == pending
