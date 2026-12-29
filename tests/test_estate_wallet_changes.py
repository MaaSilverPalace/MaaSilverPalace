"""Replay independent changes to the estate wallet, production and assistance."""

from dataclasses import replace

import pytest

from msa import estate, screens
from msa.flow import Manual, TaskOptions
from msa.ledger import Ledger
from msa.vision import View
from tests.pipeline_daily_replay import (
    _make_runner,
    estate_board,
    estate_earning,
    hit,
    pc_estate_board,
)
from tests.test_estate_pending_recovery import interrupted_collection


def board(pc, change=0, *, ready=True, produced=0, assist=None):
    if pc:
        view = pc_estate_board(ready=ready)
    else:
        view = estate_earning(produced) if ready else estate_board(ready=False)
    # The top wallet and the harvest shown on the left are separate amounts.
    wallet = (1008, 1105) if pc else (900, 1026)
    for index, label in enumerate(view.hits):
        x, y = label.point
        if y == 40 and x in wallet:
            value = int(label.text.replace(",", "")) + change
            view.hits[index] = replace(label, text=f"{value:,}")
        elif pc and ready and (x, y) == (122, 103):
            view.hits[index] = replace(label, text=f"{10_171 + produced:,}")
    if assist is not None:
        view.hits.append(hit("协助完成，可领取奖励", *((1114, 111) if pc else (1040, 130))))
        if pc:
            view.hits.append(hit(str(assist), 1225, 139))
    return view


def runner_for(pc, frames, **kwargs):
    runner, device, _, _ = _make_runner(
        frames, is_pc=pc, serial="pc-cn-wallet" if pc else "emu-wallet",
        options=TaskOptions(claim_estate=True), **kwargs,
    )
    runner.task = "estate"
    return runner, device


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("direction", [-1, 1])
def test_assistance_check_reacquires_after_gap_while_wallet_ticks(pc, direction):
    first, second, latest = [board(pc, 10 + direction * i) for i in range(3)]
    runner, device = runner_for(pc, [View(screens.BASE, [], pc=pc), second, latest])
    assert estate.assist(runner, first) is latest
    assert device.captures == 3 and not device.inputs


@pytest.mark.parametrize("pc", [False, True])
def test_assistance_keeps_the_same_badge_while_the_wallet_changes(pc):
    first, second = [board(pc, amount, ready=False, assist=2) for amount in (4, 3)]
    x, y = (813, 657) if pc else (854, 664)

    def report(dx):
        return View(screens.BASE, [
            hit("协助报告", 640, 166 if pc else 190),
            hit("关闭", 470 if pc else 428, y), hit("一键协助", x + dx, y),
        ], pc=pc)

    done = board(pc, 2, ready=False)
    done.hits.append(hit("2/2", *((1225, 139) if pc else (1180, 162))))
    runner, device = runner_for(pc, [second, report(0), report(3), done])
    assert estate.assist(runner, first) is done
    assert device.inputs == [(1225, 109) if pc else (1179, 130), (x + 3, y)]


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("direction", [-1, 1])
@pytest.mark.parametrize("settled", [False, True])
def test_estate_submits_once_from_latest_wallet_and_only_records_stable_income(
    tmp_path, pc, direction, settled,
):
    frames = [board(pc, 10 + direction * i, produced=i) for i in range(9)]
    submitted = []
    cooldown = []

    def on_input(_action, device):
        submitted.append(device.captures)
        amount = 10 + direction * device.captures
        cooldown.extend(board(pc, amount + (0 if settled else i), ready=False) for i in range(6))
        device.frames = cooldown.copy()

    runner, device = runner_for(pc, frames[1:], on_input=on_input)
    status, message = estate.process_board(runner, frames[0], tmp_path)
    assert status == "done" and len(submitted) == 1 and 2 <= submitted[0] < len(frames)
    assert device.inputs == [(156, 105) if pc else (301, 119)]
    row = Ledger(runner.serial, None, tmp_path).latest("estate")
    assert row["state"] == "complete" and row["before"] == screens.income(frames[submitted[0]]).balances()
    if settled:
        assert row["after"] == screens.income(cooldown[-1]).balances()
    else:
        assert "冷却" in message and "after" not in row and row["cooldown"]


