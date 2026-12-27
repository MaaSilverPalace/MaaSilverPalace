"""Platform navigation, practice previews, energy stops and repeat entry."""

from __future__ import annotations

from uuid import uuid4

import pytest

from msa import combat, combat_nav
from msa.flow import Manual
from msa.pipeline import PipelineSession, execute_graph, handlers_battle, run_pipeline
from msa.practice import Practice
from msa.vision import View
from tests.pipeline_battle_replay import (
    _battle_registry,
    _hit,
    _isolated_pipeline_dir,
    _make_runner,
    _refill_dialog,
    _stage_view,
    _training_view,
    _view,
    _write_plan,
)
from tests.test_pc_layout import training as pc_training


@pytest.mark.parametrize("pc", [False, True])
def test_navigation_waits_for_catalogue_before_choosing_route(pc):
    loading = View((1280, 720), [], transition=True, pc=pc)
    if pc:
        page = pc_training(("实战锻炼", 565, 216), ("30", 514, 307), ("前往", 581, 305))
    else:
        page = _training_view()
        page.hits.extend([_hit("实战锻炼", 547, 187), _hit("30", 485, 299), _hit("前往", 565, 298)])
    runner, dev = _make_runner([loading, loading, page], is_pc=pc)
    assert combat_nav.navigation_start(runner, "实战锻炼")[0] is page
    assert not dev.taps

    runner, dev = _make_runner([loading], is_pc=pc)
    with pytest.raises(Manual, match="未核实目标页面"):
        combat_nav.navigation_start(runner, "实战锻炼")
    assert not dev.taps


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


@pytest.mark.parametrize("mode", ["skills", "adaptive"])
def test_practice_refill_preview_verifies_options_and_never_clicks_confirm(tmp_path, mode):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    train = _training_view("120/240+")
    stab = _refill_dialog("消耗1稳定剂补充60精力", "120/240+", stock="3", crystals="1200")
    crys = _refill_dialog("消耗60反应釜晶体补充60精力", "120/240+", stock="3", crystals="1200")
    frames = [train, train, stab, stab, crys, crys, train]
    if mode == "adaptive":
        loading = View((1280, 720), [], transition=True)
        frames = [loading, train, loading, train, train, loading, stab, loading, stab, stab,
                  loading, crys, loading, crys, crys, crys, loading, train]
    runner, dev = _make_runner(frames)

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


@pytest.mark.parametrize("issue", ["price", "loading", "debit"])
def test_practice_refill_aborts_on_unverified_dialog_without_confirm(tmp_path, issue):
    pipe_dir = _isolated_pipeline_dir(tmp_path)
    reg = _battle_registry()

    train = _training_view("120/240+")
    loading = View((1280, 720), [], transition=True)
    item = _refill_dialog("消耗1稳定剂补充60精力")
    bad_dialog = {
        "price": _refill_dialog("消耗120反应釜晶体补充120精力"),
        "loading": loading,
        "debit": _refill_dialog("消耗1稳定剂补充60精力", "90/240+"),
    }[issue]
    runner, dev = _make_runner([train, train, item, loading, bad_dialog])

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


def test_refill_cancel_is_never_repeated_while_waiting_for_catalogue():
    train = _training_view()
    item = _refill_dialog("消耗1稳定剂补充60精力")
    crystal = _refill_dialog("消耗60反应釜晶体补充60精力")
    loading = View((1280, 720), [], transition=True)
    runner, dev = _make_runner([train, train, item, item, crystal, crystal, loading])
    with pytest.raises(Manual, match="未核实目标页面"):
        combat_nav.refill(runner)
    assert dev.taps == [("tap", 1049, 41), ("tap", 700, 281), ("tap", 495, 544)]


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
    loading = View((1280, 720), [], transition=True)
    runner, dev = _make_runner([low_training, loading, low_training, low_training])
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
