"""Single-stage quotas and daily chronicle checks before and after a battle."""

from __future__ import annotations

from uuid import uuid4

import pytest

from msa import combat, combat_nav, game_day, warrant
from msa.pipeline import PipelineSession, execute_graph, run_pipeline
from msa.practice import Practice
from msa.states import State
from tests.pipeline_battle_replay import (
    _battle_registry,
    _chronicle_rows,
    _isolated_pipeline_dir,
    _make_runner,
    _stage_view,
    _view,
    _write_plan,
)


def test_daily_single_satisfied_short_circuits_and_sets_in_warrant(tmp_path, monkeypatch):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    runner, dev = _make_runner([_view(("菜单", 1188, 47, "menu"))])
    runner.daily_stage = "燃烧实验"
    runner.farm_targets = ["燃烧实验"]

    def fake_inspect(active, tabs):
        assert tabs == ["day"]
        active.last_state = State("warrant_log", "侦探行令 · 当日纪事", "ready")
        return _chronicle_rows(energy_done=True)

    monkeypatch.setattr(warrant, "inspect", fake_inspect)
    monkeypatch.setattr(
        combat, "finish_round", lambda *a, **k: pytest.fail("已达标不应进入战斗")
    )

    settings = Practice(mode="party", reward="single", tier=2, rounds=1, cap=30)
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["enter", "battle", "warrant"], "battle": settings, "intent": "daily_single"},
        root=tmp_path,
    )
    session.queue = ["enter", "battle", "warrant"]
    session.battle = settings
    session.intent = "daily_single"

    ok, session = execute_graph(session, "Battle_Start", {}, reg, pipeline_dir=pipe_dir)
    assert ok
    assert session.error is None
    assert session.in_warrant is True
    assert runner.daily_window is None
    assert session.overall_result == "done"
    assert session.task_results["battle"] == ("satisfied", "消耗任意精力已达标，无需战斗")
    assert dev.taps == []


def test_daily_single_full_round_and_closes_difficulty_before_warrant(tmp_path, monkeypatch):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    stage_v = _stage_view("燃烧实验", "二阶", "120/240+", unlocked_tier=2)
    runner, dev = _make_runner([stage_v, stage_v, stage_v])
    runner.daily_stage = "燃烧实验"
    runner.farm_targets = ["燃烧实验"]

    returned_home = []
    closed_diff = []

    def fake_inspect(active, tabs):
        active.last_state = State("warrant_log", "侦探行令 · 当日纪事", "ready")
        return _chronicle_rows(energy_done=False)

    def fake_return_home(screen=None):
        returned_home.append(True)
        runner.last_state = State("home", "主界面", "ready")

    def fake_finish_round(active, book, row, settings):
        assert active.daily_window == game_day.start()
        assert active.battle_name == "燃烧实验"
        assert active.round_cost == 30
        book.save(
            row,
            "complete",
            "核实燃烧实验",
            claim="single",
            receipt=True,
            matched=True,
            after={"have": "90/240"},
        )
        active.last_state = State("battle_stage", "燃烧实验", "ready")
        return "燃烧实验·二阶 · 已领单倍", "90/240"

    def fake_close_difficulty(active, *_args):
        closed_diff.append(active.battle_name)
        active.last_state = State("home", "主界面", "ready")

    monkeypatch.setattr(warrant, "inspect", fake_inspect)
    monkeypatch.setattr(runner, "return_home", fake_return_home)
    monkeypatch.setattr(combat, "finish_round", fake_finish_round)
    monkeypatch.setattr(combat_nav, "close_difficulty", fake_close_difficulty)

    settings = Practice(mode="party", reward="single", tier=2, rounds=1, cap=30)
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["enter", "battle", "warrant"], "battle": settings, "intent": "daily_single"},
        root=tmp_path,
    )
    session.queue = ["enter", "battle", "warrant"]
    session.battle = settings
    session.intent = "daily_single"

    ok, session = execute_graph(session, "Battle_Start", {}, reg, pipeline_dir=pipe_dir)
    assert ok
    assert session.error is None
    assert returned_home == [True]
    assert closed_diff == ["燃烧实验"]
    assert session.in_warrant is False
    assert runner.battle_budget == 0
    assert session.overall_result == "done"
    assert session.task_results["battle"][0] == "done"
    assert "单倍 1 局 · 消耗 30 精力" in session.task_results["battle"][1]
    assert dev.taps == [("tap", 1038, 663)]


