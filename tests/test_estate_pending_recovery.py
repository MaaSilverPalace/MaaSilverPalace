"""Recover after an interrupted estate claim without collecting the same income twice."""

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
@pytest.mark.parametrize("age", [300, 25 * 60])
def test_same_day_pending_estate_stays_unverified_after_cooldown(tmp_path, monkeypatch, age, pc):
    book, pending = interrupted_collection(tmp_path, monkeypatch, age, pc)
    before = book.path.read_bytes()
    # Android production continues to rise, but the wallet never changed.
    frames = [pc_estate_board() if pc else estate_earning(i) for i in range(10)]
    runner, device, events, _ = _make_runner(
        frames, serial=book.serial, is_pc=pc, options=TaskOptions(claim_estate=True),
    )
    status = run_pipeline(runner, {"op": "run", "tasks": ["estate"]}, root=tmp_path)
    assert status == "manual"
    assert device.captures >= 2 and not device.inputs and not runner.claim_started
    assert book.latest("estate") == pending and book.path.read_bytes() == before
    result = next(row for kind, row in events if kind == "task" and row["status"] == "manual")
    assert result["task"] == "estate"
    assert "待核对" in result["message"] and "冷却" in result["message"]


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
    board = pc_estate_board() if pc else estate_earning()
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
