"""MaaFramework 6.0.0 Pipeline tests for battle, battle navigation, and practice (locate/refill)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from msa import combat, combat_nav, daily, game_day, warrant
from msa.flow import Manual, Runner, TaskOptions, Timing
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
from msa.pipeline.runtime import build_base_registry
from msa.practice import Practice
from msa.states import State
from msa.vision import Hit, View


def _hit(text: str, x: int, y: int, icon: str = "", score: float = 0.99) -> Hit:
    return Hit(text, (x - 6, y - 6, 12, 12), score, icon)


def _view(*rows, unlocked_tier: int = 0, pc: bool = False) -> View:
    v = View((1280, 720), [_hit(*r) for r in rows])
    v.unlocked_tier = unlocked_tier
    v.pc = pc
    return v


def _stage_view(
    name: str = "实战锻炼",
    tier: str = "一阶",
    energy_text: str = "120/240+",
    *,
    unlocked_tier: int = 2,
    cost: int = 30,
    pc: bool = False,
    with_close: bool = True,
) -> View:
    enemy_label = "阅历29" if name == "实战锻炼" and tier == "二阶" else "阅历5"
    if pc:
        rows = [
            (name, 108, 42),
            ("敌方情报", 997, 253),
            (enemy_label, 1021, 307),
            (f"{name}·{tier}", 1026, 81),
            ("进入历练", 1112, 657),
            (f"消耗：{cost}", 1113, 621),
            (energy_text, 1150, 40),
        ]
    else:
        rows = [
            (name, 163, 44),
            ("敌方情报", 896, 284),
            (enemy_label, 923, 351),
            (f"{name}·{tier}", 928, 91),
            ("进入历练", 1038, 663),
            (f"消耗：{cost}", 1039, 617),
            (energy_text, 1055, 40),
        ]
    if with_close:
        rows.append(("关闭", 1230 if pc else 1185, 42, "close"))
    return _view(*rows, unlocked_tier=unlocked_tier, pc=pc)


def _training_view(energy_text: str = "120/240+") -> View:
    page = _view(
        ("待办事项", 140, 42, "guide"),
        ("历练", 160, 42, "training"),
        ("日常筹备", 120, 120, "daily"),
        ("潜质探索", 120, 200, "potential"),
        ("装备获取", 120, 280, "equipment"),
        ("手法积累", 120, 360, "technique"),
        ("重案回顾", 120, 440, "cases"),
        (energy_text.rstrip("+"), 1000, 39),
    )
    page.refill_plus = (1049, 41)
    return page


def _refill_dialog(
    option_text: str,
    energy_text: str = "120/240+",
    stock: str = "5",
    crystals: str = "1200",
) -> View:
    return _view(
        ("选择精力补充方式", 375, 200),
        (option_text, 640, 399),
        (stock, 580, 343),
        (crystals, 700, 343),
        ("确认", 782, 544),
        ("取消", 495, 544),
        (energy_text, 1007, 39),
        (crystals, 1175, 40),
    )


class ScriptedDevice:
    def __init__(self, frames, *, is_pc: bool = False):
        self.frames = list(frames)
        self.is_pc = is_pc
        self.t = 0.0
        self.taps: list[tuple] = []
        self.events: list[tuple[str, dict]] = []
        self.templates = {
            "battle_exit": True,
            "battle_attack": True,
            "battle_prize": True,
        }
        self.pc = is_pc

    def foreground(self):
        return True

    def exit_reason(self):
        return None

    def wait(self, seconds: float = 0):
        self.t += seconds + 0.01

    def screenshot(self):
        if not self.frames:
            raise AssertionError("意外的多余截图调用")
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    def read(self, image):
        return image

    def tap(self, x, y):
        self.taps.append(("tap", x, y))

    def back(self):
        self.taps.append(("back",))

    def interact(self):
        self.taps.append(("interact",))

    def shortcut(self, name):
        self.taps.append(("shortcut", name))

    def short_press(self, x, y, ms):
        self.taps.append(("press", x, y, ms))

    def gesture(self, x, y, xx, yy, ms):
        self.taps.append(("gesture", x, y, xx, yy, ms))

    def emit(self, kind: str, **fields):
        self.events.append((kind, fields))


def _make_runner(
    frames,
    *,
    is_pc: bool = False,
    serial: str = "",
    options: TaskOptions | None = None,
) -> tuple[Runner, ScriptedDevice]:
    dev = ScriptedDevice(frames, is_pc=is_pc)
    default_serial = "pc-cn-test" if is_pc else "127.0.0.1:16384"
    runner = Runner(
        dev,
        dev,
        dev.emit,
        wait=dev.wait,
        clock=lambda: dev.t,
        serial=serial or default_serial,
        options=options or TaskOptions(warrant_tabs=("day",), claim_warrant=False),
        timing=Timing(page_seconds=10, poll_ms=400),
    )
    return runner, dev


def _battle_registry():
    from msa.pipeline.handlers_enter import register as register_navigation

    reg = build_base_registry()
    register_navigation(reg)
    handlers_battle.register(reg)
    return reg


def _isolated_pipeline_dir(tmp_path: Path, extra_nodes: dict | None = None) -> Path:
    """Copy core.json + battle.json into an isolated temp dir for independent testing."""
    pipe_dir = tmp_path / "pipeline"
    pipe_dir.mkdir(parents=True, exist_ok=True)
    for name in ("core.json", "nav_pc.json", "nav_android.json"):
        shutil.copy2(PIPELINE_DIR / name, pipe_dir / name)
    shutil.copy2(PIPELINE_DIR / "battle.json", pipe_dir / "battle.json")
    if extra_nodes:
        (pipe_dir / "stubs.json").write_text(
            json.dumps(extra_nodes, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return pipe_dir


def _write_plan(root: Path, serial: str, revision: str, goals: list[dict]) -> Path:
    path = root / "battle-plans.json"
    plan = {
        "Enabled": True,
        "Daily": True,
        "Revision": revision,
        "Since": game_day.start().isoformat(),
        "Goals": goals,
    }
    path.write_text(json.dumps({serial: plan}, ensure_ascii=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# 1. Static graph validation & platform isolation
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 2. Multi-round fight_* loop + stage switch + no lock re-entrancy
# ---------------------------------------------------------------------------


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
    "balance,reserve,cap,expected",
    [
        (240, 0, 0, [60, 60, 60, 60]),
        (155, 0, 0, [60, 60, 30]),
        (185, 30, 0, [60, 60, 30]),
        (240, 0, 90, [60, 30]),
    ],
)
def test_auto_farm_spends_usable_energy_not_theoretical_round_count(
    tmp_path, monkeypatch, balance, reserve, cap, expected
):
    runner, dev = _make_runner([_stage_view(energy_text=f"{balance}/240+")])
    costs = []

    def finish(active, book, row, settings):
        costs.append(active.round_cost)
        assert settings.reward == ("double" if active.round_cost == 60 else "single")
        after = f"{balance - sum(costs)}/240"
        dev.frames = [_stage_view(energy_text=after + "+")]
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


def test_battle_nav_pc_vs_android_platform_dispatch(tmp_path):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    visited_nodes: list[str] = []
    orig_inspect = handlers_battle._battle_nav_inspect

    def spy_inspect(session, context, argv, params):
        visited_nodes.append(argv.node_name)
        return orig_inspect(session, context, argv, params)

    reg.actions["MSA_BattleNavInspect"] = spy_inspect

    for is_pc, expected_node in ((True, "PC_Battle_Nav"), (False, "Android_Battle_Nav")):
        visited_nodes.clear()
        stage_v = _stage_view("实战锻炼", "一阶", "120/240+", unlocked_tier=1, pc=is_pc)
        runner, _dev = _make_runner([stage_v], is_pc=is_pc)
        runner.battle_name = "实战锻炼"
        session = PipelineSession(
            runner=runner,
            request={"op": "practice", "practice": Practice(mode="skills"), "intent": "locate"},
            root=tmp_path,
        )
        session.scratch["battle_nav.tier"] = 1
        ok, session = execute_graph(session, "Battle_Nav_Locate", {}, reg, pipeline_dir=pipe_dir)
        assert ok
        assert session.error is None
        assert visited_nodes == [expected_node]
        assert runner.battle_tier == "一阶"


# ---------------------------------------------------------------------------
# 3. daily_single: satisfied short-circuit + in_warrant, and full 1-round flow
# ---------------------------------------------------------------------------


def _chronicle_rows(*, energy_done: bool, complete: bool = True):
    rows = [
        warrant.Mission("day", daily.LOGIN, "1/1", "已领取"),
        warrant.Mission(
            "day",
            daily.ENERGY,
            "1/1" if energy_done else "0/1",
            "已领取" if energy_done else "进行中",
        ),
        warrant.Mission("day", "累计获得2000点盎司", "2000/2000" if energy_done else "0/2000", "已领取" if energy_done else "进行中"),
        warrant.Mission("day", "任意角色施放技能3次", "3/3" if energy_done else "0/3", "已领取" if energy_done else "进行中"),
    ]
    if not complete:
        rows.pop()
    return SimpleNamespace(rows=rows, tabs=["day"])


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


# ---------------------------------------------------------------------------
# 4. stage_single: quota -> overall_result == "manual"
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 5. Lock non-reentrancy: Battle_Nav_Locate works inside held exclusive(root)
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 6. Practice_Locate_Start (stops at battle_stage, zero entry clicks)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("pipeline", [False, True])
@pytest.mark.parametrize("source", ["difficulty", "map"])
def test_android_location_plan_can_leave_prior_stage(tmp_path, pipeline, source):
    if source == "map":
        previous = _view(
            ("电激实验", 876, 42), ("可获得奖励：", 853, 483), ("消耗精力：30", 1001, 607),
            ("前往", 890, 663), ("追踪", 1107, 663),
        )
        prior = [previous] * 2
        close = ("back",)
    else:
        prior = [_stage_view("实战锻炼")] * 3
        close = ("tap", 1185, 42)
    directory = _training_view()
    directory.hits.extend([
        _hit("燃烧实验", 505, 182), _hit("30", 447, 296), _hit("前往", 527, 296),
    ])
    target = _stage_view("燃烧实验", "二阶")
    runner, dev = _make_runner(prior + [directory] * 3 + [target])
    runner.farm_revision = str(uuid4())
    _write_plan(tmp_path, runner.serial, runner.farm_revision, [
        {"Name": "燃烧实验", "Category": "潜质探索", "Limit": 1, "Marks": [], "Tier": 2},
    ])
    settings = Practice(mode="party")
    if pipeline:
        outcome = run_pipeline(
            runner, {"op": "practice", "practice": settings, "intent": "locate"},
            root=tmp_path, registry=_battle_registry(), pipeline_dir=_isolated_pipeline_dir(tmp_path),
        )
    else:
        outcome, _ = combat.operate(runner, settings, "locate", tmp_path)
    assert outcome == "done"
    assert runner.battle_name == "燃烧实验" and runner.battle_tier == "二阶"
    assert dev.taps == [close, ("tap", 527, 296)]
    assert not (tmp_path / "actions.jsonl").exists()


@pytest.mark.parametrize("mode", ["skills", "adaptive"])
def test_practice_locate_resolves_plan_and_never_enters_battle(tmp_path, mode):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    stage_v = _stage_view("燃烧实验", "二阶", "135/240+", unlocked_tier=2)
    runner, dev = _make_runner([stage_v])
    rev = str(uuid4())
    runner.farm_revision = rev
    _write_plan(
        tmp_path,
        runner.serial,
        rev,
        [{"Name": "燃烧实验", "Category": "潜质探索", "Limit": 2, "Marks": [], "Tier": 2}],
    )

    outcome = run_pipeline(
        runner,
        {
            "op": "practice",
            "practice": Practice(mode=mode, tier=1),
            "intent": "locate",
        },
        root=tmp_path,
        registry=reg,
        pipeline_dir=pipe_dir,
    )

    assert outcome == "done"
    assert runner.battle_name == "燃烧实验"
    assert runner.battle_tier == "二阶"
    # Zero taps: never clicked 进入历练 (1038, 663) or anything else!
    assert dev.taps == []
    assert not (tmp_path / "actions.jsonl").exists()
    practice_events = [
        e for kind, e in dev.events if kind == "task" and e["task"] == "practice"
    ]
    assert practice_events[0] == {
        "task": "practice",
        "status": "running",
        "message": "正在核对战斗画面",
    }
    assert practice_events[-1]["status"] == "done"
    assert "已定位燃烧实验二阶" in practice_events[-1]["message"]
    assert "尚未进入" in practice_events[-1]["message"]


# ---------------------------------------------------------------------------
# 7. Practice_Refill_Start (verifies stabilizer & crystal, clicks cancel, NEVER confirm)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["skills", "adaptive"])
def test_practice_refill_preview_verifies_options_and_never_clicks_confirm(tmp_path, mode):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    train = _training_view("120/240+")
    stab = _refill_dialog("消耗1稳定剂补充60精力", "120/240+", stock="3", crystals="1200")
    crys = _refill_dialog("消耗60反应釜晶体补充60精力", "120/240+", stock="3", crystals="1200")
    # Sequence: 2x training, 2x stabilizer, 2x crystal, 1x closed training
    runner, dev = _make_runner([train, train, stab, stab, crys, crys, train])

    outcome = run_pipeline(
        runner,
        {
            "op": "practice",
            "practice": Practice(mode=mode),
            "intent": "refill",
        },
        root=tmp_path,
        registry=reg,
        pipeline_dir=pipe_dir,
    )

    assert outcome == "done"
    # Exact taps: open (+) at (1049, 41), switch tile at (700, 281), Cancel at (495, 544).
    assert dev.taps == [("tap", 1049, 41), ("tap", 700, 281), ("tap", 495, 544)]
    # Confirm button (782, 544) must NEVER be clicked!
    assert ("tap", 782, 544) not in dev.taps
    assert not (tmp_path / "actions.jsonl").exists()
    practice_events = [
        e for kind, e in dev.events if kind == "task" and e["task"] == "practice"
    ]
    assert practice_events[0]["status"] == "running"
    assert practice_events[0]["message"] == "正在核对战斗画面"
    assert practice_events[-1]["status"] == "done"
    assert practice_events[-1]["message"].startswith("仅预览，已取消 · ")


def test_practice_refill_aborts_on_unverified_dialog_without_confirm(tmp_path):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    train = _training_view("120/240+")
    bad_dialog = _refill_dialog("消耗120反应釜晶体补充120精力", "120/240+")
    runner, dev = _make_runner([train, train, bad_dialog])

    outcome = run_pipeline(
        runner,
        {
            "op": "practice",
            "practice": Practice(mode="skills"),
            "intent": "refill",
        },
        root=tmp_path,
        registry=reg,
        pipeline_dir=pipe_dir,
    )

    assert outcome == "manual"
    # Only opened dialog; stopped before switching or clicking confirm!
    assert dev.taps == [("tap", 1049, 41)]
    assert ("tap", 782, 544) not in dev.taps
    practice_events = [
        e for kind, e in dev.events if kind == "task" and e["task"] == "practice"
    ]
    assert practice_events[-1]["status"] == "manual"
    assert "不会点击确认" in practice_events[-1]["message"]


# ---------------------------------------------------------------------------
# 8. Subgraph Insufficient energy does not kill outer Tasker + LocalStage isolation
# ---------------------------------------------------------------------------


def test_android_catalogue_taps_only_after_the_same_tab_settles():
    def menu(y):
        return _view(
            ("待办事项", 140, 30, "guide"), ("历练", 122, 54, "training"),
            ("日常筹备", 132, 267), ("手法积累", 133, y), ("154/240+", 1007, 39),
        )

    opening, ready = menu(534), menu(509)
    runner, dev = _make_runner([ready, ready])
    runner.task = "battle"
    runner.press(opening, "technique", "手法积累")
    assert dev.taps == [("tap", 133, 509)]

    blocked = menu(509)
    blocked.hits.append(_hit("确认", 640, 400))
    # confirm_control samples up to five fresh frames. Do not let the fake
    # screen repeat its final frame and accidentally form a stable pair.
    for frames in ([ready, blocked], [ready, _stage_view()], [ready, opening, ready, opening, ready]):
        runner, dev = _make_runner(frames)
        runner.task = "battle"
        with pytest.raises(Manual):
            runner.press(opening, "technique", "手法积累")
        assert not dev.taps


def test_nav_subgraph_insufficient_energy_transitions_cleanly_to_battle_done(
    tmp_path, monkeypatch
):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    low_training = _training_view("20/240+")
    # Inspect sees training -> Android_Battle_Nav_Training calls training() -> reads low energy twice
    runner, dev = _make_runner([low_training, low_training, low_training])
    monkeypatch.setattr(combat_nav, "training", lambda _r: low_training)
    monkeypatch.setattr(
        combat_nav, "select_stage", lambda *a: pytest.fail("精力不足不应前往选关")
    )

    settings = Practice(mode="party", reward="single", tier=1, rounds=2, cap=60, reserve=0)
    session = PipelineSession(
        runner=runner,
        request={
            "op": "run",
            "tasks": ["enter", "battle"],
            "battle": settings,
            "intent": "fight_single",
        },
        root=tmp_path,
    )
    session.queue = ["enter", "battle"]
    session.battle = settings
    session.intent = "fight_single"

    ok, session = execute_graph(session, "Battle_Start", {}, reg, pipeline_dir=pipe_dir)
    assert ok
    assert session.error is None
    assert dev.taps == []
    assert session.task_results["battle"][0] == "limited"
    assert "不足一局，未前往" in session.task_results["battle"][1]
    assert session.overall_result == "done"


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


def test_android_same_stage_reopens_in_place_after_exit_fades(tmp_path, monkeypatch):
    name = "护卫的刚韧"
    first = _stage_view(name, "四阶", "165/240+", unlocked_tier=4)
    second = _stage_view(name, "四阶", "105/240+", unlocked_tier=4)
    fading = _view(
        ("历练成功", 639, 190), ("获得", 639, 226), ("双倍", 360, 289),
        ("再来一次", 851, 663), ("退出历练", 427, 663),
    )
    menu = ("菜单", 1188, 47, "menu")
    home = _view(menu, ("手法积累", 556, 185))
    gate = _view(menu, ("开启历练", 756, 378))
    runner, dev = _make_runner([first] * 3)
    runner.farm_revision = str(uuid4())
    runner.farm_targets = [name, name]
    _write_plan(tmp_path, runner.serial, runner.farm_revision, [
        {"Name": name, "Category": "手法积累", "Limit": 2, "Marks": [], "Tier": 0},
    ])
    completed = []

    def finish(active, book, row, settings):
        completed.append((active.round_number, active.battle_tier, settings.reward))
        book.save(row, "complete", "已领双倍", claim="double", receipt=True, settlement="result")
        # The result fades first. The prompt flickers, then settles after 4 s.
        if active.round_number == 1:
            dev.frames = [
                _view(), fading, View((1280, 720), [], dark=True), _view(),
                home, gate, *([home] * 16), gate, gate, second, second, second,
            ]
        return "已领双倍", "105/240" if active.round_number == 1 else "45/240"

    monkeypatch.setattr(combat, "finish_round", finish)
    settings = Practice(mode="party", reward="double", tier=0, rounds=2, cap=120)
    session = PipelineSession(
        runner=runner, root=tmp_path,
        request={"op": "run", "tasks": ["battle"], "battle": settings, "intent": settings.fight_intent},
    )
    session.queue = ["battle"]
    session.battle = settings
    session.intent = settings.fight_intent
    ok, session = execute_graph(
        session, "Battle_Start", {}, _battle_registry(), pipeline_dir=_isolated_pipeline_dir(tmp_path)
    )
    assert ok and session.error is None, session.error
    assert completed == [(1, "四阶", "double"), (2, "四阶", "double")]
    assert dev.taps == [("tap", 1038, 663), ("tap", 756, 378), ("tap", 1038, 663)]
    assert runner.battle_budget == 0


@pytest.mark.parametrize("stop", ["missing", "reward", "wrong"])
def test_repeat_stays_put_if_interaction_or_reopened_stage_is_wrong(stop):
    menu = ("菜单", 1188, 47, "menu")
    field = _view(menu, ("行装整顿", 550, 185))
    gate = _view(menu, ("开启历练", 756, 379))
    frames = {
        "missing": [field],
        "reward": [_view(menu, ("领取奖励", 757, 379))],
        "wrong": [gate, gate, _stage_view("狼王的狩猎")],
    }
    runner, dev = _make_runner([_view(), field, *frames[stop]])
    runner.battle_name = "护卫的刚韧"
    runner.repeat_stage = True
    with pytest.raises(Manual):
        combat_nav.locate(runner)
    assert dev.taps == ([("tap", 756, 379)] if stop == "wrong" else [])
    if stop == "missing":
        assert 5 <= dev.t < 6


def test_local_stage_respects_pc_esc_vs_android_close(tmp_path, monkeypatch):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    from msa import route

    # PC: home + in_menu -> Esc (back), never Android close tap (1185, 42)
    pc_menu = _view(
        ("城中大事", 300, 319),
        ("角色", 445, 319),
        ("地图", 1050, 319),
        ("侦探行令", 976, 319),
        pc=True,
    )
    pc_home = _view(("菜单", 1188, 47, "menu"), pc=True)
    pc_stage = _stage_view("实战锻炼", "一阶", "120/240+", unlocked_tier=1, pc=True)

    runner_pc, dev_pc = _make_runner([pc_menu, pc_menu, pc_home], is_pc=True)
    runner_pc.battle_name = "实战锻炼"
    runner_pc.repeat_stage = True
    monkeypatch.setattr(route, "seek_gate", lambda _r, _name: pc_stage)

    sess_pc = PipelineSession(
        runner=runner_pc,
        request={"op": "practice", "practice": Practice(mode="skills"), "intent": "locate"},
        root=tmp_path,
    )
    sess_pc.scratch["battle_nav.tier"] = 1
    ok, sess_pc = execute_graph(sess_pc, "Battle_Nav_Locate", {}, reg, pipeline_dir=pipe_dir)
    assert ok and sess_pc.error is None
    assert dev_pc.taps == [("back",)]

    # Android: home + in_menu -> taps close (1185, 42), never Esc (back)
    and_menu = _view(
        ("邮箱", 300, 300, "mail"),
        ("城中大事", 400, 300, "events"),
        ("关闭", 1185, 42, "close"),
        pc=False,
    )
    and_home = _view(("菜单", 1188, 47, "menu"), pc=False)
    and_stage = _stage_view("实战锻炼", "一阶", "120/240+", unlocked_tier=1, pc=False)

    gate = _view(("菜单", 1188, 47, "menu"), ("开启历练", 756, 379))
    runner_and, dev_and = _make_runner([and_menu, and_menu, and_home, gate, gate, and_stage], is_pc=False)
    runner_and.battle_name = "实战锻炼"
    runner_and.repeat_stage = True
    monkeypatch.setattr(route, "seek_gate", lambda *_: pytest.fail("原地连刷不应寻路"))

    sess_and = PipelineSession(
        runner=runner_and,
        request={"op": "practice", "practice": Practice(mode="skills"), "intent": "locate"},
        root=tmp_path,
    )
    sess_and.scratch["battle_nav.tier"] = 1
    ok, sess_and = execute_graph(sess_and, "Battle_Nav_Locate", {}, reg, pipeline_dir=pipe_dir)
    assert ok and sess_and.error is None
    assert dev_and.taps == [("tap", 1185, 42), ("tap", 756, 379)]
