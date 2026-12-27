"""Read-only probes may avoid OCR, but may not authorize actions."""

from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from msa import adb, combat_nav, growth, warrant
from msa.flow import Manual, Timing
from msa.probes import (
    HomeMonitor,
    home_visible,
    settled_list_frame,
    world_controls_absent,
)
from msa.viewport import BASE
from msa.vision import Hit, View, icon_edges
from tests.combat_replay import Replay as FightReplay
from tests.combat_replay import board, offer, panel
from tests.msa_replay import Replay, configured, goal, hit, mail_menu, warrant_frame


def frame():
    return Image.new("RGB", BASE, "#505060")


def accelerated(*frames):
    device = Replay(*frames)
    device.backend = "fast"
    device.enhanced_capture = True
    return configured(device)


def menu_frame(device):
    image = frame()
    device.templates = {}
    device.edges = {}
    for x, key in [(1000, "mail"), (110, "events")]:
        rect = (x, 175, x + 42, 206)
        ImageDraw.Draw(image).rectangle((x + 4, 180, x + 35, 190), "white")
        device.templates[key] = (*rect, *BASE)
        device.edges[key] = icon_edges(image.crop(rect))
    return image


@pytest.mark.parametrize("tap_ms", [500, 700, 1500])
def test_early_close_requires_two_icons_and_full_menu_after_configured_delay(tap_ms):
    before = warrant_frame()
    before.hits.append(Hit("关闭", (1179, 36, 12, 12), 0.99, "close"))
    runner = accelerated(before)
    runner.timing = Timing(post_tap_ms=tap_ms)
    runner.task = "enter"
    device = runner.device
    image = menu_frame(device)
    device.frames.append(image)
    device.read = lambda im: mail_menu() if im is image else im
    runner.return_home(before)
    assert runner.last_state.key == "menu"
    assert device.inputs == [(1185, 42)]
    assert 0.22 + tap_ms / 1000 <= device.now < 0.22 + tap_ms / 1000 + 0.8
    ImageDraw.Draw(image).rectangle(device.templates["events"][:4], "#505060")
    assert not home_visible(device, image)


@pytest.mark.parametrize("outcome", ["slow", "wrong", "popup", "lost"])
def test_close_probe_never_bypasses_current_screen_or_sends_input(outcome):
    runner = accelerated()
    dev = runner.device
    image = menu_frame(dev) if outcome != "slow" else frame()
    dev.frames = [image, mail_menu()]

    def read(im):
        if im is not image:
            return im
        assert outcome != "slow"
        if outcome == "lost":
            raise adb.FocusLost("lost")
        return panel(("确认购买", 630, 400)) if outcome == "popup" else warrant_frame()

    dev.read = read
    if outcome in ("popup", "lost"):
        with pytest.raises(Manual if outcome == "popup" else adb.FocusLost):
            runner._wait_closed("行令", "未返回")
    else:
        runner._wait_closed("行令", "未返回")
        assert dev.now == pytest.approx(0.8)
        assert runner.last_state.key == "menu"
    assert dev.inputs == []


def test_missing_fast_capture_skips_optional_frames():
    runner = accelerated()
    runner.device.enhanced_capture = False
    runner.device.screenshot = lambda: pytest.fail(
        "slow device requested an extra shot"
    )
    assert runner.early_page(0.8, runner.device.screenshot, bool) is None
    assert settled_list_frame(runner, warrant._list_still, 1.45) is None
    assert runner.device.now == pytest.approx(2.25)


@pytest.mark.parametrize("blocked", [False, True])
def test_menu_during_unload_allows_only_one_passive_poll(blocked):
    runner = accelerated()
    dev = runner.device
    runner.report(combat_nav.identify(mail_menu()))
    old = menu_frame(dev)
    # Even if both icons remain visible, the next poll must read the full page.
    next_frame = old.copy()
    dev.frames = [old, next_frame]
    target = warrant_frame(subtitle="行录")

    def read(im):
        assert im is next_frame
        return panel(("确认购买", 640, 420)) if blocked else target

    dev.read = read
    if blocked:
        with pytest.raises(Manual):
            runner.until({"warrant_book"}, 8, "等待行录", leaving_menu=True)
    else:
        assert (
            runner.until({"warrant_book"}, 8, "等待行录", leaving_menu=True) is target
        )
    assert dev.now == pytest.approx(0.65)
    assert not dev.inputs


