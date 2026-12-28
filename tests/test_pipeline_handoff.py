"""Recover a missed entry without repeating a click or hiding an incomplete run."""

from dataclasses import replace

import pytest

from msa import coffee, gifting
from msa.adb import DeviceError, FocusLost
from msa.flow import Manual, TaskOptions
from msa.ledger import Ledger
from msa.pipeline import run_pipeline
from msa.pipeline.context import Stopped
from tests.pipeline_daily_replay import (
    _make_runner,
    hit,
    mail_view,
    pc_esc_menu_view,
    pc_estate_board,
)
from tests.pipeline_enter_replay import _android_home
from tests.pipeline_tools_replay import _coffee_menu_view


def outcomes(events):
    return [(e["task"], e["status"]) for k, e in events if k == "task" and e["status"] != "running"]


@pytest.mark.parametrize("pc", [False, True])
def test_entry_timeout_preserves_manual_but_continues_from_same_menu(tmp_path, pc):
    menu = pc_esc_menu_view() if pc else _android_home(in_menu=True)
    sign, mail = menu.single("events").point, menu.single("mail").point

    def on_input(action, dev):
        # The first click never changes pages. A repeated click is a bug.
        if action == ("tap", *mail):
            dev.frames = [mail_view(empty=True, pc=pc)]

    runner, dev, events, _ = _make_runner(
        [menu], is_pc=pc, serial="pc-cn-1" if pc else "emu",
        options=TaskOptions(claim_mail=False), on_input=on_input,
    )
    status = run_pipeline(runner, {"op": "run", "tasks": ["sign", "mail"]}, root=tmp_path)
    assert status == "manual"
    assert outcomes(events) == [("enter", "done"), ("sign", "manual"), ("mail", "empty")]
    assert dev.inputs == [sign, mail]


def test_missing_estate_tile_does_not_block_mail_on_a_verified_menu(tmp_path):
    menu = pc_esc_menu_view()
    menu.hits.remove(menu.single("estate"))
    mail = menu.single("mail").point

    def on_input(action, dev):
        if action == ("tap", *mail):
            dev.frames = [mail_view(empty=True, pc=True)]

    runner, dev, events, _ = _make_runner(
        [menu], is_pc=True, serial="pc-cn-1", options=TaskOptions(claim_mail=False), on_input=on_input,
    )
    assert run_pipeline(runner, {"op": "run", "tasks": ["estate", "mail"]}, root=tmp_path) == "manual"
    assert outcomes(events) == [("enter", "done"), ("estate", "manual"), ("mail", "empty")]
    assert dev.inputs == [mail]


@pytest.mark.parametrize("risk", ["claim", "battle", "month", "pending", "verified", "old_battle"])
def test_entry_timeout_never_continues_with_pending_operations(tmp_path, risk):
    menu = pc_esc_menu_view()

    def on_input(action, dev):
        if risk in {"pending", "verified"}:
            Ledger.for_run(runner, tmp_path).save({"kind": "gift"}, risk, "待核实")
        elif risk == "old_battle":
            # A later battle receipt must not hide an earlier unconfirmed debit.
            book = Ledger.for_run(runner, tmp_path)
            book.save({"kind": "battle", "id": "a"}, "complete", "待核实", claim="single", matched=False)
            book.save({"kind": "battle", "id": "b"}, "complete", "已核实", claim="single", matched=True)
        else:
            setattr(runner, {"claim": "claim_started", "battle": "battle_pending",
                             "month": "monthly_unconfirmed"}[risk], True)

    runner, dev, events, _ = _make_runner([menu], is_pc=True, serial="pc-cn-1", on_input=on_input)
    assert run_pipeline(runner, {"op": "run", "tasks": ["sign", "mail"]}, root=tmp_path) == "manual"
    assert outcomes(events) == [("enter", "done"), ("sign", "manual")]
    assert dev.inputs == [menu.single("events").point]


@pytest.mark.parametrize("blocked", [True, False])
def test_unreadable_mail_footer_requires_safe_exit_before_estate(tmp_path, monkeypatch, blocked):
    menu = pc_esc_menu_view()
    mail, estate = menu.single("mail").point, menu.single("estate").point

    def on_input(action, dev):
        if action == ("tap", *mail):
            dev.frames = [mail_view(pc=True)]
        elif action == ("back",):
            conflict = replace(menu, hits=menu.hits + [hit("消耗：60", 635, 410)])
            dev.frames = [menu, conflict] if blocked else [menu]
        elif action == ("tap", *estate):
            dev.frames = [pc_estate_board(ready=False)]

    runner, dev, events, _ = _make_runner([menu], is_pc=True, serial="pc-cn-1", on_input=on_input)
    monkeypatch.setattr(runner, "_mailbox_ready", lambda _: False)
    assert run_pipeline(runner, {"op": "run", "tasks": ["mail", "estate"]}, root=tmp_path) == "manual"
    assert dev.inputs == [mail, "back"] + ([] if blocked else [estate])
    assert outcomes(events) == [("enter", "done"), ("mail", "manual")] + ([] if blocked else [("estate", "empty")])


