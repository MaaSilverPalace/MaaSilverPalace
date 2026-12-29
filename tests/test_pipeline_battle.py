"""Battle graph isolation, multi-round budgets, defeat handling and exclusive locks."""

from __future__ import annotations

import json
from uuid import uuid4

import pytest

from msa import combat, combat_nav
from msa.flow import Manual
from msa.ledger import exclusive
from msa.pipeline import (
    PipelineSession,
    execute_graph,
    handlers_battle,
    load_pipeline_graph,
    reachable_nodes,
    run_pipeline,
    run_subgraph,
    validate_pipeline_graph,
)
from msa.pipeline.routes import PIPELINE_DIR
from msa.practice import Practice
from msa.states import State
from tests.pipeline_battle_replay import (
    _battle_registry,
    _isolated_pipeline_dir,
    _make_runner,
    _refill_dialog,
    _stage_view,
    _view,
    _write_plan,
)


def test_battle_graph_static_validation_and_platform_isolation(tmp_path):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()
    graph = load_pipeline_graph(pipe_dir)

    assert validate_pipeline_graph(graph, reg) == []

    required = {
        "Battle_Start",
        "Battle_Plan",
        "Battle_Plan_ShortCircuit",
        "Battle_Plan_Ready",
        "Battle_Round",
        "Battle_Check",
        "Battle_Done",
        "Battle_Nav_Locate",
        "PC_Battle_Nav",
        "PC_Battle_Nav_LocalStage",
        "PC_Battle_Nav_Landmark",
        "PC_Battle_Nav_OpenGate",
        "PC_Battle_Nav_Training",
        "PC_Battle_Nav_Map",
        "Android_Battle_Nav",
        "Android_Battle_Nav_LocalStage",
        "Android_Battle_Nav_Landmark",
        "Android_Battle_Nav_OpenGate",
        "Android_Battle_Nav_Training",
        "Android_Battle_Nav_Map",
        "Battle_Nav_Tier",
        "Battle_Nav_Done",
        "Practice_Locate_Start",
        "Practice_Locate_Run",
        "Practice_Locate_Done",
        "Practice_Refill_Start",
        "Practice_Refill_Open",
        "Practice_Refill_Stabilizer",
        "Practice_Refill_Crystal",
        "Practice_Refill_VerifyClosed",
        "Practice_Refill_Done",
    }
    assert required.issubset(graph.keys())

    # Every node in battle.json must have explicit 0ms delays to avoid hidden framework sleeps.
    battle_nodes = json.loads((PIPELINE_DIR / "battle.json").read_text(encoding="utf-8"))
    for name, node in battle_nodes.items():
        assert node.get("pre_delay") == 0, f"{name} missing pre_delay=0"
        assert node.get("post_delay") == 0, f"{name} missing post_delay=0"

    # Platform isolation: PC_ nodes cannot reach Android_ nodes and vice versa.
    pc_reached = reachable_nodes(graph, "PC_Battle_Nav")
    android_reached = reachable_nodes(graph, "Android_Battle_Nav")
    assert not any(n.startswith("Android_") for n in pc_reached)
    assert not any(n.startswith("PC_") for n in android_reached)
    assert "Battle_Nav_Tier" in pc_reached and "Battle_Nav_Tier" in android_reached

    # Practice flows must never reach Battle_Round.
    assert "Battle_Round" not in reachable_nodes(graph, "Practice_Locate_Start")
    assert "Battle_Round" not in reachable_nodes(graph, "Practice_Refill_Start")