def test_estate_cooldown_displays_only_confirmed_wallet_and_collects_once(tmp_path):
    ready = pc_estate_board(bonds=1_003_064, coins=244_548)
    balances = []
    for bonds in (1_191_997, 71_191_997, 1_191_991, 1_191_991):
        frame = pc_estate_board(ready=False)
        frame.hits[3] = replace(frame.hits[3], text=f"{bonds:,}")
        frame.hits[4] = replace(frame.hits[4], text="251,282")
        balances.append(frame)

    def on_input(_action, device):
        device.frames = balances.copy()

    runner, device = runner_for(True, [ready], on_input=on_input)
    shown = []
    runner.on_state = shown.append
    status, message = estate.process_board(runner, ready, tmp_path)
    assert status == "done" and device.inputs == [(156, 105)]
    assert "+188,927" in message and "+6,734" in message
    cooldown = [s for s in shown if s.key == "estate" and s.progress]
    assert [s.amount for s in cooldown] == ["", "", "", screens.income(balances[-1]).summary]
    assert Ledger(runner.serial, None, tmp_path).latest("estate")["after"] == screens.income(balances[-1]).balances()

    # A real eight-digit balance remains valid, but not across a missing frame.
    high = balances[1]
    device.frames = [high, View(screens.BASE, [], transition=True, pc=True), high, high]
    for _ in range(4):
        runner.observe()
    assert [s.amount for s in shown[-4:]] == ["", "", "", screens.income(high).summary]
    assert len(device.inputs) == 1


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("gap", [False, True])
def test_estate_waits_for_second_currency_after_cooldown(tmp_path, monkeypatch, pc, gap):
    book, pending = interrupted_collection(tmp_path, monkeypatch, 2, pc)
    partial, paid = board(pc, ready=False), board(pc, ready=False)
    partial.hits[4] = board(pc).hits[4]  # Only the securities balance has changed.
    frames = [partial, paid]
    if gap:
        frames.append(View(screens.BASE, [], transition=True, pc=pc))
    runner, device = runner_for(pc, [*frames, paid, paid])
    estate.reconcile(runner, book, pending, collect=True)
    record = book.latest("estate")
    assert record["state"] == "complete" and record["after"] == screens.income(paid).balances()
    assert device.captures == (5 if gap else 3) and not device.inputs


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("phase", ["assist", "claim"])
@pytest.mark.parametrize("risk", ["truncated", "conflict", "jump", "coin_jump", "cost"])
def test_conflicting_wallet_or_paid_prompt_never_authorizes_estate_input(tmp_path, pc, phase, risk):
    badge = 2 if phase == "assist" else None
    first = board(pc, 12_000, assist=badge)
    changed = board(pc, 12_001, assist=badge)
    bond_x, coin_x = (1008, 1105) if pc else (900, 1026)
    slot = (coin_x if risk == "coin_jump" else bond_x, 40)
    index = next(i for i, label in enumerate(changed.hits) if label.point == slot)
    wallet = changed.hits[index]
    if risk == "cost":
        changed.hits.append(hit("花费60晶体", 640, 350))
    elif risk == "conflict":
        changed.hits.append(replace(wallet, text="299,999"))
    else:
        value = wallet.text[1:] if risk == "truncated" else "899,999"
        changed.hits[index] = replace(wallet, text=value)
    frames = [changed] if phase == "assist" else [first, changed]
    runner, device = runner_for(pc, frames)
    with pytest.raises(Manual):
        estate.process_board(runner, first, tmp_path)
    assert not device.inputs and not runner.claim_started
    assert not (tmp_path / "actions.jsonl").exists()


@pytest.mark.parametrize("pc", [False, True])
def test_wallet_tick_does_not_authorize_collection_after_a_production_drop(tmp_path, pc):
    first = board(pc, 1, produced=10)
    second = board(pc, 2, produced=11)
    lost = board(pc, 3, produced=0)
    runner, device = runner_for(pc, [second, lost, second, second])
    with pytest.raises(Manual):
        estate.process_board(runner, first, tmp_path)
    assert not device.inputs and not (tmp_path / "actions.jsonl").exists()


def test_pc_assistance_count_change_is_not_a_wallet_tick():
    first, changed = board(True, 1, assist=2), board(True, 2, assist=1)
    runner, device = runner_for(True, [changed, first, first])
    with pytest.raises(Manual):
        estate.assist(runner, first)
    assert not device.inputs


@pytest.mark.parametrize("pc", [False, True])
def test_late_review_archives_without_crediting_wallet_growth(tmp_path, monkeypatch, pc):
    book, pending = interrupted_collection(tmp_path, monkeypatch, 1500, pc)
    frames = [board(pc, i, produced=i) for i in range(1, 7)]
    runner, device, _, _ = _make_runner(frames, is_pc=pc, serial=book.serial)
    assert "未核实" in estate.reconcile(runner, book, pending)
    row = book.latest("estate")
    assert row["id"] == pending["id"] and row["state"] == "expired" and "after" not in row
    assert device.captures == 2 and not device.inputs


@pytest.mark.parametrize("pc", [False, True])
def test_even_one_wallet_tick_disqualifies_a_missed_tap_retry(tmp_path, monkeypatch, pc):
    book, pending = interrupted_collection(tmp_path, monkeypatch, 20, pc)
    frames = [board(pc, int(i == 3), produced=i) for i in range(6)]
    runner, device, _, _ = _make_runner(frames, is_pc=pc, serial=book.serial)
    with pytest.raises(Manual):
        estate.reconcile(runner, book, pending, collect=True)
    assert not device.inputs and book.latest("estate") == pending


@pytest.mark.parametrize("pc", [False, True])
def test_wallet_tick_that_settles_is_not_reported_as_income(tmp_path, monkeypatch, pc):
    book, pending = interrupted_collection(tmp_path, monkeypatch, 2, pc)
    ready = board(pc, change=1)
    cooldown = board(pc, ready=False)
    cooldown.hits[3:5] = ready.hits[3:5]
    runner, device, _, _ = _make_runner([cooldown, cooldown], is_pc=pc, serial=book.serial)
    estate.reconcile(runner, book, pending, collect=True)
    record = book.latest("estate")
    assert record["state"] == "complete" and record["cooldown"]
    assert "after" not in record and "金额未核实" in record["message"]
    assert not device.inputs


def test_manual_review_cannot_attribute_a_later_cooldown_to_an_old_harvest(tmp_path, monkeypatch):
    book, pending = interrupted_collection(tmp_path, monkeypatch, 301, False)
    runner, device, _, _ = _make_runner([board(False, ready=False)], serial=book.serial)
    with pytest.raises(Manual, match="冷却"):
        estate.reconcile(runner, book, pending)
    assert book.latest("estate") == pending and not device.inputs