def test_stage_single_quota_sets_overall_result_manual(tmp_path, monkeypatch):
    runner, dev = _make_runner([_view(("菜单", 1188, 47, "menu"))])
    rev = str(uuid4())
    runner.farm_revision = rev
    runner.single_stage = "燃烧实验"
    runner.farm_targets = ["燃烧实验"]
    _write_plan(
        tmp_path,
        runner.serial,
        rev,
        [
            {
                "Name": "燃烧实验",
                "Category": "潜质探索",
                "Limit": 1,
                "Marks": [game_day.start().isoformat()],
                "Tier": 2,
            }
        ],
    )
    monkeypatch.setattr(
        combat, "finish_round", lambda *a, **k: pytest.fail("达到上限不应进本")
    )

    settings = Practice(mode="party", reward="single", tier=2, rounds=1, cap=30)
    # Exercise the production enter and queue completion callbacks.
    outcome = run_pipeline(
        runner,
        {
            "op": "run",
            "tasks": ["enter", "battle"],
            "battle": settings,
            "intent": "stage_single",
        },
        root=tmp_path,
    )
    assert outcome == "manual"
    assert dev.taps == []
    battle_events = [
        e for kind, e in dev.events if kind == "task" and e["task"] == "battle"
    ]
    assert battle_events[-1]["status"] == "quota"
    assert "燃烧实验" in battle_events[-1]["message"]


def test_daily_single_unreadable_chronicle_short_circuits_manual(tmp_path, monkeypatch):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    runner, dev = _make_runner([_view(("菜单", 1188, 47, "menu"))])
    runner.daily_stage = "燃烧实验"
    runner.farm_targets = ["燃烧实验"]

    def fake_inspect(active, tabs):
        active.last_state = State("warrant_log", "侦探行令 · 当日纪事", "ready")
        return _chronicle_rows(energy_done=False, complete=False)

    monkeypatch.setattr(warrant, "inspect", fake_inspect)
    monkeypatch.setattr(
        combat, "finish_round", lambda *a, **k: pytest.fail("纪事未读全不应进本")
    )

    settings = Practice(mode="party", reward="single", tier=2, rounds=1, cap=30)
    session = PipelineSession(
        runner=runner,
        request={
            "op": "run",
            "tasks": ["enter", "battle", "warrant"],
            "battle": settings,
            "intent": "daily_single",
        },
        root=tmp_path,
    )
    session.queue = ["enter", "battle", "warrant"]
    session.battle = settings
    session.intent = "daily_single"

    ok, session = execute_graph(session, "Battle_Start", {}, reg, pipeline_dir=pipe_dir)
    assert ok
    assert session.error is None
    assert session.overall_result == "manual"
    assert session.task_results["battle"] == (
        "manual",
        "未核对到本日全部纪事和登录进度，未进本",
    )
    assert dev.taps == []


def test_battle_start_returns_home_only_when_after_other_tasks_and_not_recovered(
    tmp_path, monkeypatch
):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    for recovered, expect_return_home in ((False, True), (True, False)):
        runner, _dev = _make_runner([_view(("菜单", 1188, 47, "menu"))])
        runner.daily_stage = "燃烧实验"
        runner.farm_targets = ["燃烧实验"]
        returned = []
        monkeypatch.setattr(runner, "return_home", lambda calls=returned: calls.append(True))
        monkeypatch.setattr(
            warrant,
            "inspect",
            lambda active, tabs: (
                setattr(active, "last_state", State("warrant_log", "纪事", "ready")),
                _chronicle_rows(energy_done=True),
            )[1],
        )

        settings = Practice(mode="party", reward="single", tier=2, rounds=1, cap=30)
        session = PipelineSession(
            runner=runner,
            request={
                "op": "run",
                "tasks": ["enter", "mail", "battle", "warrant"],
                "battle": settings,
                "intent": "daily_single",
            },
            root=tmp_path,
        )
        session.queue = ["enter", "mail", "battle", "warrant"]
        session.battle = settings
        session.intent = "daily_single"
        if recovered:
            session.scratch["battle.recovered_resume"] = True

        ok, session = execute_graph(
            session, "Battle_Start", {}, reg, pipeline_dir=pipe_dir
        )
        assert ok
        assert bool(returned) is expect_return_home