def test_battle_multi_round_loop_and_stage_switch(tmp_path, monkeypatch):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    stage1 = _stage_view("燃烧实验", "二阶", "120/240+", unlocked_tier=2)
    stage2 = _stage_view("实战锻炼", "一阶", "90/240+", unlocked_tier=2)
    # Round 1: 1 nav inspect + 2 stage double-reads = 3 frames of stage1
    # Round 2: 1 nav inspect + 2 stage double-reads = 3 frames of stage2
    runner, dev = _make_runner([stage1, stage1, stage1, stage2, stage2, stage2])
    rev = str(uuid4())
    runner.farm_revision = rev
    runner.farm_targets = ["燃烧实验", "实战锻炼"]
    _write_plan(
        tmp_path,
        runner.serial,
        rev,
        [
            {"Name": "燃烧实验", "Category": "潜质探索", "Limit": 1, "Marks": [], "Tier": 2},
            {"Name": "实战锻炼", "Category": "日常筹备", "Limit": 1, "Marks": [], "Tier": 1},
        ],
    )

    closed_stages: list[str] = []
    rounds_fought: list[tuple[int, str, str]] = []
    lock_busy_during_nav: list[bool] = []

    orig_nav_tier = handlers_battle._battle_nav_tier

    def spy_nav_tier(session, context, argv, params):
        # Verify exclusive(root) IS already held by MSA_BattleRound during Battle_Nav_Locate!
        try:
            with exclusive(session.root):
                lock_busy_during_nav.append(False)
        except Manual:
            lock_busy_during_nav.append(True)
        return orig_nav_tier(session, context, argv, params)

    reg.actions["MSA_BattleNavTier"] = spy_nav_tier

    def fake_finish_round(active, book, row, settings):
        rounds_fought.append((active.round_number, active.battle_name, active.battle_tier))
        after = "90/240" if active.round_number == 1 else "60/240"
        book.save(
            row,
            "complete",
            f"核实 {active.battle_name}",
            claim="single",
            receipt=True,
            matched=True,
            after={"have": after},
        )
        # Simulate staying on battle_stage after round 1 so stage switch closes difficulty.
        active.last_state = State("battle_stage", active.battle_name, "ready")
        return f"完成 {active.battle_name}", after

    def fake_close_difficulty(active, *_args):
        closed_stages.append(active.battle_name)
        active.last_state = State("home", "主界面", "ready")
        return _view(("菜单", 1188, 47, "menu"))

    monkeypatch.setattr(combat, "finish_round", fake_finish_round)
    monkeypatch.setattr(combat_nav, "close_difficulty", fake_close_difficulty)

    settings = Practice(mode="party", reward="single", tier=1, rounds=2, cap=60, reserve=0)
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["battle"], "battle": settings, "intent": "fight_single"},
        root=tmp_path,
    )
    session.queue = ["enter", "battle"]
    session.battle = settings
    session.intent = "fight_single"

    ok, session = execute_graph(session, "Battle_Start", {}, reg, pipeline_dir=pipe_dir)
    assert ok
    assert session.error is None
    assert rounds_fought == [(1, "燃烧实验", "二阶"), (2, "实战锻炼", "一阶")]
    assert lock_busy_during_nav == [True, True]
    assert closed_stages == ["燃烧实验"]
    assert runner.battle_budget == 0
    assert session.overall_result == "done"
    assert session.task_results["battle"][0] == "done"
    assert "已完成 2 局 · 合计 60 精力" in session.task_results["battle"][1]
    messages = [e["message"] for kind, e in dev.events if kind == "task"]
    assert "燃烧实验 · 二阶 · 剩余预算 60 精力" in messages
    assert "实战锻炼 · 一阶 · 剩余预算 30 精力" in messages
    # Both rounds sent exactly 1 entrance tap each via Ledger.boundary.
    assert dev.taps == [("tap", 1038, 663), ("tap", 1038, 663)]