def test_missing_menu_icon_recognizes_same_frame_without_delay():
    runner = accelerated()
    dev = runner.device
    runner.report(combat_nav.identify(mail_menu()))
    image = menu_frame(dev)
    del dev.edges["events"]
    dev.frames = [image, frame()]
    target = warrant_frame(subtitle="行录")
    dev.read = lambda im: target if im is image else pytest.fail("extra screenshot")
    assert runner.until({"warrant_book"}, 8, "等待行录", leaving_menu=True) is target
    assert dev.now == 0
    assert not dev.inputs


def arrival_frames(device, *keys):
    rect = (1045, 29, 1080, 67)
    image = frame()
    ImageDraw.Draw(image).rectangle((1051, 38, 1066, 54), "white")
    device.templates = {k: (*rect, *BASE) for k in keys}
    device.edges = {k: icon_edges(image.crop(rect)) for k in keys}
    return image


@pytest.mark.parametrize("entry", ["estate", "menu", "warrant"])
def test_arrival_uses_the_first_matching_frame_for_full_verification(entry):
    keys, target = {
        "estate": (("close",), board()),
        "menu": (("mail", "events", "menu"), mail_menu()),
        "warrant": (("warrant_book", "warrant_log"), warrant_frame()),
    }[entry]
    runner = accelerated()
    dev = runner.device
    visible = arrival_frames(dev, *keys)
    idle = frame()
    loading = View(BASE, [], transition=True)
    dev.frames = ([loading] if entry == "estate" else []) + [panel(), idle, visible]

    def read(im):
        assert im is not idle
        return target if im is visible else im

    dev.read = read
    assert runner.until({target.scene}, 10, "timeout", arrival=entry) is target
    assert dev.now == pytest.approx(1.30 if entry == "estate" else 0.65)
    assert not dev.inputs


@pytest.mark.parametrize("trigger", ["weak", "missing", "blocked", "focus"])
def test_arrival_fallback_requires_full_checks_and_never_authorizes_taps(trigger):
    runner = accelerated()
    dev = runner.device
    visible = arrival_frames(dev, "warrant_book", "warrant_log")
    if trigger == "missing":
        dev.edges.clear()
    candidate = frame() if trigger == "missing" else visible
    dev.frames = (
        [panel()] + ([frame(), frame()] if trigger == "weak" else []) + [candidate]
    )

    def read(im):
        if im is candidate:
            return panel(("确认购买", 640, 420))
        assert isinstance(im, View)
        return im

    dev.read = read
    if trigger == "focus":
        original = dev.screenshot

        def capture():
            image = original()
            if image is visible:
                raise adb.FocusLost("focus lost")
            return image

        dev.screenshot = capture
    with pytest.raises(adb.FocusLost if trigger == "focus" else Manual):
        runner.until({"warrant_log"}, 8, "timeout", arrival="warrant")
    assert dev.now == pytest.approx(0.975 if trigger == "weak" else 0.325)
    assert not dev.inputs


def test_estate_loading_keeps_cadence_and_checks_both_wallet_balances():
    partial = board()
    partial.hits.pop()
    runner = accelerated(panel(), frame(), partial, board())
    dev = runner.device
    arrival_frames(dev, "close")
    ready = runner.until({"estate"}, 8, "timeout", arrival="estate")
    assert ready is not partial and runner.last_state.mode == "ready"
    assert dev.now == pytest.approx(2 * 0.65 + 0.2)
    assert not dev.inputs


def test_warrant_title_alone_never_authorizes_a_tab_tap():
    menu = mail_menu(hit("侦探行令", 1060, 314))
    incomplete = warrant_frame("", "行录")
    full = warrant_frame("", "行录")
    full.hits.append(Hit("纪事", (78, 192, 44, 38), 1, "warrant_log"))
    target = warrant_frame("day")
    runner = accelerated(menu, menu, incomplete, full, full, target)
    runner.task = "warrant"
    view, info = warrant.open_warrant(runner, ["day"])
    assert view is target and info["weekly"] == "3600/12000"
    assert runner.device.inputs == [(1060, 314), (100, 211)]
    assert runner.device.now == pytest.approx(2 * (0.22 + 0.70) + 0.20)