@pytest.mark.parametrize("kind", ["coffee", "gift"])
@pytest.mark.parametrize("case", ["recovered", "unstable", "purchase", "focus", "device", "cancel"])
def test_completed_activity_exit_never_replays_submission_or_escape(tmp_path, monkeypatch, kind, case):
    home = _android_home(in_menu=True)
    mail = home.single("mail")
    shifted = replace(home, hits=[replace(h, box=(h.box[0] + 3, *h.box[1:])) for h in home.hits])
    gap = replace(home, hits=[], dark=True)

    def submit(runner, book, task, mode, options, row):
        preview = book.preview(kind, task, {}, "preview", options, replay=True)
        runner.device.tap(400, 430)
        book.save(preview, "verified", "已核实结算")
        if kind == "coffee":
            dev.frames = [_coffee_menu_view()]

    def leave():
        if runner.task != kind:
            return return_home()
        runner.device.back()
        if case in {"focus", "device", "cancel"}:
            raise {"focus": FocusLost("失焦"), "device": DeviceError("连接中断"),
                   "cancel": DeviceError("F10")}[case]
        if case == "purchase":
            dev.frames = [replace(home, hits=home.hits + [hit("确认购买", 640, 370)])]
        elif case == "unstable":
            dev.frames = [_coffee_menu_view(), gap] * 3
        else:
            dev.frames = [home, gap, replace(home, transition=True), home, shifted]
        raise Manual("退出尚未确认")

    def on_input(action, dev):
        if action == ("tap", mail.point[0] + 3, mail.point[1]):
            dev.frames = [mail_view(empty=True)]

    runner, dev, events, _ = _make_runner([home], serial="emu", on_input=on_input)
    return_home = runner.return_home
    monkeypatch.setattr(coffee if kind == "coffee" else gifting, "run", submit)
    if kind == "coffee":
        # Exercise a failure inside the actual nested ReturnHome graph.
        monkeypatch.setattr(coffee, "exit_menu", lambda _: leave())
    else:
        monkeypatch.setattr(runner, "return_home", leave)
    options = {"reserve": 0, **({"stage": "intro"} if kind == "coffee" else {"recipient": ""})}
    data = {"op": "run", "tasks": [kind, "mail"], "activities": {kind: options}}
    if case == "cancel":
        with pytest.raises(Stopped):
            run_pipeline(runner, data, root=tmp_path)
    else:
        result = run_pipeline(runner, data, root=tmp_path)
        assert result == {"recovered": "done", "device": "failed"}.get(case, "manual")
    succeeded = case == "recovered"
    assert outcomes(events) == [("enter", "done"), (kind, "done")] + ([("mail", "empty")] if succeeded else [])
    assert dev.inputs == [(400, 430), "back"] + ([shifted.single("mail").point] if succeeded else [])
    assert Ledger("emu", runner.emit, tmp_path).latest(kind)["state"] == "complete"
    if case not in {"recovered", "cancel"}:
        assert any(k == "notice" and "退出页面失败" in e["message"] for k, e in events)


def test_partial_activity_keeps_its_count_when_next_round_fails(tmp_path, monkeypatch):
    runner, dev, events, _ = _make_runner([_android_home(in_menu=True)], serial="emu")
    options = {"stage": "peak", "autoPeak": True, "claimReward": True, "reserve": 20}

    def one_round(runner, book, task, mode, options, row):
        if book.latest("coffee"):
            raise Manual("行程读数冲突")
        preview = book.preview("coffee", task, {}, "preview", options, replay=True)
        runner.device.tap(500, 550)
        book.save(preview, "verified", "ok", rewardClaimed=True, after={"have": 42, "rewardCost": 6})

    monkeypatch.setattr(coffee, "run", one_round)
    data = {"op": "run", "tasks": ["coffee", "mail"], "activities": {"coffee": options}}
    assert run_pipeline(runner, data, root=tmp_path) == "manual"
    assert outcomes(events) == [("enter", "done"), ("coffee", "manual")]
    assert "峰值营业 1 局" in events[-1][1]["message"] and "行程读数冲突" in events[-1][1]["message"]
    assert dev.inputs == [(500, 550)]