@pytest.mark.parametrize(
    "balance,reserve,cap,expected,next_stage",
    [
        (240, 0, 0, [60, 60, 60, 60], None),
        (155, 0, 0, [60, 60, 30], None),
        (185, 30, 0, [60, 60, 30], None),
        (240, 0, 90, [60, 30], None),
        (155, 0, 0, [60, 60, 30], "燃烧实验"),
        (240, 0, 90, [60, 30], "燃烧实验"),
        (100, 0, 0, [60], "永恒与瞬息"),
        (240, 0, 90, [60], "永恒与瞬息"),
    ],
)
def test_auto_farm_spends_usable_energy_not_theoretical_round_count(
    tmp_path, monkeypatch, balance, reserve, cap, expected, next_stage
):
    runner, dev = _make_runner([_stage_view(energy_text=f"{balance}/240+")])
    if next_stage:
        runner.farm_revision = str(uuid4())
        runner.farm_targets = ["实战锻炼"] * len(expected) + [next_stage]
        runner.allow_weekly = next_stage == "永恒与瞬息"
        category = "重案回顾" if runner.allow_weekly else "潜质探索"
        _write_plan(tmp_path, runner.serial, runner.farm_revision, [
            {"Name": "实战锻炼", "Category": "日常筹备", "Limit": len(expected), "Marks": []},
            {"Name": next_stage, "Category": category, "Limit": 1, "Marks": []},
        ])
    costs = []

    def finish(active, book, row, settings):
        costs.append(active.round_cost)
        assert settings.reward == ("double" if active.round_cost == 60 else "single")
        after = f"{balance - sum(costs)}/240"
        dev.frames = [_stage_view(energy_text=after + "+")]
        active.last_state = State("battle_stage", active.battle_name, "ready")
        book.save(row, "complete", "结算", claim=settings.reward, receipt=True, matched=True)
        return "结算", after

    monkeypatch.setattr(combat, "finish_round", finish)
    settings = Practice(
        mode="party", tier=1, reward="auto", rounds=(cap or 240 - reserve) // 30,
        reserve=reserve, cap=cap,
    )
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["battle"], "battle": settings, "intent": "fight_auto"},
        root=tmp_path,
    )
    session.queue = ["enter", "battle"]
    session.battle = settings
    session.intent = settings.fight_intent
    ok, session = execute_graph(
        session, "Battle_Start", {}, _battle_registry(), pipeline_dir=_isolated_pipeline_dir(tmp_path)
    )
    assert ok and session.error is None, session.error
    assert session.task_results["battle"][0] == "done"
    assert costs == expected
    assert dev.taps == [("tap", 1038, 663)] * len(expected)


@pytest.mark.parametrize("limit,stock,cap", [(2, 5, 0), (-1, 2, 0), (-1, 5, 120)])
def test_battle_loop_stops_at_refill_stock_or_energy_limit(
    tmp_path, monkeypatch, limit, stock, cap
):
    frames = []
    for count in (stock, stock - 1):
        low = _stage_view(energy_text="20/240")
        low.refill_plus = (1097, 41)
        full = _stage_view(energy_text="80/240+")
        dialog = _refill_dialog("消耗1稳定剂补充60精力", "20/240", str(count))
        dialog.stabilizer_selected = True
        # Verify the entrance and offer, reconcile the debit, then recheck the entrance.
        frames.extend([low] * 4 + [dialog] * 2 + [full] * 4)
    runner, dev = _make_runner(frames)

    def finish(active, book, row, settings):
        assert settings.reward == "double" and active.round_cost == 60
        book.save(row, "complete", "结算", claim="double", receipt=True, matched=True)
        return "双倍", "20/240"

    monkeypatch.setattr(combat, "finish_round", finish)
    settings = Practice(
        mode="party",
        tier=1,
        reward="auto",
        rounds=8,
        cap=cap,
        refill=True,
        refill_limit=limit,
    )
    combat.validate(settings, settings.fight_intent)
    session = PipelineSession(
        runner=runner,
        request={
            "op": "run",
            "tasks": ["battle"],
            "battle": settings,
            "intent": settings.fight_intent,
        },
        root=tmp_path,
    )
    session.queue = ["enter", "battle"]
    session.battle = settings
    session.intent = settings.fight_intent
    ok, session = execute_graph(
        session,
        "Battle_Start",
        {},
        _battle_registry(),
        pipeline_dir=_isolated_pipeline_dir(tmp_path),
    )
    assert ok and session.error is None, session.error
    assert session.task_results["battle"][0] == "done"
    assert runner.stabilizer_used == 2
    assert dev.taps == [("tap", 1097, 41), ("tap", 782, 544), ("tap", 1038, 663)] * 2


