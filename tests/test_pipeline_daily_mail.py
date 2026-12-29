"""Mailbox checks, claim receipts and interrupted reward dialogs on Android and PC."""

from __future__ import annotations

import pytest

from msa import screens
from msa.flow import Manual, TaskOptions
from msa.pipeline import PipelineSession, execute_graph, run_pipeline
from msa.vision import Hit, View
from tests.pipeline_daily_replay import (
    _daily_registry,
    _make_runner,
    _prepare_daily_pipeline_dir,
    hit,
    mail_view,
    page,
    pc_city_view,
    pc_esc_menu_view,
    popup_view,
    reward_view,
)


@pytest.mark.parametrize("claim_mail,expected_msg", [
    (False, "仅检查 · 无待领取附件"),
    (True, "无需领取"),
])
def test_mail_empty_preserves_exact_status_and_message(tmp_path, claim_mail, expected_msg):
    pdir = _prepare_daily_pipeline_dir(tmp_path)
    runner, dev, events, _ = _make_runner(
        [mail_view(empty=True)],
        options=TaskOptions(claim_mail=claim_mail),
    )
    status = run_pipeline(
        runner,
        {"op": "run", "tasks": ["mail"]},
        root=tmp_path,
        registry=_daily_registry(),
        pipeline_dir=pdir,
    )
    assert status == "done"
    assert dev.inputs == []
    assert events[-1] == ("task", {"task": "mail", "status": "empty", "message": expected_msg})


@pytest.mark.parametrize("case", ["recovered", "missing", "available", "duplicate", "charge", "moved"])
def test_pc_empty_mail_rechecks_after_losing_delete_reference(tmp_path, case):
    empty = mail_view(empty=True, pc=True)
    gap = mail_view(pc=True)
    gap.hits.pop(2)  # Missing 删除已读 also prevents the grey-button comparison.
    gap.hits[1] = hit("领取全部", 255, 655)
    if case == "duplicate":
        gap.hits.append(hit("领取全部", 800, 654))
    elif case == "charge":
        gap.hits.append(hit("购买60晶体", 640, 350))
    elif case == "moved":
        gap.hits[1] = hit("领取全部", 800, 654)
    frames = [empty, gap]
    if case == "available":
        frames.append(mail_view(pc=True))
    if case != "missing":
        frames.extend([empty, empty])
    runner, dev, events, _ = _make_runner(frames, is_pc=True, options=TaskOptions(claim_mail=True))
    run_pipeline(
        runner, {"op": "run", "tasks": ["mail"]}, root=tmp_path,
        registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
    )
    result = [e for k, e in events if k == "task" and e["task"] == "mail"][-1]
    assert result["status"] == ("empty" if case == "recovered" else "manual")
    if case == "recovered":
        assert dev.captures == 4
    assert not dev.inputs and not runner.claim_started


def test_mail_available_check_only_never_clicks(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)
    runner, dev, events, _ = _make_runner(
        [mail_view(empty=False)],
        options=TaskOptions(claim_mail=False),
    )
    status = run_pipeline(
        runner,
        {"op": "run", "tasks": ["mail"]},
        root=tmp_path,
        registry=_daily_registry(),
        pipeline_dir=pdir,
    )
    assert status == "done"
    assert dev.inputs == []
    assert events[-1] == (
        "task",
        {"task": "mail", "status": "available", "message": "仅检查 · 发现领取入口，未领取"},
    )


@pytest.mark.parametrize("pc", [True, False])
@pytest.mark.parametrize("bad", ["body", "delete", "duplicate", "missing", "shifted", "disabled"])
def test_mail_rejects_text_outside_the_verified_control_row(bad, pc):
    inbox = mail_view(pc=pc)
    if bad == "body":
        inbox.hits[1] = hit("领取全部", 785, 650)
    elif bad == "delete":
        inbox.hits[1] = hit("领取全部", 101, 654)
    elif bad == "duplicate":
        inbox.hits.append(hit("一键收取", 810, 654))
    elif bad == "missing":
        inbox.hits.pop(0)
    elif bad == "disabled":
        inbox.hits.append(Hit("领取全部不可用", inbox.hits[1].box, 1, "mail_empty"))
    else:
        inbox.hits[2] = hit("删除已读", 101, 578)
    assert not inbox.single("mail_all", bottom=.42)


def test_pc_mail_receipt_on_recorded_control_row_with_synthetic_reward(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)
    ready, empty = mail_view(pc=True), mail_view(empty=True, pc=True)
    award = View(screens.BASE, [
        hit("已获得", 640, 156), hit("10", 640, 445), hit("点击空白区域关闭", 640, 664)
    ], pc=True)

    def transition(action, dev):
        if action == ("tap", 252, 654):
            dev.frames = [empty, award, award, empty]
        elif action == ("tap", 640, 664):
            dev.frames = [empty]

    runner, dev, events, _ = _make_runner(
        [ready], is_pc=True, serial="pc-cn-1",
        options=TaskOptions(claim_mail=True), on_input=transition,
    )
    assert run_pipeline(
        runner, {"op": "run", "tasks": ["mail"]}, root=tmp_path,
        registry=_daily_registry(), pipeline_dir=pdir,
    ) == "done"
    assert dev.inputs == [(252, 654), (640, 664)]
    assert [data for key, data in events if key == "free_receipt"] == [
        {"scope": "mail", "name": "邮件附件", "counts": [10]}
    ]


