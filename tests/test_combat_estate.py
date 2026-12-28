"""Estate income collection, interruption recovery and handoff to battle."""

from datetime import datetime, timedelta

import pytest

from msa import combat, combat_nav, estate, screens
from msa.flow import Manual
from msa.ledger import Ledger
from msa.practice import Practice
from tests.combat_replay import Replay, board, earning, hit, panel


def test_estate_collection_ends_on_cooldown_even_if_wallet_lags(tmp_path):
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    row = book.preview("estate", screens.ESTATE, screens.income(board(False)).balances(), "", {})
    pending = book.save(row, "pending", "")
    replay = Replay(board(False), board(False))
    assert "已进入冷却" in estate.reconcile(replay.runner(), book, pending, collect=True)
    result = book.latest("estate")
    assert result["state"] == "complete" and "after" not in result and not replay.actions


def test_estate_cooldown_and_manual_mode(tmp_path):
    for frame, enabled, result in [
        (board(), False, "available"),
        (board(False), False, "empty"),
        (board(False), True, "empty"),
    ]:
        rp = Replay(frame, frame)
        assert estate.run(rp.runner(enabled), tmp_path)[0] == result
        assert not rp.actions
    frame = board()
    frame.hits.append(hit("是否购买", 300, 400))
    assert not screens.income(frame)


def test_estate_assist_is_an_independent_indicator():
    frame = board()
    frame.hits.append(hit("协助完成，可领取奖励", 1040, 129))
    assert screens.income(frame).ready == (324, 85)
    assert screens.overlay(frame)
    frame.hits.append(hit("领取奖励", 638, 484))
    assert not screens.income(frame)
    frame = board()
    frame.hits.append(hit("协助完成，可领取奖励", 639, 300))
    assert not screens.income(frame)


def test_income_only_from_wallet_difference(tmp_path):
    rp = Replay(board(), board(), board(), board(False), board(False))
    assert "32,453" in estate.run(rp.runner(), tmp_path)[1]
    assert rp.actions == [("tap", 324, 85)]
    latest = Ledger("test", None, tmp_path).latest("estate")
    assert latest["state"] == "complete"
    assert latest["after"]["coins"] - latest["before"]["coins"] == 1082


def test_income_prefers_the_hit_area_below_the_gold_label(tmp_path):
    rp = Replay(earning(), earning(1), earning(3), board(False), board(False))
    assert "32,453" in estate.run(rp.runner(), tmp_path)[1]
    assert rp.actions == [("tap", 301, 119)]


def test_estate_waits_for_menu_text_after_closing_sign_in(tmp_path):
    from tests.msa_replay import mail_menu

    waiting = mail_menu()
    ready = mail_menu(hit("地产", 970, 414))
    rp = Replay(waiting, waiting, ready, ready, board(False), board(False))
    assert estate.run(rp.runner(), tmp_path)[0] == "empty"
    assert rp.actions == [("tap", 970, 414)]


def test_estate_ignores_unreadable_history_but_never_submits_twice_in_a_run(tmp_path):
    path = tmp_path / "actions.jsonl"
    old = b'{"unreadable"\n'
    path.write_bytes(old)
    rp = Replay(earning(), earning(), board(False), board(False), earning(), earning())
    runner = rp.runner()
    assert estate.process_board(runner, earning(), tmp_path)[0] == "done"
    after = path.read_bytes()
    assert after.startswith(old) and after != old
    with pytest.raises(Manual, match="本轮"):
        estate.process_board(runner, earning(), tmp_path)
    assert path.read_bytes() == after and rp.actions == [("tap", 301, 119)]


def test_unconfirmed_estate_tap_is_never_repeated(tmp_path):
    rp = Replay(
        earning(),  # wait for the assistance reminder to settle
        earning(),
        earning(),
        *(earning(i) for i in range(6)),
        board(False),
        board(False),
    )
    with pytest.raises(Manual, match="冷却"):
        estate.run(rp.runner(), tmp_path)
    assert rp.actions == [("tap", 301, 119)]
    assert Ledger("test", None, tmp_path).latest("estate")["state"] == "pending"


