"""Warrant and city roaming handoffs, recovery and reusable subgraphs."""

from __future__ import annotations

import json

import pytest

from msa import roam, warrant
from msa import warrant_rewards as rail
from msa.flow import Manual
from msa.pipeline import (
    PipelineSession,
    compile_request,
    execute_graph,
    load_pipeline_graph,
    run_subgraph,
)
from msa.screens import BASE
from msa.vision import View
from tests.msa_replay import Replay, hit
from tests.pipeline_warrant_replay import (
    _android_home,
    _android_roam_view,
    _award_popup,
    _build_registry,
    _make_runner,
    _pc_home,
    _pc_roam_guide_view,
    _pc_roam_training_view,
    _pipeline_dir,
)
from tests.test_chronicle import log_page
from tests.test_level_rewards import RailDevice, book_view, icon, reward

# Roam + Warrant flow (Android + PC)


def test_roam_collect_discards_hits_from_before_a_gap_and_taps_latest_only():
    empty = _android_roam_view(has_row=False)
    ready = _android_roam_view()
    shifted = _android_roam_view()
    shifted.hits[-1] = hit("领取", 1128, 219)
    # After opening, the row renders late. During confirmation it vanishes again.
    device = Replay(empty, empty, empty, ready, empty, View(BASE, []), ready, shifted, empty)
    runner, _ = _make_runner(device)
    runner.task = "roam"
    assert roam.collect(runner) == "城中漫游 · 活跃度 80"
    assert device.inputs == [(1128, 219)]


@pytest.mark.parametrize("change", ["other_row", "chest", "overlay", "incomplete", "changed", "taken"])
def test_roam_claim_requires_same_earned_target_after_gap(change):
    ready = _android_roam_view()
    missing = _android_roam_view(has_row=False)
    other = _android_roam_view(
        has_row=False, second_row=change == "other_row", has_chest=change == "chest"
    )
    if change == "overlay":
        other.hits.append(hit("确认", 640, 400))
    elif change in {"incomplete", "changed"}:
        progress = "进度0/1" if change == "incomplete" else "进度2/2"
        other.hits.extend([hit(progress, 350, 254), hit("领取", 1125, 219)])
    device = Replay(missing, other, ready)
    runner, _ = _make_runner(device)
    runner.task = "roam"
    taken = {"roam_row_0"} if change == "taken" else set()
    with pytest.raises(Manual):
        roam.claim_once(runner, ready, roam.target(ready), taken)
    assert not device.inputs and not runner.claim_started