@pytest.mark.parametrize("gap", [False, True])
def test_mail_claim_with_item_received_emits_free_receipt(tmp_path, gap):
    pdir = _prepare_daily_pipeline_dir(tmp_path)
    inbox_ready = mail_view(empty=False)
    inbox_empty = mail_view(empty=True)
    award = popup_view("10")

    def transition(action, dev):
        if action == ("tap", 338, 661):
            # A half-rendered receipt is not evidence for the final count.
            transient = [popup_view("1"), page(), page()] if gap else []
            dev.frames = [inbox_empty, *transient, award, award, inbox_empty]
        elif action == ("tap", 640, 664):
            dev.frames = [inbox_empty]

    runner, dev, events, _ = _make_runner(
        [inbox_ready],
        options=TaskOptions(claim_mail=True),
        on_input=transition,
    )
    status = run_pipeline(
        runner,
        {"op": "run", "tasks": ["mail"]},
        root=tmp_path,
        registry=_daily_registry(),
        pipeline_dir=pdir,
    )
    assert status == "done"
    assert dev.inputs == [(338, 661), (640, 664)]
    receipts = [data for kind, data in events if kind == "free_receipt"]
    assert receipts == [{"scope": "mail", "name": "邮件附件", "counts": [10]}]
    assert events[-1] == (
        "task",
        {"task": "mail", "status": "done", "message": "已确认奖励提示及邮箱无待领取附件"},
    )


def test_mail_claim_with_reward_dismiss_and_3s_settled_fallback(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)
    inbox_ready = mail_view(empty=False)
    inbox_empty = mail_view(empty=True)

    # Case A: reward popup dismissed
    taps_a = [0]

    def on_reward(action, dev):
        if action[0] == "tap":
            taps_a[0] += 1
            if taps_a[0] == 1:
                dev.frames = [reward_view()]
            else:
                dev.frames = [inbox_empty]

    runner, dev, events, _ = _make_runner(
        [inbox_ready],
        options=TaskOptions(claim_mail=True),
        on_input=on_reward,
    )
    assert (
        run_pipeline(
            runner,
            {"op": "run", "tasks": ["mail"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert len(dev.inputs) == 2
    assert events[-1][1]["status"] == "done"

    # Case B: persistently empty without award popup -> waits >= 3s
    def on_empty(action, dev):
        if action == ("tap", 338, 661):
            dev.frames = [inbox_empty]

    runner2, dev2, events2, now2 = _make_runner(
        [inbox_ready],
        options=TaskOptions(claim_mail=True),
        on_input=on_empty,
    )
    assert (
        run_pipeline(
            runner2,
            {"op": "run", "tasks": ["mail"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev2.inputs == [(338, 661)]
    assert now2[0] >= 3.0
    assert events2[-1] == (
        "task",
        {"task": "mail", "status": "done", "message": "已确认邮箱无待领取附件，未读到物品明细"},
    )


def test_mail_read_on_error_timeout_and_pc_esc_open(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)

    # Mail_Read on_error timeout
    runner, dev, _, _ = _make_runner([page("正在加载")])
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["mail"]})
    session.queue = ["enter", "mail"]
    session.current_task = "mail"
    ok, session = execute_graph(
        session,
        "Mail_Read",
        {"Mail_Read": {"timeout": 120, "rate_limit": 0}},
        _daily_registry(),
        pipeline_dir=pdir,
    )
    assert not ok
    assert isinstance(session.error, Manual)
    assert "未能确认邮件附件状态" in str(session.error)
    assert dev.inputs == []

    # PC mail open: PC city -> Esc -> PC Esc menu -> tap mail -> PC mailbox
    pc_city = pc_city_view()
    pc_menu = pc_esc_menu_view()
    pc_mail = mail_view(empty=True, pc=True)

    def on_pc(action, dev):
        if action == ("back",):
            dev.frames = [pc_menu]
        elif action[0] == "tap":
            dev.frames = [pc_mail]

    runner_pc, dev_pc, events_pc, _ = _make_runner(
        [pc_city],
        is_pc=True,
        serial="pc-cn-1",
        options=TaskOptions(claim_mail=False),
        on_input=on_pc,
    )
    assert (
        run_pipeline(
            runner_pc,
            {"op": "run", "tasks": ["mail"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev_pc.inputs[0] == "back"
    assert dev_pc.inputs[1] == (944, 217)
    assert events_pc[-1][1]["status"] == "empty"


def test_mail_stalled_popup_and_blocked_never_duplicate_or_click(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)

    # Stalled award popup: dismiss once, never retry, returns manual
    inbox_ready = mail_view(empty=False)
    award = popup_view("10")
    runner, dev, events, _ = _make_runner(
        [inbox_ready],
        options=TaskOptions(claim_mail=True),
        on_input=lambda act, d: setattr(d, "frames", [award]) if act == ("tap", 338, 661) else None,
    )
    assert (
        run_pipeline(
            runner,
            {"op": "run", "tasks": ["mail"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "manual"
    )
    assert dev.inputs == [(338, 661), (640, 664)]
    assert "奖励提示尚未消失" in events[-1][1]["message"]

    # Ambiguous multiple mail_all buttons -> zero taps, manual
    ambig = page("邮件", "一键领取", "全部领取")
    runner_b, dev_b, _, _ = _make_runner(
        [ambig], options=TaskOptions(claim_mail=True)
    )
    assert (
        run_pipeline(
            runner_b,
            {"op": "run", "tasks": ["mail"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "manual"
    )
    assert dev_b.inputs == []