def test_mailbox_waits_for_the_calibrated_close_button_and_attachment_state():
    menu = mail_menu(Hit("邮箱", (998, 171, 43, 32), 1, "mail"))

    def mailbox(x, populated):
        view = panel(("邮箱", 114, 44), ("邮件列表", 168, 225))
        view.hits.append(Hit("关闭", (x - 22, 19, 45, 46), 0.96, "close"))
        if populated:
            view.hits.append(hit("全部领取", 1050, 660))
        assert view.scene == "mailbox"
        return view

    ready = mailbox(1185, True)
    replay = Replay(menu, menu, mailbox(1203, True), mailbox(1185, False), ready)
    replay.templates = {"close": (1163, 19, 1208, 65, *BASE)}
    runner = configured(replay)
    runner.task = "mail"
    assert runner.open_page("mail", "邮箱", {"mailbox"}) is ready
    # Footer text proves arrival but is outside the Android claim control.
    assert not ready.single("mail_all", bottom=.42)
    assert replay.inputs == [menu.single("mail").point]
    assert replay.now == pytest.approx(0.22 + 0.7 + 2 * 0.65)


@pytest.mark.parametrize("case", ["changed", "stale", "moving", "wrong_tab", "blocked"])
def test_tab_shortcut_checks_highlight_list_and_fresh_titles(case):
    old = warrant_frame("day")
    stale = warrant_frame("week")
    fresh = warrant_frame("week")
    fresh.hits = [h for h in fresh.hits if not 516 < h.point[0] < 810]
    fresh.hits += [hit("累计战斗五次", 590, 253), hit("3/5", 580, 302)]
    first = frame()
    if case != "wrong_tab":
        ImageDraw.Draw(first).rectangle((365, 372, 409, 387), "white")
    second = first.copy()
    if case == "moving":
        second.putpixel((550, 303), (255, 255, 255))
    images = [first] if case == "wrong_tab" else [first, second]
    runner = accelerated(old, *images, fresh)
    runner.task = "warrant"
    dev = runner.device

    def read(im):
        assert im is not first
        if im is not second:
            return im
        assert case != "moving"
        if case == "blocked":
            return panel(("确认购买", 640, 420))
        return stale if case == "stale" else fresh

    dev.read = read
    if case == "blocked":
        with pytest.raises(Manual):
            warrant.open_tab(runner, old, "week")
    else:
        assert warrant.open_tab(runner, old, "week") is fresh
        assert dev.now == pytest.approx(1.08 if case == "changed" else 1.62)
    assert dev.inputs == [(285, 369)]


def test_list_retries_movement_and_only_returns_the_last_stable_frame():
    first, second = frame(), frame()
    second.putpixel((982, 315), (255, 255, 255))
    last = second.copy()
    runner = accelerated(first, second, last)
    assert settled_list_frame(runner, growth._list_still, 1.15) is last
    assert runner.device.now == pytest.approx(0.79)
    runner = accelerated(first, second, first)
    assert settled_list_frame(runner, growth._list_still, 1.15) is None
    assert runner.device.now == pytest.approx(1.15)


def test_growth_checks_character_again_after_stable_local_crops():
    start = goal(hit("通用材料", 339, 208))
    last = frame()
    runner = accelerated(start, start, frame(), last)
    dev = runner.device
    dev.read = lambda im: goal(name="其他角色") if im is last else im
    dev.scroll_growth = lambda up: dev.inputs.append(up)
    with pytest.raises(Manual, match="保持同一角色"):
        growth.scan_growth(runner)
    assert dev.inputs == [True]
    assert dev.now == pytest.approx(0.59)


def test_idle_checks_force_periodic_reads_and_reset_on_focus_loss():
    now = [0]
    monitor = HomeMonitor(lambda: now[0])
    home = panel(("菜单", 1188, 47, "menu"))
    reader = SimpleNamespace(read=lambda _: home)
    image = frame()
    for second in (0, 3, 6, 9):
        now[0] = second
        assert monitor.read(reader, image).key == "home"
    assert monitor.full_reads == 2
    now[0] = 16
    monitor.read(reader, image)
    assert monitor.full_reads == 3
    monitor.reset()
    monitor.read(reader, image)
    assert monitor.full_reads == 4


@pytest.mark.parametrize("region", HomeMonitor.regions)
def test_changed_hud_reclassifies_current_frame_and_never_reuses_popup(region):
    monitor = HomeMonitor()
    before = frame()
    changed = before.copy()
    ImageDraw.Draw(changed).rectangle(region, "white")
    reader = SimpleNamespace(
        read=lambda im: (
            panel(("菜单", 1188, 47, "menu"))
            if im is before
            else panel(("确认购买", 640, 420))
        )
    )
    assert monitor.read(reader, before).key == "home"
    assert monitor.read(reader, changed).mode == "manual"
    assert monitor.read(reader, changed).mode == "manual"
    assert monitor.full_reads == 3