@pytest.mark.parametrize("reject_stop", [False, True])
def test_battle_defeated_stops_subsequent_rounds(tmp_path, monkeypatch, reject_stop):
    from maa.context import Context

    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    stage_v = _stage_view("实战锻炼", "一阶", "120/240+", unlocked_tier=1)
    runner, dev = _make_runner([stage_v] * 10)
    attempts = []

    def fake_finish_round(active, book, row, settings):
        attempts.append(active.round_number)
        book.save(row, "complete", "战斗失败", defeated=True, after={"have": "120/240"})
        raise combat.Defeated("实战锻炼·一阶 · 战斗失败，未领奖 · 精力 120/240 → 120/240")

    monkeypatch.setattr(combat, "finish_round", fake_finish_round)

    if reject_stop:
        original = Context.override_next

        def override(ctx, name, targets):
            if name == "Battle_Check" and targets == ["Battle_Done"] and attempts == [1]:
                return False
            return original(ctx, name, targets)

        monkeypatch.setattr(Context, "override_next", override)

    settings = Practice(mode="party", reward="single", tier=1, rounds=2, cap=60, reserve=0)
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["battle"], "battle": settings, "intent": "fight_single"},
        root=tmp_path,
    )
    session.queue = ["enter", "battle"]
    session.battle = settings
    session.intent = "fight_single"

    ok, session = execute_graph(session, "Battle_Start", {}, reg, pipeline_dir=pipe_dir)
    assert attempts == [1]
    assert dev.taps == [("tap", 1038, 663)]
    if reject_stop:
        assert not ok and isinstance(session.error, RuntimeError)
        return
    assert ok
    assert session.error is None
    assert session.overall_result == "failed"
    assert session.task_results["battle"][0] == "failed"
    assert session.task_results["battle"][1].startswith("实战锻炼·一阶 · 战斗失败")
    assert all("第 1/2 局" not in e["message"] for kind, e in dev.events if kind == "task")
    assert "已停止后续战斗" in session.task_results["battle"][1]


def test_battle_nav_locate_does_not_reacquire_exclusive_lock(tmp_path):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    stage_v = _stage_view("实战锻炼", "二阶", "150/240+", unlocked_tier=2)
    runner, _dev = _make_runner([stage_v])
    runner.battle_name = "实战锻炼"

    sub_results = {}

    def outer_holding_lock(session, ctx, _argv, _params):
        with exclusive(session.root):
            # Confirm a second exclusive(session.root) would fail immediately.
            with pytest.raises(Manual, match="另一个窗口"), exclusive(session.root):
                pass
            # Now invoke Battle_Nav_Locate synchronously while holding exclusive(root).
            session.scratch["battle_nav.tier"] = 2
            _detail, sub = run_subgraph(session, ctx, "Battle_Nav_Locate")
            sub_results.update(sub)
        session.record_task("battle", "done", sub["message"])
        return True

    reg.register_action("Test_HoldLockAndNav", outer_holding_lock)
    (pipe_dir / "lock_test.json").write_text(
        json.dumps(
            {
                "Test_LockEntry": {
                    "recognition": {"type": "DirectHit"},
                    "action": {
                        "type": "Custom",
                        "param": {"custom_action": "Test_HoldLockAndNav"},
                    },
                    "pre_delay": 0,
                    "post_delay": 0,
                }
            }
        ),
        encoding="utf-8",
    )

    session = PipelineSession(
        runner=runner,
        request={"op": "practice", "practice": Practice(mode="skills"), "intent": "locate"},
        root=tmp_path,
    )
    ok, session = execute_graph(session, "Test_LockEntry", {}, reg, pipeline_dir=pipe_dir)
    assert ok
    assert session.error is None
    assert sub_results["status"] == "done"
    assert "已定位实战锻炼二阶" in sub_results["message"]


def test_battle_round_aborts_cleanly_when_lock_held_externally(tmp_path):
    _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    stage_v = _stage_view("实战锻炼", "一阶", "120/240+", unlocked_tier=1)
    runner, dev = _make_runner([stage_v])
    settings = Practice(mode="party", reward="single", tier=1, rounds=1, cap=30, reserve=0)

    stub_dir = _isolated_pipeline_dir(
        tmp_path,
        extra_nodes={
            "Enter_Start": {
                "recognition": {"type": "DirectHit"},
                "action": {"type": "Custom", "param": {"custom_action": "MSA_Noop"}},
                "next": ["Enter_Done"],
                "pre_delay": 0,
                "post_delay": 0,
            },
            "Enter_Done": {
                "recognition": {"type": "DirectHit"},
                "action": {"type": "Custom", "param": {"custom_action": "MSA_Noop"}},
                "next": ["Run_End"],
                "pre_delay": 0,
                "post_delay": 0,
            },
        },
    )

    with exclusive(tmp_path):
        outcome = run_pipeline(
            runner,
            {
                "op": "run",
                "tasks": ["enter", "battle"],
                "battle": settings,
                "intent": "fight_single",
            },
            root=tmp_path,
            registry=reg,
            pipeline_dir=stub_dir,
        )

    assert outcome == "manual"
    assert dev.taps == []
    assert any(
        kind == "task" and e["status"] == "manual" and "另一个窗口" in e["message"]
        for kind, e in dev.events
    )
