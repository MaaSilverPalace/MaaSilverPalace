"""Startup, update, recovery and task handoff for the entry pipeline."""

from __future__ import annotations

import pytest

from msa.flow import Manual, TaskOptions, Timing, paced_delay
from msa.pipeline import (
    PipelineSession,
    execute_graph,
    load_pipeline_graph,
    reachable_nodes,
    run_pipeline,
    validate_pipeline_graph,
)
from msa.states import State
from msa.vision import View
from tests.pipeline_enter_replay import (
    RestartDevice,
    _android_home,
    _android_mailbox,
    _android_title,
    _android_warrant_log,
    _download_notice,
    _hit,
    _icon,
    _make_runner,
    _monthly_card_claim,
    _monthly_card_reward,
    _pc_city,
    _pc_mailbox,
    _pipeline_dir,
    _registry,
    _text_view,
    _update_notice,
)


def test_wait_jitter_is_bounded_and_preserves_precise_actions(monkeypatch):
    monkeypatch.setattr("msa.flow.uniform", lambda a, b: b)
    ready = State("home", "主界面")
    assert paced_delay(0.4, "gift", ready) == pytest.approx(0.44)
    assert paced_delay(1, "coffee", ready) == pytest.approx(1.08)
    assert paced_delay(1, "coffee", State("coffee_heat", "火候")) == 1
    assert paced_delay(1, "battle", ready) == 1
    assert paced_delay(0, "mail", ready) == 0
    assert paced_delay(0.5, "mail", State("loading", "加载", "wait")) == 0.5


# Static validation & platform isolation


