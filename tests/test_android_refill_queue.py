"""Offline Android queue from the verified difficulty page through zero energy."""

from uuid import uuid4

import pytest

from msa import combat, farming
from msa.ledger import Ledger
from msa.pipeline import PipelineSession, execute_graph
from msa.practice import Practice
from msa.vision import verify_stage_energy
from tests.pipeline_battle_replay import (
    _battle_registry,
    _isolated_pipeline_dir,
    _make_runner,
    _refill_dialog,
    _stage_view,
    _view,
    _write_plan,
)
from tests.test_energy import android_bar


@pytest.mark.parametrize("stock", [0, 3])
def test_android_repeat_zero_energy_respects_one_refill_and_remaining_plan(tmp_path, monkeypatch, stock):
    name = "亡者的谕示"
    gate = _view(("菜单", 1188, 47, "menu"), ("开启历练", 756, 378))
    raw, image = android_bar()
    balance = 60

    def stage():
        text = f"{balance}/240"
        page = _stage_view(name, "四阶", text, unlocked_tier=4)
        if not balance:
            # Real OCR returned two boxes, with only 0.698 confidence on "+".
            page.hits[6] = raw.hits[6]
            page.hits.append(raw.hits[-1])
        verify_stage_energy(page, lambda _: text, image)
        return page

    runner, dev = _make_runner([stage()])
    runner.farm_revision = str(uuid4())
    runner.farm_targets = [name] * 5
    _write_plan(tmp_path, runner.serial, runner.farm_revision, [
        {"Name": name, "Category": "手法积累", "Limit": 5, "Marks": [], "Tier": 0},
    ])
    enter, reopen, plus = (1038, 663), (756, 378), (1097, 41)
    confirm, cancel = (782, 544), (495, 544)
    record = dev.tap

    def tap(x, y):
        nonlocal balance
        record(x, y)
        if (x, y) == reopen:
            dev.frames = [stage()]
        elif (x, y) == plus:
            assert balance == 0
            offer = "消耗1稳定剂补充60精力" if stock else "消耗60反应釜晶体补充60精力"
            popup = _refill_dialog(offer, "0/240", str(stock))
            popup.stabilizer_selected = bool(stock)
            dev.frames = [popup]
        elif (x, y) in (confirm, cancel):
            assert (x, y) == (confirm if stock else cancel)
            balance = 60 if stock else 0
            dev.frames = [stage()]

    def finish(active, book, row, settings):
        nonlocal balance
        assert active.battle_name == name and active.battle_tier == "四阶"
        assert settings.reward == "single" and active.round_cost == 30 <= balance
        balance -= active.round_cost
        book.save(row, "complete", "单倍结算", claim="single", receipt=True, matched=True)
        dev.frames = [gate]
        return "已领单倍", f"{balance}/240"

    monkeypatch.setattr(dev, "tap", tap)
    monkeypatch.setattr(combat, "finish_round", finish)
    settings = Practice(mode="skills", reward="single", tier=0, rounds=5, cap=150, refill=True, refill_limit=1)
    request = {"op": "run", "tasks": ["battle"], "battle": settings, "intent": settings.fight_intent}
    session = PipelineSession(runner=runner, root=tmp_path, request=request)
    session.queue = ["battle"]
    session.battle = settings
    session.intent = settings.fight_intent
    ok, session = execute_graph(
        session, "Battle_Start", {}, _battle_registry(), pipeline_dir=_isolated_pipeline_dir(tmp_path)
    )
    assert ok and session.error is None, session.error
    assert session.task_results["battle"][0] == "done"
    taps = [enter, reopen, enter, reopen, plus]
    taps += [confirm, enter, reopen, enter] if stock else [cancel]
    assert dev.taps == [("tap", *xy) for xy in taps]
    assert balance == 0 and runner.stabilizer_used == int(bool(stock))
    book = Ledger(runner.serial, dev.emit, tmp_path)
    assert farming.pending(book, runner.farm_revision) == {name: 1 if stock else 3}
    if stock:
        assert book.latest("refill")["state"] == "complete"
    else:
        assert not book.latest("refill")
