"""Tests for `enter` task and dual-platform navigation MaaFramework 6.0.0 pipelines."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from msa import pc_hud, pc_ui
from msa.adb import FocusLost
from msa.flow import Manual, Runner, TaskOptions, Timing, paced_delay
from msa.pipeline import (
    PIPELINE_DIR,
    PipelineSession,
    execute_graph,
    load_pipeline_graph,
    reachable_nodes,
    run_pipeline,
    validate_pipeline_graph,
)
from msa.pipeline.handlers_enter import open_page, register, return_home
from msa.pipeline.runtime import build_base_registry
from msa.states import State
from msa.vision import Hit, View


def test_wait_jitter_is_bounded_and_preserves_precise_actions(monkeypatch):
    monkeypatch.setattr("msa.flow.uniform", lambda a, b: b)
    ready = State("home", "主界面")
    assert paced_delay(0.4, "gift", ready) == pytest.approx(0.44)
    assert paced_delay(1, "coffee", ready) == pytest.approx(1.08)
    assert paced_delay(1, "coffee", State("coffee_heat", "火候")) == 1
    assert paced_delay(1, "battle", ready) == 1
    assert paced_delay(0, "mail", ready) == 0
    assert paced_delay(0.5, "mail", State("loading", "加载", "wait")) == 0.5

# ---------------------------------------------------------------------------
# Test helpers & fixtures
# ---------------------------------------------------------------------------


def _registry():
    reg = build_base_registry()
    register(reg)
    return reg


def _pipeline_dir(tmp_path: Path) -> Path:
    dest = tmp_path / "pipeline"
    dest.mkdir(exist_ok=True)
    for name in ("core.json", "enter.json", "nav_pc.json", "nav_android.json"):
        shutil.copy2(PIPELINE_DIR / name, dest / name)
    return dest


def _hit(text, x, y, score=0.98, icon=""):
    return Hit(text, (x - 10, y - 10, 20, 20), score, icon)


def _icon(name, x, y, score=0.98):
    return _hit(name, x, y, score, name)


def _android_home(*, in_menu=False, icons=()):
    hits = [_icon("menu", 1190, 46)]
    if in_menu:
        hits.extend(
            [
                _icon("mail", 1040, 213),
                _icon("events", 280, 310),
                _icon("warrant", 960, 310),
            ]
        )
    hits.extend(icons)
    return View((1280, 720), hits)


def _android_title(x=500, y=531):
    return View((1280, 720), [
        _hit("公告", 1195, 65), _hit("登出", 1195, 265), _hit("进入游戏", x, y),
    ])


def _android_mailbox(*, with_close=True, empty=True):
    hits = [_hit("邮件", 120, 42)]
    if empty:
        hits.append(_hit("暂无邮件", 640, 360))
    else:
        hits.append(_hit("一键领取", 1100, 660))
    if with_close:
        hits.append(_icon("close", 1185, 42))
    return View((1280, 720), hits)


def _android_signin():
    return View(
        (1280, 720),
        [
            _hit("城中大事", 120, 42),
            _hit("开幕签到", 640, 120),
            _hit("明日可领", 640, 500),
            _hit("已领取", 500, 500),
            _icon("close", 1185, 42),
        ],
    )


def _android_warrant_log():
    return View(
        (1280, 720),
        [
            _hit("侦探行令", 154, 30),
            _hit("纪事", 144, 54),
            _hit("当日纪事", 285, 289),
            _hit("本周纪事", 285, 369),
            _hit("本期纪事", 285, 449),
            _icon("warrant_log", 100, 200),
            _icon("warrant_book", 100, 126),
            _icon("close", 1185, 42),
        ],
    )


def _pc_warrant_log():
    return View(
        (1280, 720),
        [
            _hit("侦探行令", 97, 32),
            _hit("纪事", 89, 51),
            _hit("当日纪事", 285, 289),
            _hit("本周纪事", 285, 369),
            _hit("本期纪事", 285, 449),
        ],
        pc=True,
    )


def _pc_city():
    view = View(
        (1280, 720),
        [
            _hit("功能轮盘Tab", 1201, 690),
            _hit("缓行Ctrl", 1214, 662),
            _hit("抓取", 1210, 522),
            _hit("观察", 1210, 550),
            _hit("召唤马匹V", 1210, 578),
            _hit("跳跃", 1210, 606),
            _hit("冲刺Shift", 1212, 634),
            _hit("…Enter", 84, 687),
        ],
        pc=True,
    )
    pc_hud.enrich(view)
    return view


def _pc_esc_menu(*, with_mail=True):
    hits = [
        _hit("城中大事", 300, 319),
        _hit("角色", 445, 319),
        _hit("地图", 1050, 319),
        _hit("侦探行令", 976, 319),
        _hit("待办事项", 371, 319),
    ]
    if with_mail:
        hits.append(_hit("邮箱", 944, 217, 0.99, "mail"))
    return View((1280, 720), hits, pc=True)


def _pc_mailbox():
    return View(
        (1280, 720),
        [_hit("邮件", 89, 43), _hit("暂无邮件", 640, 360)],
        pc=True,
    )


def _pc_signin():
    return View(
        (1280, 720),
        [
            _hit("城中大事", 86, 43),
            _hit("开幕签到", 640, 120),
            _hit("明日可领", 640, 500),
            _hit("已领取", 500, 500),
        ],
        pc=True,
    )


def _pc_training():
    return View(
        (1280, 720),
        [
            _hit("待办事项", 97, 32),
            _hit("历练", 89, 51),
            _hit("日常筹备", 233, 281),
            _hit("潜质探索", 233, 347),
            _hit("94/240+", 1079, 38),
        ],
        pc=True,
    )


def _update_notice():
    return View(
        (1280, 720),
        [
            _hit("更新已完成，请重新启动游戏。", 640, 356),
            _hit("提示", 643, 238),
            _hit("确认", 643, 504),
        ],
    )


def _download_notice():
    return View(
        (1280, 720),
        [
            _hit("需要下载 120MB 资源更新", 640, 300),
            _hit("确认下载", 760, 500),
        ],
    )


def _text_view(*texts, dark=False, pc=False):
    hits = [_hit(t, 640, 300 + i * 40) for i, t in enumerate(texts)]
    return View((1280, 720), hits, dark=dark, pc=pc)


class FakeDevice:
    def __init__(
        self,
        frames,
        *,
        is_pc=False,
        foreground=True,
        launcher=True,
        self_start=None,
        exit_code=None,
    ):
        self.frames = list(frames)
        self.is_pc = is_pc
        self.focus = foreground
        self.launcher = launcher
        self.self_start = self_start
        self.exit_code = exit_code
        self.exit_time = None
        self.now = 0.0
        self.taps = []
        self.shortcuts = []
        self.backs = 0
        self.launches = 0
        self.captures = 0

    def foreground(self):
        return self.focus

    def at_launcher(self):
        return self.launcher

    def exit_reason(self):
        return self.exit_code

    def launch(self):
        self.launches += 1
        self.focus = True

    def screenshot(self):
        self.captures += 1
        if not self.focus:
            if self.self_start is None or (
                self.exit_time is not None and self.now - self.exit_time < self.self_start
            ):
                raise FocusLost("Game not in foreground")
            self.focus = True
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    def tap(self, x, y):
        self.taps.append((x, y))
        if (x, y) == (643, 504) and (self.self_start is not None or self.launcher is not None):
            # Simulate update restart exit when configured via RestartFakeDevice
            pass

    def back(self):
        self.backs += 1
        self.taps.append("back")

    def shortcut(self, name):
        self.shortcuts.append(name)
        self.taps.append(("key", name))


class RestartDevice(FakeDevice):
    def tap(self, x, y):
        self.taps.append((x, y))
        if (x, y) == (643, 504):
            self.exit_time = self.now
            self.focus = False


class PassthroughVision:
    def __init__(self):
        self.reads = 0

    def read(self, image):
        self.reads += 1
        return image


def _make_runner(
    frames,
    *,
    device_cls=FakeDevice,
    is_pc=False,
    serial="",
    auto_launch=True,
    restart_after_update=True,
    timeout=30,
    timing=None,
    options=None,
    **device_kw,
):
    dev = device_cls(frames, is_pc=is_pc, **device_kw)
    events = []

    def emit(kind, **fields):
        events.append((kind, fields))

    def wait(seconds=0):
        dev.now += seconds

    runner = Runner(
        dev,
        PassthroughVision(),
        emit,
        wait=wait,
        clock=lambda: dev.now,
        serial=serial or ("pc-cn-1" if is_pc else "127.0.0.1:16416"),
        auto_launch=auto_launch,
        restart_after_update=restart_after_update,
        timeout=timeout,
        timing=timing or Timing(page_seconds=10, poll_ms=500, post_tap_ms=500),
        options=options or TaskOptions(),
    )
    return runner, dev, events


# ---------------------------------------------------------------------------
# 1. Static validation & platform isolation
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 2. Normal title -> home entry, foreground prep, and auto-launch
# ---------------------------------------------------------------------------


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
    from tests.test_combat import stage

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


# ---------------------------------------------------------------------------
# 3. Already-at-target-page entry, cleanup, recovery, and daily_stage rewrite
# ---------------------------------------------------------------------------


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


def test_enter_reward_receipt_blocking_and_claim_levels_handoff(tmp_path):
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

    # With claim_levels=True and next_task="warrant" (not before_warrant) -> hands off cleanly.
    runner2, dev2, _ = _make_runner(
        [reward_view], options=TaskOptions(claim_levels=True)
    )
    session2 = PipelineSession(
        runner=runner2, request={"op": "run", "tasks": ["warrant"]}
    )
    session2.queue = ["enter", "warrant"]
    ok, session2 = execute_graph(session2, "Enter_Start", {}, reg, pipeline_dir=pdir)
    assert ok and session2.error is None
    assert session2.task_results["enter"] == (
        "done",
        "已确认物品画面，准备核对上次行录记录",
    )
    assert dev2.taps == []


# ---------------------------------------------------------------------------
# 4. Update download confirm & restart flows
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 5. Timeout & 12s login_pending handling
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 6. Dual-platform navigation: PC vs Android open_page & return_home
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "key,hotkey,label,dest_scene,dest_view_fn",
    [
        ("events", "F1", "城中大事", "signin", _pc_signin),
        ("guide", "F2", "待办事项", "training", _pc_training),
        ("warrant", "L", "侦探行令", "warrant_log", _pc_warrant_log),
    ],
)
def test_pc_open_page_uses_shortcuts_with_two_frame_world_anchor(
    tmp_path, key, hotkey, label, dest_scene, dest_view_fn
):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    city = _pc_city()
    dest = dest_view_fn()
    runner, dev, _ = _make_runner([city, city, dest], is_pc=True)
    runner.task = "sign" if key == "events" else "warrant" if key == "warrant" else "battle"
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
    session.scratch["nav.open"] = {"key": key, "label": label, "scenes": {dest_scene}}

    ok, session = execute_graph(session, "PC_OpenPage", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.shortcuts == [hotkey]
    assert dev.backs == 0
    assert dev.taps == [("key", hotkey)]
    assert session.scratch["nav.result_view"].scene == dest_scene

    # If the second frame changes (e.g. popup appears), shortcut must NOT be pressed.
    runner2, dev2, _ = _make_runner([city, _text_view("确认", pc=True)], is_pc=True)
    runner2.task = runner.task
    session2 = PipelineSession(runner=runner2, request={"op": "run", "tasks": ["enter"]})
    session2.scratch["nav.open"] = {"key": key, "label": label, "scenes": {dest_scene}}
    _ok, session2 = execute_graph(session2, "PC_OpenPage", {}, reg, pipeline_dir=pdir)
    assert isinstance(session2.error, Manual)
    assert dev2.shortcuts == []


def test_android_menu_and_close_reacquire_after_short_gaps(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()
    menu = _android_home(in_menu=True)
    box = _android_mailbox()
    runner, dev, _ = _make_runner([
        _android_home(), _android_home(), menu, _text_view(), _android_home(), menu, menu,
        box, box, _android_mailbox(with_close=False), box, box, _android_home(),
    ])
    runner.task = "mail"
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["mail"]})
    session.scratch["nav.open"] = {"key": "mail", "label": "邮箱", "scenes": {"mailbox"}}
    ok, session = execute_graph(session, "Android_OpenPage", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    ok, session = execute_graph(session, "Android_ReturnHome", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.taps == [(1190, 46), (1040, 213), (1185, 42)]


def test_pc_shortcut_and_exit_need_fresh_pairs_after_gaps(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()
    city, training, gap = _pc_city(), _pc_training(), _text_view(pc=True)
    runner, dev, _ = _make_runner([
        city, gap, city, city, training, training, gap, training, training, city,
    ], is_pc=True)
    runner.task = "battle"
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["battle"]})
    session.scratch["nav.open"] = {"key": "guide", "label": "待办事项", "scenes": {"training"}}
    ok, session = execute_graph(session, "PC_OpenPage", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    ok, session = execute_graph(session, "PC_ReturnHome", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.taps == [("key", "F2"), "back"]


def test_pc_open_page_esc_menu_for_mail_and_transition_grace(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    city = _pc_city()
    esc_menu = _pc_esc_menu(with_mail=True)
    pc_mb = _pc_mailbox()
    # Provide enough slow frames after clicking mail to trigger +20s transition grace once!
    slow_frames = [View((1280, 720), [], pc=True)] * 22
    runner, dev, events = _make_runner(
        [city, city, esc_menu, esc_menu, *slow_frames, pc_mb],
        is_pc=True,
        timing=Timing(page_seconds=10, poll_ms=500, post_tap_ms=500),
    )
    runner.task = "mail"
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["mail"]})
    session.scratch["nav.open"] = {"key": "mail", "label": "邮箱", "scenes": {"mailbox"}}

    ok, session = execute_graph(session, "PC_OpenPage", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.shortcuts == []
    assert dev.backs == 1
    assert dev.taps == ["back", (944, 217)]
    assert session.scratch["nav.result_view"].scene == "mailbox"
    assert any("继续等待 20 秒，不重复点击" in d.get("message", "") for _, d in events)


def test_pc_return_home_waits_for_stable_exit_anchor_and_rejects_changed_page(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    first = _pc_training()
    shifted = _pc_training()
    shifted.hits[0] = _hit("待办事项", 112, 32)
    runner, dev, _ = _make_runner([first, shifted, shifted, _pc_city()], is_pc=True)
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
    ok, session = execute_graph(session, "PC_ReturnHome", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.backs == 1
    assert dev.taps == ["back"]

    # Changed page mid-check must abort without sending Esc.
    runner2, dev2, _ = _make_runner([first, _pc_city()], is_pc=True)
    session2 = PipelineSession(runner=runner2, request={"op": "run", "tasks": ["enter"]})
    _ok, session2 = execute_graph(session2, "PC_ReturnHome", {}, reg, pipeline_dir=pdir)
    assert isinstance(session2.error, Manual)
    assert "PC 页面已变化" in str(session2.error)
    assert dev2.backs == 0


def test_pc_return_from_fortnight_when_header_ocr_includes_the_icon(tmp_path):
    def event(header):
        return View(
            (1280, 720),
            [
                header,
                _hit("十四日推演", 92, 143),
                _hit("十四日推演", 1144, 157),
                _hit("已领取", 983, 383),
                _hit("明日可领", 694, 416),
                _icon("close", 1230, 40),
            ],
            pc=True,
        )

    wide = event(Hit("城中大事", (26, 25, 118, 37)))
    narrow = event(Hit("城中大事", (60, 31, 80, 24)))
    runner, dev, _ = _make_runner([wide, narrow, _pc_city()], is_pc=True)
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
    ok, session = execute_graph(session, "PC_ReturnHome", {}, _registry(), pipeline_dir=_pipeline_dir(tmp_path))
    assert ok and session.error is None
    assert dev.taps == ["back"]

    narrow.hits.pop(0)
    assert pc_ui.exit_anchor(narrow) is None


def test_android_open_page_uses_icons_never_shortcuts(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    home = _android_home(in_menu=False)
    menu = _android_home(in_menu=True)
    signin = _android_signin()
    runner, dev, _ = _make_runner([home, home, menu, menu, signin], is_pc=False)
    runner.task = "sign"
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["sign"]})
    session.scratch["nav.open"] = {
        "key": "events",
        "label": "城中大事",
        "scenes": {"event_list", "signin"},
    }
    ok, session = execute_graph(session, "Android_OpenPage", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.shortcuts == []
    assert dev.taps == [(1190, 46), (280, 310)]
    assert session.scratch["nav.result_view"].scene == "signin"


def test_android_return_home_close_icon_and_mailbox_back_fallback(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # Mailbox with close icon -> taps close icon.
    mb_close = _android_mailbox(with_close=True)
    runner, dev, _ = _make_runner([mb_close, mb_close, _android_home()], is_pc=False)
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
    ok, session = execute_graph(session, "Android_ReturnHome", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.taps == [(1185, 42)]
    assert dev.backs == 0

    # Mailbox without close icon -> 2nd frame check + Android back.
    mb_no_close = _android_mailbox(with_close=False)
    runner2, dev2, _ = _make_runner(
        [mb_no_close, mb_no_close, _android_home()], is_pc=False
    )
    session2 = PipelineSession(
        runner=runner2, request={"op": "run", "tasks": ["enter"]}
    )
    ok, session2 = execute_graph(
        session2, "Android_ReturnHome", {}, reg, pipeline_dir=pdir
    )
    assert ok and session2.error is None
    assert dev2.backs == 1
    assert dev2.taps == ["back"]


def test_nav_timeout_after_transition_grace(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # Android menu tap -> target never arrives -> waits page_seconds + 20s grace -> Manual.
    menu = _android_home(in_menu=True)
    runner, dev, events = _make_runner(
        [menu, menu, View((1280, 720), [])],
        is_pc=False,
        timing=Timing(page_seconds=10, poll_ms=500, post_tap_ms=500),
    )
    runner.task = "sign"
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["sign"]})
    session.scratch["nav.open"] = {
        "key": "events",
        "label": "城中大事",
        "scenes": {"event_list", "signin"},
    }
    _ok, session = execute_graph(session, "Android_OpenPage", {}, reg, pipeline_dir=pdir)
    assert isinstance(session.error, Manual)
    assert "城中大事页面未打开" in str(session.error)
    assert dev.taps == [(280, 310)]  # Never taps a second time!
    assert dev.now >= 30.0
    assert any("继续等待 20 秒，不重复点击" in d.get("message", "") for _, d in events)


def test_open_page_and_return_home_subgraph_helpers_dual_platform(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    def outer_flow(session, context, _argv, _params):
        view = open_page(session, context, "events", "城中大事", {"signin", "event_list"})
        assert view.scene in {"signin", "event_list"}
        return_home(session, context, view)
        session.record_task("growth", "done", "nav_ok")
        return True

    reg.register_action("Test_OuterNav", outer_flow)
    (pdir / "test_outer.json").write_text(
        '{"Growth_Start": {"recognition": {"type": "DirectHit"}, "action": {"type": "Custom", "param": {"custom_action": "Test_OuterNav"}}, "pre_delay": 0, "post_delay": 0}}',
        encoding="utf-8",
    )

    # PC: F1 -> signin -> Esc -> city
    city = _pc_city()
    pc_sign = _pc_signin()
    pc_runner, pc_dev, _ = _make_runner(
        [city, city, pc_sign, pc_sign, city], is_pc=True
    )
    assert (
        run_pipeline(pc_runner, {"op": "growth"}, registry=reg, pipeline_dir=pdir)
        == "done"
    )
    assert pc_dev.shortcuts == ["F1"]
    assert pc_dev.backs == 1

    # Android: tap menu -> tap events -> signin -> tap close -> home
    home = _android_home(in_menu=False)
    menu = _android_home(in_menu=True)
    and_sign = _android_signin()
    and_runner, and_dev, _ = _make_runner(
        [home, home, menu, menu, and_sign, and_sign, home], is_pc=False
    )
    assert (
        run_pipeline(and_runner, {"op": "growth"}, registry=reg, pipeline_dir=pdir)
        == "done"
    )
    assert and_dev.shortcuts == []
    assert and_dev.taps == [(1190, 46), (280, 310), (1185, 42)]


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


def _monthly_card_claim(days="28", *, pc=False, dx=0):
    return View(
        (1280, 720),
        [_hit(f"剩余天数:{days}", 663, 202 if pc else 168, 0.95),
         _hit("点击领取", 638 + dx, 566 if pc else 620, 1.0)],
        pc=pc,
    )


def _monthly_card_reward(days="28", qty="90", *, pc=False, dx=0):
    hits = [
        _hit(f"剩余天数:{days}", 663, 202 if pc else 168, 0.98),
        _hit("点击空白区域关闭", 639 + dx, 566 if pc else 619, 0.998),
    ]
    if qty:
        hits.append(_hit(qty, 640, 402, 0.96))
    return View((1280, 720), hits, pc=pc)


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