@pytest.mark.parametrize("second_row", [False, True])
def test_android_roam_then_warrant_keeps_separate_results(tmp_path, second_row):
    pdir = _pipeline_dir(tmp_path)
    registry = _build_registry()
    graph = load_pipeline_graph(pdir)

    seen_tasks = []

    class RoamAndWarrantDevice(Replay):
        def __init__(self):
            super().__init__(_android_home(in_menu=True))
            self.is_pc = False
            self.runner_ref = None
            self.stage = "home_before_roam"

        def tap(self, x, y):
            super().tap(x, y)
            if self.runner_ref is not None:
                seen_tasks.append((self.runner_ref.task, (x, y)))
            if (x, y) == (300, 310):  # guide entry in menu
                self.frames = [_android_roam_view(has_chest=True, second_row=second_row)]
            elif (x, y) == (1125, 219):
                self.stage = "after_first"
                self.frames = [_award_popup()]
            elif (x, y) == (1125, 359):
                assert second_row and self.stage == "after_first"
                self.stage = "after_second"
                self.frames = [_award_popup()]
            elif (x, y) == (640, 664):
                self.frames = [_android_roam_view(
                    has_row=False, has_chest=self.stage != "after_chest",
                    second_row=second_row and self.stage == "after_first",
                )]
                if self.stage == "after_first":
                    # The header reappears before the rows and chest markers.
                    blank = _android_roam_view(has_row=False)
                    self.frames = [blank, self.frames[0], blank, self.frames[0]]
            elif (x, y) == (114, 272):  # roam chest claim -> award popup
                self.stage = "after_chest"
                self.frames = [_award_popup()]
            elif (x, y) == (1185, 42):  # close guide -> return home
                self.frames = [_android_home(in_menu=True)]
            elif (x, y) == (1060, 314):  # open warrant
                empty_warrant = log_page(claimed=(0, 1))
                empty_warrant.hits.append(icon("warrant_close", 1185, 42))
                self.frames = [empty_warrant]
            else:
                raise AssertionError(f"unexpected tap: {(x, y)}")

    device = RoamAndWarrantDevice()
    runner, events = _make_runner(
        device,
        serial="127.0.0.1:5555",
        options={"warrant_tabs": ["day"], "claim_warrant": True},
        lock_root=tmp_path,
    )
    device.runner_ref = runner
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["roam", "warrant"]},
        root=tmp_path,
    )
    session.queue = ["enter", "roam", "warrant"]
    _entry, override = compile_request(session, graph)
    override = {k: v for k, v in override.items() if k in graph}

    ok, session = execute_graph(
        session, "Roam_Start", override, registry, pipeline_dir=pdir
    )
    assert session.error is None
    assert ok
    # Task was "roam" during roam taps and restored to "warrant" before opening warrant!
    assert runner.task == "warrant"
    roam_taps = [pt for task, pt in seen_tasks if task == "roam"]
    warrant_taps = [pt for task, pt in seen_tasks if task == "warrant"]
    assert (300, 310) in roam_taps
    assert roam_taps.count((1125, 219)) == 1
    assert roam_taps.count((1125, 359)) == int(second_row)
    assert roam_taps.count((640, 664)) == 2 + int(second_row)
    assert roam_taps.count((114, 272)) == 1
    assert (1060, 314) in warrant_taps

    status, message = session.task_results["warrant"]
    assert status == "empty"
    assert "城中漫游" not in message
    assert session.task_results["roam"] == ("done", "城中漫游 · 活跃度 80")
    assert any(kind == "free_receipt" for kind, _ in events)
    assert [e["tabs"] for kind, e in events if kind == "warrant"] == [["day"]]


@pytest.mark.parametrize("title", ["历练", "作战范式"])
def test_android_roam_takes_over_guide_tab_after_missing_label(tmp_path, title):
    from tests.msa_replay import training

    first = training(title=title)
    gap = training(title=title)
    gap.hits.pop(2)
    shifted = training(title=title)
    shifted.hits[2] = hit("城中漫游", 178, 117)

    class OpenGuide(Replay):
        def tap(self, x, y):
            super().tap(x, y)
            if (x, y) == (178, 117):
                self.frames = [_android_roam_view(has_row=False)]
            elif (x, y) == (1185, 42):
                self.frames = [_android_home(in_menu=True)]

    device = OpenGuide(first, gap, first, shifted)
    runner, _ = _make_runner(device)
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["roam"]}, root=tmp_path)
    ok, session = execute_graph(session, "Roam_Start", {}, _build_registry(), pipeline_dir=_pipeline_dir(tmp_path))
    assert ok and not session.error
    assert device.inputs == [(178, 117), (1185, 42)]


@pytest.mark.parametrize("settled", [False, True])
def test_roam_fourth_claim_must_read_final_page(tmp_path, settled):
    pages = [_android_roam_view(), _android_roam_view(False, second_row=True),
             _android_roam_view(False), _android_roam_view(False, True)]
    pages[2].hits.extend([hit("进度3/3", 350, 534), hit("领取", 1125, 499)])
    final = _android_roam_view(False, score="100") if settled else pages[3]

    class FourClaims(Replay):
        def tap(self, x, y):
            super().tap(x, y)
            self.frames = [[*pages, final, _android_home(in_menu=True)][len(self.inputs)]]

    device = FourClaims(pages[0])
    runner, _ = _make_runner(device)
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["roam"]}, root=tmp_path)
    _, session = execute_graph(session, "Roam_Start", {}, _build_registry(), pipeline_dir=_pipeline_dir(tmp_path))
    assert device.inputs[:4] == [(1125, 219), (1125, 359), (1125, 499), (114, 272)]
    if settled:
        assert not session.error and session.task_results["roam"] == ("done", "城中漫游 · 活跃度 100")
        assert device.inputs[4:] == [(1185, 42)]
    else:
        assert isinstance(session.error, Manual) and "roam" not in session.task_results
        assert len(device.inputs) == 4


