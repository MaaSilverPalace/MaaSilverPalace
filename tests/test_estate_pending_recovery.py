"""Recover after an interrupted estate claim without collecting the same income twice."""

import json
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from msa import estate, game_day, ledger, screens
from msa.flow import TaskOptions
from msa.pipeline import run_pipeline
from tests.msa_replay import mail_menu
from tests.pipeline_daily_replay import (
    _make_runner,
    estate_board,
    estate_earning,
    hit,
    mail_view,
    pc_esc_menu_view,
    pc_estate_board,
)


def interrupted_collection(tmp_path, monkeypatch, age, pc):
    # Keep both the original submission and this run inside one server day,
    # including when pytest itself runs close to the 04:00 reset.
    now = game_day.start() + timedelta(hours=8)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is None else now.astimezone(tz)

    for module in (game_day, estate, ledger):
        monkeypatch.setattr(module, "datetime", Clock)
    serial = "pc-cn-pending" if pc else "emu-pending"
    book = ledger.Ledger(serial, lambda *a, **kw: None, tmp_path)
    board = pc_estate_board() if pc else estate_earning()
    info = screens.income(board)
    row = book.preview("estate", screens.ESTATE, info.balances(), info.summary, {}, replay=True)
    pending = book.save(row, "pending", "正在收取地产收益")
    now += timedelta(seconds=age)
    return book, pending


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("age", [300, 25 * 60, 75 * 60 + 46])
def test_new_harvest_after_cooldown_never_credits_the_interrupted_claim(tmp_path, monkeypatch, age, pc):
    book, pending = interrupted_collection(tmp_path, monkeypatch, age, pc)
    frames = [pc_estate_board() if pc else estate_earning(i) for i in range(10)]
    point = (156, 105) if pc else (301, 119)

    def collect(action, device):
        assert action == ("tap", *point)
        device.frames = [pc_estate_board(ready=False) if pc else estate_board(ready=False)]

    runner, device, _, _ = _make_runner(
        frames, serial=book.serial, is_pc=pc, options=TaskOptions(claim_estate=True),
        on_input=collect,
    )
    status = run_pipeline(runner, {"op": "run", "tasks": ["estate"]}, root=tmp_path)
    assert status == "done" and device.inputs == [point]
    events = [json.loads(line) for line in book.path.read_text("utf-8").splitlines()]
    old = [e for e in events if e["id"] == pending["id"]]
    assert [e["state"] for e in old] == ["preview", "pending", "expired"]
    assert "after" not in old[-1] and "未核实" in old[-1]["message"]
    current = book.latest("estate")
    assert current["id"] != pending["id"] and current["state"] == "complete"
    assert [e["state"] for e in events if e["id"] == current["id"]] == [
        "preview", "pending", "complete",
    ]


@pytest.mark.parametrize("age", [299, 300, 4546])
def test_elapsed_time_and_wallet_changes_alone_do_not_authorize_a_new_claim(tmp_path, monkeypatch, age):
    book, pending = interrupted_collection(tmp_path, monkeypatch, age, pc=False)
    before = book.path.read_bytes()
    frames = [estate_board(bonds=431_216 + i, coins=209_604) for i in range(12)]
    runner, device, _, _ = _make_runner(
        frames, serial=book.serial, options=TaskOptions(claim_estate=True),
    )
    assert run_pipeline(runner, {"op": "run", "tasks": ["estate"]}, root=tmp_path) == "manual"
    assert not device.inputs and not runner.claim_started
    assert book.latest("estate") == pending and book.path.read_bytes() == before


@pytest.mark.parametrize("animation", [False, True])
def test_recovery_waits_for_a_fresh_pair_after_missing_production(tmp_path, monkeypatch, animation):
    book, pending = interrupted_collection(tmp_path, monkeypatch, 4546, pc=False)

    # Reproduce the MuMu production tick and inject a missing field between
    # two reads. Slight wallet movement must not be credited to the old ID.
    def observed(value, dx=0):
        view = estate_board(bonds=430_786 + dx, coins=209_604)
        view.hits[5] = hit("当前可领取", 324 + dx, 83)
        view.hits.extend([
            hit(value, 179, 118), hit("2,390", 354, 119),
            hit("+336/分钟", 123, 154), hit("+12/分钟", 335, 155),
        ])
        return view

    gap = replace(estate_board(bonds=430_786, coins=209_604), transition=animation)
    frames = [observed("67,090"), gap, observed("67,100"), observed("67,100", 2)]

    def collected(action, device):
        assert device.captures == 4 and action == ("tap", 301, 119)
        device.frames = [estate_board(ready=False, bonds=430_788, coins=209_604)]

    runner, device, _, _ = _make_runner(
        frames, serial=book.serial, options=TaskOptions(claim_estate=True), on_input=collected,
    )
    runner.task = "estate"
    assert estate.process_board(runner, observed("67,090"), tmp_path)[0] == "done"
    row = book.latest("estate")
    assert row["id"] != pending["id"] and row["before"]["bonds"] == 430_788
    assert device.inputs == [(301, 119)]


