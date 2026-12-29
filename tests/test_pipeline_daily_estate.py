"""Estate income, assistance, cooldowns and reconciliation on Android and PC."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from msa import estate as estate_mod
from msa import pc_ui, screens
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
    mail_view,
    pc_city_view,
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


def test_android_estate_checks_late_and_wrapped_reminder_once():
    first = estate_board(ready=False)
    hint = estate_board(ready=False)
    hint.hits.append(hit("协助完成，可领取奖励", 1040, 130))
    wrapped = estate_board(ready=False)
    wrapped.hits.extend([Hit("协助完成，可领取奖", (973, 109, 152, 19)), Hit("励", (972, 132, 18, 18))])
    report = View(screens.BASE, [
        hit("协助报告", 640, 190), hit("关闭", 428, 664), hit("一键协助", 854, 664)
    ])
    done = estate_board(ready=False)
    done.hits.append(hit("3/3", 1180, 162))
    runner, dev, _, _ = _make_runner([hint, first, hint, wrapped, report, report, done])
    runner.task = "estate"
    assert estate_mod.assist(runner, first) is done
    assert dev.inputs == [(1179, 130), (854, 664)]


@pytest.mark.parametrize("pc", [False, True])
def test_estate_paid_assistance_above_income_is_not_a_board(pc):
    frame = pc_estate_board() if pc else estate_board()
    frame.hits.extend([
        hit("协助报告", 640, 166 if pc else 190),
        hit("关闭", 450 if pc else 428, 655 if pc else 664),
        hit("一键协助", 830 if pc else 854, 655 if pc else 664),
        hit("消耗100", 640, 411),
    ])
    assert frame.scene != "estate" and not screens.income(frame)
    runner, dev, _, _ = _make_runner([frame], is_pc=pc)
    runner.task = "estate"
    with pytest.raises(Manual):
        estate_mod.assist(runner, frame)
    assert not dev.inputs


def test_estate_android_no_retry_no_archive_on_unconfirmed_tap(tmp_path):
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

    def on_submit(action, dev):
        assert action == ("tap", 301, 119)
        dev.frames = [estate_earning(i) for i in range(6)]

    runner_r, dev_r, _, _ = _make_runner(
        [estate_earning(0)],
        serial="emu-retry",
        options=TaskOptions(claim_estate=True),
        on_input=on_submit,
    )
    assert (
        run_pipeline(
            runner_r,
            {"op": "run", "tasks": ["estate"]},
            root=root2,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "manual"
    )
    assert dev_r.inputs == [(301, 119)]
    history = [json.loads(line) for line in book.path.read_text("utf-8").splitlines()]
    assert [r for r in history if r["id"] == old_row["id"]][-1] == old_row
    latest = book.latest("estate")
    assert latest["state"] == "pending" and latest["id"] != old_row["id"]


@pytest.mark.parametrize("wallet", [3, 4])
def test_pc_estate_recovers_short_wallet_only_with_matching_crops(wallet):
    def board(first, second, *extra):
        view = pc_estate_board(bonds=59, coins=8674)
        del view.hits[wallet]
        view.hits.extend(extra)
        fields = iter((first, second))
        pc_ui.estate_fields(view, lambda box: next(fields) if box[1] < 32 else "")
        return view

    x = 1008 if wallet == 3 else 1105
    conflict = board("5", "5", hit("59", x, 40), hit("5", x + 2, 39))
    assert screens.income(conflict) is None
    miss = board("5", "59")
    assert screens.income(miss) is None
    latest = board("0", "0")
    runner, dev, _, _ = _make_runner([miss, board("5", "5"), latest], is_pc=True)
    status, note = estate_mod.inspect_board(runner, board("6", "6"))
    assert status == "available" and screens.income(latest).summary in note
    assert not dev.inputs


@pytest.mark.parametrize("raw,score,second,valid", [
    ("3.674", .89, "8,674", True), ("3.674", .82, "3,674", False),
    ("3.674", .95, "8,674", False), ("674", .99, "8,674", True),
    ("674", .99, "", False), ("675", .99, "8,674", False),
])
def test_pc_estate_rechecks_faint_grouped_balance(raw, score, second, valid):
    view = pc_estate_board(bonds=5)
    view.hits[4] = Hit(raw, (1094, 35, 28, 11), score)
    pc_ui.estate_fields(view, lambda box: ("8,674" if box[1] == 28 else second) if box[1] < 32 else "")
    info = screens.income(view)
    assert (info.coins if info else None) == (8674 if valid else None)


@pytest.mark.parametrize("raw,second,valid", [
    ("5.724", "5,724", True), ("724", "5，724", True),
    ("724", "", False), ("4.724", "5,724", False), ("724", "5,728", False),
])
def test_pc_estate_uses_inside_crops_on_a_translucent_board(raw, second, valid):
    view = pc_estate_board(bonds=5, coins=8674)
    view.hits[7] = Hit(raw, (236, 97, 42, 14), .98)
    del view.hits[3]

    def read(box):
        x, y, w, h = box
        if x > 960:
            return "5" if y >= 28 and y + h <= 53 and w >= 66 else ""
        if y < 90 or y + h > 115:
            return ""
        return "5.724" if y > 90 else second

    pc_ui.estate_fields(view, read)
    info = screens.income(view)
    assert (info.production if info else None) == ((10171, 5724) if valid else None)


def test_pc_estate_wide_wallet_shifts_left_without_merging_or_reusing_readings():
    def board(x, amount):
        view = pc_estate_board(coins=244_548)
        view.hits[3] = hit(f"{amount:,}", x, 39)
        return view

    first = board(995, 1_046_322)
    missing = board(955, 1_046_322)
    recovered = board(981, 1_046_316)
    latest = board(982, 1_046_236)
    runner, dev, _, _ = _make_runner([missing, recovered, latest], is_pc=True)
    status, note = estate_mod.inspect_board(runner, first)
    assert status == "available" and "1,046,236" in note and "244,548" in note
    assert not dev.inputs

    ambiguous = board(981, 1_046_316)
    ambiguous.hits.append(hit("1,046,236", 1008, 40))
    assert not screens.income(ambiguous)
    runner, dev, _, _ = _make_runner([board(982, 46_316)], is_pc=True)
    with pytest.raises(Manual, match="余额读数跳变"):
        estate_mod.inspect_board(runner, recovered)
    assert not dev.inputs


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


def test_pc_estate_can_leave_a_verified_board_without_reading_money():
    partial = pc_estate_board()
    del partial.hits[3:5]
    assert partial.scene == "estate" and screens.income(partial) is None
    runner, dev, _, _ = _make_runner([partial, pc_city_view()], is_pc=True)
    estate_mod.leave(runner, partial)
    assert dev.inputs == ["back"]


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("gap", ["black", "unknown", "world_loading"])
@pytest.mark.parametrize("entry", ["leave", "pipeline"])
def test_estate_exit_requires_a_new_pair_after_a_gap(tmp_path, pc, gap, entry):
    make_board = pc_estate_board if pc else estate_board
    board, first, latest = [make_board(ready=False) for _ in range(3)]
    if not pc:
        for frame, x in zip((board, first, latest), (1185, 1186, 1190)):
            frame.hits.append(hit("关闭", x, 42, icon="close"))
    missing = View(screens.BASE, [], pc=pc, dark=gap == "black", transition=gap == "world_loading")
    assert missing.scene == gap
    city = pc_city_view() if pc else View(screens.BASE, [hit("菜单", 1188, 47, icon="menu")])
    submitted = []
    runner, dev, _, _ = _make_runner(
        [missing, first, latest, latest, city], is_pc=pc,
        serial="pc-cn-estate" if pc else "emu-estate",
        on_input=lambda action, device: submitted.append(device.captures),
    )
    runner.task = "estate"
    if entry == "pipeline":
        session = PipelineSession(
            runner=runner, request={"op": "run", "tasks": ["estate", "mail"]}, root=tmp_path,
        )
        session.queue = ["enter", "estate", "mail"]
        session.current_index = 1
        session.current_task = "estate"
        session.scratch["estate.result"] = ("empty", "收益冷却中")
        ok, session = execute_graph(
            session, "Estate_Leave", {}, _daily_registry(),
            pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
        )
        assert ok and session.error is None
        assert session.task_results["estate"][0] == "empty"
    else:
        estate_mod.leave(runner, board)
    assert submitted == [3]  # two fresh boards after missing the header
    assert dev.inputs == (["back"] if pc else [(1190, 42)])
    assert dev.captures == 5  # the old board lingered after the one exit action


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("change", ["page", "overlay", "never_stable"])
def test_estate_exit_rejects_a_changed_or_unstable_board(pc, change):
    board = (pc_estate_board if pc else estate_board)(ready=False)
    missing = View(screens.BASE, [], pc=pc)
    if change == "page":
        frames = [missing, mail_view(pc=pc), board, board]
    elif change == "overlay":
        overlay = View(screens.BASE, [*board.hits, hit("是否购买", 640, 350)], pc=pc)
        frames = [missing, overlay, board, board]
    else:
        frames = [missing, board] * 4
    runner, dev, _, _ = _make_runner(frames, is_pc=pc)
    with pytest.raises(Manual):
        estate_mod.leave(runner, board)
    assert not dev.inputs and dev.captures <= 5


def test_estate_exit_does_not_substitute_a_fixed_point_for_a_missing_icon():
    board = estate_board(ready=False)
    board.hits.append(hit("关闭", 1187, 45, icon="close"))
    runner, dev, _, _ = _make_runner([estate_board(ready=False)])
    with pytest.raises(Manual):
        estate_mod.leave(runner, board)
    assert not dev.inputs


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