def test_pc_roam_switches_from_training_tab_to_city_roam_and_returns_home(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    registry = _build_registry()

    class PCRoamDevice(Replay):
        def __init__(self):
            super().__init__(_pc_home())
            self.is_pc = True

        def shortcut(self, key):
            self.inputs.append(("key", key))
            assert key == "F2"
            self.frames = [_pc_roam_training_view()]

        def tap(self, x, y):
            super().tap(x, y)
            if (x, y) == (251, 158):
                self.frames = [_pc_roam_guide_view(has_row=True, score="60")]
            elif (x, y) == (1028, 243):
                self.frames = [_pc_roam_guide_view(has_row=False, score="80")]
            else:
                raise AssertionError(f"unexpected PC roam tap: {(x, y)}")

        def back(self):
            super().back()
            self.frames = [_pc_home()]

    device = PCRoamDevice()
    runner, _ = _make_runner(
        device,
        serial="pc-cn-1",
        options={},
        lock_root=tmp_path,
    )
    session = PipelineSession(
        runner=runner, request={"op": "run", "tasks": ["roam"]}, root=tmp_path
    )

    ok, session = execute_graph(session, "Roam_Start", {}, registry, pipeline_dir=pdir)
    assert ok
    assert session.error is None
    assert runner.task == "roam"
    assert device.inputs == [("key", "F2"), (251, 158), (1028, 243), "back"]
    assert session.task_results["roam"][1] == "城中漫游 · 活跃度 80"


# Reusable subgraphs: Warrant_ScanDay & Warrant_ResumeLevel


def test_warrant_scan_day_subgraph_returns_inspection_and_sets_in_warrant(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    registry = _build_registry()
    captured = {}

    def daily_preflight_action(session, ctx, _argv, _params):
        session.runner.task = "battle"
        _detail, sub = run_subgraph(session, ctx, "Warrant_ScanDay")
        captured.update(sub)
        return True

    registry.register_action("Test_DailyPreflight", daily_preflight_action)
    (pdir / "test_sub.json").write_text(
        json.dumps(
            {
                "Test_PreflightEntry": {
                    "recognition": {"type": "DirectHit"},
                    "action": {
                        "type": "Custom",
                        "param": {"custom_action": "Test_DailyPreflight"},
                    },
                    "next": ["Warrant_Start"],
                    "pre_delay": 0,
                    "post_delay": 0,
                }
            }
        ),
        encoding="utf-8",
    )

    device = Replay(log_page(claimed=(0, 1)))
    device.is_pc = False
    runner, _ = _make_runner(
        device,
        serial="127.0.0.1:5555",
        options={"claim_warrant": False, "claim_levels": False, "warrant_tabs": ["day"]},
        lock_root=tmp_path,
    )
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["battle", "warrant"]},
        root=tmp_path,
    )
    # Simulate warrant at index 2 (after enter, battle) so Warrant_Prepare would
    # call return_home() UNLESS Warrant_ScanDay set session.in_warrant = True!
    session.queue = ["enter", "battle", "warrant"]

    ok, session = execute_graph(
        session, "Test_PreflightEntry", {}, registry, pipeline_dir=pdir
    )
    assert ok
    assert session.error is None
    assert captured["status"] == "done"
    assert isinstance(captured["inspection"], warrant.Inspection)
    assert len(captured["rows"]) == 4
    assert captured["progress"] is not None
    assert session.in_warrant is True
    # Zero taps: stayed directly in warrant_log without returning home!
    assert device.inputs == []
    assert session.task_results["warrant"][0] == "done"


