"""Daily graph isolation, check-only reachability and the full task queue."""

from __future__ import annotations

import pytest

from msa import screens
from msa.flow import TaskOptions, Timing
from msa.pipeline import (
    PipelineSession,
    compile_request,
    load_pipeline_graph,
    reachable_nodes,
    run_pipeline,
    validate_pipeline_graph,
)
from msa.vision import Hit, View
from tests.pipeline_daily_replay import (
    _daily_registry,
    _make_runner,
    _prepare_daily_pipeline_dir,
    activity_view,
    estate_board,
    hit,
    mail_view,
    page,
)


def test_daily_pipeline_static_validation_and_platform_isolation(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path, with_stub_enter=False)
    graph = load_pipeline_graph(pdir)
    reg = _daily_registry()
    assert validate_pipeline_graph(graph, reg) == []
    for entry in ("Mail_Start", "Sign_Start", "Estate_Start"):
        assert entry in graph
    for done in ("Mail_Done", "Sign_Done", "Estate_Done"):
        assert graph[done]["next"] == ["Run_End"]


def test_check_only_pruning_makes_all_daily_commit_nodes_unreachable(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path, with_stub_enter=True)
    graph = load_pipeline_graph(pdir)

    # Mail check-only
    runner, _, _, _ = _make_runner([mail_view()], options=TaskOptions(claim_mail=False))
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["mail"]})
    entry, override = compile_request(session, graph)
    reached = reachable_nodes(graph, entry, override)
    assert "Mail_Read" in reached
    assert "Mail_Available_CheckOnly" in reached
    assert "Mail_Done" in reached
    assert "Mail_Available" not in reached
    assert "Mail_Claim" not in reached
    assert "Mail_WaitSettled" not in reached

    # Sign check-only
    runner, _, _, _ = _make_runner([activity_view("十四日推演")], options=TaskOptions(claim_sign=False, check_sign=True))
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["sign"]})
    entry, override = compile_request(session, graph)
    reached = reachable_nodes(graph, entry, override)
    assert "Sign_Ready" in reached
    assert "Sign_CheckOnly" in reached
    assert "Sign_Done" in reached
    assert "Sign_EventLoop" not in reached
    assert "Sign_ClaimEvent" not in reached
    assert "Sign_WaitSettled" not in reached

    # Estate check-only
    runner, _, _, _ = _make_runner([estate_board()], options=TaskOptions(claim_estate=False))
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["estate"]})
    entry, override = compile_request(session, graph)
    reached = reachable_nodes(graph, entry, override)
    assert "Estate_Ready" in reached
    assert "Estate_CheckOnly" in reached
    assert "Estate_Leave" in reached
    assert "Estate_Done" in reached
    assert "Estate_Claim" not in reached


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("pipeline", [False, True])
@pytest.mark.parametrize("scenario", ["mail", "sign", "showcase"])
def test_settled_time_excludes_partial_receipts_and_showcases(tmp_path, pc, pipeline, scenario):
    task = "mail" if scenario == "mail" else "sign"
    if task == "mail":
        start, done = mail_view(pc=pc), mail_view(empty=True, pc=pc)
        claim = start.single("mail_all").point
    else:
        start = activity_view("十四日推演", "已领取", "明日可领", pc=pc)
        done = activity_view("十四日推演", "已领取", "明日可领", pc=pc)
        claim = (1065, 385)
        start.hits.append(hit("待领取", *claim))
        done.hits.append(hit("已领取", *claim))

    award = page("获得奖励", "点击空白处关闭", pc=pc)
    if scenario == "showcase":
        showcase = View(screens.BASE, [
            hit("馨西亚二世", 187, 278), hit("千金", 128, 252),
            hit("证人", 134, 344), hit("点击空白处继续", 646, 654),
        ], pc=pc)
        # Closing the showcase crosses the 2.5 s boundary of the old card.
        pending = [done] * 4 + [showcase, showcase]
    else:
        # Poll every 500 ms. At 3 s (mail) or 2.5 s (sign), the first frame
        # back on the card must start a fresh observation window.
        ticks = 6 if task == "mail" else 5
        pending = [done] + [page("获得奖励", pc=pc)] * (ticks - 1) + [done, award, award]

    def on_input(action, dev):
        if action == ("tap", *claim):
            dev.frames = pending
        elif action == ("tap", 646, 654):
            dev.frames = [done, award, award]
        else:
            dev.frames = [done]

    runner, device, _, _ = _make_runner(
        [start], is_pc=pc, on_input=on_input,
        timing=Timing(page_seconds=10, poll_ms=500, post_tap_ms=650),
        options=TaskOptions(events=("fortnight",), claim_sign=True, claim_mail=True),
    )
    if pipeline:
        status = run_pipeline(runner, {"op": "run", "tasks": [task]}, root=tmp_path)
    else:
        runner.task = task
        status, _ = runner.mail() if task == "mail" else runner.sign()
    assert status == "done"
    show = [(646, 654)] if scenario == "showcase" else []
    assert device.inputs == [claim, *show, award.single("dismiss").point]


