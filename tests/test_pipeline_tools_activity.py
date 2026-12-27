"""Activity graph reachability, review, coffee and gift execution."""

from __future__ import annotations

import pytest

from msa import coffee, estate, orders, screens, warrant_rewards
from msa.ledger import Ledger
from msa.pipeline import (
    load_pipeline_graph,
    reachable_nodes,
    run_pipeline,
    validate_pipeline_graph,
)
from msa.viewport import BASE
from msa.vision import View
from tests.pipeline_tools_replay import (
    _REGISTRY,
    GIFT_TASK,
    _build_registry,
    _coffee_beans_view,
    _coffee_menu_view,
    _coffee_result_view,
    _gift_selected_view,
    _h,
    _home_view,
    _make_runner,
    prepare_pipeline_dir,
)

pipeline_dir = pytest.fixture(scope="module")(prepare_pipeline_dir)


# Static Validation & Reachability


def test_static_validation_all_four_json_files(pipeline_dir):
    registry = _build_registry()
    graph = load_pipeline_graph(pipeline_dir)
    assert validate_pipeline_graph(graph, registry) == []

    # Verify required milestone nodes exist and are reachable from each entry.
    assert {
        "Practice_Lesson_Start",
        "Practice_Lesson_Check",
        "Practice_Lesson_Run",
        "Practice_Lesson_Verify",
        "Practice_Lesson_Done",
        "Run_End",
    } <= reachable_nodes(graph, "Practice_Lesson_Start")

    assert {
        "Growth_Start",
        "Growth_VerifyPage",
        "Growth_RewindTop",
        "Growth_ScanPages",
        "Growth_EmitResult",
        "Run_End",
    } <= reachable_nodes(graph, "Growth_Start")

    assert {
        "Locate_Start",
        "Locate_Validate",
        "Locate_OpenWarrant",
        "Locate_FindTarget",
        "Locate_WaitGoal",
        "Locate_Done",
        "Run_End",
    } <= reachable_nodes(graph, "Locate_Start")

    assert {
        "Activity_Review_Start",
        "Activity_Review_Validate",
        "Activity_Review_Estate",
        "Activity_Review_Refill",
        "Activity_Review_Battle",
        "Activity_Review_Level",
        "Activity_Review_Warrant",
        "Activity_Review_Done",
        "Run_End",
    } <= reachable_nodes(graph, "Activity_Review_Start")

    assert {
        "Activity_Start",
        "Activity_Validate",
        "Activity_Gift_Preview",
        "Activity_Gift_Execute",
        "Activity_Gift_Check",
        "Activity_Coffee_Preview",
        "Activity_Coffee_Execute",
        "Activity_Coffee_Check",
        "Activity_Done",
        "Run_End",
    } <= reachable_nodes(graph, "Activity_Start")


# Activity_Review_Start


