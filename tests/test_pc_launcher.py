"""A stale official-launcher window must not receive a click after OCR."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from msa import pc
from msa.adb import DeviceError, FocusLost
from msa.flow import Manual
from msa.pc_window import Window
from msa.vision import Hit, View
from tests.test_pc_adaptation import replay
from tests.test_pc_layout import hit, page

WINDOW = Window(18, 46, (828, 136), (1296, 736), False)
MOVED = replace(WINDOW, origin=(812, 139))
PLAY = View(WINDOW.size, [Hit("开始游戏", (1094, 579, 80, 18), 1)], pc=True)
DIALOG = replace(WINDOW, hwnd=33, origin=(1253, 358), size=(444, 290))
CONFIG_ERROR = View(DIALOG.size, [
    Hit("获取配置異常", (34, 23, 96, 16), .964),
    Hit("请稍后重试或联系客服。(-25)", (128, 133, 186, 16), .985),
    Hit("好的", (209, 233, 26, 16), 1),
], pc=True)


def setup_launcher(monkeypatch):
    desktop = SimpleNamespace(window=WINDOW, active=True, game=None)
    desktop.elevated = lambda pid: False
    desktop.foreground_dialog = lambda w: None
    desktop.locate = lambda path, launcher=False: (
        desktop.window if launcher else desktop.game
    )
    desktop.focused = lambda w: desktop.active and w == desktop.window
    desktop.read = lambda hwnd: desktop.window
    desktop.activate = Mock()
    bindings = []
    taps = []

    def bind(d, w, wait):
        bindings.append(w)
        return SimpleNamespace(window=w, image=lambda: w, click=lambda *pt: taps.append((w, pt)))

    monkeypatch.setattr(pc, "Channel", bind)
    monkeypatch.setattr(pc, "check_stopped", Mock(return_value=frozenset({WINDOW.pid})))
    device = pc.PCDevice.__new__(pc.PCDevice)
    device.desktop = desktop
    device.wait = Mock()
    device.emit = Mock()
    device.game = "game"
    return device, bindings, taps


def test_wait_for_models_before_binding_and_do_not_launch_twice(tmp_path, monkeypatch):
    device, bindings, taps = setup_launcher(monkeypatch)
    path = tmp_path / "Launcher.exe"
    path.touch()
    (tmp_path / "1").mkdir()
    (tmp_path / "1" / "SilverPalaceLauncherCN.exe").touch()
    monkeypatch.setenv("MSA_PC_LAUNCHER", str(path))

    def cold_load():
        assert not bindings
        device.desktop.window = MOVED
        return SimpleNamespace(read=lambda _: PLAY)

    device._start(cold_load)
    assert bindings == [MOVED]
    assert taps == [(MOVED, (1134, 588))]


def test_start_keeps_preexisting_tray_pid_after_launcher_is_revealed(tmp_path, monkeypatch):
    device, _, taps = setup_launcher(monkeypatch)
    path = tmp_path / "Launcher.exe"
    path.touch()
    (tmp_path / "1").mkdir()
    (tmp_path / "1" / "SilverPalaceLauncherCN.exe").touch()
    monkeypatch.setenv("MSA_PC_LAUNCHER", str(path))
    device.desktop.window = None
    device._open_launcher = Mock(side_effect=lambda _: setattr(device.desktop, "window", WINDOW))
    device._launch_when_ready = Mock(return_value=None)
    vision = SimpleNamespace()
    device._start(vision)
    device._open_launcher.assert_called_once_with(path)
    device._launch_when_ready.assert_called_once_with(path, vision, previous_pids={WINDOW.pid})
    assert not taps


@pytest.mark.parametrize("cause", ["move", "focus", "replace"])
def test_stale_frames_are_discarded_before_launch(monkeypatch, cause):
    device, bindings, taps = setup_launcher(monkeypatch)
    frames = []

    def read(window):
        frames.append(window)
        if len(frames) == 2:
            if cause == "move":
                device.desktop.window = MOVED
            elif cause == "replace":
                device.desktop.window = replace(WINDOW, hwnd=47)
            else:
                device.desktop.active = False
        return PLAY

    def wait(seconds):
        if seconds and len(frames) == 2:
            device.desktop.active = True

    device.wait = wait
    device._launch_when_ready("launcher", SimpleNamespace(read=read))
    assert len(frames) == 4
    assert bindings == [WINDOW, device.desktop.window]
    assert frames[2:] == [device.desktop.window] * 2
    assert taps == [(device.desktop.window, (1134, 588))]
    assert device.desktop.activate.call_count == 1


def test_user_moved_away_no_forced_focus_or_input(monkeypatch):
    device, _, taps = setup_launcher(monkeypatch)

    def read(w):
        device.desktop.active = False
        return PLAY

    with pytest.raises(DeviceError, match="前台"):
        device._launch_when_ready("launcher", SimpleNamespace(read=read))
    assert device.desktop.activate.call_count == 1
    assert not taps


@pytest.mark.parametrize("outcome", ["focus", "client", "timeout", "cancel", "dialog"])
def test_first_launcher_focus_uses_remaining_startup_time(monkeypatch, outcome):
    device, bindings, taps = setup_launcher(monkeypatch)
    desk = device.desktop
    desk.active = False
    now = 0.
    device.startup_deadline = 12.
    monkeypatch.setattr(pc.time, "monotonic", lambda: now)

    def wait(seconds):
        nonlocal now
        now += seconds
        if now >= 6:
            if outcome == "cancel":
                raise DeviceError("F10")
            if outcome == "client":
                desk.game = MOVED
            if outcome == "focus":
                desk.window = MOVED

    def activate(window):
        assert window == desk.window and now < device.startup_deadline
        if outcome == "focus" and now >= 6:
            desk.active = True

    device.wait = wait
    desk.activate.side_effect = activate
    if outcome == "dialog":
        desk.foreground_dialog = lambda _: DIALOG
    vision = Mock()
    vision.read.return_value = PLAY
    if outcome in ("timeout", "cancel", "dialog"):
        with pytest.raises(DeviceError, match="F10" if outcome == "cancel" else "超时"):
            device._launch_when_ready("launcher", vision)
        if outcome != "cancel":
            assert now == pytest.approx(device.startup_deadline)
    else:
        device._launch_when_ready("launcher", vision)
    if outcome == "dialog":
        desk.activate.assert_not_called()
    else:
        assert any(c.args == ("pc_focus",) for c in device.emit.call_args_list)
    if outcome == "focus":
        assert bindings == [MOVED] and vision.read.call_count == 2
        assert taps == [(MOVED, (1134, 588))]
    else:
        assert not taps and not any(w != DIALOG for w in bindings)


def test_launcher_waiting_is_diagnosed_and_never_clicked(monkeypatch):
    device, _, taps = setup_launcher(monkeypatch)
    waiting = replace(PLAY, hits=[replace(PLAY.hits[0], text="等待中...")])
    with pytest.raises(DeviceError, match="等待中.*未检测到游戏进程"):
        device._launch_when_ready("launcher", SimpleNamespace(read=lambda _: waiting))
    assert not taps
    assert not pc.play_button(replace(PLAY, hits=waiting.hits + PLAY.hits))
    frames = iter((PLAY, waiting, PLAY, PLAY))
    device._launch_when_ready("launcher", SimpleNamespace(read=lambda _: next(frames)))
    assert taps == [(WINDOW, (1134, 588))]


@pytest.mark.parametrize("after", ["ready", "waiting", "running", "tray", "dialog", "focus", "unknown",
                                   "hidden_pid", "new_pid"])
def test_only_reopen_a_preexisting_stuck_launcher_once(monkeypatch, after):
    device, _, taps = setup_launcher(monkeypatch)
    desk = device.desktop
    new = replace(WINDOW, pid=87, hwnd=120)
    now = [0.]
    monkeypatch.setattr(pc.time, "monotonic", lambda: now[0])
    device.wait = lambda seconds: now.__setitem__(0, now[0] + seconds + .10)
    waiting = replace(PLAY, hits=[replace(PLAY.hits[0], text="等待中")])
    def read(w):
        if after == "unknown" and pc.check_stopped.called:
            return replace(PLAY, hits=[])
        return PLAY if w == new and after != "waiting" else waiting
    vision = SimpleNamespace(read=read)

    def check():
        if after == "running":
            raise pc.ClientRunning("loading")
        if after == "focus":
            desk.active = False
        if after == "hidden_pid":
            return frozenset({WINDOW.pid})
        if after == "new_pid" and desk.request_close.called:
            return frozenset({new.pid})
        return frozenset()

    monkeypatch.setattr(pc, "check_stopped", Mock(side_effect=check))
    desk.request_close = Mock(side_effect=lambda w: setattr(desk, "window", None))
    desk.executable = lambda pid: "launcher" if after == "tray" or now[0] < 52 else None
    desk.foreground_dialog = lambda w: DIALOG if after == "dialog" and now[0] >= 35 else None
    device._open_launcher = Mock(side_effect=lambda _: setattr(desk, "window", new))

    def start():
        return device._launch_when_ready("launcher", vision, previous_pids={WINDOW.pid})

    if after in ("ready", "running"):
        start()
    else:
        with pytest.raises(DeviceError):
            start()
    assert device._open_launcher.call_count == int(after in ("ready", "waiting"))
    assert desk.request_close.call_count == int(after in ("ready", "waiting", "tray", "hidden_pid", "new_pid"))
    assert taps == ([(new, (1134, 588))] if after == "ready" else [])


@pytest.mark.parametrize("before_click", [True, False])
def test_launcher_error_before_or_after_click_never_receives_input(monkeypatch, before_click):
    device, bindings, taps = setup_launcher(monkeypatch)
    vision = SimpleNamespace(read=lambda w: CONFIG_ERROR if w == DIALOG else PLAY)
    device.desktop.foreground_dialog = lambda w: DIALOG if before_click or taps else None
    with pytest.raises(DeviceError, match=r"获取配置异常.*-25"):
        owner = device._launch_when_ready("launcher", vision)
        device._wait_for_client((owner, vision))
    assert bindings[-1] == DIALOG
    assert taps == ([] if before_click else [(WINDOW, (1134, 588))])


def test_config_error_requires_exact_dialog_and_discards_stale_frame(monkeypatch):
    device, bindings, taps = setup_launcher(monkeypatch)
    vision = SimpleNamespace(read=lambda w: CONFIG_ERROR)
    for other in (None, MOVED, replace(DIALOG, origin=(0, 0))):
        device.desktop.foreground_dialog = Mock(return_value=other)
        device._check_launcher_dialog(WINDOW, vision)
    assert not bindings
    for hits in (CONFIG_ERROR.hits[1:], CONFIG_ERROR.hits[:-1], PLAY.hits):
        assert not pc.launcher_config_error(replace(CONFIG_ERROR, hits=hits))
    device.desktop.foreground_dialog = Mock(side_effect=[DIALOG, None])
    device._check_launcher_dialog(WINDOW, vision)
    assert bindings == [DIALOG] and not taps


def test_foreground_dialog_ignores_unrelated_process_or_replaced_owner():
    desktop = pc.Desktop.__new__(pc.Desktop)
    desktop.u = Mock()
    desktop.u.GetForegroundWindow.return_value = DIALOG.hwnd
    desktop.u.IsIconic.return_value = False
    windows = {WINDOW.hwnd: WINDOW, DIALOG.hwnd: DIALOG}
    desktop.read = windows.get
    assert desktop.foreground_dialog(WINDOW) == DIALOG
    assert desktop.foreground_dialog(MOVED) is None
    windows[DIALOG.hwnd] = replace(DIALOG, pid=98)
    assert desktop.foreground_dialog(WINDOW) is None


def test_start_progress_distinguishes_process_from_window(monkeypatch):
    device, _, taps = setup_launcher(monkeypatch)
    clock = [0.]
    monkeypatch.setattr(pc.time, "monotonic", lambda: clock[0])
    pc.check_stopped.side_effect = [None, pc.ClientRunning()]

    def wait(seconds):
        clock[0] += seconds
        if clock[0] >= 34:
            device.desktop.game = MOVED

    device.wait = wait
    assert device._wait_for_client(None) == MOVED
    notes = [c.kwargs["message"] for c in device.emit.call_args_list]
    assert len(notes) == 2 and "尚未检测到游戏进程" in notes[0] and "进程已启动" in notes[1]
    assert not taps


@pytest.mark.parametrize("clicked,process,window", [
    (67, 68, 101), (67, 82, 101), (82, 83, 86), (82, 83, 111), (67, 68, None),
])
def test_confirmed_game_process_credits_launcher_time_only_once(monkeypatch, clicked, process, window):
    device, _, taps = setup_launcher(monkeypatch)
    clock = [clicked]
    monkeypatch.setattr(pc.time, "monotonic", lambda: clock[0])
    device.startup_timeout = 90
    device.startup_deadline = 90

    def check():
        if clock[0] >= process:
            raise pc.ClientRunning("loading")
        return frozenset()

    def wait(seconds):
        clock[0] += seconds
        if window and clock[0] >= window:
            device.desktop.game = MOVED
        assert clock[0] <= clicked + 90

    pc.check_stopped.side_effect = check
    device.wait = wait
    launch = WINDOW, SimpleNamespace(read=lambda _: PLAY)
    if window:
        assert device._wait_for_client(launch) == MOVED
    else:
        with pytest.raises(DeviceError, match="超时"):
            device._wait_for_client(launch)
        assert clock[0] == pytest.approx(clicked + 90)
    assert device.startup_deadline == pytest.approx(clicked + 90)
    assert not taps


def test_late_process_check_cannot_revive_expired_start(monkeypatch):
    device, _, taps = setup_launcher(monkeypatch)
    clock = [82.]
    monkeypatch.setattr(pc.time, "monotonic", lambda: clock[0])
    device.startup_timeout = device.startup_deadline = 90
    device.wait = lambda delay: clock.__setitem__(0, clock[0] + delay)

    def slow_check():
        clock[0] += 3
        raise pc.ClientRunning("loading")

    pc.check_stopped.side_effect = slow_check
    with pytest.raises(DeviceError, match="超时"):
        device._wait_for_client((WINDOW, SimpleNamespace(read=lambda _: PLAY)))
    pc.check_stopped.assert_called_once()
    assert device.startup_deadline == 90 and not taps


def test_slow_cold_launcher_and_window_share_the_configured_time(monkeypatch):
    device, _, taps = setup_launcher(monkeypatch)
    clock = [0.]
    monkeypatch.setattr(pc.time, "monotonic", lambda: clock[0])
    device.startup_timeout = 45
    device.startup_deadline = 45
    device.wait = lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    blank = replace(PLAY, hits=[])
    vision = SimpleNamespace(read=lambda _: PLAY if clock[0] > 37 else blank)
    owner = device._launch_when_ready("launcher", vision)
    assert 37 <= clock[0] < 40
    assert taps == [(WINDOW, (1134, 588))]
    with pytest.raises(DeviceError, match="超时"):
        device._wait_for_client((owner, vision))
    assert clock[0] == pytest.approx(45) and len(taps) == 1


@pytest.mark.parametrize("ready_at", [7, 30])
def test_cold_capture_uses_remaining_startup_time_without_relaunch(monkeypatch, ready_at):
    device, _, taps = setup_launcher(monkeypatch)
    clock = [0.]
    monkeypatch.setattr(pc.time, "monotonic", lambda: clock[0])
    device.wait = lambda delay: clock.__setitem__(0, clock[0] + delay)
    device.startup_timeout = 12
    device.root = "root"
    monkeypatch.setattr(pc, "install", lambda: (device.root, None))
    client = replace(WINDOW, size=(3440, 1440))
    device.desktop.window = client
    device.desktop.watch_client = Mock()
    device.desktop.guard = Mock()
    device._start = Mock(side_effect=lambda v: setattr(device.desktop, "game", client))
    attempts = []

    def connect(_desktop, window, _wait):
        attempts.append(clock[0])
        assert window == client
        if clock[0] < ready_at:
            raise pc.CaptureNotReady("窗口刚出现")
        return SimpleNamespace(window=window)

    monkeypatch.setattr(pc, "Channel", connect)
    if ready_at < device.startup_timeout:
        device.prepare(None, True)
        assert ready_at <= clock[0] < device.startup_timeout
        device.desktop.watch_client.assert_called_once_with(client)
    else:
        with pytest.raises(DeviceError, match="超时"):
            device.prepare(None, True)
        assert clock[0] == pytest.approx(device.startup_timeout)
        device.desktop.watch_client.assert_not_called()
    assert len(attempts) > 3 and not taps
    device._start.assert_called_once()


def test_launcher_ocr_that_outlives_the_deadline_never_clicks(monkeypatch):
    device, _, taps = setup_launcher(monkeypatch)
    clock = [0.]
    monkeypatch.setattr(pc.time, "monotonic", lambda: clock[0])
    device.startup_deadline = 10

    def read(window):
        clock[0] += 6
        return PLAY

    with pytest.raises(DeviceError, match="超时"):
        device._launch_when_ready("launcher", SimpleNamespace(read=read))
    assert not taps


@pytest.mark.parametrize("change", [
    "flicker", "missing", "dialog", "switched", "other_prompt", "lost_menu", "late_dialog"
])
def test_title_waits_for_two_fresh_matching_prompts(change):
    loading = page(("公告", 1237, 180), ("设置", 1237, 247), ("登出", 1237, 313),
                   ("修复", 1237, 381), ("退出", 1237, 663))
    assert loading.scene == "title_loading"
    title = replace(loading, hits=[*loading.hits, hit("CLICKTOSTART", 640, 509, "start")])
    assert title.scene == "title"
    frames = {
        "flicker": (loading, title, title),
        "missing": (loading,) * 13,
        "dialog": (loading, replace(title, hits=[*title.hits, hit("确认", 640, 350)])),
        "switched": (loading,) + (page(),) * 12,
        "lost_menu": (loading, title) + (replace(title, hits=title.hits[-1:]),) * 11,
        "late_dialog": (loading, title, replace(title, hits=[*title.hits, hit("确认", 640, 350)])),
        "other_prompt": (loading, replace(loading, hits=[*loading.hits, hit("开始", 640, 510, "start")])),
    }
    runner, taps = replay(*frames[change])
    runner.task = "enter"
    if change == "flicker":
        runner.press(title, "start", "进入游戏")
        assert taps == [(640, 509)]
        with pytest.raises(Manual, match="不重复"):
            runner.press(title, "start", "进入游戏")
    else:
        with pytest.raises(Manual):
            runner.press(title, "start", "进入游戏")
        assert not taps


@pytest.mark.parametrize(
    "case", ["running", "unknown", "ambiguous", "blocked", "stopped"]
)
def test_guard_does_not_dispatch_in_uncertain_state(monkeypatch, case):
    device, _, taps = setup_launcher(monkeypatch)
    vision = Mock()
    vision.read.return_value = PLAY
    if case == "running":
        pc.check_stopped.side_effect = pc.ClientRunning("已启动")
        device._launch_when_ready("launcher", vision)
        assert not taps
        return
    if case == "ambiguous":
        vision.read.return_value = replace(PLAY, hits=PLAY.hits * 2)
    if case == "unknown":
        pc.check_stopped.side_effect = ValueError("无法核实进程")
    if case == "blocked":
        io = Mock()
        io.click.side_effect = FocusLost("遮挡")
        monkeypatch.setattr(pc, "Channel", Mock(return_value=io))
    if case == "stopped":
        device.wait.side_effect = DeviceError("F10")
    with pytest.raises((DeviceError, ValueError)):
        device._launch_when_ready("launcher", vision)
    assert not taps
    if case == "blocked":
        io.click.assert_called_once()


def test_same_resolution_fullscreen_change_during_loading_rebinds_before_input(
    monkeypatch,
):
    original = replace(WINDOW, size=(1920, 1080), framed=True)
    fullscreen = replace(original, origin=(0, 0), framed=False)
    device, _, taps = setup_launcher(monkeypatch)
    device.desktop.window = fullscreen
    device.desktop.locate = lambda path: device.desktop.window
    device.desktop.guard = Mock()
    device.channel = Mock(window=original)
    device.channel.image.side_effect = FocusLost("模式变化")
    device._startup_until = float("inf")
    assert device.screenshot() == fullscreen
    assert not taps and device._startup_until == 0
    device.desktop.guard.assert_called_once_with(fullscreen)
    device.desktop.window = original
    assert not device.foreground()


@pytest.mark.parametrize("check_focus", [True, False])
def test_cold_splash_switch_to_ultrawide_discards_the_old_viewport(monkeypatch, check_focus):
    from PIL import Image

    from msa.flow import Runner
    from msa.ui_stability import observation_epoch
    from msa.viewport import ScreenDevice

    device, _, taps = setup_launcher(monkeypatch)
    splash = replace(WINDOW, size=(1920, 1080), framed=True)
    full = replace(splash, origin=(0, 0), size=(3440, 1440), framed=False)
    device.desktop.window = splash
    device.desktop.guard = Mock()
    device.desktop.watch_client = Mock()
    device.desktop.locate = lambda path: device.desktop.game
    device.root = "root"
    monkeypatch.setattr(pc, "install", lambda: (device.root, None))
    device._start = Mock(side_effect=lambda v: setattr(device.desktop, "game", splash))
    device.prepare(None, True)
    device.channel.image = Mock(side_effect=[Image.new("RGB", splash.size), FocusLost("启动切换")])
    screen = ScreenDevice(device)
    Runner.prepare_entry(SimpleNamespace(device=screen, clock=pc.time.monotonic, timeout=90))
    assert device.startup_deadline is None
    screen.screenshot()
    assert screen.point(640, 360) == (960, 540)
    before = observation_epoch()
    device.desktop.game = device.desktop.window = full
    fresh = Mock(window=full)
    fresh.image.side_effect = [Image.new("RGB", full.size), Image.new("RGB", splash.size)]
    monkeypatch.setattr(pc, "Channel", Mock(return_value=fresh))
    if check_focus:
        assert screen.foreground()
        with pytest.raises(FocusLost, match="尚未重新观察"):
            screen.tap(640, 360)
    screen.screenshot()
    assert observation_epoch() != before and device._startup_until == 0
    assert screen.point(640, 360) == (1720, 720)
    with pytest.raises(DeviceError, match="分辨率发生变化"):
        screen.screenshot()
    fresh.click.assert_not_called()
    assert not taps


@pytest.mark.parametrize(
    "reason", ["pid", "focus", "size", "replaced", "moved", "after_click", "timeout"]
)
def test_client_never_rebinds_on_unrelated_changes(monkeypatch, reason):
    original = replace(WINDOW, size=(1920, 1080), framed=True)
    device, _, taps = setup_launcher(monkeypatch)
    target = replace(original, origin=(0, 0), framed=False)
    if reason == "pid":
        target = replace(target, pid=21)
    if reason == "focus":
        device.desktop.active = False
    if reason == "size":
        target = replace(target, size=(2560, 1440))
    if reason == "replaced":
        device._cold_launch = True
        target = replace(target, hwnd=43, size=(3440, 1440))
    if reason == "moved":
        target = replace(target, framed=True)
    device.channel = Mock(window=original)
    device.channel.image.side_effect = FocusLost("原画面失效")
    device.desktop.window = target
    device.desktop.locate = lambda path: target
    device._startup_until = 0 if reason == "timeout" else float("inf")
    if reason == "after_click":
        device.tap(902, 325)
    with pytest.raises(DeviceError if reason == "size" else FocusLost):
        device.screenshot()
    assert not taps


@pytest.mark.parametrize("case", ["cold", "clicked", "other_hwnd", "other_size", "background"])
def test_splash_resolution_change_never_resizes_or_rebinds(monkeypatch, case):
    device, bindings, taps = setup_launcher(monkeypatch)
    original = replace(WINDOW, size=(1920, 1080), framed=True)
    reset = replace(original, origin=(160, 16), size=(1600, 1000))
    if case == "other_hwnd":
        reset = replace(reset, hwnd=43)
    if case == "other_size":
        reset = replace(reset, size=(1600, 900))
    device._startup_until = float("inf")
    device.channel = Mock(window=original)
    device.channel.image.side_effect = FocusLost("启动切换")
    device.desktop.window = reset
    device.desktop.locate = lambda path: device.desktop.window
    device.desktop.guard = Mock()
    if case == "clicked":
        device.back()
    if case == "background":
        device.desktop.active = False
    with pytest.raises(DeviceError, match="启动切换" if case == "other_size" else "1920 × 1080"):
        device.screenshot()
    assert device.desktop.window == reset
    assert not bindings and not taps and not device.desktop.activate.called


def test_cold_launch_with_wrong_size_stops_without_changing_settings(monkeypatch, tmp_path):
    device, bindings, taps = setup_launcher(monkeypatch)
    device.root = tmp_path
    ini = tmp_path / "game.ini"
    ini.write_bytes(b"ResolutionSizeX=1600")
    monkeypatch.setattr(pc, "install", lambda: (tmp_path, ini))
    device._start = Mock(side_effect=lambda v: setattr(device.desktop, "game", MOVED))
    with pytest.raises(DeviceError, match="1296 × 736.*1920 × 1080"):
        device.prepare(Mock(), True)
    assert ini.read_bytes() == b"ResolutionSizeX=1600"
    assert not bindings and not taps and not device.desktop.activate.called
