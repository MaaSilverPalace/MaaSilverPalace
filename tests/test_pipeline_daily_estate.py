"""Estate income, assistance, cooldowns and reconciliation on Android and PC."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from msa import estate as estate_mod
from msa import screens
from msa.flow import Manual, TaskOptions
from msa.ledger import Ledger
from msa.pipeline import PipelineSession, execute_graph, run_pipeline
from msa.vision import Hit, View
from tests.pipeline_daily_replay import (
    _daily_registry,
    _make_runner,
    _prepare_daily_pipeline_dir,
    estate_board,
    estate_earning,
    hit,
    pc_estate_board,
)


@pytest.mark.parametrize(
    "ready,claim,expected_status,expected_substr",
    [
        (True, False, "available", "可领取，仅检查"),
        (False, False, "empty", "04:59 后可收取"),
        (False, True, "empty", "收益冷却中 · 04:59 后可领取"),
    ],
)
def test_estate_check_only_and_cooldown(tmp_path, ready, claim, expected_status, expected_substr):
    pdir = _prepare_daily_pipeline_dir(tmp_path)
    runner, dev, events, _ = _make_runner(
        [estate_board(ready=ready)],
        serial="emu-1",
        options=TaskOptions(claim_estate=claim),
    )
    status = run_pipeline(
        runner,
        {"op": "run", "tasks": ["estate"]},
        root=tmp_path,
        registry=_daily_registry(),
        pipeline_dir=pdir,
    )
    assert status == "done"
    assert dev.inputs == []
    assert events[-1][1]["status"] == expected_status
    assert expected_substr in events[-1][1]["message"]
    assert not (tmp_path / "actions.jsonl").exists()


def test_estate_claim_reconcile_and_ledger_on_android(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)
    ready_frame = estate_earning(0)
    done_frame = estate_board(ready=False)

    def on_tap(action, dev):
        if action == ("tap", 301, 119):
            dev.frames = [done_frame]

    runner, dev, events, _ = _make_runner(
        [ready_frame],
        serial="emu-1",
        options=TaskOptions(claim_estate=True),
        on_input=on_tap,
    )
    status = run_pipeline(
        runner,
        {"op": "run", "tasks": ["estate"]},
        root=tmp_path,
        registry=_daily_registry(),
        pipeline_dir=pdir,
    )
    assert status == "done"
    # Preferred production panel hit area (301, 119), no leave tap when estate is last task.
    assert dev.inputs == [(301, 119)]
    assert "32,453" in events[-1][1]["message"]
    assert "1,082" in events[-1][1]["message"]
    latest = Ledger("emu-1", lambda *a, **k: None, tmp_path).latest("estate")
    assert latest["state"] == "complete"
    assert latest["after"]["bonds"] - latest["before"]["bonds"] == 32_453
    assert latest["after"]["coins"] - latest["before"]["coins"] == 1_082


@pytest.mark.parametrize(
    "reminder, expect_assist",
    [
        ([hit("协助完成，可领取奖励", 1040, 130)], True),
        ([Hit("协助完成，可领取奖", (973, 109, 152, 19)), Hit("励", (972, 132, 18, 18))], True),
        ([Hit("协助完成，可领取奖", (973, 109, 152, 19))], False),
        ([Hit("协助完成，可领取奖", (973, 109, 152, 19)), Hit("励", (960, 132, 42, 18))], False),
    ],
)
def test_estate_android_assists_during_income_cooldown(tmp_path, reminder, expect_assist):
    pdir = _prepare_daily_pipeline_dir(tmp_path)
    with_assist = estate_board(ready=False)
    with_assist.hits.extend(reminder)
    assist_report = View(
        screens.BASE,
        [
            hit("协助报告", 640, 190),
            hit("关闭", 428, 664),
            hit("一键协助", 854, 664),
        ],
    )
    after_assist = estate_board(ready=False)
    after_assist.hits.append(hit("3/3", 1180, 162))

    def on_assist(action, dev):
        if action == ("tap", 1179, 130):
            dev.frames = [assist_report]
        elif action == ("tap", 854, 664):
            dev.frames = [after_assist]

    runner_a, dev_a, events_a, _ = _make_runner(
        [with_assist],
        serial="emu-assist",
        options=TaskOptions(claim_estate=True),
        on_input=on_assist,
    )
    assert (
        run_pipeline(
            runner_a,
            {"op": "run", "tasks": ["estate"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev_a.inputs == ([(1179, 130), (854, 664)] if expect_assist else [])
    assert events_a[-1][1]["status"] == "empty"


def test_estate_android_missed_retry_and_stale_archive(tmp_path, monkeypatch):
    pdir = _prepare_daily_pipeline_dir(tmp_path)
    root2 = tmp_path / "retry_root"
    root2.mkdir(parents=True, exist_ok=True)
    book = Ledger("emu-retry", lambda *a, **k: None, root2)
    old_row = book.preview(
        "estate", screens.ESTATE, screens.income(estate_earning()).balances(), "", {}
    )
    old_row.update(state="pending", at=(datetime.now() - timedelta(days=1)).isoformat())
    with book.path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(old_row) + "\n")

    now_base = datetime.now()
    monkeypatch.setattr(
        estate_mod,
        "datetime",
        type("Clock", (datetime,), {"now": lambda: now_base + timedelta(seconds=20)}),
    )
    taps = [0]

    def on_retry(action, dev):
        if action == ("tap", 301, 119):
            taps[0] += 1
            if taps[0] == 1:
                dev.frames = [estate_earning(i) for i in range(6)]
            else:
                dev.frames = [estate_board(ready=False)]

    runner_r, dev_r, _, _ = _make_runner(
        [estate_earning(0)],
        serial="emu-retry",
        options=TaskOptions(claim_estate=True),
        on_input=on_retry,
    )
    assert (
        run_pipeline(
            runner_r,
            {"op": "run", "tasks": ["estate"]},
            root=root2,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev_r.inputs == [(301, 119), (301, 119)]
    history = [json.loads(line) for line in book.path.read_text("utf-8").splitlines()]
    assert any(r["id"] == old_row["id"] and r["state"] == "expired" for r in history)
    latest = book.latest("estate")
    assert latest["state"] == "complete" and latest["attempt"] == 2


@pytest.mark.parametrize("blocked", [False, True])
def test_estate_exit_waits_for_balance_without_leaving_a_changed_page(blocked):
    board = estate_board(ready=False)
    partial = estate_board(ready=False)
    partial.hits.pop(3)
    city = View(screens.BASE, [hit("菜单", 1188, 47, icon="menu")])
    runner, dev, _, _ = _make_runner(
        [partial, city if blocked else board, board, city],
        serial="emu-leave",
    )
    if blocked:
        with pytest.raises(Manual):
            estate_mod.leave(runner, board)
        assert not dev.inputs
    else:
        estate_mod.leave(runner, board)
        assert dev.inputs == [(1185, 42)]


@pytest.mark.parametrize("claim", [False, True])
def test_pc_estate_checks_assistance_during_cooldown_only_when_authorized(tmp_path, claim):
    board = pc_estate_board(ready=False)
    board.hits = [h for h in board.hits if h.text not in ("计划阶段", "里程碑")]
    board.hits.extend([
        hit("城市地产", 48, 44, icon="estate_crest"),
        hit("协助完成", 1225, 109, icon="estate_assist_ready"),
        hit("3", 1225, 138),
    ])
    report = View(screens.BASE, [
        hit("协助报告", 639, 158), hit("关闭", 470, 658), hit("一键协助", 813, 657),
    ], pc=True)
    done = pc_estate_board(ready=False)
    done.hits.append(hit("3/3", 1225, 138))

    def advance(action, dev):
        if action == ("tap", 1225, 108):
            dev.frames = [report]
        elif action == ("tap", 813, 657):
            dev.frames = [done]

    runner, dev, events, _ = _make_runner(
        [board], is_pc=True, serial="pc-cn-assist",
        options=TaskOptions(claim_estate=claim), on_input=advance,
    )
    assert run_pipeline(
        runner, {"op": "run", "tasks": ["estate"]}, root=tmp_path,
        registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
    ) == "done"
    assert dev.inputs == ([(1225, 108), (813, 657)] if claim else [])
    assert events[-1][1]["status"] == "empty"
    assert not (tmp_path / "actions.jsonl").exists()


def test_estate_pc_claim_and_multi_task_leave_behavior(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)
    pc_ready = pc_estate_board(ready=True)
    pc_done = pc_estate_board(ready=False)

    def on_pc_claim(action, dev):
        if action == ("tap", 156, 105):
            dev.frames = [pc_done]

    runner_pc, dev_pc, events_pc, _ = _make_runner(
        [pc_ready],
        is_pc=True,
        serial="pc-cn-1",
        options=TaskOptions(claim_estate=True),
        on_input=on_pc_claim,
    )
    assert (
        run_pipeline(
            runner_pc,
            {"op": "run", "tasks": ["estate"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    # PC taps (156, 105), never (301, 119) or Android assist.
    assert dev_pc.inputs == [(156, 105)]
    assert "10,171" in events_pc[-1][1]["message"]

    # Verify Estate_Leave leaves estate when another task follows in session.queue
    city = View(screens.BASE, [Hit("菜单", (1168, 37, 40, 20), 1.0, "menu")])
    runner_leave, dev_leave, _, _ = _make_runner(
        [estate_board(ready=False)],
        serial="emu-leave",
        options=TaskOptions(claim_estate=False),
        on_input=lambda act, d: setattr(d, "frames", [city]) if act == ("tap", 1185, 42) else None,
    )
    session = PipelineSession(
        runner=runner_leave,
        request={"op": "run", "tasks": ["estate", "warrant"]},
        root=tmp_path,
    )
    session.queue = ["enter", "estate", "warrant"]
    ok, session = execute_graph(
        session,
        "Estate_Start",
        {"Estate_Ready": {"next": ["Estate_Blocked", "Estate_CheckOnly"]}},
        _daily_registry(),
        pipeline_dir=pdir,
    )
    assert ok
    assert session.error is None
    assert dev_leave.inputs == [(1185, 42)]
    assert session.task_results["estate"][0] == "empty"
