"""Warrant inspection, collection guards, chronicle and level rewards."""

from __future__ import annotations

import pytest

from msa import pc_warrant, warrant
from msa import warrant_rewards as rail
from msa.flow import Manual
from msa.pipeline import (
    PipelineSession,
    compile_request,
    execute_graph,
    load_pipeline_graph,
    reachable_nodes,
    validate_pipeline_graph,
)
from msa.screens import BASE
from msa.vision import View
from tests.msa_replay import Replay, hit, warrant_frame
from tests.pipeline_warrant_replay import (
    _android_home,
    _award_popup,
    _build_registry,
    _make_runner,
    _pc_home,
    _pc_warrant_log,
    _pipeline_dir,
)
from tests.test_chronicle import log_page
from tests.test_level_rewards import RailDevice, book_view, icon, reward

# Static validation & check-only commit unreachability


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
        "Warrant_ScanDay",
    ):
        assert entry in graph
    for removed in ("Warrant_CheckOnly", "Warrant_TabLoop", "Warrant_ProcessTab", "Warrant_ResumeLevel"):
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
        "Roam_Start",
        "Roam_ClaimStep",
    ):
        assert commit_node not in reached


# Check-only execution + PC vs Android convergence at Warrant_Ready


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
    assert "已检查 0 项纪事" not in message
    warrant_events = [data for kind, data in events if kind == "warrant"]
    assert len(warrant_events) == 1
    assert warrant_events[0]["level"] == "5"


# Chronicle claim (authorized rows and bulk shortcut) & lock safety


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


def test_pc_bulk_recovers_missing_leading_stroke_before_clicking_once():
    first = _pc_warrant_log()
    first.hits.append(hit("一键收取", 942, 658, .965))
    latest = _pc_warrant_log()
    latest.hits.append(hit("键收取", 943, 658, .999))
    crops = {(896, 643, 82, 30): "一键收取", (901, 646, 72, 24): "一键收取"}
    pc_warrant.read_collect(latest, crops.get)
    device = Replay(_pc_warrant_log(), first, latest, _pc_warrant_log())
    device.is_pc = True
    runner, _ = _make_runner(device, options={"warrant_tabs": list(warrant.TABS), "claim_warrant": True})
    runner.task = "warrant"
    assert warrant.collect_all(runner, first).claimed == 1
    assert device.inputs == [(943, 658)]


@pytest.mark.parametrize("issue", ["duplicate", "misplaced", "purchase", "missing"])
def test_pc_partial_collect_needs_a_unique_label_and_two_complete_crops(issue):
    page = _pc_warrant_log()
    page.hits.append(hit("键收取", 1144 if issue == "misplaced" else 943, 658))
    if issue == "duplicate":
        page.hits.append(hit("键收取", 942, 658))
    second = {"purchase": "一键购买", "missing": ""}.get(issue, "一键收取")
    pc_warrant.read_collect(page, {(896, 643, 82, 30): "一键收取", (901, 646, 72, 24): second}.get)
    assert not any(h.text == "一键收取" for h in page.hits)


@pytest.mark.parametrize("reason", ["flicker", "daily", "charge", "submitted", "loading"])
def test_only_unsubmitted_free_shortcut_can_be_skipped_on_a_ready_page(reason):
    button, gap = _pc_warrant_log(), _pc_warrant_log()
    button.hits.append(hit("一键收取", 942, 658))
    last = _pc_warrant_log()
    if reason == "charge":
        last.hits.append(hit("购买", 640, 360))
    if reason == "loading":
        last = View(BASE, [], dark=True, pc=True)
    device = Replay(gap, button, gap, button, last)
    device.is_pc = True
    runner, _ = _make_runner(device, options={"warrant_tabs": list(warrant.TABS), "claim_warrant": True})
    runner.task = "warrant"
    runner.daily_stage = "day" if reason == "daily" else None
    runner.claim_started = reason == "submitted"
    if reason == "flicker":
        result = warrant.collect_all(runner, button)
        assert result.bulk_skipped and not result.claimed
    else:
        with pytest.raises(Manual):
            warrant.collect_all(runner, button)
    assert not device.inputs


@pytest.mark.parametrize("pc,button", [
    *((pc, state) for pc in (False, True) for state in ("present", "missing", "duplicate", "wrong_place")),
    (True, "flicker"),
])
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
    device = Replay(*([page, _pc_warrant_log()] * 8)) if button == "flicker" else Replay(page)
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
    assert session.task_results["warrant"][0] == {"present": "clicked", "flicker": "skip"}.get(button, "empty")
    assert session.overall_result == "done"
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


# Level rewards (one or two cards, without opening item details)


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
