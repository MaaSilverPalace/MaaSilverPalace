"""Offline Windows integration: no launcher, desktop input, energy or real data."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from msa import pc, pc_hud
from msa.adb import DeviceError, FocusLost
from msa.capabilities import resolve_template
from msa.combat_nav import world_motion
from msa.flow import Runner
from msa.pc_window import Channel, Desktop, Window
from msa.rotation import BASIC, Move
from msa.ui_stability import near, stable_pair
from msa.viewport import BASE, ScreenDevice, StaleFrame, Viewport
from msa.vision import Hit, View

READY = Window(12, 50, (200, 100), (1920, 1080), True)


@pytest.mark.parametrize("channels", [3, 4])
def test_frame_pool_preserves_bgr_colour_and_validates_the_window(channels):
    channel = Channel.__new__(Channel)
    channel.window = replace(READY, size=(5, 4))
    channel.guard = Mock()
    channel.io = Mock()
    job = channel.io.post_screencap.return_value
    pixels = np.zeros((4, 5, channels), dtype=np.uint8)
    pixels[2, 3, :3] = (20, 33, 109)
    job.get.return_value = pixels
    frame = channel.image()
    assert frame.getpixel((3, 2)) == (109, 33, 20)
    if channels == 3:
        assert frame.info["msa_bgr"] is pixels
    else:
        assert "msa_bgr" not in frame.info
    assert channel.guard.call_count == 2
    job.get.return_value = pixels[:2]
    with pytest.raises(DeviceError):
        channel.image()


def test_pc_capture_never_reuses_a_borrowed_or_previous_frame():
    channel = Channel.__new__(Channel)
    channel.window = replace(READY, size=(16, 9))
    channel.guard = Mock()
    channel.io = Mock()
    first = np.full((9, 16, 3), 77, dtype=np.uint8)
    borrowed = first.view()
    channel.io.post_screencap.return_value.get.side_effect = [first, borrowed]
    assert channel.image().info["msa_bgr"] is first
    assert "msa_bgr" not in channel.image().info


@pytest.mark.parametrize("size,tap", [((1920, 1080), (1506, 267)), ((2560, 1440), (2008, 356))])
def test_fast_cafe_frame_keeps_control_transform_and_invalidation(size, tap):
    pytest.importorskip("cv2")
    raw = Mock(is_pc=True)
    raw.screenshot.return_value = Image.new("RGB", size, (30, 87, 147))
    native = np.full((*size[::-1], 3), (147, 87, 30), dtype=np.uint8)
    raw.screenshot.return_value.info["msa_bgr"] = native
    device = ScreenDevice(raw)
    invalidated = Mock()
    device.set_invalidator(invalidated)
    view = device.screenshot(fast_pc=True)
    assert view.size == (1280, 720) and view.getpixel((400, 210)) == (30, 87, 147)
    assert view.info["msa_bgr"].shape == (720, 1280, 3)
    assert view.info["msa_bgr"][210, 400].tolist() == [147, 87, 30]
    device.tap(1004, 178)
    raw.tap.assert_called_once_with(*tap)
    assert invalidated.call_count == 2
    assert "msa_bgr" not in device.screenshot().info
    raw.screenshot.return_value = Image.new("RGB", (1280, 720))
    with pytest.raises(DeviceError):
        device.screenshot(fast_pc=True)


class FakeDesktop:
    def __init__(self, window=READY):
        self.window = window
        self.actions = []

    def read(self, hwnd):
        return self.window

    def locate(self, exe):
        return self.window

    def elevated(self, pid):
        return False

    def activate(self, window):
        self.actions.append("activate")

    def focused(self, window):
        return window is not None and window == self.window

    def guard(self, window):
        if not self.focused(window):
            raise FocusLost("失焦")


@pytest.mark.parametrize("failure", ["recover", "permanent", "replaced", "focus", "other", "deadline"])
def test_only_initial_frame_pool_connection_can_retry(monkeypatch, failure):
    device = pc.PCDevice.__new__(pc.PCDevice)
    device.desktop = desktop = FakeDesktop()
    device.game, device.emit, device.wait = "game", Mock(), Mock()
    desktop.watch_client = Mock()
    moved = replace(READY, size=(3440, 1440), origin=(0, 0), framed=False)
    channel = Mock()
    calls = []

    def connect(_desktop, window, _wait):
        calls.append(window)
        if failure == "other":
            raise DeviceError("权限")
        if failure == "permanent" or len(calls) == 1:
            desktop.window = replace(moved, pid=99) if failure == "replaced" else moved
            if failure == "focus":
                desktop.focused = lambda _: False
            if failure == "deadline":
                device.startup_deadline = pc.time.monotonic() - 1
            raise pc.CaptureNotReady("截图通道")
        return channel

    monkeypatch.setattr(pc, "Channel", connect)
    if failure == "recover":
        device.prepare(None, False)
        assert device.channel is channel and calls == [READY, moved]
        desktop.watch_client.assert_called_once_with(moved)
    else:
        error = {"permanent": "截图通道", "replaced": "窗口已变化", "focus": "失焦",
                 "other": "权限", "deadline": "超时"}[failure]
        with pytest.raises(DeviceError, match=error):
            device.prepare(None, False)
        assert len(calls) == (3 if failure == "permanent" else 1)
        desktop.watch_client.assert_not_called()
    assert not channel.mock_calls and desktop.actions == ["activate"]


@pytest.mark.parametrize("framed", [True, False])
@pytest.mark.parametrize("size", [(1600, 1000), (1280, 960), (5120, 1440), (1920, 1040)])
def test_wrong_size_is_reported_before_activation_or_input(monkeypatch, framed, size):
    desktop = FakeDesktop(replace(READY, size=size, framed=framed))
    channel = Mock()
    monkeypatch.setattr(pc, "Channel", channel)
    with pytest.raises(DeviceError, match=rf"{size[0]} × {size[1]}.*游戏设置.*1920 × 1080.*重试"):
        pc.prepare_window(desktop, desktop.window, lambda t: None)
    assert desktop.window.size == size and not desktop.actions and not channel.called


@pytest.mark.parametrize("framed", [True, False])
@pytest.mark.parametrize("size", [
    BASE, (1366, 768), (1920, 1080), (2560, 1440), (3840, 2160),
    (2520, 1080), (2560, 1080), (3440, 1440), (3840, 1600), (5120, 2160),
])
def test_accepts_pc_aspect_without_switching_mode(monkeypatch, framed, size):
    desktop = FakeDesktop(replace(READY, framed=framed, size=size))
    channel = Mock()
    monkeypatch.setattr(pc, "Channel", channel)
    assert pc.prepare_window(desktop, desktop.window, lambda t: None) == desktop.window
    assert desktop.window.framed == framed and desktop.actions == ["activate"]
    channel.assert_not_called()


@pytest.mark.parametrize("size", [(2520, 1080), (2560, 1080), (3440, 1440), (3840, 1600)])
def test_wide_controls_and_calibration_follow_height_and_anchor(size):
    width, height = size
    scale = height / 720
    frame = Image.new("RGB", size, "gray")
    assert Viewport.detect(frame) is None  # Android has its own layout.
    raw = Mock(is_pc=True)
    raw.screenshot.return_value = frame
    screen = ScreenDevice(raw)
    for x, y, native in [
        (96, 40, 96 * scale), (1190, 40, width - 90 * scale),
        (640, 310, width / 2), (160, 325, width / 2 - 480 * scale),
    ]:
        a, b = round(native), round(y * scale)
        frame.paste("red", (a - 6, b - 6, a + 6, b + 6))
        normalized = screen.screenshot()
        assert normalized.size == BASE and normalized.getpixel((x, y)) == (255, 0, 0)
        screen.tap(x, y)
        assert near(raw.tap.call_args.args, (a, b), 1)
        rect = screen.current.rect([a, b, round(24 * scale), round(18 * scale)])
        assert near(rect, [x, y, 24, 18], 1)
    with pytest.raises(ValueError):
        screen.current.rect([round(320 * scale), 15, 64, 32])


@pytest.mark.parametrize("size", [(2520, 1080), (3440, 1440), (3840, 1600)])
def test_wide_training_divider_does_not_move_the_next_click_to_the_edge(size):
    width = round(size[0] * 720 / size[1])
    mid = (width - 1280) // 2
    raw = Mock(is_pc=True)
    device = ScreenDevice(raw)

    def observe(i):
        frame = Image.new("RGB", (width, 720), "#191922")
        # The first frame is still dim. The line then moves and brightens.
        if i:
            frame.paste("white", (width - 199, 153 + i, width - 25, 160 + i))
        x = 230 + i
        frame.paste("red", (mid + x - 5, 211, mid + x + 5, 221))
        raw.screenshot.return_value = frame.resize(size)
        image = device.screenshot()
        if image.getpixel((x, 216))[0] > 230:
            return x, 216

    pair = stable_pair(Mock(), observe, lambda a, b: near(a, b, 4))
    assert pair == ((230, 216), (231, 216))
    device.tap(*pair[-1])
    raw.tap.assert_called_once_with(round((mid + 231) * size[0] / width), round(216 * size[1] / 720))


@pytest.mark.parametrize("width", [1680, 1720])
def test_wide_warrant_keeps_tabs_centred_and_content_on_both_edges(width):
    from PIL import ImageDraw

    frame = Image.new("RGB", (width, 720), "#171727")
    draw = ImageDraw.Draw(frame)
    draw.rectangle((60, 160, 110, 390), fill="white")
    mid = (width - 1280) // 2
    for x in (532, 592, 652):
        draw.rectangle((x + mid - 6, 36, x + mid + 6, 48), fill="white")
    assert not Viewport.detect(frame, pc=True).split
    draw.ellipse((mid + 509, 19, mid + 555, 65), outline="gold", width=3)
    viewport = Viewport.detect(frame, pc=True)
    assert viewport.split and viewport.point(592, 42) == (592 + mid, 42)
    bright = Image.new("RGB", frame.size, "#808080")
    bright.paste(frame, mask=frame.convert("L").point(lambda v: 255 if v > 150 else 0))
    assert not Viewport.detect(bright, pc=True).split
    for x, y, actual in [(360, 320, 360), (780, 175, 780 + 2 * mid)]:
        frame.putpixel((actual, y), (255, 0, 0))
        assert viewport.image(frame).getpixel((x, y)) == (255, 0, 0)
        assert viewport.point(x, y) == (actual, y)
        assert viewport.rect((actual, y, 12, 12)) == [x, y, 12, 12]


@pytest.mark.parametrize("size", [(2520, 1080), (3440, 1440)])
def test_wide_cafe_keeps_both_history_panels_and_start_button_intact(size):
    path, (x, y, *_), _ = resolve_template("coffee_header", pc=True)
    scale = size[1] / 720
    width = round(size[0] / scale)
    frame = Image.new("RGB", (width, 720), "#14141a")
    frame.paste("#eeddbc", (35, 136, 300, 200))
    frame.paste("#ffffff", (654, 204, 707, 218))
    # The first character of Peak history lies before the normal HUD seam.
    frame.paste("#ffffff", (width - 435, 242, width - 320, 260))
    with Image.open(path) as icon:
        frame.paste(icon, (x + 1, y))
    raw = frame.resize(size)
    viewport = Viewport.detect(raw, pc=True)
    normalized = viewport.image(raw)
    assert normalized.getpixel((701, 211)) == (255, 255, 255)
    assert normalized.getpixel((848, 251)) == (255, 255, 255)
    for px, py, actual in [(407, 275, 407), (679, 211, 679), (848, 251, width - 432),
                           (1110, 620, width - 170)]:
        point = viewport.point(px, py)
        assert near(point, (round(actual * scale), round(py * scale)), 1)
        assert viewport.rect((*point, 12, 12))[:2] == [px, py]


@pytest.mark.parametrize("resized", [(1920, 1080), (2560, 1080)])
def test_wide_layout_switch_discards_previous_observation(resized):
    panel = Image.new("RGB", (3440, 1440), "gray")
    field = panel.copy()
    field.paste("white", (120, 320, 240, 880))
    raw = Mock(is_pc=True)
    raw.screenshot.side_effect = [panel, field, field, Image.new("RGB", resized)]
    device = ScreenDevice(raw)

    def observe(i):
        device.screenshot()
        return 94 + i, 252

    pair = stable_pair(Mock(), observe, lambda a, b: near(a, b, 5))
    assert pair == ((95, 252), (96, 252))
    device.tap(*pair[1])
    raw.tap.assert_called_once_with(192, 504)
    with pytest.raises(DeviceError):
        device.screenshot()


def test_wide_esc_menu_keeps_both_tile_banks_over_a_detailed_backdrop():
    path, (x, y, *_), _ = resolve_template("mail", pc=True)
    with Image.open(path) as icon:
        stamp = icon.convert("RGB")
    background = Image.new("RGB", (1720, 720), "gray")
    background.paste("white", (60, 160, 120, 440))

    def frame(dx):
        image = background.copy()
        image.paste(stamp, (220 + x + dx, y))
        return image

    def read(image):
        # Stand in for OCR only. Locate the actual pixels after normalization.
        for dx in (-3, 0, 2):
            if image.crop((x + dx, y, x + dx + stamp.width, y + stamp.height)).tobytes() == stamp.tobytes():
                tiles = [Hit(text, (a - 8, b - 4, 16, 8)) for text, a, b in (
                    ("城中大事", 300, 319), ("角色", 445, 319), ("地图", 1050, 319), ("地产", 902, 399),
                )]
                return View(BASE, [*tiles, Hit.template("mail", (x + dx, y, *stamp.size), .98)], pc=True)
        return View(BASE, [], pc=True)

    raw = Mock(is_pc=True)
    raw.screenshot.side_effect = [frame(0), background, frame(-3), frame(2)]
    runner = Runner(ScreenDevice(raw), Mock(), Mock(), wait=lambda _: None)
    runner.vision.read.side_effect = read
    runner.task = "mail"
    runner.press(runner.observe(), "mail", "邮箱")
    assert raw.screenshot.call_count == 4
    raw.tap.assert_called_once_with(220 + x + 2 + stamp.width // 2, y + stamp.height // 2)


def test_window_pid_change_and_privilege_mismatch_cancel_before_activation():
    desktop = FakeDesktop(replace(READY, pid=900))
    with pytest.raises(FocusLost):
        pc.prepare_window(desktop, READY, lambda t: None)
    assert desktop.actions == []
    desktop.elevated = lambda pid: pid == READY.pid
    with pytest.raises(DeviceError, match="管理员"):
        pc.prepare_window(desktop, READY, lambda t: None)
    assert desktop.actions == []


def test_activation_retries_restores_then_stops_after_focus():
    desktop = FakeDesktop(replace(READY, size=(0, 0)))
    assert pc.status(desktop.window) == ("窗口已最小化", "恢复后核实")
    assert pc.status(None) == ("未启动", "待启动核实")
    desktop.focused = lambda window: window == READY

    def wake(window):
        desktop.actions.append(window.size)
        if len(desktop.actions) == 2:
            desktop.window = READY

    desktop.activate = wake
    emit = Mock()
    assert pc.prepare_window(desktop, desktop.window, lambda t: None, emit) == READY
    assert desktop.actions == [(0, 0), (0, 0)]
    assert [c.args for c in emit.call_args_list] == [("pc_focus",)] * 2


def test_focus_denied_is_bounded_and_cancellation_works():
    desktop = FakeDesktop()
    desktop.focused = lambda window: False
    with pytest.raises(FocusLost, match="激活"):
        pc.prepare_window(desktop, READY, lambda t: None)
    assert desktop.actions == ["activate"] * 4
    with pytest.raises(DeviceError, match="停止"):
        pc.prepare_window(desktop, READY, Mock(side_effect=DeviceError("停止")))
    assert len(desktop.actions) == 4


@pytest.mark.parametrize("outcome", ["delayed", "replaced", "denied", "stopped"])
def test_attach_to_running_client_uses_startup_budget(monkeypatch, outcome):
    clock = [0.]
    monkeypatch.setattr(pc.time, "monotonic", lambda: clock[0])
    device = pc.PCDevice.__new__(pc.PCDevice)
    device.desktop = desktop = FakeDesktop()
    device.game, device.emit, device.startup_timeout = "game", Mock(), 10
    desktop.watch_client = Mock()
    desktop.focused = lambda _: outcome == "delayed" and clock[0] >= 3.4
    channel = Mock()
    monkeypatch.setattr(pc, "Channel", channel)

    def wait(delay):
        clock[0] += delay
        if clock[0] >= 3.4:
            if outcome == "replaced":
                desktop.window = replace(READY, pid=900)
            if outcome == "stopped":
                raise DeviceError("停止")

    device.wait = wait
    if outcome == "delayed":
        device.prepare(None, False)
        channel.assert_called_once_with(desktop, READY, wait)
        assert 3.4 <= clock[0] < 5
    else:
        message = {"replaced": "窗口已变化", "denied": "激活", "stopped": "停止"}[outcome]
        with pytest.raises(DeviceError, match=message):
            device.prepare(None, False)
        channel.assert_not_called()
        if outcome == "denied":
            assert clock[0] == pytest.approx(10)


def test_minimized_window_is_restored_asynchronously():
    desktop = Desktop.__new__(Desktop)
    desktop.u = Mock()
    desktop.u.IsIconic.return_value = True
    desktop.activate(READY)
    desktop.u.ShowWindowAsync.assert_called_once_with(READY.hwnd, 9)
    desktop.u.SetForegroundWindow.assert_called_once_with(READY.hwnd)


def test_maximized_window_stays_maximized():
    desktop = Desktop.__new__(Desktop)
    desktop.u = Mock()
    desktop.u.IsIconic.return_value = False
    desktop.u.IsZoomed.return_value = True
    desktop.activate(READY)
    desktop.u.ShowWindowAsync.assert_not_called()
    desktop.u.SetForegroundWindow.assert_called_once_with(READY.hwnd)


def test_scan_never_writes_ini_or_resizes_even_for_legacy_requests(tmp_path, monkeypatch):
    from msa import __main__ as worker
    from msa import startup

    desktop = FakeDesktop()
    ini = tmp_path / "game.ini"
    ini.write_bytes(b"ResolutionSizeX=1600")
    monkeypatch.setattr(pc, "install", lambda: (tmp_path, ini))
    monkeypatch.setattr(pc, "Desktop", lambda: desktop)
    monkeypatch.setattr(pc, "USER", tmp_path)
    monkeypatch.delenv("MSA_PC_LAUNCHER", raising=False)
    monkeypatch.setattr(startup, "pc_launcher", lambda: "")
    emit = Mock()
    monkeypatch.setattr(worker, "emit", emit)
    req = {"op": "pc_display", "apply": True}
    assert worker.handle(req) == "done"
    assert emit.call_args.kwargs["size"] == "1920x1080"
    desktop.window = replace(READY, size=(1600, 1000))
    with pytest.raises(DeviceError, match="1600 × 1000.*1920 × 1080"):
        worker.handle(req)
    assert emit.call_args.kwargs["size"] == "1600x1000"
    assert "游戏设置" in emit.call_args.kwargs["message"]
    desktop.window = None
    assert worker.handle(req) == "done"
    assert emit.call_args.kwargs["size"] == "待启动核实"
    assert ini.read_bytes() == b"ResolutionSizeX=1600"
    assert not (tmp_path / "pc-resolution").exists() and not desktop.actions
    with pytest.raises(DeviceError, match="安装目录"):
        pc.PCDevice(pc.identity(tmp_path / "other"), lambda t: None, emit)


@pytest.mark.parametrize("custom", [True, False])
@pytest.mark.parametrize("elevated", [True, False])
def test_scan_checks_the_same_launcher_as_start_without_activation(
    tmp_path, monkeypatch, custom, elevated
):
    from msa import startup

    detected = tmp_path / "auto" / "Launcher.exe"
    selected = tmp_path / "other" / "Launcher.exe"
    lookup = Mock(return_value=str(detected))
    monkeypatch.setattr(startup, "pc_launcher", lookup)
    monkeypatch.setenv("MSA_PC_LAUNCHER", str(selected) if custom else "")
    desktop = FakeDesktop(None)
    desktop.locate = Mock(side_effect=[None, READY])
    desktop.elevated = lambda pid: elevated and pid == READY.pid
    monkeypatch.setattr(pc, "Desktop", lambda: desktop)
    monkeypatch.setattr(pc, "install", lambda: (tmp_path, None))
    monkeypatch.setattr(pc, "USER", tmp_path)
    emit = Mock()
    assert pc.scan(emit, lambda _: None) == "done"
    emit.assert_any_call("pc", path=str(selected if custom else detected))
    assert lookup.call_count == int(not custom)
    desktop.locate.assert_called_with(selected if custom else detected, launcher=True)
    assert bool(emit.call_args.kwargs["warning"]) == elevated
    assert emit.call_args.kwargs["mode"] == "未启动"
    assert not desktop.actions


def test_foreground_geometry_and_covered_point_guards(monkeypatch):
    desktop = Desktop.__new__(Desktop)
    desktop.u = Mock()
    desktop.u.GetAsyncKeyState.return_value = 0
    desktop.u.GetForegroundWindow.return_value = READY.hwnd
    desktop.u.IsIconic.return_value = False
    desktop.u.WindowFromPoint.return_value = READY.hwnd
    desktop.u.GetAncestor.return_value = READY.hwnd
    desktop.read = lambda hwnd: READY
    desktop.guard(READY, (0, 0))
    with pytest.raises(DeviceError, match="超出"):
        desktop.guard(READY, (1920, 0))
    desktop.u.GetAncestor.return_value = 99
    with pytest.raises(FocusLost, match="遮挡"):
        desktop.guard(READY, (960, 540))
    monkeypatch.setenv("MSA_PIPE", "1")
    monkeypatch.setenv("MSA_DESKTOP_PID", "87")
    desktop.read = lambda hwnd: READY if hwnd == READY.hwnd else replace(READY, hwnd=99, pid=87)
    with pytest.raises(FocusLost, match="助手窗口遮挡"):
        desktop.guard(READY, (960, 540))
    with pytest.raises(FocusLost):
        desktop.guard(replace(READY, origin=(208, 100)))
    desktop.u.GetForegroundWindow.return_value = 33
    with pytest.raises(FocusLost):
        desktop.guard(READY)
    for state in (-32768, 1):
        desktop.u.GetAsyncKeyState.return_value = state
        with pytest.raises(DeviceError, match="F10"):
            desktop.guard(READY)


def test_pc_screen_maps_menu_taps_scroll_and_combat_separately():
    raw = pc.PCDevice.__new__(pc.PCDevice)
    raw.channel = Mock()
    raw.channel.image.return_value = Image.new("RGB", READY.size)
    screen = ScreenDevice(raw)
    with pytest.raises(DeviceError):
        screen.tap(100, 100)
    assert screen.screenshot().size == (1280, 720)
    screen.tap(200, 320)
    raw.channel.click.assert_called_once_with(300, 480)
    screen.scroll_warrant(True)
    raw.channel.drag.assert_called_once_with(1102, 753, 1102, 525, 160, stepped=True)
    raw.channel.hold.assert_not_called()
    world_motion(screen, 225, 570, 225, 430, 400)
    raw.channel.hold.assert_called_once_with([ord("W")], 400)
    screen.combat_action(BASIC, 65)
    raw.channel.attack.assert_called_once_with(65)
    screen.combat_action(Move("技能"), 70)
    raw.channel.hold.assert_called_with([ord("E")], 70)
    screen.interact()
    raw.channel.hold.assert_called_with([ord("F")], 85)
    screen.back()
    raw.channel.hold.assert_called_with([27], 65)
    for name, code in (("F1", 112), ("F2", 113), ("L", 76)):
        screen.shortcut(name)
        raw.channel.hold.assert_called_with([code], 82)
    with pytest.raises(DeviceError):
        screen.shortcut("F3")


def test_key_and_mouse_released_on_cancellation():
    io = Channel.__new__(Channel)
    job = Mock()
    job.wait.return_value = SimpleNamespace(succeeded=True)
    io.io = Mock()
    io.io.post_key_down.return_value = job
    io.io.post_touch_down.return_value = job
    io.guard = Mock()
    io.window = READY
    io.pause = Mock(side_effect=FocusLost("stop"))
    with pytest.raises(FocusLost):
        io.hold([87, 68], 400)
    assert [args.args[0] for args in io.io.post_key_up.call_args_list] == [68, 87]
    with pytest.raises(FocusLost):
        io.attack(60)
    io.io.post_touch_up.assert_called_once()


@pytest.mark.parametrize("failure", ["exception", "rejected"])
def test_pc_release_checks_receipt_and_attempts_every_key(failure):
    channel = Channel.__new__(Channel)
    channel.window = READY
    channel.io = Mock()
    channel.pause = channel.wait = channel.guard = Mock()
    for release in (channel.io.post_key_up, channel.io.post_touch_up):
        if failure == "exception":
            release.side_effect = OSError("lost")
        else:
            release.return_value.wait.return_value.succeeded = False
    with pytest.raises(DeviceError, match="释放失败"):
        channel.hold([87, 68], 100)
    assert [call.args[0] for call in channel.io.post_key_up.call_args_list] == [68, 87]
    with pytest.raises(DeviceError, match="释放失败"):
        channel.attack(65)
    with pytest.raises(DeviceError, match="释放失败"):
        channel.drag(100, 200, 130, 230, 60)
    assert channel.io.post_touch_up.call_count == 2
    channel.pause.side_effect = FocusLost("stop")
    with pytest.raises(FocusLost, match="stop"):
        channel.attack(65)


def test_unconfirmed_key_release_stops_following_inputs_on_the_same_channel():
    channel = Channel.__new__(Channel)
    channel.window, channel.desktop, channel.io = READY, Mock(), Mock()
    channel.pause = channel.wait = Mock()
    channel.io.post_key_up.return_value.wait.return_value.succeeded = False
    with pytest.raises(DeviceError, match="释放失败"):
        channel.hold([69], 70)
    with pytest.raises(DeviceError, match="释放失败"):
        channel.click(100, 100)
    channel.io.post_click.assert_not_called()


def test_pc_combat_frame_can_expire_during_focus_check():
    channel = Channel.__new__(Channel)
    channel.window = READY
    channel.io = Mock()
    channel.pause = Mock()
    for action in (lambda: channel.hold([69], 70), lambda: channel.attack(65)):
        channel.guard = Mock()
        with pytest.raises(StaleFrame), ScreenDevice(channel).combat_deadline(
            .8, lambda: .9 if channel.guard.called else .7
        ):
            action()
    assert not channel.io.mock_calls
    channel.attack(65)
    channel.io.post_touch_up.assert_called_once()


def test_office_wheel_checks_the_real_cursor_before_scrolling():
    channel = Channel.__new__(Channel)
    channel.desktop = Mock()
    channel.desktop.cursor.return_value = (734, 524)
    channel.window = READY
    channel.guard = Mock()
    channel.io = Mock()
    channel.next_interaction()
    channel.guard.assert_called_once_with((734, 524))
    channel.io.post_scroll.assert_called_once_with(0, -120)
    channel.guard.side_effect = FocusLost("遮挡")
    with pytest.raises(FocusLost):
        channel.next_interaction()
    channel.io.post_scroll.assert_called_once()


def test_list_drag_hovers_first_and_releases_on_cancel():
    channel = Channel.__new__(Channel)
    channel.desktop = Mock()
    channel.window = READY
    channel.guard = Mock()
    channel.wait = Mock()
    channel.io = Mock()
    channel.desktop.cursor.return_value = (100, 200)
    with pytest.raises(FocusLost):
        channel.drag(1102, 753, 1102, 525, 160, stepped=True)
    channel.io.post_touch_down.assert_not_called()
    channel.desktop.cursor.return_value = (1101, 752)
    channel.pause = Mock(side_effect=[None, None, FocusLost("stop")])
    with pytest.raises(FocusLost):
        channel.drag(1102, 753, 1102, 525, 160, stepped=True)
    assert [c.args for c in channel.io.post_touch_move.call_args_list[-3:]] == [
        (1102, 753), (1102, 639), (1102, 525)
    ]
    channel.io.post_touch_up.assert_called_once()


def label(text, x, y):
    return Hit(text, (x - 8, y - 8, 16, 16), 0.99)


def test_play_only_unique_in_launch_region():
    hit = label("开始游戏", 1130, 588)
    view = View((1296, 736), [hit])
    assert pc.play_button(view) == (1130, 588)
    for other in [hit, label("扫码登录", 640, 325), label("确认购买", 931, 140)]:
        assert not pc.play_button(View(view.size, [hit, other]))
    assert not pc.play_button(View(view.size, [label("开始游戏", 100, 110)]))


def test_pc_hud_requires_independent_anchors():
    skills = [label("E", 961, 630), label("Q", 1090, 621)]
    base = [label("Esc", 51, 65), label("F1", 958, 55), label("F2", 1000, 55)]
    page = View((1280, 720), base + skills, pc=True)
    pc_hud.enrich(page)
    assert page.single("menu") and page.scene == "home"
    page.hits.append(label("开启历练", 792, 360))
    assert not pc_hud.interaction(page, "开启历练")
    page.hits.append(label("F", 712, 360))
    assert pc_hud.interaction(page, "开启历练").point == (792, 360)
    page.hits.append(label("确认", 817, 500))
    assert not pc_hud.interaction(page, "开启历练")
    hud = skills + [
        label("击败所有敌人2/7", 153, 227),
        label("02:17.25", 640, 103),
        label("530/640", 630, 663),
    ]
    view = View(page.size, hud, pc=True)
    active = pc_hud.battle(view, expected_total=7)
    assert (active.hp, active.kills, active.total, active.seconds) == (
        "530/640",
        2,
        7,
        137,
    )
    assert not pc_hud.battle(view, expected_total=10)
    for hit in hud:
        assert not pc_hud.battle(View(page.size, [h for h in hud if h != hit]))
    assert not pc_hud.battle(View(page.size, hud + [label("确认", 640, 350)]))


@pytest.mark.parametrize("problem, expected", [
    (FocusLost("未能激活国服启动器"), "failed"),
    (DeviceError("启动超时"), "failed"),
    (DeviceError("已按 F10，停止 PC 输入"), "stopped"),
    (None, "stopped"),
])
def test_pc_preparation_failure_belongs_to_enter_only(monkeypatch, tmp_path, problem, expected):
    from msa import __main__ as engine
    from msa.states import Journal

    problem = problem or engine.Stopped()
    device = Mock(is_pc=True)
    device.prepare.side_effect = problem
    events = []
    monkeypatch.setattr(engine, "emit", lambda kind, **kw: events.append((kind, kw)))
    monkeypatch.setattr(engine, "pc_status", lambda _: {"battleReady": True})
    monkeypatch.setattr(engine, "Journal", lambda s, name: Journal(s, name, tmp_path / "test.jsonl"))
    monkeypatch.setattr(engine.diagnostics, "exception", Mock())
    # The worker prepends enter even when a caller only names a daily task.
    tasks = ["mail"] if isinstance(problem, FocusLost) else ["enter", "mail", "gift"]
    request = {"serial": "pc-cn-test", "op": "run", "tasks": tasks}
    assert engine.track(device, request) == expected
    assert [data for kind, data in events if kind == "task"] == [{
        "task": "enter", "status": expected,
        "message": str(problem) if expected == "failed" else "准备 PC 游戏时已停止",
    }]
    device.close_focus_reader.assert_called_once()
    events.clear()
    if isinstance(problem, engine.Stopped):
        assert engine.track(device, dict(request, op="pc_probe")) == "stopped"
    else:
        with pytest.raises(type(problem)):
            engine.track(device, dict(request, op="pc_probe"))
    assert not any(kind == "task" for kind, _ in events)


def test_pc_probe_detects_window_and_never_enters_game(monkeypatch, tmp_path):
    from msa import __main__ as engine
    from msa.states import Journal

    device = Mock(is_pc=True)
    device.screenshot.return_value = Image.new("RGB", (1920, 1080))
    observed = []
    home = View((1280, 720), [Hit("菜单", (1180, 35, 10, 10), 1, "menu")], pc=True)
    vision = Mock(backend="fast")
    vision.read.side_effect = [View((1280, 720), [], pc=True), home]

    def build_vision(pc):
        assert pc and device.prepare.called
        return vision

    monkeypatch.setattr(engine, "Vision", build_vision)
    monkeypatch.setattr(
        engine, "emit", lambda kind, **data: observed.append((kind, data))
    )
    monkeypatch.setattr(engine, "wait", lambda *args: None)
    monkeypatch.setattr(
        engine, "Journal", lambda s, name: Journal(s, name, tmp_path / "probe.jsonl")
    )
    assert engine.track(device, {"serial": "pc-cn-test", "op": "pc_probe"}) == "done"
    device.prepare.assert_called_once()
    factory, launch = device.prepare.call_args.args
    assert factory() is vision and launch
    assert device.screenshot.call_count == 2
    assert any(k == "state" and data["key"] == "home" for k, data in observed)
    assert all(
        call[0] in {"prepare", "screenshot", "close_focus_reader"}
        for call in device.method_calls
    )
    device.close_focus_reader.assert_called_once()


@pytest.mark.parametrize("failure", [None, "prepare", "screenshot", "preview"])
def test_pc_preview_releases_the_window_even_on_interruption(monkeypatch, tmp_path, failure):
    from msa import __main__ as engine

    device = Mock(is_pc=True)
    device.info.return_value = {"version": "PC"}
    preview = Mock()
    if failure is not None:
        step = preview if failure == "preview" else getattr(device, failure)
        step.side_effect = FocusLost("interrupted")
    monkeypatch.setattr(pc, "PCDevice", lambda *_: device)
    monkeypatch.setattr(engine, "preview", preview)
    monkeypatch.setattr(engine, "emit", Mock())
    monkeypatch.setattr(engine, "USER", tmp_path)
    request = {"serial": "pc-cn-test", "op": "preview", "pc": True}
    if failure is None:
        assert engine.handle(request) == "done"
        preview.assert_called_once_with(device.screenshot.return_value, pc=True)
    else:
        with pytest.raises(FocusLost, match="interrupted"):
            engine.handle(request)
    device.prepare.assert_called_once_with(None, False)
    device.close_focus_reader.assert_called_once()


def test_preview_counts_only_calibrated_template_matches(monkeypatch):
    from msa import __main__ as engine

    page = View((1280, 720), [
        Hit("邮件", (70, 33, 38, 21)),
        Hit("领取全部不可用", (221, 647, 63, 18), 1, "mail_empty"),
        Hit("邮箱", (930, 208, 28, 19), 1, "mail"),
    ], pc=True)
    monkeypatch.setattr(engine, "Vision", Mock(return_value=Mock(read=lambda _: page)))
    send = Mock()
    monkeypatch.setattr(engine, "emit", send)
    image = Image.new("RGB", page.size)
    engine.preview(image, pc=True)
    assert send.call_args.kwargs["icons"] == []
    page.hits.append(Hit.template("mail_context", (31, 24, 91, 37), .998))
    engine.preview(image, pc=True)
    assert send.call_args.kwargs["icons"] == ["mail_context"]
    assert len(send.call_args.kwargs["boxes"]) == 4


@pytest.mark.parametrize("states", [[-32768], [0, -32768], [1, 0, 1], [0, 1]])
def test_pc_f10_stops_on_a_hold_or_new_tap_and_ignores_old_presses(monkeypatch, states):
    import threading

    from msa import __main__ as engine

    key = Mock(side_effect=states)
    stop = Mock()
    monkeypatch.setattr(engine, "cancel", threading.Event())
    monkeypatch.setattr(engine, "request_stop", stop)
    engine._watch_f10(key)
    assert key.call_count == len(states)
    assert all(call.args == (0x79,) for call in key.call_args_list)
    assert engine.cancel.is_set()
    stop.assert_called_once_with()


def test_pc_probe_rejects_android(monkeypatch):
    from msa import __main__ as engine

    device = Mock()
    monkeypatch.setattr(engine, "Android", lambda *args: device)
    with pytest.raises(ValueError, match="PC 国服"):
        engine.handle({"serial": "127.0.0.1:12345", "op": "pc_probe"})
    assert not device.method_calls


def test_pc_close_only_requests_the_bound_foreground_game(monkeypatch):
    device = pc.PCDevice.__new__(pc.PCDevice)
    device.desktop = Mock()
    device.wait = Mock()
    device.channel = SimpleNamespace(window=READY)
    device.game = pc.SHIPPING
    device.desktop.locate.return_value = replace(READY, pid=READY.pid + 1)
    with pytest.raises(DeviceError, match="窗口已变化"):
        device.close_game()
    device.desktop.request_close.assert_not_called()
    device.desktop.locate.return_value = READY
    device.desktop.executable.return_value = device.game
    with pytest.raises(DeviceError, match="退出提示"):
        device.close_game()
    device.desktop.request_close.assert_called_once_with(READY)
    device.desktop.executable.return_value = None
    monkeypatch.setattr(pc, "check_stopped", Mock())
    device.close_game()
    pc.check_stopped.assert_called_once()
    desktop = Desktop.__new__(Desktop)
    desktop.u = Mock()
    desktop.guard = Mock(side_effect=FocusLost("焦点变化"))
    with pytest.raises(FocusLost):
        desktop.request_close(READY)
    desktop.u.PostMessageW.assert_not_called()
    desktop.guard = Mock()
    desktop.request_close(READY)
    desktop.u.PostMessageW.assert_called_once_with(READY.hwnd, 0x0010, 0, 0)


def test_pc_close_waits_for_delayed_process_after_window_disappears(monkeypatch):
    device = pc.PCDevice.__new__(pc.PCDevice)
    device.desktop = Mock()
    device.wait = Mock()
    device.emit = Mock()
    device.channel = SimpleNamespace(window=READY)
    device.game = pc.SHIPPING
    device.desktop.locate.side_effect = [READY, None]
    device.desktop.executable.side_effect = [device.game] * 54 + [None, None]
    monkeypatch.setattr(pc, "check_stopped", Mock(side_effect=[pc.ClientRunning("loading"), None]))
    device.close_game()
    device.desktop.request_close.assert_called_once_with(READY)
    assert pc.check_stopped.call_count == 2
    device.emit.assert_called_once_with("log", message="游戏窗口已关闭，等待客户端进程退出")


def test_android_close_stays_on_the_selected_game_and_verifies_exit():
    from msa.adb import PACKAGE, Android

    device = Android.__new__(Android)
    device.shell = Mock()
    device.check = Mock()
    device.foreground = Mock(return_value=False)
    with pytest.raises(FocusLost):
        device.close_game()
    device.shell.assert_not_called()
    device.foreground.return_value = True
    device.shell.side_effect = ["", "USER PID NAME\nu0 123 com.android.launcher"]
    device.close_game()
    device.shell.assert_any_call("am", "force-stop", PACKAGE)
    device.shell.side_effect = ["", "USER PID NAME\nu0 123 " + PACKAGE]
    with pytest.raises(DeviceError, match="仍在运行"):
        device.close_game()
    device.shell.side_effect = ["", ""]
    with pytest.raises(DeviceError, match="无法确认"):
        device.close_game()