def test_static_validation_and_strict_platform_isolation(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()
    graph = load_pipeline_graph(pdir)
    assert validate_pipeline_graph(graph, reg) == []

    required_nodes = {
        "Enter_Start",
        "Enter_Prepare",
        "Enter_Wait",
        "Enter_Blocked",
        "Enter_DownloadConfirm",
        "Enter_RestartUpdate",
        "Enter_RestartWait",
        "Enter_Title",
        "Enter_Landed",
        "Enter_Timeout",
        "Enter_Cleanup",
        "Enter_Done",
        "PC_OpenPage",
        "PC_ReturnHome",
        "Android_OpenPage",
        "Android_ReturnHome",
    }
    assert required_nodes <= set(graph)
    assert graph["Enter_Done"]["next"] == ["Run_End"]

    # Reachability strictly isolates PC_* from Android_* and vice versa.
    for pc_entry in ("PC_OpenPage", "PC_ReturnHome"):
        reached = reachable_nodes(graph, pc_entry)
        assert reached
        assert all(name.startswith("PC_") for name in reached)
        assert not any(name.startswith("Android_") for name in reached)

    for android_entry in ("Android_OpenPage", "Android_ReturnHome"):
        reached = reachable_nodes(graph, android_entry)
        assert reached
        assert all(name.startswith("Android_") for name in reached)
        assert not any(name.startswith("PC_") for name in reached)


def test_cross_platform_nav_entry_is_rejected(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # Android device must reject PC_OpenPage.
    android_runner, android_dev, _ = _make_runner([_android_home()], is_pc=False)
    session = PipelineSession(runner=android_runner, request={"op": "run", "tasks": ["enter"]})
    session.scratch["nav.open"] = {"key": "events", "label": "城中大事", "scenes": {"signin"}}
    _ok, session = execute_graph(session, "PC_OpenPage", {}, reg, pipeline_dir=pdir)
    assert isinstance(session.error, Manual)
    assert "不是 PC 端" in str(session.error)
    assert android_dev.taps == []

    # PC device must reject Android_OpenPage.
    pc_runner, pc_dev, _ = _make_runner([_pc_city()], is_pc=True)
    session2 = PipelineSession(runner=pc_runner, request={"op": "run", "tasks": ["enter"]})
    session2.scratch["nav.open"] = {"key": "events", "label": "城中大事", "scenes": {"signin"}}
    _ok, session2 = execute_graph(session2, "Android_OpenPage", {}, reg, pipeline_dir=pdir)
    assert isinstance(session2.error, Manual)
    assert "不是安卓端" in str(session2.error)
    assert pc_dev.taps == []


# Normal title -> home entry, foreground prep, and auto-launch


def test_enter_title_to_home_android_and_pc(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # Android: title -> tap start -> home
    title = _android_title()
    runner, dev, events = _make_runner([title, title, _android_home()], is_pc=False)
    status = run_pipeline(
        runner, {"op": "run", "tasks": ["enter"]}, registry=reg, pipeline_dir=pdir
    )
    assert status == "done"
    assert dev.taps == [(500, 531)]
    task_events = [d for k, d in events if k == "task"]
    assert task_events[0] == {
        "task": "enter",
        "status": "running",
        "message": "正在执行进入游戏",
    }
    assert task_events[-1] == {
        "task": "enter",
        "status": "done",
        "message": "已确认游戏画面",
    }

    # PC: title -> tap start -> pc city home
    pc_title = View((1280, 720), [
        _hit("公告", 1237, 180), _hit("设置", 1237, 247),
        _hit("登出", 1237, 313), _hit("修复", 1237, 381),
        _hit("退出", 1237, 663), _hit("CLICKTOSTART", 640, 509, .95, "start"),
    ], pc=True)
    pc_runner, pc_dev, pc_events = _make_runner(
        [pc_title, pc_title, _pc_city()], is_pc=True
    )
    status = run_pipeline(
        pc_runner, {"op": "run", "tasks": ["enter"]}, registry=reg, pipeline_dir=pdir
    )
    assert status == "done"
    assert pc_dev.taps == [(640, 509)]
    assert any(
        k == "task" and d["status"] == "done" and d["message"] == "已确认游戏画面"
        for k, d in pc_events
    )


def test_pc_start_text_without_title_controls_never_dispatches(tmp_path):
    isolated = View((1280, 720), [_hit("进入游戏", 640, 540)], pc=True)
    runner, device, events = _make_runner([isolated, isolated, _pc_city()], is_pc=True)
    status = run_pipeline(
        runner, {"op": "run", "tasks": ["enter"]},
        registry=_registry(), pipeline_dir=_pipeline_dir(tmp_path),
    )
    assert status == "manual" and not device.taps
    assert any("标题页" in event.get("message", "") for kind, event in events if kind == "task")


@pytest.mark.parametrize("label", ["点击进入", "进入游戏", "开始游戏"])
def test_android_start_requires_the_title_rail_and_expected_button_band(label):
    text = _hit(label, 640, 550)
    assert View((1280, 720), [text]).scene != "title"
    assert _android_title(640, 265).scene != "title"
    assert _android_title(98, 550).scene != "title"
    crowded = _android_title()
    crowded.hits.append(_hit("确认", 622, 311))
    assert crowded.scene != "title"


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (1920, 864)])
def test_android_start_uses_centered_roi_at_native_scale(size):
    width, height = size
    scale = height / 720
    point = round(width / 2 - 140 * scale), round(531 * scale)
    view = View(size, [
        _hit("登出", width - 60, 300), _hit("修复", width - 60, 400),
        _hit("TAPTOSTART", *point, icon="start")
    ])
    assert view.scene == "title" and view.single("start").point == point


def test_android_start_reacquires_after_missing_labels_and_uses_last_position(tmp_path):
    title = _android_title()
    missing = View(title.size, title.hits[:-1])
    frames = [title, missing, _android_title(602), _android_title(640),
              _android_title(644, 535), _android_home()]
    runner, dev, _ = _make_runner(frames)
    result = run_pipeline(runner, {"op": "run", "tasks": ["enter"]},
                          registry=_registry(), pipeline_dir=_pipeline_dir(tmp_path))
    assert result == "done" and dev.taps == [(644, 535)]
    runner, dev, _ = _make_runner([_android_title(640), _android_title(515)] * 3)
    runner.task = "enter"
    with pytest.raises(Manual):
        runner.press(runner.observe(), "start", "开始游戏")
    assert not dev.taps


@pytest.mark.parametrize("budget,delay,succeeds", [(30, 18, True), (10, 18, False)])
def test_android_foreground_wait_uses_configured_time_once(tmp_path, budget, delay, succeeds):
    runner, dev, _ = _make_runner([_android_home()], foreground=False, timeout=budget)
    dev.foreground = lambda: bool(dev.launches) and dev.now >= delay
    result = run_pipeline(runner, {"op": "run", "tasks": ["enter"]},
                          registry=_registry(), pipeline_dir=_pipeline_dir(tmp_path))
    assert (result == "done") == succeeds
    assert dev.launches == 1 and not dev.taps
    assert min(delay, budget) <= dev.now <= min(delay + .61, budget)


@pytest.mark.parametrize("pc", [False, True])
def test_enter_only_has_remaining_cold_launch_time_after_window_appears(tmp_path, pc):
    frames = [View((1280, 720), [], pc=pc)]
    runner, dev, _ = _make_runner(frames, is_pc=pc, timeout=10)
    if pc:
        dev.now = 7
        dev.startup_deadline = 10
    else:
        dev.foreground = lambda: bool(dev.launches) and dev.now >= 7
    result = run_pipeline(runner, {"op": "run", "tasks": ["enter"]},
                          registry=_registry(), pipeline_dir=_pipeline_dir(tmp_path))
    assert result == "manual" and dev.now == pytest.approx(10)
    assert dev.launches == int(not pc) and not dev.taps


def test_resource_only_entry_preserves_difficulty_for_the_read_only_clock(tmp_path):
    from tests.combat_replay import stage

    view = stage()
    assert view.scene == "battle_stage"
    for enabled in (False, True):
        runner, dev, _ = _make_runner([view])
        session = PipelineSession(
            runner=runner, request={"op": "run", "tasks": ["enter"], "reportSchedule": enabled},
        )
        session.queue = ["enter"]
        ok, session = execute_graph(session, "Enter_Start", {}, _registry(),
                                    pipeline_dir=_pipeline_dir(tmp_path))
        assert bool(ok) == enabled and not dev.taps
        if enabled:
            assert session.scratch["enter.landed_view"] is view
        else:
            assert isinstance(session.error, Manual)


def test_enter_auto_launch_and_foreground_guards(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # Android not in foreground with auto_launch=True -> launches and lands.
    runner, dev, _ = _make_runner(
        [_android_home()], is_pc=False, foreground=False, auto_launch=True
    )
    status = run_pipeline(
        runner, {"op": "run", "tasks": ["enter"]}, registry=reg, pipeline_dir=pdir
    )
    assert status == "done"
    assert dev.launches == 1

    # Android not in foreground with auto_launch=False -> manual without launch.
    runner2, dev2, events2 = _make_runner(
        [_android_home()], is_pc=False, foreground=False, auto_launch=False
    )
    status2 = run_pipeline(
        runner2, {"op": "run", "tasks": ["enter"]}, registry=reg, pipeline_dir=pdir
    )
    assert status2 == "manual"
    assert dev2.launches == 0
    assert any("未开启自动启动" in d.get("message", "") for _, d in events2)

    # PC not in foreground -> FocusLost -> manual, never launches.
    pc_runner, pc_dev, _ = _make_runner([_pc_city()], is_pc=True, foreground=False)
    status3 = run_pipeline(
        pc_runner, {"op": "run", "tasks": ["enter"]}, registry=reg, pipeline_dir=pdir
    )
    assert status3 == "manual"
    assert pc_dev.launches == 0


# Already-at-target-page entry, cleanup, recovery, and daily_stage rewrite


def test_enter_already_at_target_page_skips_return_home(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # Queue is ["enter", "mail"], already on mailbox -> zero taps!
    runner, dev, _ = _make_runner([_android_mailbox()], is_pc=False)
    session = PipelineSession(
        runner=runner, request={"op": "run", "tasks": ["mail"]}
    )
    session.queue = ["enter", "mail"]
    ok, session = execute_graph(session, "Enter_Start", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.taps == []
    assert session.task_results["enter"] == ("done", "已确认游戏画面")


@pytest.mark.parametrize("task", ["mail", "sign", "estate", "warrant", "battle", "roam", "coffee", "gift"])
def test_enter_from_nested_role_list(tmp_path, task):
    roles = View((1280,720), [_hit("角色列表",116,30), _hit("等级",152,662),
                               _icon("profile_selected",124,142)])
    identity = View((1280,720), [_hit("角色身份",153,31), _hit("同谋",1007,662),
                                  _icon("inner_home",1123,41)])
    runner, dev, _ = _make_runner([roles, roles, identity, identity, _android_home()])
    session = PipelineSession(runner=runner, request={"op":"run","tasks":[task]})
    session.queue = ["enter",task]
    ok, session = execute_graph(session, "Enter_Start", {}, _registry(), pipeline_dir=_pipeline_dir(tmp_path))
    assert ok and not session.error
    assert dev.taps == ([] if task == "gift" else [(666,160),(1123,41)])


def test_enter_does_not_click_if_exit_is_covered_or_changed(tmp_path):
    roles = View((1280,720), [_hit("角色列表",116,30), _hit("等级",152,662),
                               _icon("profile_selected",124,142)])
    other = View((1280,720), [*roles.hits, _hit("确认",782,442)])
    runner, dev, _ = _make_runner([roles,other])
    session = PipelineSession(runner=runner, request={"op":"run","tasks":["mail"]})
    session.queue = ["enter","mail"]
    ok, session = execute_graph(session, "Enter_Start", {}, _registry(), pipeline_dir=_pipeline_dir(tmp_path))
    assert not ok and dev.taps == []


def test_enter_on_wrong_page_triggers_platform_return_home(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # Android: queue ["enter", "sign"], currently on mailbox -> closes via close icon -> home.
    mb = _android_mailbox(with_close=True)
    runner, dev, _ = _make_runner([mb, mb, _android_home()], is_pc=False)
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["sign"]})
    session.queue = ["enter", "sign"]
    ok, session = execute_graph(session, "Enter_Start", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.taps == [(1185, 42)]
    assert dev.shortcuts == []

    # PC: queue ["enter", "sign"], currently on PC mailbox -> closes via Esc -> PC city.
    pc_mb = _pc_mailbox()
    pc_runner, pc_dev, _ = _make_runner([pc_mb, pc_mb, _pc_city()], is_pc=True)
    pc_session = PipelineSession(
        runner=pc_runner, request={"op": "run", "tasks": ["sign"]}
    )
    pc_session.queue = ["enter", "sign"]
    ok, pc_session = execute_graph(
        pc_session, "Enter_Start", {}, reg, pipeline_dir=pdir
    )
    assert ok and pc_session.error is None
    assert pc_dev.backs == 1
    assert pc_dev.taps == ["back"]


@pytest.mark.parametrize("next_task", ["mail", "battle"])
def test_pc_enter_from_a_previous_map_preserves_the_battle_route_only(tmp_path, next_task):
    previous = View((1280, 720), [
        _hit("电激实验", 987, 40), _hit("可获得奖励：", 964, 513),
        _hit("消耗精力：30", 1083, 613), _hit("前往", 993, 658), _hit("追踪", 1168, 658),
    ], pc=True)
    r, device, _ = _make_runner([previous, previous, _pc_city()], is_pc=True)
    session = PipelineSession(runner=r, request={"op": "run", "tasks": [next_task]})
    session.queue = ["enter", next_task]
    ok, session = execute_graph(
        session, "Enter_Start", {}, _registry(), pipeline_dir=_pipeline_dir(tmp_path)
    )
    assert ok and session.error is None
    assert device.taps == (["back"] if next_task == "mail" else [])


def test_enter_daily_stage_rewrites_battle_next_task_to_warrant(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # When daily_stage is set and queue is ["enter", "battle"], next_task becomes "warrant",
    # so landing on warrant_log must NOT call return_home.
    runner, dev, _ = _make_runner([_android_warrant_log()], is_pc=False)
    runner.daily_stage = ("实战锻炼", 1)
    session = PipelineSession(
        runner=runner, request={"op": "run", "tasks": ["battle"]}
    )
    session.queue = ["enter", "battle"]
    ok, session = execute_graph(session, "Enter_Start", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.taps == []


def test_enter_respects_recovering_and_override_next_task(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # Recovering from Android crash mid-queue for "mail" with silent_begin & silent_finish.
    runner, dev, events = _make_runner(
        [_android_mailbox()], is_pc=False, foreground=False, launcher=True
    )
    session = PipelineSession(
        runner=runner, request={"op": "run", "tasks": ["mail", "warrant"]}
    )
    session.queue = ["enter", "mail", "warrant"]
    session.scratch["enter.recovering"] = True
    session.scratch["enter.override_next_task"] = "mail"
    session.scratch["enter.silent_begin"] = True
    session.scratch["enter.silent_finish"] = True
    ok, session = execute_graph(session, "Enter_Start", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.launches == 1
    assert dev.taps == []
    assert not any(k == "task" for k, _ in events)

    # Recovering when not at Android launcher must abort safely.
    runner2, dev2, _ = _make_runner(
        [_android_home()], is_pc=False, foreground=False, launcher=False
    )
    session2 = PipelineSession(
        runner=runner2, request={"op": "run", "tasks": ["mail"]}
    )
    session2.queue = ["enter", "mail"]
    session2.scratch["enter.recovering"] = True
    _ok, session2 = execute_graph(session2, "Enter_Start", {}, reg, pipeline_dir=pdir)
    assert isinstance(session2.error, Manual)
    assert "已离开安卓桌面" in str(session2.error)
    assert dev2.launches == 0


def test_enter_never_confirms_a_preexisting_level_receipt(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    reward_view = View(
        (1280, 720),
        [
            _hit("获得道具", 640, 194),
            _hit("解锁「真相的通途」可额外获取", 640, 412),
            _hit("解锁「真理的信标」", 495, 654),
            _hit("确认", 779, 654),
        ],
    )

    # Without claim_levels -> blocked with explicit message.
    runner, dev, _ = _make_runner(
        [reward_view], options=TaskOptions(claim_levels=False)
    )
    session = PipelineSession(
        runner=runner, request={"op": "run", "tasks": ["warrant"]}
    )
    session.queue = ["enter", "warrant"]
    _ok, session = execute_graph(session, "Enter_Start", {}, reg, pipeline_dir=pdir)
    assert isinstance(session.error, Manual)
    assert "检测到行录奖励弹窗" in str(session.error)
    assert dev.taps == []

    # Selecting level claims does not authorize a preexisting receipt popup.
    runner2, dev2, _ = _make_runner(
        [reward_view], options=TaskOptions(claim_levels=True)
    )
    session2 = PipelineSession(
        runner=runner2, request={"op": "run", "tasks": ["warrant"]}
    )
    session2.queue = ["enter", "warrant"]
    ok, session2 = execute_graph(session2, "Enter_Start", {}, reg, pipeline_dir=pdir)
    assert not ok and isinstance(session2.error, Manual)
    assert "检测到行录奖励弹窗" in str(session2.error)
    assert dev2.taps == []


# Update download confirm & restart flows


@pytest.mark.parametrize("self_start,expected_launches", [(2, 0), (None, 1)])
def test_enter_update_restart_and_dynamic_progress_extension(
    tmp_path, self_start, expected_launches
):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    title = _android_title()
    notice = _update_notice()
    frames = [
        _text_view("资源下载并解压中", "86%"),
        _text_view("检查资源完整性", "100%"),
        notice,
        notice,
        View((1280, 720), [], dark=True),
        _text_view("健康游戏忠告"),
        *[_text_view("正在编译着色器", f"{n}%") for n in range(1, 26)],
        title,
        title,
        _android_home(),
    ]
    # timeout=10s is shorter than 25 shader frames * 0.5s = 12.5s;
    # dynamic progress extension must prevent premature timeout!
    runner, dev, events = _make_runner(
        frames,
        device_cls=RestartDevice,
        timeout=10,
        self_start=self_start,
        launcher=True,
    )
    status = run_pipeline(
        runner, {"op": "run", "tasks": ["enter"]}, registry=reg, pipeline_dir=pdir
    )
    assert status == "done"
    assert dev.taps == [(643, 504), (500, 531)]
    assert dev.launches == expected_launches
    assert any(
        k == "task" and "已完成更新重启" in d.get("message", "")
        for k, d in events
    )


def test_enter_update_confirm_download_and_disabled_guard(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    dl = _download_notice()
    runner, dev, _ = _make_runner(
        [dl, dl, _android_home()], restart_after_update=True
    )
    status = run_pipeline(
        runner, {"op": "run", "tasks": ["enter"]}, registry=reg, pipeline_dir=pdir
    )
    assert status == "done"
    assert dev.taps == [(760, 500)]
    assert runner.sent["download"] == 1

    # Disabled restart_after_update must never tap confirm_download or restart.
    for frame in (_download_notice(), _update_notice()):
        r2, d2, _ = _make_runner([frame, frame], restart_after_update=False)
        status2 = run_pipeline(
            r2, {"op": "run", "tasks": ["enter"]}, registry=reg, pipeline_dir=pdir
        )
        assert status2 == "manual"
        assert d2.taps == []


def test_enter_update_rejects_second_restart_prompt(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    notice = _update_notice()
    runner, dev, events = _make_runner(
        [notice, notice, _text_view("健康游戏忠告"), notice],
        restart_after_update=True,
    )
    status = run_pipeline(
        runner, {"op": "run", "tasks": ["enter"]}, registry=reg, pipeline_dir=pdir
    )
    assert status == "manual"
    assert dev.taps == [(643, 504)]
    assert any("再次出现重启提示" in d.get("message", "") for _, d in events)


def test_download_rechecks_after_gap_and_never_repeats_lingering_confirmation(tmp_path):
    first, shifted, last = _download_notice(), _download_notice(), _download_notice()
    shifted.hits[-1] = _hit("确认下载", 773, 495)
    last.hits[-1] = _hit("确认下载", 775, 499)
    runner, dev, _ = _make_runner([first, View(first.size, []), shifted, last, last, last, _android_home()])
    result = run_pipeline(runner, {"op": "run", "tasks": ["enter"]},
                          registry=_registry(), pipeline_dir=_pipeline_dir(tmp_path))
    assert result == "done" and dev.taps == [(775, 499)]


def test_alternating_unchanged_progress_cannot_keep_extending_startup(tmp_path):
    loading = _text_view("资源下载并解压中", "86%")
    verify = _text_view("检查资源完整性", "20%")
    runner, dev, _ = _make_runner([loading, verify] * 36, timeout=10)
    result = run_pipeline(runner, {"op": "run", "tasks": ["enter"]},
                          registry=_registry(), pipeline_dir=_pipeline_dir(tmp_path))
    assert result == "manual" and 10 <= dev.now <= 11
    assert not dev.taps


# Timeout & 12s login_pending handling


def test_enter_timeout_and_login_pending_12s(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # Generic unknown screen timeout.
    runner, dev, events = _make_runner(
        [View((1280, 720), [])], timeout=10, timing=Timing(page_seconds=10, poll_ms=500)
    )
    status = run_pipeline(
        runner, {"op": "run", "tasks": ["enter"]}, registry=reg, pipeline_dir=pdir
    )
    assert status == "manual"
    assert dev.now == pytest.approx(10)
    assert any("等待进入游戏超时" in d.get("message", "") for _, d in events)

    # 12s login_pending timer fires before 30s startup timeout.
    login_frame = _text_view("登录")
    runner2, dev2, events2 = _make_runner(
        [login_frame], timeout=30, timing=Timing(page_seconds=10, poll_ms=500)
    )
    status2 = run_pipeline(
        runner2, {"op": "run", "tasks": ["enter"]}, registry=reg, pipeline_dir=pdir
    )
    assert status2 == "manual"
    assert 12.0 <= dev2.now < 15.0
    assert any("等待登录" in d.get("message", "") for _, d in events2)

    # Post-title timeout uses post-title hint.
    title = _android_title()
    runner3, _dev3, events3 = _make_runner(
        [title, title, View((1280, 720), [])],
        timeout=10,
        timing=Timing(page_seconds=10, poll_ms=500),
    )
    status3 = run_pipeline(
        runner3, {"op": "run", "tasks": ["enter"]}, registry=reg, pipeline_dir=pdir
    )
    assert status3 == "manual"
    assert any("进入游戏后未确认主界面" in d.get("message", "") for _, d in events3)


def test_enter_cleanup_item_received_and_warrant_return_home(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # item_received on mail queue -> dismiss_award -> mailbox (no return_home needed).
    award = View(
        (1280, 720),
        [_hit("已获得", 640, 194), _hit("点击空白区域关闭", 640, 664)],
    )
    mb = _android_mailbox()
    runner, dev, events = _make_runner([award, award, mb], is_pc=False)
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["mail"]})
    session.queue = ["enter", "mail"]
    ok, session = execute_graph(session, "Enter_Start", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert len(dev.taps) == 1
    assert any(k == "free_receipt" for k, _ in events)

    # Android return_home from warrant_log -> taps warrant close icon -> home.
    wlog = _android_warrant_log()
    r2, d2, _ = _make_runner([wlog, wlog, _android_home()], is_pc=False)
    s2 = PipelineSession(runner=r2, request={"op": "run", "tasks": ["enter"]})
    ok, s2 = execute_graph(s2, "Android_ReturnHome", {}, reg, pipeline_dir=pdir)
    assert ok and s2.error is None
    assert d2.taps == [(1185, 42)]


def test_enter_monthly_card_two_step_claim_and_close(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    title = _android_title()
    claim = _monthly_card_claim("28")
    reward = _monthly_card_reward("28", "90")
    home = _android_home()

    # title (x2 for press stability) -> claim (x2 for stability) -> reward (x2) -> home
    runner, dev, events = _make_runner(
        [title, title, claim, claim, reward, reward, home], is_pc=False
    )
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
    session.queue = ["enter"]
    ok, session = execute_graph(session, "Enter_Start", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.taps == [(500, 531), (638, 620), (639, 619)]
    assert session.scratch["enter.result"] == ("done", "已确认游戏画面（已领取月卡奖励）")
    logs = [d.get("message", "") for k, d in events if k == "log"]
    assert any("月卡每日奖励（剩余 28 天）" in msg for msg in logs)
    assert any("已关闭月卡奖励弹窗（剩余 28 天 · 数量 90）" in msg for msg in logs)

    # Without monthly card popup, title lands directly on home with no extra taps.
    r_plain, d_plain, _ = _make_runner([title, title, home], is_pc=False)
    s_plain = PipelineSession(runner=r_plain, request={"op": "run", "tasks": ["enter"]})
    s_plain.queue = ["enter"]
    ok, s_plain = execute_graph(s_plain, "Enter_Start", {}, reg, pipeline_dir=pdir)
    assert ok and s_plain.error is None
    assert d_plain.taps == [(500, 531)]
    assert s_plain.scratch["enter.result"] == ("done", "已确认游戏画面")


def test_enter_monthly_card_guards_purchase_and_limits_retries(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # Any purchase/renewal wording must prevent classifying as monthly_card.
    renewal = View(
        (1280, 720),
        [
            _hit("剩余天数:0", 663, 168, 0.96),
            _hit("点击领取", 638, 620, 1.0),
            _hit("立即续费", 640, 480, 0.95),
        ],
    )
    assert renewal.scene == "unknown"

    # One submission only, regardless of how many frames retain the claim prompt.
    stuck = _monthly_card_claim("15")
    runner, dev, _ = _make_runner([stuck] * 12, is_pc=False)
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
    session.queue = ["enter"]
    _ok, session = execute_graph(session, "Enter_Start", {}, reg, pipeline_dir=pdir)
    assert isinstance(session.error, Manual)
    assert "月卡" in str(session.error)
    assert dev.taps == [(638, 620)] and runner.claim_started


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("direct", [False, True])
def test_monthly_card_opt_out_blocks_entry_without_any_input(tmp_path, pc, direct):
    options = TaskOptions.parse({"claim_monthly": False})
    card = _monthly_card_claim(pc=pc)
    runner, dev, _ = _make_runner([card, card], is_pc=pc, options=options)
    if direct:
        with pytest.raises(Manual, match="已关闭月卡领取"):
            runner.enter(None)
    else:
        session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
        session.queue = ["enter"]
        _, session = execute_graph(session, "Enter_Start", {}, _registry(),
                                   pipeline_dir=_pipeline_dir(tmp_path))
        assert isinstance(session.error, Manual) and "已关闭月卡领取" in str(session.error)
    assert not dev.taps and not runner.claim_started
    with pytest.raises(TypeError):
        TaskOptions.parse({"claim_monthly": "false"})


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("direct", [False, True])
def test_monthly_card_shared_flow_waits_through_gaps_and_lingering_pages(tmp_path, pc, direct):
    claim, reward = _monthly_card_claim(pc=pc), _monthly_card_reward(pc=pc)
    gap = View((1280, 720), [], dark=True, pc=pc)
    home = _pc_city() if pc else _android_home()
    frames = [claim, gap, claim, _monthly_card_claim(pc=pc, dx=4),
              claim, claim, gap, reward, gap, reward, _monthly_card_reward(pc=pc, dx=-3),
              reward, reward, home]
    runner, dev, _ = _make_runner(frames, is_pc=pc)
    if direct:
        runner.task = "enter"
        status, message = runner.enter(None)
    else:
        session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
        session.queue = ["enter"]
        ok, session = execute_graph(session, "Enter_Start", {}, _registry(),
                                    pipeline_dir=_pipeline_dir(tmp_path))
        assert ok and not session.error
        status, message = session.task_results["enter"]
    assert status == "done" and "已领取月卡奖励" in message
    assert dev.taps == [(642, 566 if pc else 620), (636, 566 if pc else 619)]
    assert not runner.claim_started
    assert runner.sent["monthly_card_claim"] == runner.sent["monthly_card_close"] == 1


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("direct", [False, True])
def test_monthly_card_no_receipt_never_claims_success_or_retries_on_restart(tmp_path, pc, direct):
    claim = _monthly_card_claim(pc=pc)
    home = _pc_city() if pc else _android_home()
    runner, dev, _ = _make_runner([claim, claim, home, home], is_pc=pc)
    if direct:
        runner.task = "enter"
        _, message = runner.enter(None)
    else:
        session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
        session.queue = ["enter"]
        ok, session = execute_graph(session, "Enter_Start", {}, _registry(),
                                    pipeline_dir=_pipeline_dir(tmp_path))
        assert ok and not session.error
        _, message = session.task_results["enter"]
    assert "未看到奖励回执" in message and "已领取" not in message
    assert runner.monthly_unconfirmed and not runner.claim_started
    dev.frames = [claim, claim, home, home]
    runner.enter(None, recovering=True)
    assert dev.taps == [(638, 566 if pc else 620)]


@pytest.mark.parametrize("pc", [False, True])
def test_unconfirmed_monthly_allows_the_check_but_does_not_close_the_game(tmp_path, monkeypatch, pc):
    claim = _monthly_card_claim(pc=pc)
    home = _pc_city() if pc else _android_home()
    runner, dev, events = _make_runner([claim, claim, home, home], is_pc=pc)
    actions = []
    dev.close_game = lambda: actions.append("close")

    def report(_runner):
        actions.append("read")
        return "done"

    monkeypatch.setattr("msa.pipeline.runtime._check_resources", report)
    result = run_pipeline(
        runner, {"op": "run", "tasks": ["enter"], "reportSchedule": True, "closeAfterRun": True},
        registry=_registry(), pipeline_dir=_pipeline_dir(tmp_path),
    )
    assert result == "manual" and actions == ["read"]
    assert any(k == "task" and data.get("status") == "manual" and "回执" in data["message"]
               for k, data in events)


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("case", ["days", "renewal", "moving", "unstable_home"])
def test_monthly_card_conflict_or_unsettled_target_never_submits_again(pc, case):
    claim = _monthly_card_claim(pc=pc)
    if case == "days":
        frames = [claim, _monthly_card_claim("27", pc=pc)]
    elif case == "renewal":
        renewal = _monthly_card_claim(pc=pc)
        renewal.hits.append(_hit("确认购买", 668, 355))
        frames = [claim, renewal]
    elif case == "moving":
        frames = [claim, _monthly_card_claim(pc=pc, dx=30)] * 4
    else:
        frames = [claim, claim, _pc_city() if pc else _android_home(), View(claim.size, [], pc=pc)]
    runner, dev, _ = _make_runner(frames, is_pc=pc)
    runner.task = "enter"
    with pytest.raises(Manual):
        runner.enter(None)
    assert len(dev.taps) == int(case == "unstable_home")
    assert runner.claim_started == (case == "unstable_home")
