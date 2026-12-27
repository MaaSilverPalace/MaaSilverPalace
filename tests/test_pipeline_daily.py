"""Tests for MaaFramework 6.0.0 daily reward pipelines (mail, sign, estate)."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from msa import estate as estate_mod
from msa import pc_hud, screens
from msa.flow import Manual, Runner, TaskOptions, Timing
from msa.ledger import Ledger
from msa.pipeline import (
    PIPELINE_DIR,
    PipelineSession,
    compile_request,
    execute_graph,
    load_pipeline_graph,
    reachable_nodes,
    run_pipeline,
    validate_pipeline_graph,
)
from msa.pipeline.handlers_daily import register as register_daily
from msa.pipeline.handlers_enter import register as register_navigation
from msa.pipeline.runtime import build_base_registry
from msa.vision import Hit, View
from msa.vision_helpers import pc_sign_sidebar

# ---------------------------------------------------------------------------
# Helpers & deterministic fake fixtures
# ---------------------------------------------------------------------------


def _daily_registry():
    reg = build_base_registry()
    register_navigation(reg)
    register_daily(reg)
    return reg


def _prepare_daily_pipeline_dir(tmp_path: Path, *, with_stub_enter: bool = True) -> Path:
    """Copy core + mail/sign/estate JSONs (plus optional stub enter) into tmp_path."""
    pdir = tmp_path / "pipeline"
    pdir.mkdir(parents=True, exist_ok=True)
    for name in ("core.json", "nav_pc.json", "nav_android.json", "mail.json", "sign.json", "estate.json"):
        shutil.copy2(PIPELINE_DIR / name, pdir / name)
    if with_stub_enter:
        stub = {
            "Enter_Start": {
                "recognition": {"type": "DirectHit"},
                "action": {
                    "type": "Custom",
                    "param": {
                        "custom_action": "MSA_BeginTask",
                        "custom_action_param": {"task": "enter"},
                    },
                },
                "next": ["Enter_Done"],
                "pre_delay": 0,
                "post_delay": 0,
            },
            "Enter_Done": {
                "recognition": {"type": "DirectHit"},
                "action": {
                    "type": "Custom",
                    "param": {
                        "custom_action": "MSA_FinishTask",
                        "custom_action_param": {
                            "task": "enter",
                            "status": "done",
                            "message": "已确认游戏画面",
                        },
                    },
                },
                "next": ["Run_End"],
                "pre_delay": 0,
                "post_delay": 0,
            },
        }
        (pdir / "enter_stub.json").write_text(
            json.dumps(stub, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return pdir


def hit(text: str, x: int, y: int, score: float = 1.0, icon: str = "") -> Hit:
    return Hit(text, (x - 20, y - 10, 40, 20), score, icon)


def page(*labels: str, pc: bool = False) -> View:
    return View(
        screens.BASE,
        [Hit(label, (460 + 110 * i, 515, 80, 32)) for i, label in enumerate(labels)],
        pc=pc,
    )


def mail_view(*, empty: bool = False, pc: bool = False) -> View:
    if pc:
        hits = [
            Hit("邮件", (70, 33, 38, 19), 1),
            Hit("领取全部", (221, 644, 63, 20), 1),
            Hit("删除已读", (69, 644, 64, 20), .999),
        ]
        if empty:
            hits.append(Hit("领取全部不可用", hits[1].box, 1, "mail_empty"))
        return View(screens.BASE, hits, pc=True)
    from tests.test_msa import android_mailbox

    return android_mailbox("暂无可领取附件" if empty else "领取全部")


def popup_view(number: str = "10", *extra: Hit) -> View:
    return View(
        screens.BASE,
        [
            hit("已获得", 639, 193),
            hit(number, 640, 463),
            hit("点击空白区域关闭", 640, 664),
            *extra,
        ],
    )


def reward_view() -> View:
    return page("获得奖励", "点击空白处关闭")


def activity_view(title: str, *labels: str, pc: bool = False) -> View:
    hits = [
        hit("城中大事", 86 if pc else 167, 43 if pc else 46),
        hit("十四日推演", 149, 167),
        hit("开幕签到", 134, 256),
        hit(title, 1150, 151),
        *[hit(t, 700 + 100 * i, 388) for i, t in enumerate(labels)],
    ]
    return View(screens.BASE, hits, pc=pc)


def fortnight_week_view(second: bool, labels: list[str]) -> View:
    frame = activity_view("十四日推演")
    x, key = (631, "fortnight_prev") if second else (1220, "fortnight_next")
    frame.hits.append(Hit("翻页", (x - 15, 394, 30, 30), 1.0, key))
    short, long = (720, 858, 1065), (720, 858, 996, 1134)
    rows = (long, short) if second else (short, long)
    points = [(px, py) for py, cols in zip((385, 574), rows) for px in cols]
    frame.hits.extend(hit(t, *pt) for t, pt in zip(labels, points))
    return frame


def estate_board(*, ready: bool = True, bonds: int = 100_000, coins: int = 5_000) -> View:
    if not ready:
        bonds += 32_453
        coins += 1_082
    status = hit("当前可领取", 324, 85) if ready else hit("04:59后可领取收益", 292, 84)
    return View(
        screens.BASE,
        [
            hit("城市地产", 161, 43),
            hit("计划阶段", 639, 115),
            hit("里程碑", 122, 213),
            hit(f"{bonds:,}", 900, 40),
            hit(f"{coins:,}", 1026, 40),
            status,
        ],
    )


def estate_earning(delta: int = 0) -> View:
    view = estate_board(ready=True)
    view.hits.extend(
        [
            hit(f"{32_452 + delta:,}", 179, 119),
            hit("1,082", 353, 120),
            hit("+117/分钟", 123, 155),
            hit("+2/分钟", 342, 153),
        ]
    )
    return view


def pc_estate_board(*, ready: bool = True, bonds: int = 172_792, coins: int = 15_442) -> View:
    if not ready:
        bonds += 10_171
        coins += 122
    hits = [
        hit("城市地产", 103, 42),
        hit("计划阶段", 639, 100),
        hit("里程碑", 68, 178),
        hit(f"{bonds:,}", 1008, 40),
        hit(f"{coins:,}", 1105, 40),
    ]
    if ready:
        hits.extend(
            [
                hit("当前可领取", 242, 75),
                hit("10,171", 122, 103),
                hit("122", 265, 103),
                hit("+166/分钟", 68, 132),
                hit("+2/分钟", 248, 132),
            ]
        )
    else:
        hits.append(hit("04:59后可领取收益", 214, 75))
    return View(screens.BASE, hits, pc=True)


def pc_city_view() -> View:
    view = View(
        screens.BASE,
        [
            Hit("Enter", (76, 683, 16, 8), 1.0),
            Hit("功能轮盘Tab", (1193, 685, 16, 8), 1.0),
            Hit("观察", (1215, 545, 16, 8), 1.0),
            Hit("召唤马匹", (1203, 574, 16, 8), 1.0),
            Hit("跳跃", (1202, 602, 16, 8), 1.0),
            Hit("冲刺Shift", (1204, 630, 16, 8), 1.0),
        ],
        pc=True,
    )
    pc_hud.enrich(view)
    return view


def pc_esc_menu_view() -> View:
    return View(
        screens.BASE,
        [
            Hit("城中大事", (292, 315, 16, 8), 1.0),
            Hit("角色", (437, 315, 16, 8), 1.0),
            Hit("地图", (1042, 315, 16, 8), 1.0),
            Hit("侦探行令", (968, 315, 16, 8), 1.0),
            Hit("待办事项", (363, 315, 16, 8), 1.0),
            Hit("地产", (894, 395, 16, 8), 1.0),
            Hit("邮箱", (936, 213, 16, 8), 1.0, "mail"),
        ],
        pc=True,
    )


class FakeDailyDevice:
    """Deterministic fake device supporting scripted screen transitions."""

    def __init__(self, frames, *, is_pc: bool = False, on_input=None):
        self.frames = list(frames)
        self.is_pc = is_pc
        self.inputs = []
        self.captures = 0
        self._on_input = on_input

    def foreground(self):
        return True

    def exit_reason(self):
        return None

    def screenshot(self):
        self.captures += 1
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    def tap(self, x, y):
        self.inputs.append((x, y))
        if self._on_input:
            self._on_input(("tap", x, y), self)

    def back(self):
        self.inputs.append("back")
        if self._on_input:
            self._on_input(("back",), self)

    def shortcut(self, name):
        self.inputs.append(("key", name))
        if self._on_input:
            self._on_input(("key", name), self)

    def gesture(self, x, y, xx, yy, ms):
        self.inputs.append(("gesture", x, y, xx, yy, ms))
        if self._on_input:
            self._on_input(("gesture", x, y, xx, yy, ms), self)


class PassThroughVision:
    @staticmethod
    def read(frame):
        return frame


def _make_runner(
    frames,
    *,
    is_pc: bool = False,
    serial: str = "",
    options: TaskOptions | None = None,
    timing: Timing | None = None,
    on_input=None,
):
    events = []
    now = [0.0]

    def emit(kind, **fields):
        events.append((kind, fields))

    def wait(seconds=0):
        now[0] += seconds

    dev = FakeDailyDevice(frames, is_pc=is_pc, on_input=on_input)
    runner = Runner(
        dev,
        PassThroughVision(),
        emit,
        wait=wait,
        clock=lambda: now[0],
        serial=serial,
        options=options or TaskOptions(),
        timing=timing or Timing(page_seconds=10, poll_ms=400),
    )
    return runner, dev, events, now


# ---------------------------------------------------------------------------
# 1. Static validation & check-only reachability
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 2. Mail pipeline tests
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 3. Sign pipeline tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("pc", [False, True])
def test_sign_weak_paid_makeup_must_not_authorize_free_claim(tmp_path, pc):
    page = activity_view("开幕签到", "今日可领", pc=pc)
    page.hits.append(hit("付费补签", 759, 500, .70))
    assert page.sign_status == "unknown" and not page.single("sign_take")
    runner, dev, _, _ = _make_runner([page], is_pc=pc)
    result = run_pipeline(
        runner, {"op": "run", "tasks": ["sign"]}, root=tmp_path,
        registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
    )
    assert result != "done" and not dev.inputs


def _android_events(dy=0):
    labels = ("成长叙事", "拾星入夜", "都市游览", "活动预告", "故事回顾", "相片纪念")
    return View(screens.BASE, [hit("城中大事", 167, 46), *(
        hit(label, 142, 167 + 89 * index + dy) for index, label in enumerate(labels)
    )])


def test_android_both_sign_events_absent_requires_full_stable_sidebar(tmp_path):
    first = _android_events()
    gap = _android_events()
    gap.hits.pop(3)
    assert first.scene == "event_list" and not gap.event_rows
    runner, dev, events, _ = _make_runner(
        [first, first, gap, _android_events(2), first, _android_events(-1)]
    )
    assert run_pipeline(
        runner, {"op": "run", "tasks": ["sign"]}, root=tmp_path,
        registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
    ) == "done"
    assert not dev.inputs and dev.captures >= 6
    assert events[-1][1]["status"] == "empty"
    assert "十四日推演、开幕签到入口未显示" in events[-1][1]["message"]


@pytest.mark.parametrize("problem", ["clipped", "ambiguous", "moving"])
def test_android_incomplete_sidebar_cannot_prove_expired_sign_events(problem):
    page = _android_events()
    if problem == "clipped":
        page.hits.pop()
    elif problem == "ambiguous":
        page.hits[1] = hit("十四日推寅", 144, 167, .9)
    else:
        page = _android_events(28)
    assert not page.event_rows and page.scene != "event_list"


@pytest.mark.parametrize("claim", [True, False])
def test_sign_completed_event_disappears_from_loaded_sidebar(tmp_path, claim):
    page = activity_view("十四日推演", "已领取", "明日可领")
    page.hits = [h for h in page.hits if h.text != "开幕签到"]
    page.hits.append(hit("关闭", 1185, 42, icon="close"))
    runner, dev, events, _ = _make_runner([page], options=TaskOptions(claim_sign=claim, check_sign=not claim))
    assert run_pipeline(
        runner, {"op": "run", "tasks": ["sign"]}, root=tmp_path,
        registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
    ) == "done"
    assert not dev.inputs and not runner.confirmed_signs
    assert events[-1][1]["status"] == "empty"
    assert events[-1][1]["message"] == "十四日推演今日已领取 · 开幕签到入口未显示，已跳过"


def test_pc_sign_rechecks_only_the_selected_row_before_skipping_absent_tab():
    def frame(offset, second_read):
        view = View(screens.BASE, [
            hit("城中大事", 85, 43), hit("十四日推演", 1146, 157),
            hit("今日已领取", 790, 390), hit("成长叙事", 79, 212 + offset),
            hit("拾星入夜", 76, 283 + offset),
        ], pc=True)
        crops = {(49, 129 + offset, 84, 24): "十四日推演", (51, 130 + offset, 86, 22): second_read}
        pc_sign_sidebar(view, crops.__getitem__)
        return view

    absent = frame(0, "开幕签到")
    assert not absent.single("fortnight") and not absent.single("opening")
    good = [frame(offset, "十四日推演") for offset in (-1, 2, 0)]
    runner, dev, _, _ = _make_runner(good, is_pc=True)
    assert runner.next_sign(absent, ["opening"], ["fortnight"]) == (None, good[-1])
    assert dev.captures == 3 and not dev.inputs

    runner, dev, _, _ = _make_runner([good[0], absent, good[1]], is_pc=True)
    with pytest.raises(Manual, match="未确认开幕签到"):
        runner.next_sign(good[0], ["opening"], ["fortnight"])
    assert not dev.inputs


def test_pc_sign_selected_opening_recovers_between_sidebar_rows_without_hiding_other_tab():
    view = View(screens.BASE, [
        hit("城中大事", 86, 43), hit("开幕签到", 1202, 127),
        hit("十四日推演", 88, 140), hit("成长叙事", 80, 282),
        hit("已领取", 700, 629), hit("明日可领", 826, 629),
    ], pc=True)
    crops = {(49, 199, 84, 24): "开幕签到", (51, 200, 86, 22): "开幕签到"}
    pc_sign_sidebar(view, crops.__getitem__)
    assert view.single("opening").point == (91, 211)
    assert view.single("fortnight").point == (88, 140)


def test_sign_check_only_multi_event_reports_available_without_claiming(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)
    first_done = activity_view("十四日推演", "已领取", "明日可领")
    second_avail = activity_view("开幕签到", "已领取", "明日可领")
    second_avail.hits.append(hit("待领取", 696, 629))

    def on_input(action, dev):
        if action == ("tap", 134, 256):
            dev.frames = [second_avail]

    runner, dev, events, _ = _make_runner(
        [first_done],
        options=TaskOptions(claim_sign=False, check_sign=True),
        on_input=on_input,
    )
    status = run_pipeline(
        runner,
        {"op": "run", "tasks": ["sign"]},
        root=tmp_path,
        registry=_daily_registry(),
        pipeline_dir=pdir,
    )
    assert status == "done"
    # Only switched tab to opening; never tapped (696, 629)!
    assert dev.inputs == [(134, 256)]
    assert events[-1] == (
        "task",
        {"task": "sign", "status": "available", "message": "仅检查 · 开幕签到可签，未领取"},
    )


def test_sign_multi_event_claim_with_showcase_award_and_23px_check(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)

    def make_card(name: str, x: int, y: int, claimed: bool) -> View:
        v = activity_view(name, "已领取", "明日可领")
        v.hits.append(hit("已领取" if claimed else "待领取", x, y))
        return v

    first = make_card("十四日推演", 1065, 385, False)
    first_done = make_card("十四日推演", 1065, 385, True)
    second = make_card("开幕签到", 696, 629, False)
    second_done = make_card("开幕签到", 696 + 20, 629, True)  # within 23px
    showcase = View(
        screens.BASE,
        [
            hit("馨西亚二世", 187, 278),
            hit("千金", 128, 252),
            hit("证人", 134, 344),
            hit("点击空白处继续", 646, 654),
        ],
    )
    award = popup_view("5")

    stage = {"step": 0}

    def on_input(action, dev):
        if action == ("tap", 1065, 385):
            stage["step"] = 1
            dev.frames = [showcase]
        elif action == ("tap", 646, 654):
            stage["step"] = 2
            # Closing the showcase takes several frames before the receipt arrives.
            dev.frames = [showcase, showcase, award]
        elif action == ("tap", 640, 664) and stage["step"] == 2:
            stage["step"] = 3
            dev.frames = [first_done]
        elif action == ("tap", 134, 256):
            stage["step"] = 4
            dev.frames = [second]
        elif action == ("tap", 696, 629):
            stage["step"] = 5
            dev.frames = [award]
        elif action == ("tap", 640, 664) and stage["step"] == 5:
            stage["step"] = 6
            dev.frames = [second_done]

    runner, dev, events, _ = _make_runner(
        [first],
        options=TaskOptions(claim_sign=True),
        on_input=on_input,
    )
    status = run_pipeline(
        runner,
        {"op": "run", "tasks": ["sign"]},
        root=tmp_path,
        registry=_daily_registry(),
        pipeline_dir=pdir,
    )
    assert status == "done"
    assert dev.inputs == [
        (1065, 385),
        (646, 654),
        (640, 664),
        (134, 256),
        (696, 629),
        (640, 664),
    ]
    assert runner.confirmed_signs == ["fortnight", "opening"]
    receipts = [d for k, d in events if k == "free_receipt"]
    assert [r["scope"] for r in receipts] == ["fortnight", "opening"]
    assert events[-1] == (
        "task",
        {"task": "sign", "status": "done", "message": "已检查十四日推演、开幕签到，领取 2 项"},
    )


def test_sign_fortnight_week_flip_and_pc_f1_shortcut(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)

    # Fortnight flip from week 1 (done + tomorrow) -> week 2 (other_week) -> empty
    first_week = fortnight_week_view(False, ["已领取"] * 5 + ["待签到"] * 2)
    first_week.hits.append(hit("明日可领", 970, 419))
    second_week = fortnight_week_view(True, ["待签到"] * 7)
    opening_done = activity_view("开幕签到", "今日已领取")

    def on_flip(action, dev):
        if action == ("tap", 1220, 409):
            dev.frames = [second_week]
        elif action == ("tap", 134, 256):
            dev.frames = [opening_done]

    runner, dev, events, _ = _make_runner(
        [first_week],
        options=TaskOptions(claim_sign=True),
        on_input=on_flip,
    )
    assert (
        run_pipeline(
            runner,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev.inputs == [(1220, 409), (134, 256)]
    assert events[-1] == (
        "task",
        {"task": "sign", "status": "empty", "message": "十四日推演、开幕签到今日均已领取"},
    )

    # PC F1 shortcut opens events directly from PC city
    pc_city = pc_city_view()
    pc_opening = activity_view("开幕签到", "今日已领取", pc=True)

    def on_pc_f1(action, dev):
        if action == ("key", "F1"):
            dev.frames = [pc_opening]

    runner_pc, dev_pc, events_pc, _ = _make_runner(
        [pc_city],
        is_pc=True,
        serial="pc-cn-1",
        options=TaskOptions(events=("opening",), claim_sign=True),
        on_input=on_pc_f1,
    )
    assert (
        run_pipeline(
            runner_pc,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev_pc.inputs == [("key", "F1")]
    assert events_pc[-1][1]["status"] == "empty"


def test_sign_taken_outside_23px_fails_and_2500ms_settled_without_popup(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)

    avail = activity_view("开幕签到", "已领取", "明日可领")
    avail.hits.append(hit("待领取", 696, 629))

    # Case A: taken card >23px away -> never settles -> manual
    wrong_done = activity_view("开幕签到", "已领取", "明日可领")
    wrong_done.hits.append(hit("已领取", 824, 629))

    runner_bad, dev_bad, _, _ = _make_runner(
        [avail],
        options=TaskOptions(events=("opening",), claim_sign=True),
        on_input=lambda act, d: setattr(d, "frames", [wrong_done]) if act == ("tap", 696, 629) else None,
    )
    assert (
        run_pipeline(
            runner_bad,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "manual"
    )
    assert dev_bad.inputs == [(696, 629)]

    # Case B: matching taken card without award popup -> waits >= 2.5s settled_since
    good_done = activity_view("开幕签到", "已领取", "明日可领")
    good_done.hits.append(hit("已领取", 696, 629))

    runner_ok, dev_ok, events_ok, now_ok = _make_runner(
        [avail],
        options=TaskOptions(events=("opening",), claim_sign=True),
        on_input=lambda act, d: setattr(d, "frames", [good_done]) if act == ("tap", 696, 629) else None,
    )
    assert (
        run_pipeline(
            runner_ok,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev_ok.inputs == [(696, 629)]
    assert now_ok[0] >= 2.5
    assert events_ok[-1][1]["status"] == "done"


# ---------------------------------------------------------------------------
# 4. Estate pipeline tests
# ---------------------------------------------------------------------------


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


def test_estate_android_missed_retry_and_stale_archive(tmp_path, monkeypatch):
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

    now_base = datetime.now()
    monkeypatch.setattr(
        estate_mod,
        "datetime",
        type("Clock", (datetime,), {"now": lambda: now_base + timedelta(seconds=20)}),
    )
    taps = [0]

    def on_retry(action, dev):
        if action == ("tap", 301, 119):
            taps[0] += 1
            if taps[0] == 1:
                dev.frames = [estate_earning(i) for i in range(6)]
            else:
                dev.frames = [estate_board(ready=False)]

    runner_r, dev_r, _, _ = _make_runner(
        [estate_earning(0)],
        serial="emu-retry",
        options=TaskOptions(claim_estate=True),
        on_input=on_retry,
    )
    assert (
        run_pipeline(
            runner_r,
            {"op": "run", "tasks": ["estate"]},
            root=root2,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev_r.inputs == [(301, 119), (301, 119)]
    history = [json.loads(line) for line in book.path.read_text("utf-8").splitlines()]
    assert any(r["id"] == old_row["id"] and r["state"] == "expired" for r in history)
    latest = book.latest("estate")
    assert latest["state"] == "complete" and latest["attempt"] == 2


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


def _opening_strip(statuses, *, arrow: str, tomorrow: bool = False):
    cols = (
        (426, 563, 701, 838, 975, 1113)
        if arrow == "opening_next"
        else (458, 595, 733, 870, 1007, 1145)
    )
    hits = [
        hit("城中大事", 138, 44),
        hit("开幕签到", 1154, 149),
        hit("干幕签到", 138, 253, 0.88),
        Hit(
            "向右查看" if arrow == "opening_next" else "向左查看",
            (1204, 488, 30, 30) if arrow == "opening_next" else (326, 485, 30, 30),
            1.0,
            arrow,
        ),
    ]
    for x, label in zip(cols, statuses):
        hits.append(hit(label, x, 629, 0.99))
    if tomorrow:
        hits.append(hit("明日可领", 1130, 378, 0.99))
    return View(screens.BASE, hits)


def test_sign_opening_scrolls_right_for_day7_and_accepts_ocr_tab_variant(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)

    # 1. Sidebar tab misread as 干幕签到 still switches to 开幕签到,
    #    then Day 1-6 all claimed triggers horizontal swipe to claim Day 7.
    on_fortnight = View(
        screens.BASE,
        [
            hit("城中大事", 159, 44),
            hit("十四日推演", 1166, 152),
            hit("干幕签到", 138, 253, 0.88),
            hit("今日已领取", 720, 573),
        ],
    )
    day1_to_6_claimed = _opening_strip(["已领取"] * 6, arrow="opening_next")
    day7_available = _opening_strip(
        ["已领取"] * 5 + ["待领取"], arrow="opening_prev"
    )
    day7_claimed = _opening_strip(["已领取"] * 6, arrow="opening_prev")

    def on_day7(action, dev):
        if action == ("tap", 138, 253):
            dev.frames = [day1_to_6_claimed]
        elif action == ("gesture", 1050, 500, 450, 500, 450):
            dev.frames = [day7_available]
        elif action == ("tap", 1145, 629):
            dev.frames = [day7_claimed]

    runner, dev, events, _ = _make_runner(
        [on_fortnight],
        serial="emu-opening-d7",
        options=TaskOptions(claim_sign=True, events=("opening",)),
        on_input=on_day7,
    )
    assert (
        run_pipeline(
            runner,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev.inputs == [
        (138, 253),
        ("gesture", 1050, 500, 450, 500, 450),
        (1145, 629),
    ]
    assert events[-1] == (
        "task",
        {"task": "sign", "status": "done", "message": "已检查开幕签到，领取 1 项"},
    )

    # 2. Day 6 claimed settles cleanly on Day 1-6 view (all 6 taken + opening_next),
    #    and a subsequent check swipes right to verify Day 7 明日可领 without tapping.
    day6_available = _opening_strip(
        ["已领取"] * 5 + ["待领取"], arrow="opening_next"
    )
    day7_tomorrow = _opening_strip(
        ["已领取"] * 5 + ["待签到"], arrow="opening_prev", tomorrow=True
    )

    def on_day6(action, dev):
        if action == ("tap", 1113, 629):
            dev.frames = [day1_to_6_claimed]

    r6, d6, ev6, _ = _make_runner(
        [day6_available],
        serial="emu-opening-d6",
        options=TaskOptions(claim_sign=True, events=("opening",)),
        on_input=on_day6,
    )
    assert (
        run_pipeline(
            r6,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert d6.inputs == [(1113, 629)]
    assert ev6[-1][1]["status"] == "done"

    def on_recheck(action, dev):
        if action == ("gesture", 1050, 500, 450, 500, 450):
            dev.frames = [day7_tomorrow]

    r_done, d_done, ev_done, _ = _make_runner(
        [day1_to_6_claimed],
        serial="emu-opening-done",
        options=TaskOptions(claim_sign=True, events=("opening",)),
        on_input=on_recheck,
    )
    assert (
        run_pipeline(
            r_done,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert d_done.inputs == [("gesture", 1050, 500, 450, 500, 450)]
    assert ev_done[-1] == (
        "task",
        {"task": "sign", "status": "empty", "message": "开幕签到今日已领取"},
    )