def test_warrant_resume_level_subgraph_for_enter_hook_and_skip_duplicate(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    registry = _build_registry()
    captured = {}

    def enter_resume_hook(session, ctx, _argv, _params):
        session.runner.task = "enter"
        _detail, sub = run_subgraph(session, ctx, "Warrant_ResumeLevel")
        captured.update(sub)
        assert session.runner.task == "enter"
        if sub.get("resumed"):
            session.runner.level_reviewed = True
        return True

    registry.register_action("Test_EnterResumeHook", enter_resume_hook)
    (pdir / "test_resume.json").write_text(
        json.dumps(
            {
                "Test_EnterWithResume": {
                    "recognition": {"type": "DirectHit"},
                    "action": {
                        "type": "Custom",
                        "param": {"custom_action": "Test_EnterResumeHook"},
                    },
                    "next": ["Warrant_Start"],
                    "pre_delay": 0,
                    "post_delay": 0,
                }
            }
        ),
        encoding="utf-8",
    )

    # Seed a verified level receipt so Warrant_ResumeLevel closes the reward popup
    # and finishes the ledger entry.
    device = RailDevice(tmp_path, pair=False)
    before = rail.inspect(book_view()).balances()
    preview = device.book.preview(
        "level",
        rail.TASK,
        before,
        "行录 5 级 · 已确认一键收取",
        {"claim_levels": True},
        replay=True,
    )
    pending = device.book.save(preview, "pending", "已提交")
    rail.record_receipt(device.book, pending, reward(False), reward(False))
    device.frames = [reward(False)]

    runner, _ = _make_runner(
        device,
        serial="test",
        options={"claim_levels": True, "warrant_tabs": []},
        lock_root=tmp_path,
    )
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["warrant"]},
        root=tmp_path,
    )
    session.queue = ["enter", "warrant"]

    ok, session = execute_graph(
        session, "Test_EnterWithResume", {}, registry, pipeline_dir=pdir
    )
    assert ok
    assert session.error is None
    assert captured["resumed"] is True
    assert runner.level_reviewed is False
    assert device.book.latest("level")["state"] == "complete"
    assert device.inputs == [(779, 654)]
    status, message = session.task_results["warrant"]
    assert status == "reconciled"
    assert "已核对上次等级奖励" in message


def test_roam_error_is_attributed_to_roam_only(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    registry = _build_registry()
    graph = load_pipeline_graph(pdir)

    class FailingRoamDevice(Replay):
        def __init__(self):
            # Starts at home menu -> guide tap leads to unstable/duplicate button
            super().__init__(_android_home(in_menu=True))
            self.is_pc = False

        def tap(self, x, y):
            super().tap(x, y)
            if (x, y) == (300, 310):
                # Button stays identical after claim -> second loop sees duplicate text -> Manual
                self.frames = [_android_roam_view(has_row=True, has_chest=False, score="80")]
            elif (x, y) == (1125, 219):
                # Claim never disappears -> next loop fails stability/duplicate check!
                self.frames = [_android_roam_view(has_row=True, has_chest=False, score="80")]
            else:
                raise AssertionError(f"unexpected tap: {(x, y)}")

    device = FailingRoamDevice()
    runner, _ = _make_runner(
        device,
        serial="127.0.0.1:5555",
        options={"warrant_tabs": ["day"], "claim_warrant": True},
        lock_root=tmp_path,
    )
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["roam"]},
        root=tmp_path,
    )
    session.queue = ["enter", "roam"]
    _entry, override = compile_request(session, graph)

    ok, session = execute_graph(
        session, "Roam_Start", override, registry, pipeline_dir=pdir
    )
    assert not ok
    assert isinstance(session.error, Manual)
    assert "城中漫游" in str(session.error)
    assert runner.task == session.current_task == "roam"
    assert "warrant" not in session.task_results


def test_warrant_daily_stage_verdict_in_check_only_mode(tmp_path):
    from msa.practice import Practice

    pdir = _pipeline_dir(tmp_path)
    registry = _build_registry()
    graph = load_pipeline_graph(pdir)

    # All 4 daily cards present, 3/4 complete (盎司 400/2000 still in progress) -> manual verdict
    device = Replay(log_page(claimed=(0, 1)))
    device.is_pc = False
    runner, _ = _make_runner(
        device,
        serial="127.0.0.1:5555",
        options={"claim_warrant": False, "claim_levels": False, "warrant_tabs": ["day"]},
        lock_root=tmp_path,
        daily_stage="燃烧实验",
    )
    runner.farm_targets = ["燃烧实验"]
    battle = Practice(mode="skills", rounds=1, cap=30, reward="single", refill=False)
    session = PipelineSession(
        runner=runner,
        request={
            "op": "run",
            "tasks": ["battle", "warrant"],
            "battle": battle,
            "intent": "daily_single",
        },
        root=tmp_path,
    )
    session.in_warrant = True
    _entry, override = compile_request(session, graph)
    override = {k: v for k, v in override.items() if k in graph}

    ok, session = execute_graph(
        session, "Warrant_Start", override, registry, pipeline_dir=pdir
    )
    assert session.error is None
    assert ok
    status, message = session.task_results["warrant"]
    assert status == "manual"
    assert "当日达标 3/4" in message
    assert "盎司 400/2000" in message
    assert session.overall_result == "manual"


