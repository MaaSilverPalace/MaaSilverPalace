"""A stale official-launcher window must not receive a click after OCR."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from msa import pc
from msa.adb import DeviceError, FocusLost
from msa.pc_window import Window
from msa.vision import Hit, View

WINDOW = Window(18, 46, (828, 136), (1296, 736), False)
MOVED = replace(WINDOW, origin=(812, 139))
PLAY = View(WINDOW.size, [Hit("开始游戏", (1094, 579, 80, 18), 1)], pc=True)


def setup_launcher(monkeypatch):
    desktop = SimpleNamespace(window=WINDOW, active=True, game=None)
    desktop.elevated = lambda pid: False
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
    monkeypatch.setattr(pc, "check_stopped", Mock())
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


@pytest.mark.parametrize(
    "reason", ["pid", "focus", "size", "moved", "after_click", "timeout"]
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
    if reason == "moved":
        target = replace(target, framed=True)
    device.channel = Mock(window=original)
    device.channel.image.side_effect = FocusLost("原画面失效")
    device.desktop.window = target
    device.desktop.locate = lambda path: target
    device._startup_until = 0 if reason == "timeout" else float("inf")
    if reason == "after_click":
        device.tap(902, 325)
    with pytest.raises(FocusLost):
        device.screenshot()
    assert not taps