@pytest.mark.parametrize(
    "reason",
    [
        "review",
        "already",
        "old",
        "early",
        "stale",
        "decrease",
        "missing",
        "changed",
        "overlay",
    ],
)
def test_no_estate_retry_without_conclusive_evidence(tmp_path, reason):
    rp = Replay()
    book = Ledger("test", lambda *a, **k: None, tmp_path)
    row = book.preview(
        "estate", screens.ESTATE, screens.income(earning()).balances(), "", {}
    )
    row = book.save(row, "pending", "", attempt=2 if reason == "already" else 1)
    age = {"old": 300, "early": 1}.get(reason, 20)
    row["at"] = (datetime.now() - timedelta(seconds=age)).isoformat()
    frames = [earning(i if reason != "stale" else 0) for i in range(6)]
    if reason == "decrease":
        frames[3] = earning(0)
    if reason == "missing":
        frames[3] = board()
    if reason == "changed":
        frames[3] = board(False)
    if reason == "overlay":
        frames[3].hits.append(hit("确认", 618, 526))
    rp = Replay(*frames)
    book.latest = lambda _: row
    with pytest.raises(Manual, match="冷却"):
        estate.reconcile(rp.runner(), book, row, collect=reason != "review")
    assert not rp.actions


def old_harvest(tmp_path, age):
    import json

    book = Ledger("test", lambda *a, **k: None, tmp_path)
    row = book.preview(
        "estate", screens.ESTATE, screens.income(earning()).balances(), "", {}
    )
    row.update(state="pending", at=(datetime.now() - age).isoformat())
    with book.path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    return book, row


def test_late_estate_review_never_invents_a_deposit(tmp_path):
    book, row = old_harvest(tmp_path, timedelta(hours=2))
    rp = Replay(earning(), earning(2))
    assert "未核实" in estate.reconcile(rp.runner(), book, row)
    updated = book.latest("estate")
    assert updated["state"] == "expired" and "after" not in updated and not rp.actions


def test_yesterdays_interruption_does_not_lock_today(tmp_path):
    import json

    book, old = old_harvest(tmp_path, timedelta(days=1))
    rp = Replay(earning(), earning(1), earning(2), earning(4), board(False), board(False))
    assert "32,453" in estate.run(rp.runner(), tmp_path)[1]
    assert rp.actions == [("tap", 301, 119)]
    assert not any(
        e["state"] == "expired" and e["id"] == old["id"]
        for e in map(json.loads, book.path.read_text("utf-8").splitlines())
    )
    current = book.latest("estate")
    assert current["state"] == "complete" and current["id"] != old["id"]


def test_old_claim_does_not_change_live_label_target(tmp_path):
    book, row = old_harvest(tmp_path, timedelta(days=1))
    rp = Replay(board(), board(), board(), board(False), board(False))
    assert estate.run(rp.runner(), tmp_path)[0] == "done"
    assert rp.actions == [("tap", 324, 85)]
    assert book.latest("estate")["id"] != row["id"]


def test_estate_handoff_to_combat_goes_straight_to_guide(monkeypatch, tmp_path):
    city = panel(("菜单", 1188, 47, "menu"))
    menu = panel(("邮件", 500, 531, "mail"), ("待办事项", 304, 315))
    # Enter on the estate page. The task finds income on cooldown and closes
    # the page before starting the battle. No category sweep is needed.
    guide = panel(
        ("待办事项", 150, 30),
        ("历练", 149, 55),
        ("城中漫游", 172, 114),
        ("历练", 412, 114),
        ("作战范式", 651, 114),
        ("195/240+", 985, 40),
        ("日常筹备", 135, 267),
        ("潜质探索", 135, 348),
        ("行装整顿", 135, 429),
    )
    # Estate exit, return-home, guide navigation and the final pre-tap check.
    replay = Replay(*([board(False)] * 5 + [city] * 4 + [menu] * 2 + [guide]))
    runner = replay.runner()
    monkeypatch.setattr("msa.pipeline.runtime.USER", tmp_path)

    def transition(active, settings, root):
        assert active.task == "battle" and active.round_number == 1
        assert combat_nav.training(active).scene == "training"
        active.round_cost = 30
        return "已核账", "60/240"

    monkeypatch.setattr(combat, "once", transition)
    assert (
        runner.run(
            ["estate", "battle"], battle=Practice(mode="basic"), intent="fight_single"
        )
        == "done"
    )
    assert replay.actions == [("tap", 1185, 42), ("tap", 1188, 47), ("tap", 304, 315)]