@pytest.mark.parametrize(
    "kind,task",
    [
        ("estate", screens.ESTATE),
        ("refill", screens.REFILL),
        ("warrant", {"tab": "warrant", "name": "纪事领取", "progress": ""}),
    ],
)
def test_activity_review_archive_forbidden_on_non_archivable_tabs(
    pipeline_dir, tmp_path, kind, task
):
    book = Ledger("emu-1", lambda *a, **kw: None, tmp_path)
    plan = book.preview(kind, task, {"v": 1}, f"{kind} preview", {})
    pending = book.save(plan, "pending", "submitted")

    runner, device, events = _make_runner([_home_view()], serial="emu-1")
    status = run_pipeline(
        runner,
        {
            "op": "activity",
            "serial": "emu-1",
            "mode": "archive",
            "mission": task,
            "token": pending["id"],
        },
        root=tmp_path,
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "manual"
    assert device.captures == 0
    assert events[-1] == ("error", {"message": "请先核对上次结果，未归档"})
    assert book.latest(kind)["state"] == "pending"


def test_activity_review_archive_allowed_on_battle(pipeline_dir, tmp_path):
    book = Ledger("emu-1", lambda *a, **kw: None, tmp_path)
    plan = book.preview("battle", screens.BATTLE, {"energy": 120}, "battle", {})
    unmatched = book.save(
        plan, "complete", "unmatched", claim=True, matched=False
    )

    runner, device, events = _make_runner([_home_view()], serial="emu-1")
    status = run_pipeline(
        runner,
        {
            "op": "activity",
            "serial": "emu-1",
            "mode": "archive",
            "mission": screens.BATTLE,
            "token": unmatched["id"],
        },
        root=tmp_path,
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "done"
    assert device.captures == 0
    assert book.latest("battle")["state"] == "expired"
    assert any(kind == "action" and fields["item"]["state"] == "expired" for kind, fields in events)


def test_activity_review_archive_allowed_on_level(pipeline_dir, tmp_path, monkeypatch):
    book = Ledger("emu-1", lambda *a, **kw: None, tmp_path)
    plan = book.preview(
        "level",
        warrant_rewards.TASK,
        {"level": 5, "xp": "600/1000"},
        "level claim",
        {"claim_levels": True},
    )
    pending = book.save(plan, "pending", "submitted")

    class _FakeStatus:
        def balances(self):
            return {"level": 6, "xp": "100/1000"}

    monkeypatch.setattr(warrant_rewards, "stable", lambda _runner: _FakeStatus())
    runner, _device, _events = _make_runner([_home_view()], serial="emu-1")
    status = run_pipeline(
        runner,
        {
            "op": "activity",
            "serial": "emu-1",
            "mode": "archive",
            "mission": warrant_rewards.TASK,
            "token": pending["id"],
        },
        root=tmp_path,
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "done"
    assert book.latest("level")["state"] == "expired"


def test_activity_review_check_estate_delegates(pipeline_dir, tmp_path, monkeypatch):
    book = Ledger("emu-1", lambda *a, **kw: None, tmp_path)
    plan = book.preview("estate", screens.ESTATE, {"gold": 100}, "estate", {})
    pending = book.save(plan, "pending", "submitted")

    called = []
    monkeypatch.setattr(
        estate,
        "reconcile",
        lambda _runner, b, row: called.append(row["id"]) or b.save(row, "complete", "ok"),
    )
    runner, _device, _events = _make_runner([_home_view()], serial="emu-1")
    status = run_pipeline(
        runner,
        {
            "op": "activity",
            "serial": "emu-1",
            "mode": "check",
            "mission": screens.ESTATE,
            "token": pending["id"],
        },
        root=tmp_path,
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "done"
    assert called == [pending["id"]]
    assert book.latest("estate")["state"] == "complete"


# Activity_Start (coffee REPLAY, gift guard)


def test_activity_coffee_replay_preview_execute_and_check(
    pipeline_dir, tmp_path, monkeypatch
):
    menu = _coffee_menu_view(balance=300, score=854)
    beans = _coffee_beans_view()
    result_view = _coffee_result_view(balance=300)

    # 1) Preview REPLAY on coffee_menu
    prev_runner, prev_device, _ = _make_runner([menu, menu, menu], serial="emu-1")
    assert (
        run_pipeline(
            prev_runner,
            {
                "op": "activity",
                "serial": "emu-1",
                "mode": "preview",
                "mission": coffee.REPLAY,
                "activityOptions": {"stage": "intro", "reserve": 0},
            },
            root=tmp_path,
            registry=_REGISTRY,
            pipeline_dir=pipeline_dir,
        )
        == "done"
    )
    assert prev_device.taps == []
    book = Ledger("emu-1", lambda *a, **kw: None, tmp_path)
    plan = book.latest("coffee")
    assert plan["state"] == "preview"
    assert plan["replay"] is True

    # 2) Execute REPLAY: runs orders.serve, skips reward claim (357, 663), finishes replay.
    def fake_serve(_runner, submitted, goal, heat=False, *, seconds=None):
        assert goal == 250 and heat is False
        submitted(1, "果香型、小杯", 260)
        return 1

    monkeypatch.setattr(orders, "serve", fake_serve)
    exec_runner, exec_device, _ = _make_runner(
        [
            menu,  # stable 1
            menu,  # stable 2 -> tap 开始制作 (1036, 616)
            beans,  # until coffee_beans
            result_view,  # until coffee_result
            result_view,  # leave stable 1
            result_view,  # leave stable 2 -> tap 跳过并退出 (357, 663)
            menu,  # leave until coffee_menu
            menu,  # finish_replay observe
        ],
        serial="emu-1",
    )
    assert (
        run_pipeline(
            exec_runner,
            {
                "op": "activity",
                "serial": "emu-1",
                "mode": "execute",
                "mission": coffee.REPLAY,
                "token": plan["id"],
            },
            root=tmp_path,
            registry=_REGISTRY,
            pipeline_dir=pipeline_dir,
        )
        == "done"
    )
    assert exec_device.taps == [(1036, 616), (357, 663)]
    assert (922, 663) not in exec_device.taps  # Never tap "领取奖励"
    done_row = book.latest("coffee")
    assert done_row["state"] == "complete"
    assert "260 PT" in done_row["message"]

    # 3) Check interrupted REPLAY (pending) directly on coffee_menu -> read-only reconcile_menu
    plan2 = book.preview(
        "coffee",
        coffee.REPLAY,
        done_row["before"],
        "replay 2",
        {"stage": "intro", "reserve": 0},
        replay=True,
    )
    pending2 = book.save(plan2, "pending", "interrupted")
    chk_runner, chk_device, _ = _make_runner([menu, menu, menu], serial="emu-1")
    assert (
        run_pipeline(
            chk_runner,
            {
                "op": "activity",
                "serial": "emu-1",
                "mode": "check",
                "mission": coffee.REPLAY,
                "token": pending2["id"],
            },
            root=tmp_path,
            registry=_REGISTRY,
            pipeline_dir=pipeline_dir,
        )
        == "done"
    )
    assert chk_device.taps == []
    reconciled = book.latest("coffee")
    assert reconciled["state"] == "complete"
    assert reconciled["settlementSeen"] is False


def test_activity_gift_preview_and_options_mismatch_guard(pipeline_dir, tmp_path):
    gift_view = _gift_selected_view()
    runner, device, _ = _make_runner(
        [gift_view, gift_view, gift_view, gift_view], serial="emu-1"
    )
    assert (
        run_pipeline(
            runner,
            {
                "op": "activity",
                "serial": "emu-1",
                "mode": "preview",
                "mission": GIFT_TASK,
                "activityOptions": {"recipient": "馨西亚二世", "reserve": 0},
            },
            root=tmp_path,
            registry=_REGISTRY,
            pipeline_dir=pipeline_dir,
        )
        == "done"
    )
    assert device.taps == []
    book = Ledger("emu-1", lambda *a, **kw: None, tmp_path)
    plan = book.latest("gift")
    assert plan["state"] == "preview"

    # Changing activityOptions on execute must be rejected before any tap.
    exec_runner, exec_device, events = _make_runner([gift_view], serial="emu-1")
    assert (
        run_pipeline(
            exec_runner,
            {
                "op": "activity",
                "serial": "emu-1",
                "mode": "execute",
                "mission": GIFT_TASK,
                "token": plan["id"],
                "activityOptions": {"recipient": "馨西亚二世", "reserve": 5},
            },
            root=tmp_path,
            registry=_REGISTRY,
            pipeline_dir=pipeline_dir,
        )
        == "manual"
    )
    assert exec_device.taps == []
    assert events[-1] == ("error", {"message": "收礼人或预留数量已变更，请重新预览"})


def _single_activity(pipeline_dir, root, frames, task, options):
    # Standalone commands now inspect the starting page before task-specific reads.
    runner, device, _ = _make_runner([frames[0], *frames])
    outcome = run_pipeline(
        runner,
        {"op": "activity", "mode": "run", "mission": task, "activityOptions": options},
        root=root, registry=_REGISTRY, pipeline_dir=pipeline_dir,
    )
    return outcome, device.taps, Ledger(runner.serial, runner.emit, root)


def test_direct_gift_uses_selected_recipient_once(pipeline_dir, tmp_path):
    task = {"tab": "gift", "name": "赠礼", "progress": ""}
    before = _gift_selected_view()
    after = View(BASE, [
        _h("赠送礼物", 163, 44), _h("默契等级", 1135, 126),
        _h("馨西亚二世", 974, 180), _h("馨西亚二世今日可接受", 1118, 440),
        _h("今日可赠送：10", 1138, 510), _h("1", 1107, 474, "gift_limit"),
        _h("200/500", 1135, 232, "trust"), _h("请选择要赠送的礼物", 1120, 670),
    ])
    outcome, taps, book = _single_activity(
        pipeline_dir, tmp_path, [before] * 3 + [after] * 2, task,
        {"recipient": "馨西亚二世", "reserve": 0},
    )
    assert outcome == "done" and taps == [(1107, 663)]
    assert book.latest("gift")["state"] == "complete"


def test_direct_coffee_skips_paid_reward(pipeline_dir, tmp_path, monkeypatch):
    def serve(_runner, submitted, goal, heat=False, *, seconds=None):
        assert goal == 250 and not heat
        submitted(1, "果香型、小杯", 260)
        return 1

    monkeypatch.setattr(orders, "serve", serve)
    menu = _coffee_menu_view()
    frames = [menu] * 3 + [_coffee_beans_view()] + [_coffee_result_view(balance=300)] * 3 + [menu]
    outcome, taps, book = _single_activity(
        pipeline_dir, tmp_path, frames, coffee.REPLAY, {"stage": "intro", "reserve": 0}
    )
    assert outcome == "done" and taps == [(1036, 616), (357, 663)]
    assert book.latest("coffee")["state"] == "complete"


@pytest.mark.parametrize("after", [20, 21, 22])
def test_direct_coffee_claim_once_at_reserve(pipeline_dir, tmp_path, monkeypatch, after):
    monkeypatch.setattr(orders, "serve", lambda *args, **kwargs: 1)
    frames = ([_coffee_menu_view(24)] * 3 + [_coffee_beans_view()]
              + [_coffee_result_view(24)] * 3 + [_coffee_menu_view(after)] * 3)
    outcome, taps, book = _single_activity(
        pipeline_dir, tmp_path, frames, coffee.REPLAY,
        {"stage": "intro", "reserve": 20, "claimReward": True}
    )
    assert taps == [(1036, 616), (922, 663)]
    row = book.latest("coffee")
    assert row["claimSent"]
    if after in (20, 21):  # One point may regenerate while the receipt is open.
        assert outcome == "done" and row["state"] == "complete" and row["rewardClaimed"]
    else:
        assert outcome != "done" and not row.get("rewardClaimed")


def test_direct_coffee_too_low_skips_before_start(pipeline_dir, tmp_path):
    outcome, taps, book = _single_activity(
        pipeline_dir, tmp_path, [_coffee_menu_view(23)] * 3, coffee.REPLAY,
        {"stage": "intro", "reserve": 20, "claimReward": True}
    )
    assert outcome == "skip" and not taps and not book.latest("coffee")


def test_queued_coffee_under_reserve_is_skipped_without_opening_round(tmp_path):
    runner, device, events = _make_runner([_coffee_menu_view(23)])
    outcome = run_pipeline(
        runner, {"op": "run", "tasks": ["enter", "coffee"],
                 "activities": {"coffee": {"stage": "intro", "reserve": 20, "claimReward": True}}},
        root=tmp_path,
    )
    assert outcome == "done" and device.taps == []
    assert any(k == "task" and e["task"] == "coffee" and e["status"] == "skip" for k, e in events)
