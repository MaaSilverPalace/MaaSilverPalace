"""Offline checks at the boundary between observation and irreversible input."""

import json
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from msa import coffee, farming, game_day, jobs, ledger, warrant_items
from msa import warrant_rewards as rail
from msa.flow import Manual
from msa.ledger import Ledger
from tests import test_gift_profile as gift
from tests.test_coffee import menu
from tests.test_daily_e2e import difficulty, interrupted
from tests.test_level_rewards import (
    RailDevice,
    book_view,
    detail,
    icon,
    reward,
    runner,
)
from tests.test_msa import Replay, configured, hit, warrant_frame


def loading(frame):
    return replace(frame, hits=[*frame.hits, hit("正在加载", 640, 350)])


@pytest.mark.parametrize("kind", ["gift", "coffee"])
def test_loading_cannot_reuse_an_old_button(tmp_path, kind):
    request, page = {
        "gift": (gift.PREVIEW, gift.bag(gift.GUEST, selected=True)),
        "coffee": (
            {
                "mission": coffee.REPLAY,
                "activityOptions": {
                    "stage": "challenge",
                    "allowFirst": True,
                },
            },
            menu(coffee.STAGES["challenge"]),
        ),
    }[kind]
    game = Replay(page)
    r = gift.client(game)
    request = dict(request, serial=r.serial, mode="preview")
    jobs.run(r, request, tmp_path)
    book = Ledger(r.serial, r.emit, tmp_path)
    preview = book.latest(kind)
    game.frames = [page, loading(page)]
    with pytest.raises(Manual, match="加载"):
        jobs.run(r, dict(request, mode="execute", token=preview["id"]), tmp_path)
    assert not game.inputs and book.latest(kind) == preview


def test_loading_resets_pair_but_temporary_wait_recovers():
    stage = coffee.STAGES["intro"]
    first = menu(stage, record="300PT", have=200)
    fresh = menu(stage, record="300PT", have=199)
    game = Replay(first, loading(first), fresh, fresh)
    before, _ = jobs.stable(configured(game), coffee.info)
    assert before["have"] == 199 and not game.inputs


def local(day, hour, minute):
    return (
        datetime(2026, 12, day, hour, minute, tzinfo=game_day.CN)
        .astimezone()
        .replace(tzinfo=None)
    )


@pytest.mark.parametrize("legacy", [True, False])
def test_week_reset_does_not_credit_an_old_intent(tmp_path, monkeypatch, legacy):
    now = local(14, 3, 59)  # Monday, one minute before the mainland reset.

    class Clock(datetime):
        @classmethod
        def now(cls):
            return now

    monkeypatch.setattr(ledger, "datetime", Clock)
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    old = book.preview("gift", gift.TASK, {}, "preview", {})
    book.save(old, "pending", "submitted")
    other = book.preview("coffee", {"tab": "season", "name": "通关5次咖啡工坊", "progress": "0/5"}, {}, "preview", {})
    if legacy:
        events = [json.loads(line) for line in book.path.read_text("utf8").splitlines()]
        for event in events:
            event.pop("window")
        book.path.write_text("".join(json.dumps(e) + "\n" for e in events), "utf8")
    now = local(14, 4, 0)
    with pytest.raises(Manual, match="期限"):
        book.authorize("coffee", {"tab": "season", "name": "通关5次咖啡工坊", "progress": "0/5"}, other["id"])
    book.save(
        book.latest("gift"), "verified", "late inventory check", after={"today": 1}
    )
    book.reconcile([{**gift.TASK, "progress": "3/5", "status": "进行中"}])
    last = book.latest("gift")
    assert last["state"] == "expired" and "progress" not in last
    assert last["after"]["today"] == 1 and last["id"] == old["id"]
    assert book.preview("gift", gift.TASK, {}, "preview", {})["id"] != old["id"]


@pytest.mark.parametrize("legacy", [False, True])
def test_balance_can_be_checked_twice_never_debited_twice(tmp_path, legacy):
    book, action, request = interrupted(tmp_path)
    entry = book.save(action, "verified", "receipt", receipt=True)
    game = Replay(difficulty(118))
    r = configured(game)
    r.serial = book.serial
    if legacy:
        book.save(
            entry,
            "complete",
            "old incorrect balance",
            matched=False,
            after={"have": "118/240"},
        )
        with pytest.raises(Manual):
            jobs.run(r, dict(request, token=""), tmp_path)
    else:
        with pytest.raises(Manual, match="仍待核实"):
            jobs.run(r, request, tmp_path)
        assert book.latest("battle")["state"] == "verified"
    with pytest.raises(Manual):
        book.preview("battle", entry["task"], {}, "new", {})
    assert not farming._settled(book, game_day.start())
    game.frames = [difficulty(90)]
    assert jobs.run(r, request, tmp_path) == "done"
    final = book.latest("battle")
    assert final["id"] == action["id"] and final["matched"]
    assert final["state"] == "complete" and final["claim_at"] == entry["claim_at"]
    assert farming._settled(book, game_day.start()) == {"燃烧实验": 1}
    with pytest.raises(Manual, match="没有需要复核"):
        jobs.run(r, request, tmp_path)
    assert not game.inputs


def test_archived_attempt_does_not_count_as_a_win(tmp_path):
    book, action, request = interrupted(tmp_path)
    book.save(action, "verified", "receipt", receipt=True)
    game = Replay(difficulty(116))
    r = configured(game)
    r.serial = book.serial
    archive = dict(request, mode="archive")
    with pytest.raises(Manual):
        jobs.run(r, archive, tmp_path)
    with pytest.raises(Manual):
        jobs.run(r, request, tmp_path)
    assert jobs.run(r, archive, tmp_path) == "done"
    row = book.latest("battle")
    assert row["state"] == "expired" and not row["matched"] and not game.inputs
    assert not farming._settled(book, game_day.start())
    assert not farming._settled(book, game_day.start() + timedelta(days=1))