@pytest.mark.parametrize("risk", ["early", "future", "wallet", "reset", "paid", "inspection"])
def test_incomplete_or_conflicting_new_harvest_never_retires_the_old_record(tmp_path, monkeypatch, risk):
    age = {"early": 299, "future": -1}.get(risk, 1500)
    book, pending = interrupted_collection(tmp_path, monkeypatch, age, pc=False)
    before = book.path.read_bytes()
    changed = estate_earning(2)
    if risk == "wallet":
        changed.hits[3] = hit("900,000", 900, 40)
    if risk == "reset":
        changed.hits[6] = hit("10", 179, 119)
    if risk == "paid":
        changed.hits.append(hit("购买60晶体", 640, 410))
    frames = [estate_earning(), estate_earning(1), changed, estate_earning(3), estate_earning(4)]
    runner, device, _, _ = _make_runner(
        frames, serial=book.serial, options=TaskOptions(claim_estate=risk != "inspection"),
    )
    status = run_pipeline(runner, {"op": "run", "tasks": ["estate"]}, root=tmp_path)
    if risk != "inspection":
        assert status == "manual"
    assert not device.inputs and book.latest("estate") == pending and book.path.read_bytes() == before


@pytest.mark.parametrize("age", [1, 301])
def test_later_cooldown_cannot_verify_an_earlier_estate_tap(tmp_path, monkeypatch, age):
    book, pending = interrupted_collection(tmp_path, monkeypatch, age, pc=False)
    # The same 04:59 timer and wallet increase could belong to a later harvest.
    runner, device, _, _ = _make_runner(
        [estate_board(ready=False)], serial=book.serial, options=TaskOptions(claim_estate=True),
    )
    status = run_pipeline(runner, {"op": "run", "tasks": ["estate"]}, root=tmp_path)
    latest = book.latest("estate")
    assert not device.inputs
    if age == 1:
        assert status == "done" and latest["id"] == pending["id"] and latest["state"] == "complete"
        assert latest["after"] == screens.income(estate_board(ready=False)).balances()
    else:
        assert status == "manual" and latest == pending


@pytest.mark.parametrize("pc", [False, True])
def test_unresolved_old_estate_can_return_safely_and_check_mail(tmp_path, monkeypatch, pc):
    book, pending = interrupted_collection(tmp_path, monkeypatch, 25 * 60, pc)
    before = book.path.read_bytes()
    # A cooldown from a later harvest, or a ready label without both
    # production counters, is insufficient to release the old record.
    board = pc_estate_board(ready=False) if pc else estate_board()
    if not pc:
        board.hits.append(hit("关闭", 1188, 43, icon="close"))
    menu = pc_esc_menu_view() if pc else mail_menu(hit("邮箱", 942, 218, icon="mail"))
    mail = menu.single("mail").point
    leave = ("back",) if pc else ("tap", 1188, 43)

    def proceed(action, device):
        if action == leave:
            device.frames = [menu]
        elif action == ("tap", *mail):
            device.frames = [mail_view(empty=True, pc=pc)]

    runner, device, events, _ = _make_runner(
        [board], serial=book.serial, is_pc=pc, on_input=proceed,
        options=TaskOptions(claim_estate=True, claim_mail=False),
    )
    status = run_pipeline(runner, {"op": "run", "tasks": ["estate", "mail"]}, root=tmp_path)
    assert status == "manual"
    assert device.inputs == ["back" if pc else (1188, 43), mail]
    assert book.latest("estate") == pending and book.path.read_bytes() == before
    assert [
        (row["task"], row["status"]) for kind, row in events
        if kind == "task" and row["task"] in {"estate", "mail"} and row["status"] != "running"
    ] == [("estate", "manual"), ("mail", "empty")]