def test_small_or_upscaled_frames_always_get_full_reads():
    monitor = HomeMonitor()
    reader = SimpleNamespace(read=lambda _: panel(("菜单", 1188, 47, "menu")))
    for image in (Image.new("RGB", (960, 540)), frame()):
        image.info["msa_content_height"] = 540
        monitor.read(reader, image)
        monitor.read(reader, image)
        assert not warrant._list_still(image, image)
    assert monitor.full_reads == 4


def test_animated_list_uses_normal_settle_check_and_stops_on_overlay():
    first = frame()
    second = first.copy()
    second.putpixel((600, 250), (255, 255, 255))
    assert not warrant._list_still(first, second)
    view = warrant_frame("week")
    device = Replay(view, first, second, panel(("确认购买", 640, 420)))
    device.backend = "fast"
    device.enhanced_capture = True
    runner = configured(device)
    runner.last_state = combat_nav.identify(view)
    with pytest.raises(Manual):
        next(warrant.walk_tab(runner, view, "week"))
    assert device.inputs == [("swipe", False)]


@pytest.mark.parametrize("change", ["none", "tab", "overlay"])
def test_warrant_stable_pixels_always_read_latest_frame(change):
    view = warrant_frame("week")
    first, second = frame(), frame()
    second.putpixel((950, 310), (0, 0, 0))
    latest = {
        "none": view,
        "tab": warrant_frame("season"),
        "overlay": panel(("确认购买", 640, 420)),
    }[change]
    calls = []

    def read(obj):
        calls.append(obj)
        return latest if obj is second else view

    device = Replay(view, first, second)
    device.read = read
    device.backend = "fast"
    device.enhanced_capture = True
    runner = configured(device)
    runner.last_state = combat_nav.identify(view)
    walk = warrant.walk_tab(runner, view, "week")
    if change == "none":
        assert next(walk) is view
        assert device.now == pytest.approx(0.59)
    else:
        with pytest.raises(Manual):
            next(walk)
    assert len(calls) == 2 and calls[-1] is second
    assert device.inputs == [("swipe", False)]


def test_victory_wait_drops_only_blank_frames_and_requires_two_new_full_views():
    blank = frame()
    visible = frame()
    ImageDraw.Draw(visible).rectangle((1168, 35, 1188, 58), "white")
    rect = (1167, 34, 1210, 61)
    keys = ("home_anchor", "bag", "menu")
    replay = FightReplay(blank, blank, visible, visible, offer())
    assert not world_controls_absent(replay, blank)
    replay.templates = {k: (*rect, *BASE) for k in keys}
    replay.edges = {k: icon_edges(visible.crop(rect)) for k in keys}
    assert world_controls_absent(replay, blank)
    assert not world_controls_absent(replay, visible)
    arrived = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    calls = []

    def read(obj):
        calls.append(obj)
        return panel() if obj is blank else arrived if obj is visible else obj

    replay.read = read
    combat_nav.follow(replay.runner())
    assert len(calls) == 4 and calls[1] is visible and calls[2] is visible
    assert replay.actions == [("tap", 757, 379)]


def test_stale_focus_channel_needs_an_independent_fresh_check(monkeypatch):
    monkeypatch.setattr(adb, "adb_path", lambda: "test-adb")
    phone = adb.Android("127.0.0.1:12345")
    phone._capture = lambda: pytest.fail("captured after losing focus")
    phone._reuse_focus = True
    calls = []

    def broken():
        raise EOFError()

    phone._focus_reader = SimpleNamespace(
        read=broken, close=lambda: calls.append("close")
    )
    phone.foreground = lambda: calls.append("check") or False
    with pytest.raises(adb.FocusLost):
        phone.screenshot()
    assert calls == ["close", "check"] and phone._focus_reader is None


def test_both_capture_checks_required_and_tap_checks_focus_separately(monkeypatch):
    monkeypatch.setattr(adb, "adb_path", lambda: "test-adb")
    phone = adb.Android("127.0.0.1:12345")
    phone._capture = frame
    phone._reuse_focus = True
    replies = iter(
        [f"displayId=0, name='1 {adb.PACKAGE}/.Game'", "  <none>"]
    )
    phone._focus_reader = SimpleNamespace(read=lambda: next(replies))
    phone.foreground = lambda: False
    with pytest.raises(adb.FocusLost):
        phone.screenshot()
    with pytest.raises(adb.FocusLost):
        phone.tap(1, 2)