def test_review_restores_navigation_scope_and_archive_requires_exact_id(tmp_path):
    class Device(RailDevice):
        def tap(self, x, y):
            if (x, y) == (100, 126):
                self.inputs.append((x, y))
                self.frames = [book_view(False)]
                self.frames[0].hits[2] = hit("6", 192, 125)
            else:
                super().tap(x, y)

    d = Device(tmp_path)
    r = runner(d)
    row = rail.submit(r, d.book, rail.stable(r))
    proof = rail.record_receipt(d.book, row, reward(), reward())
    page = warrant_frame()
    page.hits.append(icon("warrant_book", 100, 126))
    d.frames = [page]
    r.task = ""
    req = {
        "mode": "check",
        "token": row["id"],
        "serial": r.serial,
        "mission": rail.TASK,
    }
    with pytest.raises(Manual, match="经验有变化"):
        jobs.run(r, req, tmp_path)
    assert r.task == "" and {k[0] for k in r.sent} == {"warrant"}
    assert d.book.latest("level") == proof
    for token in ("", "unrelated"):
        with pytest.raises(Manual):
            jobs.run(r, dict(req, mode="archive", token=token), tmp_path)
    assert jobs.run(r, dict(req, mode="archive"), tmp_path) == "done"
    final = d.book.latest("level")
    assert final["state"] == "expired" and final["receipt"]
    assert final["icons"] == proof["icons"] and "after" not in final
    assert d.inputs == [rail.CLAIM, (100, 126)]
    with pytest.raises(Manual):
        jobs.run(r, dict(req, mode="archive"), tmp_path)


@pytest.mark.parametrize(
    "issue", ["slow", "wrong_icons", "wait_switch", "wait_close", "crystal"]
)
def test_two_card_recovery_never_taps_a_wrong_or_loading_detail(tmp_path, issue):
    class Device(RailDevice):
        def tap(self, x, y):
            super().tap(x, y)
            if (x, y) == (580, 297):
                if issue == "slow":
                    self.frames = [reward(True), detail(0)]
                elif issue == "wrong_icons":
                    self.frames[0].detail_icons = self.frames[0].detail_icons[::-1]
                elif issue == "wait_switch":
                    self.frames = [detail(0), loading(detail(0))]
                elif issue == "crystal":
                    self.frames[0].hits[3] = hit("反应釜晶体", 597, 168)
                    self.frames[0].hits.append(hit("货币", 999, 171))
            elif (x, y) == (684, 639):
                if issue == "slow":
                    self.frames = [detail(0), detail(1)]
                if issue == "wait_close":
                    self.frames = [detail(1), detail(1), loading(detail(1))]

    d = Device(tmp_path, True)
    r = runner(d)
    row = rail.submit(r, d.book, rail.stable(r))
    if issue in ("slow", "crystal"):
        assert rail.verify_popup(r, d.book, row, inspect_items=True)
        final = d.book.latest("level")
        assert final["owned"] == [18, 22] and final["labels"][0] == (
            "反应釜晶体" if issue == "crystal" else "稳定剂"
        )
        assert d.inputs == [rail.CLAIM, (580, 297), (684, 639), (1047, 117), (779, 654)]
    else:
        with pytest.raises(Manual):
            rail.verify_popup(r, d.book, row, inspect_items=True)
        assert d.book.latest("level")["state"] == "verified"
        assert d.inputs == [rail.CLAIM, (580, 297)] + (
            [(684, 639)] if issue == "wait_close" else []
        )


@pytest.mark.parametrize(
    "icons", [None, "xx", {}, ["x", "y"], ["%" * 6400] * 2, [1, 2]]
)
def test_invalid_icon_data_is_a_failed_match(icons):
    assert not warrant_items.matching_slot(
        detail(0), {"icons": icons, "drops": [1, 6]}, 0
    )


def test_plain_reward_with_conflicting_cards_cannot_fall_back_to_empty(tmp_path):
    d = RailDevice(tmp_path)
    r = runner(d)
    row = rail.submit(r, d.book, rail.stable(r))
    labels = [hit("已获得", 640, 194), hit("点击空白区域关闭", 640, 664)]
    d.frames = [
        replace(reward(), hits=labels),
        replace(reward(True), hits=labels),
        replace(reward(), hits=labels, rail_drops=()),
    ]
    with pytest.raises(Manual, match="不一致"):
        rail.verify_popup(r, d.book, row)
    assert d.inputs == [rail.CLAIM] and d.book.latest("level") == row


@pytest.mark.parametrize("disappears", [False, True])
def test_oscillating_rewards_are_never_confirmed_as_empty(tmp_path, disappears):
    d = RailDevice(tmp_path)
    r = runner(d)
    row = rail.submit(r, d.book, rail.stable(r))
    d.frames = (
        [reward(), reward(True), replace(reward(), rail_drops=())]
        if disappears
        else [reward(), reward(True)] * 3
    )
    with pytest.raises(Manual, match="不一致"):
        rail.verify_popup(r, d.book, row)
    assert d.inputs == [rail.CLAIM] and d.book.latest("level") == row
    d.frames = [reward(), reward(True), reward(True)]
    assert rail.verify_popup(r, d.book, row)
    assert d.book.latest("level")["drops"] == [1, 6]
    assert d.inputs == [rail.CLAIM, (779, 654)]