def test_warrant_failure_returns_home_and_continues_to_roam(tmp_path):
    from msa.pipeline.runtime import run_pipeline

    unstable_a = log_page()
    unstable_a.hits.extend([icon("warrant_close", 1185, 42), hit("一键收取", 818, 664)])
    unstable_b = log_page()
    unstable_b.hits.extend([icon("warrant_close", 1185, 42), hit("一键收取", 848, 664)])

    class WarrantFailThenRoamDevice(Replay):
        def __init__(self):
            super().__init__(_android_home(in_menu=True))
            self.is_pc = False

        def tap(self, x, y):
            super().tap(x, y)
            if (x, y) == (1060, 314):
                # Moving bulk button causes collect_all to raise Manual without clicking;
                # subsequent _daily_handoff observes stable warrant_close and exits home.
                self.frames = [unstable_a, unstable_b, unstable_b, unstable_b]
            elif (x, y) == (1185, 42):
                self.frames = [_android_home(in_menu=True)]
            elif (x, y) == (300, 310):
                self.frames = [_android_roam_view(has_row=False, has_chest=False, score="100")]
            else:
                raise AssertionError(f"unexpected tap: {(x, y)}")

    device = WarrantFailThenRoamDevice()
    runner, events = _make_runner(
        device,
        serial="127.0.0.1:5555",
        options={"warrant_tabs": ["day", "week", "season"], "claim_warrant": True},
        lock_root=tmp_path,
    )
    result = run_pipeline(
        runner,
        {"op": "run", "tasks": ["warrant", "roam"]},
        root=tmp_path,
    )
    assert result == "manual"
    outcomes = [
        (e["task"], e["status"])
        for kind, e in events
        if kind == "task" and e["status"] != "running"
    ]
    assert outcomes == [("enter", "done"), ("warrant", "manual"), ("roam", "done")]


def test_roam_failure_before_claim_returns_home_and_continues_to_warrant(tmp_path):
    from msa.pipeline.runtime import run_pipeline

    unstable_roam_a = _android_roam_view(has_row=True, score="60")
    unstable_roam_b = _android_roam_view(has_row=False, score="60")
    empty_warrant = log_page(claimed=(0, 1))
    empty_warrant.hits.append(icon("warrant_close", 1185, 42))

    class RoamFailThenWarrantDevice(Replay):
        def __init__(self):
            super().__init__(_android_home(in_menu=True))
            self.is_pc = False

        def tap(self, x, y):
            super().tap(x, y)
            if (x, y) == (300, 310):
                # Open sees a, check_iteration sees a (button present), then claim_once
                # re-observes b (button disappeared) -> raises Manual before claim_started!
                self.frames = [
                    unstable_roam_a,
                    unstable_roam_a,
                    unstable_roam_b,
                    unstable_roam_b,
                    unstable_roam_b,
                ]
            elif (x, y) == (1185, 42):
                self.frames = [_android_home(in_menu=True)]
            elif (x, y) == (1060, 314):
                self.frames = [empty_warrant]
            else:
                raise AssertionError(f"unexpected tap: {(x, y)}")

    device = RoamFailThenWarrantDevice()
    runner, events = _make_runner(
        device,
        serial="127.0.0.1:5555",
        options={"warrant_tabs": ["day"], "claim_warrant": True},
        lock_root=tmp_path,
    )
    result = run_pipeline(
        runner,
        {"op": "run", "tasks": ["roam", "warrant"]},
        root=tmp_path,
    )
    assert result == "manual"
    outcomes = [
        (e["task"], e["status"])
        for kind, e in events
        if kind == "task" and e["status"] != "running"
    ]
    assert outcomes == [("enter", "done"), ("roam", "manual"), ("warrant", "empty")]
