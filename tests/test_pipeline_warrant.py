"""MaaFramework 6.0.0 Pipeline tests for Detective Warrant (`warrant`) and City Roaming (`roam`)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from msa import roam, warrant
from msa import warrant_rewards as rail
from msa.flow import Manual, Runner, TaskOptions, Timing
from msa.ledger import exclusive
from msa.pipeline import (
    PIPELINE_DIR,
    PipelineSession,
    compile_request,
    execute_graph,
    load_pipeline_graph,
    reachable_nodes,
    run_subgraph,
    validate_pipeline_graph,
)
from msa.pipeline.handlers_enter import register as register_navigation
from msa.pipeline.handlers_warrant import register as register_warrant
from msa.pipeline.runtime import build_base_registry
from msa.screens import BASE
from msa.vision import Hit, View
from tests.test_chronicle import log_page
from tests.test_level_rewards import RGB, RailDevice, book_view, icon, reward
from tests.test_msa import Replay, hit, warrant_frame


def _build_registry():
    registry = build_base_registry()
    register_navigation(registry)
    register_warrant(registry)
    return registry


def _pipeline_dir(tmp_path: Path) -> Path:
    dest = tmp_path / "pipeline"
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("core.json", "nav_pc.json", "nav_android.json", "roam.json", "warrant.json"):
        shutil.copy2(PIPELINE_DIR / name, dest / name)
    return dest


def _make_runner(
    device,
    *,
    options=None,
    serial="test",
    lock_root: Path | None = None,
    daily_stage=None,
):
    events = []

    def emit(kind, **fields):
        # Mirror __main__.py:notify lock behavior: "warrant" and "free_receipt"
        # acquire exclusive(root) so any emission inside exclusive(root) deadlocks.
        if lock_root is not None and kind in ("warrant", "free_receipt"):
            with exclusive(lock_root):
                pass
        events.append((kind, fields))
        if hasattr(device, "events"):
            device.events.append((kind, fields))

    runner = Runner(
        device,
        device,
        emit,
        wait=device.wait,
        clock=lambda: device.now,
        serial=serial,
        timing=Timing(page_seconds=10, poll_ms=400),
        options=TaskOptions.parse(options) if isinstance(options, dict) else (options or TaskOptions()),
    )
    runner.daily_stage = daily_stage
    return runner, events


def _android_home(in_menu=False):
    hits = [Hit("菜单", (1180, 34, 24, 24), 0.98, "menu")]
    if in_menu:
        hits.extend(
            [
                Hit("城中大事", (1040, 144, 40, 20), 0.98, "events"),
                Hit("侦探行令", (1040, 304, 40, 20), 0.98, "warrant"),
                Hit("待办事项", (280, 300, 40, 20), 0.98, "guide"),
            ]
        )
    return View(BASE, hits)


def _pc_home():
    return View(
        BASE,
        [
            Hit("Esc", (1180, 34, 24, 24), 0.98, "menu"),
            hit("功能轮盘Tab", 1201, 690),
            hit("抓取", 1210, 522),
            hit("观察", 1210, 550),
            hit("跳跃Space", 1210, 606),
            hit("冲刺Shift", 1210, 634),
            hit("Alt", 1225, 68),
        ],
        pc=True,
    )


def _pc_warrant_log(claimed=()):
    items = [
        ("登录游戏1次", "1/1", "领取"),
        ("消耗任意精力", "1/1", "已领取"),
        ("累计获得2000点盎司", "400/2000", "前往"),
        ("任意角色施放技能3次", "3/3", "已领取"),
    ]
    hits = [
        hit("侦探行令", 97, 32),
        hit("纪事", 100, 52),
        Hit("5", (31, 145, 52, 49), 1, "warrant_level"),
        hit("600/1000", 116, 175),
        hit("本周经验上限：3600/12000", 850, 175),
        hit("剩余时间：63天11小时", 90, 657),
        Hit("行录", (520, 30, 24, 24), 1, "warrant_book"),
        Hit("纪事", (580, 30, 24, 24), 1, "warrant_log"),
        hit("当日纪事", 130, 300),
        hit("本周纪事", 130, 364),
        hit("本期纪事", 130, 428),
    ]
    for i, (title, progress, button) in enumerate(items):
        y = 270 + i * 76
        hits.extend(
            [
                hit(title, 420, y),
                hit(progress, 367, y + 40),
                hit("已领取" if i in claimed else button, 1126, y + 17),
            ]
        )
    return View(BASE, hits, active_warrant="day", pc=True)


def _award_popup(*, pc=False, x=640):
    return View(
        BASE,
        [
            hit("已获得", 640, 156 if pc else 194),
            hit("点击空白区域关闭", x, 664),
            hit("100", 640, 445 if pc else 463),
        ],
        reward_rgb=RGB,
        pc=pc,
    )


def _android_roam_view(has_row=True, has_chest=False, score="80", second_row=False):
    hits = [
        hit("待办事项", 154, 30),
        hit("城中漫游", 164, 53),
        Hit("关闭", (1175, 32, 20, 20), 0.98, "close"),
        hit(score, 150, 593),
    ]
    if has_row:
        hits.extend(
            [
                hit("进度1/1", 350, 254),
                hit("领取", 1125, 219),
            ]
        )
    if second_row:
        hits.extend([hit("进度2/2", 350, 394), hit("领取", 1125, 359)])
    if has_chest:
        hits.append(Hit("80", (99, 257, 30, 30), 1, "roam_gift"))
    return View(BASE, hits)


def _pc_roam_training_view():
    return View(
        BASE,
        [
            hit("待办事项", 97, 32),
            hit("历练", 89, 51),
            hit("城中漫游", 251, 158),
            hit("日常筹备", 233, 281),
            hit("潜质探索", 233, 347),
            hit("94/240+", 1079, 38),
        ],
        pc=True,
    )


def _pc_roam_guide_view(has_row=True, score="60"):
    hits = [
        hit("待办事项", 97, 32),
        hit("城中漫游", 104, 51),
        hit(score, 251, 542),
    ]
    if has_row:
        hits.extend(
            [
                hit("进度1/1", 401, 270),
                hit("领取", 1028, 243),
            ]
        )
    return View(BASE, hits, pc=True)


# ---------------------------------------------------------------------------
# 1. Static validation & check-only commit unreachability
# ---------------------------------------------------------------------------


def test_static_validation_and_platform_isolation(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    registry = _build_registry()
    graph = load_pipeline_graph(pdir)

    assert validate_pipeline_graph(graph, registry) == []
    # Verify expected exported entries exist.
    for entry in (
        "Roam_Start",
        "PC_Roam_Open",
        "Android_Roam_Open",
        "Roam_CollectLoop",
        "Roam_ReturnHome",
        "Roam_Done",
        "Warrant_Start",
        "PC_Warrant_Open",
        "Android_Warrant_Open",
        "Warrant_Ready",
        "Warrant_NoClaim",
        "Warrant_InspectAndClaim",
        "Warrant_BulkClaim",
        "Warrant_LevelRewards",
        "Warrant_Finalize",
        "Warrant_Done",
        "Warrant_ResumeLevel",
        "Warrant_ScanDay",
    ):
        assert entry in graph
    for removed in ("Warrant_CheckOnly", "Warrant_TabLoop", "Warrant_ProcessTab"):
        assert removed not in graph


@pytest.mark.parametrize("is_pc,serial", [(False, "127.0.0.1:5555"), (True, "pc-cn-1")])
def test_check_only_mode_prunes_all_commit_nodes(tmp_path, is_pc, serial):
    pdir = _pipeline_dir(tmp_path)
    graph = load_pipeline_graph(pdir)
    # Add minimal stub for Enter_Start/Enter_Done so compile_request can compile ["warrant"].
    graph_with_enter = dict(
        graph,
        Enter_Start={"recognition": {"type": "DirectHit"}, "next": ["Enter_Done"]},
        Enter_Done={"recognition": {"type": "DirectHit"}, "next": ["Run_End"]},
    )

    device = Replay(warrant_frame())
    device.is_pc = is_pc
    runner, _ = _make_runner(
        device,
        serial=serial,
        options={"claim_warrant": False, "claim_levels": False, "warrant_tabs": ["day"]},
    )
    session = PipelineSession(
        runner=runner, request={"op": "run", "tasks": ["warrant"]}, root=tmp_path
    )
    entry, override = compile_request(session, graph_with_enter)
    assert entry == "Enter_Start"
    reached = reachable_nodes(graph_with_enter, "Warrant_Start", override)

    assert "Warrant_Ready" in reached
    assert "Warrant_NoClaim" in reached
    assert "Warrant_Done" in reached
    for commit_node in (
        "Warrant_InspectAndClaim",
        "Warrant_BulkClaim",
        "Warrant_EmitReport",
        "Warrant_LevelRewards",
        "Warrant_Finalize",
        "Warrant_ResumeLevel",
        "Roam_Start",
        "Roam_ClaimStep",
    ):
        assert commit_node not in reached


# ---------------------------------------------------------------------------
# 2. Check-only execution + PC vs Android convergence at Warrant_Ready
# ---------------------------------------------------------------------------


def test_android_open_and_check_only_converges_at_warrant_ready(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    registry = _build_registry()
    graph = load_pipeline_graph(pdir)

    class AndroidNavDevice(Replay):
        def __init__(self):
            super().__init__(_android_home(in_menu=False))
            self.is_pc = False

        def tap(self, x, y):
            super().tap(x, y)
            if (x, y) == (1192, 46):
                self.frames = [_android_home(in_menu=True)]
            elif (x, y) == (1060, 314):
                self.frames = [log_page()]
            else:
                raise AssertionError(f"unexpected Android tap: {(x, y)}")

    device = AndroidNavDevice()
    runner, events = _make_runner(
        device,
        serial="127.0.0.1:5555",
        options={"claim_warrant": False, "claim_levels": False, "warrant_tabs": ["day"]},
        lock_root=tmp_path,
    )
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["warrant"]},
        root=tmp_path,
    )
    session.queue = ["enter", "warrant"]
    _entry, override = compile_request(session, graph)
    override = {k: v for k, v in override.items() if k in graph}

    ok, session = execute_graph(
        session, "Warrant_Start", override, registry, pipeline_dir=pdir
    )
    assert session.error is None
    assert ok
    assert session.in_warrant is True
    assert device.inputs == [(1192, 46), (1060, 314)]
    assert session.task_results["warrant"][0] == "done"
    assert "仅检查，未领奖" in session.task_results["warrant"][1]
    warrant_events = [data for kind, data in events if kind == "warrant"]
    assert len(warrant_events) == 1
    assert warrant_events[0]["tabs"] == []
    assert warrant_events[0]["items"] == []


def test_pc_open_with_shortcut_and_check_only_converges_at_warrant_ready(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    registry = _build_registry()
    graph = load_pipeline_graph(pdir)

    class PCNavDevice(Replay):
        def __init__(self):
            super().__init__(_pc_home())
            self.is_pc = True

        def shortcut(self, key):
            self.inputs.append(("key", key))
            assert key == "L"
            self.frames = [_pc_warrant_log(claimed=(0,))]

    device = PCNavDevice()
    runner, events = _make_runner(
        device,
        serial="pc-cn-1",
        options={"claim_warrant": False, "claim_levels": False, "warrant_tabs": ["day"]},
        lock_root=tmp_path,
    )
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["warrant"]},
        root=tmp_path,
    )
    session.queue = ["enter", "warrant"]
    _entry, override = compile_request(session, graph)
    override = {k: v for k, v in override.items() if k in graph}

    ok, session = execute_graph(
        session, "Warrant_Start", override, registry, pipeline_dir=pdir
    )
    assert session.error is None
    assert ok
    assert device.inputs == [("key", "L")]
    status, message = session.task_results["warrant"]
    assert status == "done"
    assert "仅检查，未领奖" in message
    warrant_events = [data for kind, data in events if kind == "warrant"]
    assert len(warrant_events) == 1
    assert warrant_events[0]["level"] == "5"


# ---------------------------------------------------------------------------
# 3. Chronicle claim (per-tab reorder + Android bulk shortcut) & lock safety
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("pc", [False, True])
def test_single_tab_option_collects_authorized_row_only(tmp_path, pc):
    pdir = _pipeline_dir(tmp_path)
    registry = _build_registry()
    graph = load_pipeline_graph(pdir)

    page = _pc_warrant_log() if pc else log_page(claimed=(1,))
    page.hits.append(hit("一键收取", *((937, 658) if pc else (818, 664))))
    after = _pc_warrant_log(claimed=(0,)) if pc else log_page(claimed=(0, 1))
    point = (1126, 287) if pc else (1054, 273)
    if not pc:
        for frame in (page, after):
            frame.hits.append(icon("warrant_close", 1185, 42))

    class DailyDevice(Replay):
        def __init__(self):
            super().__init__(page)
            self.is_pc = pc

        def tap(self, x, y):
            super().tap(x, y)
            assert (x, y) == point
            self.frames = [after]

        def scroll_warrant(self, *a, **kw):
            pytest.fail("all four daily rows are already visible")

    device = DailyDevice()
    runner, events = _make_runner(
        device,
        serial="pc-cn-test" if pc else "test",
        options={"warrant_tabs": ["day"], "claim_warrant": True},
        lock_root=tmp_path,
    )
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["warrant"]},
        root=tmp_path,
    )
    session.queue = ["enter", "warrant"]
    _entry, override = compile_request(session, graph)
    override = {k: v for k, v in override.items() if k in graph}

    ok, session = execute_graph(
        session, "Warrant_Start", override, registry, pipeline_dir=pdir
    )
    assert session.error is None
    assert ok
    status, message = session.task_results["warrant"]
    assert status == "claimed"
    assert "已核对领取 1 项" in message
    assert device.inputs == [point]
    assert any(kind == "warrant" and data["tabs"] == ["day"] for kind, data in events)
    with pytest.raises(Manual, match="未授权全部纪事"):
        warrant.collect_all(runner, page)
    assert device.inputs == [point]


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("button", ["present", "missing", "duplicate", "wrong_place"])
def test_bulk_never_scans_rows_or_resubmits_a_still_visible_button(tmp_path, pc, button):
    pdir = _pipeline_dir(tmp_path)
    graph = load_pipeline_graph(pdir)
    page = _pc_warrant_log() if pc else log_page()
    if not pc:
        page.hits.append(icon("warrant_close", 1185, 42))
    page.active_warrant = ""
    # The XP header is partially obscured. A row still has a 领取 button.
    page.hits[:] = [h for h in page.hits if not h.text.startswith("本周经验")]
    point = (942, 658) if pc else (818, 664)
    if button != "missing":
        page.hits.append(hit("一键收取", *(point if button != "wrong_place" else (1144, 656))))
    if button == "duplicate":
        page.hits.append(hit("一键收取", *point))
    device = Replay(page)
    device.is_pc = pc
    runner, events = _make_runner(
        device, serial="pc-cn-test" if pc else "127.0.0.1:5555",
        options={"warrant_tabs": list(warrant.TABS), "claim_warrant": True},
        lock_root=tmp_path,
    )
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["warrant"]}, root=tmp_path)
    session.queue = ["enter", "warrant"]
    _, override = compile_request(session, graph)
    ok, session = execute_graph(
        session, "Warrant_Start", {k: v for k, v in override.items() if k in graph},
        _build_registry(), pipeline_dir=pdir,
    )
    assert ok and session.error is None
    assert session.task_results["warrant"][0] == ("clicked" if button == "present" else "empty")
    assert device.inputs == ([point] if button == "present" else [])
    assert not any(kind in ("free_receipt", "warrant") for kind, _ in events)


def _log_with_book(tab="day", x=100):
    page = warrant_frame(tab)
    page.hits.append(icon("warrant_close", 1185, 42))
    if x is not None:
        page.hits.append(icon("warrant_book", x, 126))
    return page


@pytest.mark.parametrize("delayed_receipt", [False, True])
def test_collect_then_switch_to_levels_after_highlight_and_button_flicker(tmp_path, delayed_receipt):
    class ClaimDevice(RailDevice):
        def tap(self, x, y):
            if delayed_receipt and (x, y) == (818, 664):
                self.inputs.append((x, y))
                self.frames = [View(BASE, [], dark=True), _award_popup()]
            elif (x, y) == ((640, 664) if delayed_receipt else (818, 664)):
                self.inputs.append((x, y))
                popup_check = [] if delayed_receipt else [_log_with_book("")]
                self.frames = [
                    *popup_check,
                    _log_with_book(""),  # the highlight hasn't reappeared yet
                    _log_with_book("day"),
                    _log_with_book("day", None),
                    _log_with_book("day", 103),
                    _log_with_book("day", 104),
                ]
            elif (x, y) == (104, 126):
                self.inputs.append((x, y))
                self.frames = [book_view()]
            else:
                super().tap(x, y)

    device = ClaimDevice(tmp_path)
    page = _log_with_book()
    page.hits.append(hit("一键收取", 818, 664))
    device.frames = [page]
    runner, _ = _make_runner(
        device, options={"claim_warrant": True, "claim_levels": True, "warrant_tabs": list(warrant.TABS)}
    )
    runner.task = "warrant"
    assert warrant.collect_all(runner, page).claimed == 1
    assert rail.run(runner, root=tmp_path)
    close = [(640, 664)] if delayed_receipt else []
    assert device.inputs == [(818, 664), *close, (104, 126), rail.CLAIM, (779, 654)]


@pytest.mark.parametrize("change", ["other_tab", "missing", "overlay", "other_page"])
def test_switch_to_book_rejects_unsafe_or_persistently_unreadable_frames(change):
    fresh = _log_with_book()
    if change == "other_tab":
        fresh.active_warrant = "week"
    elif change == "missing":
        fresh.active_warrant = ""
    elif change == "overlay":
        fresh.hits.append(hit("确认", 750, 450))
    else:
        fresh = book_view()
    device = Replay(fresh)
    runner, _ = _make_runner(device)
    runner.task = "warrant"
    with pytest.raises(Manual):
        runner.press(_log_with_book(), "warrant_book", "行录")
    assert not device.inputs
    assert device.now < 2


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("gap", ["none", "black", "loading", "old", "old2", "old3", "title"])
def test_bulk_claim_shortcut_dismisses_award_outside_lock(tmp_path, pc, gap):
    pdir = _pipeline_dir(tmp_path)
    registry = _build_registry()
    graph = load_pipeline_graph(pdir)

    claim = (937, 658) if pc else (818, 664)

    def bulk_log(with_button=True):
        page = (_pc_warrant_log if pc else log_page)(claimed=(0, 1) if not with_button else ())
        if not pc:
            page.hits.append(icon("warrant_close", 1185, 42))
        if with_button:
            page.hits.append(hit("一键收取", *claim))
        return page

    class BulkDevice(Replay):
        def __init__(self):
            super().__init__(bulk_log(True))
            self.is_pc = pc

        def tap(self, x, y):
            super().tap(x, y)
            if (x, y) == claim:
                award = _award_popup(pc=pc)
                before = {
                    "none": [],
                    "black": [View(BASE, [], dark=True, pc=pc)],
                    "loading": [View(BASE, [], transition=True, pc=pc)],
                    "old": [bulk_log(True)],
                    "old2": [bulk_log(True)] * 2,
                    "old3": [bulk_log(True)] * 3,
                    "title": [View(BASE, award.hits[:1], pc=pc)],
                }[gap]
                self.frames = [*before, award, _award_popup(pc=pc, x=643)]
            elif (x, y) == (643, 664):
                self.frames = [bulk_log(False)]
            else:
                raise AssertionError(f"unexpected bulk tap: {(x, y)}")

    device = BulkDevice()
    runner, events = _make_runner(
        device,
        serial="pc-cn-test" if pc else "127.0.0.1:5555",
        options={
            "warrant_tabs": ["day", "week", "season"],
            "claim_warrant": True,
        },
        lock_root=tmp_path,
    )
    session = PipelineSession(
        runner=runner,
        request={"op": "run", "tasks": ["warrant"]},
        root=tmp_path,
    )
    session.queue = ["enter", "warrant"]
    _entry, override = compile_request(session, graph)
    override = {k: v for k, v in override.items() if k in graph}

    ok, session = execute_graph(
        session, "Warrant_Start", override, registry, pipeline_dir=pdir
    )
    assert session.error is None
    assert ok
    status, message = session.task_results["warrant"]
    assert status == "clicked"
    assert "已点击纪事一键收取" in message
    assert device.inputs == [claim, (643, 664)]
    kinds = [kind for kind, _ in events]
    assert "free_receipt" not in kinds
    assert "warrant" not in kinds


@pytest.mark.parametrize("pc", [False, True])
def test_unchanged_chronicle_after_bulk_claim_never_repeats_input(pc):
    page = _pc_warrant_log() if pc else _log_with_book()
    claim = (937, 658) if pc else (818, 664)
    page.hits.append(hit("一键收取", *claim))
    device = Replay(page)
    device.is_pc = pc
    runner, _ = _make_runner(device)
    rail.click_once(runner, "纪事", claim)
    assert device.inputs == [claim]
    assert device.now < 2.2


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("change", ["page", "charge", "receipt"])
def test_delayed_popup_never_taps_through_a_changed_page(pc, change):
    popup = _award_popup(pc=pc)
    if change == "page":
        changed = _pc_warrant_log() if pc else _log_with_book()
    elif change == "charge":
        changed = View(BASE, [hit("花费60晶体", 640, 360)], pc=pc)
    else:
        changed = reward()
        changed.pc = pc
    device = Replay(View(BASE, [], dark=True, pc=pc), popup, changed, popup, popup)
    device.is_pc = pc
    runner, _ = _make_runner(device)
    claim = (937, 658) if pc else (818, 664)
    with pytest.raises(Manual):
        rail.click_once(runner, "纪事", claim)
    assert device.inputs == [claim]


# ---------------------------------------------------------------------------
# 4. Level rewards (one or two cards, without opening item details)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("pair", [False, True])
def test_warrant_level_rewards_end_to_end_and_idempotent(tmp_path, pair):
    pdir = _pipeline_dir(tmp_path)
    registry = _build_registry()
    graph = load_pipeline_graph(pdir)

    device = RailDevice(tmp_path, pair=pair)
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
    _entry, override = compile_request(session, graph)
    override = {k: v for k, v in override.items() if k in graph}

    ok, session = execute_graph(
        session, "Warrant_Start", override, registry, pipeline_dir=pdir
    )
    assert session.error is None
    assert ok
    status, message = session.task_results["warrant"]
    assert status == "clicked"
    assert "已点击等级奖励一键收取" in message

    row = device.book.latest("level")
    assert row["state"] == "complete" and row["submitted"]
    assert not {"receipt", "after", "drops", "owned", "icons"}.intersection(row)
    assert len(device.inputs) == 2 and device.inputs[-1] == (779, 654)

    # Second execution sees empty rail and sends zero additional taps.
    taps_after_first = list(device.inputs)
    runner2, _ = _make_runner(
        device,
        serial="test",
        options={"claim_levels": True, "warrant_tabs": []},
        lock_root=tmp_path,
    )
    session2 = PipelineSession(
        runner=runner2,
        request={"op": "run", "tasks": ["warrant"]},
        root=tmp_path,
    )
    session2.queue = ["enter", "warrant"]
    _entry2, override2 = compile_request(session2, graph)
    ok2, session2 = execute_graph(
        session2, "Warrant_Start", override2, registry, pipeline_dir=pdir
    )
    assert ok2
    assert session2.error is None
    status2, message2 = session2.task_results["warrant"]
    assert status2 == "empty"
    assert "暂无等级奖励" in message2
    assert device.inputs == taps_after_first


# ---------------------------------------------------------------------------
# 5. Roam + Warrant flow (Android + PC)
# ---------------------------------------------------------------------------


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
    from tests.test_msa import training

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


# ---------------------------------------------------------------------------
# 6. Reusable subgraphs: Warrant_ScanDay & Warrant_ResumeLevel
# ---------------------------------------------------------------------------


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
