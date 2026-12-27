"""Android gate navigation with scripted OCR frames and no device access."""

from uuid import uuid4

import pytest

from msa import combat_nav
from msa.dungeons import GROUP_BY_NAME, GROUPS
from msa.flow import Manual
from msa.pipeline import PipelineSession, execute_graph
from msa.practice import Practice
from tests.pipeline_battle_replay import (
    _battle_registry,
    _hit,
    _isolated_pipeline_dir,
    _make_runner,
    _stage_view,
    _training_view,
    _view,
    _write_plan,
)

NORMAL_STAGES = tuple(name for name, group in GROUP_BY_NAME.items() if group != "cases")
MENU = ("菜单", 1188, 47, "menu")
PROMPT = ("开启历练", 756, 379)
TRAVEL = ("tap", 1002, 663)
OPEN = ("tap", 756, 379)


def _map(target):
    return _view(
        (target, 876, 42),
        ("可获得奖励：", 853, 483),
        ("消耗精力：30", 1001, 607),
        ("快速移动", 1002, 663),
    )


@pytest.mark.parametrize("pipeline", [False, True])
@pytest.mark.parametrize("start", [
    "first", "landmark", "switch", "prior_page", "late_price", "wrong_repeat", "missing", "directory",
])
def test_android_planned_trip_skips_old_gate_or_recovers_once(tmp_path, pipeline, start):
    target, old = "逃犯的计谋", "护卫的刚韧"
    field = _view(MENU, (old, 553, 160), ("手法积累", 553, 182))
    gate = _view(MENU, PROMPT)
    previous = _stage_view(old, "四阶", "106/240+", unlocked_tier=4)
    opening = _stage_view(old, "四阶", "106/240+", unlocked_tier=0)
    opening.hits = [hit for hit in opening.hits if not hit.text.startswith("消耗")]
    close = ("tap", 1185, 42)
    directory = _training_view("106/240+")
    directory.hits.extend([
        _hit(target, 510, 173), _hit("30", 632, 173), _hit("前往", 560, 603),
    ])
    prefix, expected = {
        "first": ([gate], []),
        "landmark": ([field], []),
        "switch": ([_view(), gate], []),
        "prior_page": ([previous] * 3 + [gate], [close]),
        "late_price": ([opening, previous, previous, gate], [close]),
        "wrong_repeat": ([gate, gate] + [previous] * 3 + [gate], [OPEN, close]),
        "missing": ([field] * 24, []),
        "directory": ([_view(), directory], []),
    }[start]
    if start != "directory":
        menu = _view(("邮件", 500, 531, "mail"), ("待办事项", 304, 315))
        prefix.extend([gate, gate, menu, menu])
        expected.extend([("tap", 1188, 47), ("tap", 304, 315)])
    runner, device = _make_runner([
        *prefix, directory, directory,
        _map(target), _map(target), gate, gate, gate, _stage_view(target, unlocked_tier=1),
    ])
    runner.task = "battle"
    runner.round_number = 2 if start in ("switch", "wrong_repeat", "missing", "directory") else 1
    runner.repeat_stage = start in ("wrong_repeat", "missing")
    runner.expected_name = runner.battle_name = target
    if pipeline:
        session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["battle"]}, root=tmp_path)
        ok, session = execute_graph(
            session, "Battle_Nav_Locate", {}, _battle_registry(),
            pipeline_dir=_isolated_pipeline_dir(tmp_path),
        )
        assert ok and session.subgraph_result.get("stage") == target, session.subgraph_result
    else:
        assert f"已定位{target}一阶" in combat_nav.locate(runner)
    assert device.taps == expected + [("tap", 560, 603), TRAVEL, OPEN]


@pytest.mark.parametrize("target", NORMAL_STAGES)
@pytest.mark.parametrize("sign", ["missing", "misread", "wrong_page"])
def test_android_checks_each_normal_stage_after_opening_the_gate(target, sign):
    other = next(name for name in NORMAL_STAGES if GROUP_BY_NAME[name] != GROUP_BY_NAME[target])
    labels = ()
    if sign != "missing":
        # Even a plausible name and category from another group cannot decide identity.
        label = other if sign == "misread" else target
        labels = ((label, 553, 160), (GROUPS[GROUP_BY_NAME[label]]["label"], 553, 182))
    world = _view(MENU, *labels)
    gate = _view(MENU, *labels, PROMPT)
    opened = other if sign == "wrong_page" else target
    page = _stage_view(opened, unlocked_tier=1)
    runner, device = _make_runner([_map(target)] * 2 + [world] * 3 + [gate] * 2 + [page])
    runner.battle_name = target

    if opened != target:
        with pytest.raises(Manual, match=f"计划为「{target}」.*当前副本「{opened}」"):
            combat_nav.locate(runner)
    else:
        assert f"已定位{target}一阶" in combat_nav.locate(runner)
    assert len(device.taps) == 3
    assert device.taps[0] == TRAVEL
    assert device.taps[1][:3] == ("gesture", 225, 570)
    assert device.taps[2] == OPEN


@pytest.mark.parametrize("start_at_old_gate", [False, True])
def test_android_battle_pipeline_never_enters_wrong_stage(tmp_path, start_at_old_gate):
    target, other = "燃烧实验", "凝结实验"
    gate = _view(MENU, (target, 553, 160), ("潜质探索", 553, 182), PROMPT)
    page = _stage_view(other, unlocked_tier=1)
    prefix = []
    expected = []
    if start_at_old_gate:
        old_gate = _view(MENU, PROMPT)
        menu = _view(("邮件", 500, 531, "mail"), ("待办事项", 304, 315))
        directory = _training_view()
        directory.hits.extend([
            _hit(target, 505, 182), _hit("30", 447, 296), _hit("前往", 527, 296),
        ])
        prefix = [old_gate] * 3 + [menu] * 2 + [directory] * 2
        expected = [("tap", 1188, 47), ("tap", 304, 315), ("tap", 527, 296)]
    runner, device = _make_runner(prefix + [_map(target)] * 2 + [gate] * 3 + [page])
    runner.farm_revision = str(uuid4())
    runner.farm_targets = [target]
    _write_plan(tmp_path, runner.serial, runner.farm_revision, [
        {"Name": target, "Category": "潜质探索", "Limit": 1, "Marks": [], "Tier": 1},
    ])
    settings = Practice(mode="party", reward="single", tier=1, rounds=1, cap=30, reserve=0)
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["battle"], "battle": settings, "intent": "fight_single"},
        root=tmp_path,
    )
    session.queue = ["enter", "battle"]
    session.battle = settings
    session.intent = "fight_single"

    ok, session = execute_graph(
        session, "Battle_Start", {}, _battle_registry(), pipeline_dir=_isolated_pipeline_dir(tmp_path)
    )
    assert not ok and isinstance(session.error, Manual), session.error
    assert f"当前副本「{other}」" in str(session.error)
    assert device.taps == expected + [TRAVEL, OPEN]
    assert not (tmp_path / "actions.jsonl").exists()