@pytest.mark.parametrize("check_sign", [False, True])
def test_sign_respects_confirmed_signs_and_full_daily_queue_returns_home(tmp_path, check_sign):
    pdir = _prepare_daily_pipeline_dir(tmp_path)

    # 1. runner.confirmed_signs skips already-confirmed event
    opening_done = activity_view("开幕签到", "今日已领取")
    runner_c, dev_c, events_c, _ = _make_runner(
        [opening_done],
        options=TaskOptions(events=("fortnight", "opening"), claim_sign=True),
    )
    runner_c.confirmed_signs.append("fortnight")
    assert (
        run_pipeline(
            runner_c,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev_c.inputs == []
    assert events_c[-1] == (
        "task",
        {"task": "sign", "status": "done", "message": "已检查十四日推演、开幕签到，领取 1 项"},
    )

    # 2. Full queue ["mail", "sign", "estate"] with return_home between tasks (index > 1)
    inbox_empty = mail_view(empty=True)
    home_menu = View(
        screens.BASE,
        [
            Hit("城中大事", (93, 265, 65, 60), 1.0, "events"),
            Hit("关闭", (1163, 19, 45, 46), 1.0, "close"),
            hit("待办事项", 304, 314),
            hit("地产", 970, 414),
        ],
    )
    sign_done = activity_view("开幕签到", "今日已领取")
    sign_done.hits.append(Hit("关闭", (1165, 32, 40, 20), 1.0, "close"))
    estate_cool = estate_board(ready=False)

    def on_queue(action, dev):
        if action == ("back",):
            dev.frames = [home_menu]
        elif action == ("tap", 125, 295):
            dev.frames = [sign_done]
        elif action == ("tap", 1185, 42):
            dev.frames = [home_menu]
        elif action == ("tap", 970, 414):
            dev.frames = [estate_cool]

    runner_q, dev_q, events_q, _ = _make_runner(
        [inbox_empty],
        serial="emu-queue",
        options=TaskOptions(
            claim_mail=False,
            claim_sign=False,
            check_sign=check_sign,
            events=("opening",),
            claim_estate=False,
        ),
        on_input=on_queue,
    )
    assert (
        run_pipeline(
            runner_q,
            {"op": "run", "tasks": ["mail", "sign", "estate"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    # mail (empty) -> return_home (back) -> open sign (125, 295) -> sign (empty)
    # -> return_home (close 1185, 42) -> open estate (970, 414) -> estate (empty)
    sign_actions = [(125, 295), (1185, 42)] if check_sign else []
    assert dev_q.inputs == ["back", *sign_actions, (970, 414)]
    if not check_sign:
        assert not any(k == "task" and d["task"] == "sign" for k, d in events_q)
    done_tasks = [
        (d["task"], d["status"])
        for k, d in events_q
        if k == "task" and d["status"] != "running"
    ]
    assert done_tasks == [
        ("enter", "done"),
        ("mail", "empty"),
        *([("sign", "empty")] if check_sign else []),
        ("estate", "empty"),
    ]
