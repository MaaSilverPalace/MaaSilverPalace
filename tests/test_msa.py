"""State detection, Android input guards, capture and navigation timing."""

import json
import struct

import pytest
from PIL import Image, ImageDraw, ImageFont

from msa import vision
from msa.adb import (
    Android,
    DeviceError,
    FocusLost,
    decode_raw,
    local_address,
)
from msa.capture import instance_index
from msa.flow import Manual, Runner, TaskOptions, Timing, plan
from msa.states import Journal, State, identify
from msa.viewport import Viewport
from msa.vision import Hit, View, Vision, save_icon
from tests.msa_replay import (
    Replay,
    activity,
    android_mailbox,
    android_title,
    configured,
    hit,
    mail_menu,
    page,
    warrant_frame,
)


@pytest.mark.parametrize(
    "label,key,mode",
    [
        ("游戏用户协议与隐私政策", "agreement", "manual"),
        ("请输入手机号", "login", "manual"),
        ("更新已完成，请重新启动游戏", "restart", "manual"),
        ("检查资源完整性", "verify", "wait"),
        ("资源下载并解压中...", "download_extract", "wait"),
        ("正在编译着色器，请耐心等待", "shader", "wait"),
        ("正在加载", "loading", "wait"),
        ("确认下载", "confirm_download", "manual"),
        ("领取", "unknown", "wait"),
        ("确认", "unknown", "wait"),
        ("退出游戏", "blocked", "manual"),
        ("需要重新登录", "relogin", "manual"),
        ("账号已在其他设备登录，请重新登录", "other_login", "manual"),
        ("账号在其它设备", "other_login", "manual"),
        ("检测到异地登陆", "other_login", "manual"),
        ("与服务器连接中断", "network", "manual"),
        ("服务器维护中，请重新登录", "maintenance", "manual"),
        ("资源更新失败", "update_failed", "manual"),
        ("是否购买", "purchase", "manual"),
        ("确认补签", "makeup", "manual"),
        ("确认删除", "delete", "manual"),
    ],
)
def test_states(label, key, mode):
    state = identify(page(label))
    assert (state.key, state.mode) == (key, mode)


def test_loading_journal_ignores_flicker_until_the_scene_changes(tmp_path):
    journal = Journal("device", path=tmp_path / "state.jsonl")

    def loading(value):
        return journal.observe(State("world_loading", "加载游戏场景", "wait", value))

    assert loading("90%")
    for value in ("6%", "", "60%", "90%"):
        assert not loading(value)
    assert loading("96%")
    assert loading("100%")
    journal.observe(State("home", "主界面"))
    assert loading("6%")
    assert journal.previous.progress == "6%"


def test_progress_journal(tmp_path):
    instant = [5.0]
    journal = Journal("device", path=tmp_path / "state.jsonl", clock=lambda: instant[0])
    state = identify(
        page(
            "资源下载并解压中", "11.89%", "26.67MB/s(2.36GB/19.85GB)", "PrivatePlayerID"
        )
    )
    assert state.summary == "资源下载并解压 · 11.89% · 2.36GB/19.85GB · 26.67MB/s"
    journal.observe(state)
    assert not journal.observe(state)
    instant[0] += 6
    journal.observe(identify(page("资源下载并解压中", "25%")))
    instant[0] += 31
    journal.observe(identify(page("资源下载并解压中", "25%")))
    instant[0] += 2
    journal.observe(State("shader", "编译着色器", "wait"))
    journal.finish("暂停监测")
    text = journal.path.read_text(encoding="utf-8")
    assert "PrivatePlayerID" not in text
    lines = [json.loads(line) for line in text.splitlines()]
    assert [r["event"] for r in lines] == [
        "进入",
        "进度",
        "进度",
        "结束",
        "进入",
        "结束",
    ]
    assert lines[3]["seconds"] == 39
    assert lines[3]["reason"] == "转到编译着色器"


def test_title_requires_visible_target():
    menu = [
        Hit(t, (1173, i * 100 + 50, 45, 30))
        for i, t in enumerate(["公告", "设置", "登出", "修复", "退出"])
    ]
    view = View((1280, 720), menu)
    assert identify(view).key == "title_loading"
    menu.append(Hit("TAPTOSTART", (478, 533, 324, 34), 0.98, "start"))
    assert identify(view).key == "title"
    assert view.single("start").point == (640, 550)


def test_anchored_menu_fallback():
    anchors = [
        Hit("背包", (1046, 32, 40, 30), 0.974, "bag"),
        Hit("主界面", (1120, 35, 34, 28), 0.957, "home_anchor"),
    ]
    origin = (1167, 34)
    box = [1167, 34, 43, 27]
    assert vision.valid_menu_fallback(anchors, 0.895, box, origin)
    for single in anchors:
        assert not vision.valid_menu_fallback([single], 0.895, box, origin)
    assert not vision.valid_menu_fallback(anchors, 0.87, box, origin)
    assert not vision.valid_menu_fallback(anchors, 0.895, [1172, 34, 43, 27], origin)
    replay = Replay(View((1280, 720), anchors))
    assert replay.run("mail") == "manual"
    assert not replay.inputs
    assert "菜单图标" in replay.events[-1][1]["message"]


@pytest.mark.parametrize(
    "values",
    [
        [],
        {"poll_ms": True},
        {"page_seconds": 7},
        {"post_tap_ms": 2000},
        {"monitor_seconds": 1},
        {"allow_challenge": 1},
    ],
)
def test_bad_timing(values):
    with pytest.raises(TypeError if not isinstance(values, dict) else ValueError):
        Timing.parse(values)


def test_timing_for_navigation_and_taps():
    assert Timing.parse(None) == Timing()
    timing = Timing.parse({"page_seconds": 8, "poll_ms": 350, "post_tap_ms": 1000})
    title = android_title()
    replay = Replay(page("正在加载"), title)
    runner = Runner(
        replay,
        replay,
        lambda *args, **kwargs: None,
        wait=replay.wait,
        clock=lambda: replay.now,
        timing=timing,
    )
    runner.until({"title"}, 8, "等待标题")
    assert replay.now == pytest.approx(0.35)
    runner.press(title, "start", "进入游戏")
    assert replay.inputs == [(500, 531)]
    assert replay.now == pytest.approx(0.35 + 0.22 + 1.0)
    start = replay.now
    with pytest.raises(Manual, match="未找到任务入口"):
        runner.open_page("mail", "邮箱", {"mailbox"})
    assert 8 <= replay.now - start <= 8.35
    assert replay.inputs == [(500, 531)]


@pytest.mark.parametrize("end", ["slow", "unchanged", "other_login"])
def test_slow_menu_transition_can_only_wait_once(end):
    menu = mail_menu(hit("侦探行令", 1060, 314))
    target = warrant_frame(subtitle="行录")
    replay = Replay(
        *([menu] * 29),
        {
            "slow": target,
            "unchanged": menu,
            "other_login": page("账号已在其他设备登录"),
        }[end],
    )
    runner = configured(replay)
    runner.task = "warrant"
    if end == "slow":
        assert runner.open_page("warrant", "侦探行令", {"warrant_book"}) is target
    else:
        with pytest.raises(
            Manual, match="页面未打开" if end == "unchanged" else "其他设备"
        ):
            runner.open_page("warrant", "侦探行令", {"warrant_book"})
    assert len(replay.inputs) == 1
    assert 12 < replay.now < 36
    assert sum("切换较慢" in e["message"] for _, e in replay.events) == 1


def test_enter_mail_sign():
    title = android_title()
    home = page("邮件", "城中大事")
    mail = android_mailbox("一键领取")
    reward = page("获得奖励", "点击空白处关闭")
    inbox = page("邮件", "暂无可领取附件", "删除已读")
    sign = activity("开幕签到", "今日可领")
    replay = Replay(
        title,
        title,
        home,
        home,
        home,
        mail,
        mail,
        reward,
        reward,
        inbox,
        inbox,  # Confirm the empty inbox after dismissal, before the return guard.
        inbox,
        inbox,
        home,
        home,
        home,
        sign,
        sign,
        sign,
        reward,
        reward,
        activity("开幕签到", "今日已签到"),
    )
    assert configured(replay, {"events": ["opening"]}).run(["mail", "sign"]) == "done"
    assert replay.inputs == [
        (500, 531),
        (500, 531),
        (338, 661),
        (610, 531),
        "back",
        (610, 531),
        (700, 388),
        (610, 531),
    ]
    assert [
        e["task"]
        for kind, e in replay.events
        if kind == "task" and e["status"] == "done"
    ] == ["enter", "mail", "sign"]


@pytest.mark.parametrize("task", ["mail", "sign"])
def test_idempotent(task):
    frame = (
        page("邮件", "暂无邮件")
        if task == "mail"
        else activity("开幕签到", "今日已领取")
    )
    replay = Replay(frame)
    assert configured(replay, {"events": ["opening"]}).run([task]) == "done"
    assert not replay.inputs
    assert replay.events[-1][1]["status"] == "empty"


def test_no_repeat_after_unconfirmed_tap():
    replay = Replay(android_mailbox("全部领取"))
    assert replay.run("mail") == "manual"
    assert len(replay.inputs) == 1


@pytest.mark.parametrize(
    "frame",
    [
        page("邮件", "一键领取", "全部领取"),
        page("领取"),
        page("获取验证码", "进入游戏"),
        page("邮件", "一键领取", "隐私授权"),
        page("开幕签到", "确认补签", "领取"),
        page("提示", "更新已完成，请重新启动游戏", "确认"),
        page("进入游戏", "正在编译着色器"),
        page("进入游戏", "资源下载并解压中", "55.64%"),
    ],
)
def test_no_blind_input(frame):
    replay = Replay(frame)
    assert replay.run("mail", "sign") == "manual"
    assert not replay.inputs


def test_scene_shift():
    replay = Replay(android_title(), page("进入游戏", "用户协议与隐私政策"))
    assert replay.run("enter") == "manual"
    assert not replay.inputs


def test_disallow_launch():
    replay = Replay()
    replay.focus = False
    assert replay.run("mail", auto=False) == "manual"


def test_wait_extends_while_progress_advances():
    replay = Replay(
        *[page("正在编译着色器", f"{n}%") for n in range(1, 22)],
        page("邮件", "城中大事"),
    )
    assert replay.run("enter") == "done"
    assert replay.now > 10
    assert not replay.inputs


def test_no_input_after_unfocus(monkeypatch):
    monkeypatch.setattr("msa.adb.adb_path", lambda: "fake")
    phone = Android("test")
    monkeypatch.setattr(phone, "foreground", lambda: False)
    with pytest.raises(DeviceError):
        phone.tap(1, 2)
    with pytest.raises(DeviceError):
        phone.back()


def test_transport():
    assert local_address("localhost:16416") == "127.0.0.1:16416"
    for address in [
        "0.0.0.0:42",
        "localhost:0",
        "127.0.0.1:65536",
        "localhost:5 & echo",
    ]:
        with pytest.raises(DeviceError):
            local_address(address)
    data = struct.pack("<IIII", 2, 1, 1, 1) + bytes([255, 0, 0, 255, 0, 255, 0, 255])
    assert decode_raw(data).getpixel((1, 0)) == (0, 255, 0)
    assert decode_raw(b"broken") is None
    assert plan(["sign", "mail", "mail"]) == ["enter", "sign", "mail"]


def test_actual_maa_ocr_and_template(tmp_path, monkeypatch):
    monkeypatch.setattr(vision, "USER", tmp_path)
    image = Image.new("RGB", (1280, 720), "#18283E")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("msyh.ttc", 34)
    except OSError:
        pytest.skip("Windows Chinese system font required")
    draw.text((450, 350), "正在编译着色器", font=font, fill="white")
    draw.text((520, 438), "77.08%", font=font, fill="white")
    draw.polygon([(22, 18), (79, 44), (27, 64)], fill="orange")
    save_icon(image, "menu", [15, 12, 73, 60])
    engine = Vision()
    result = engine.read(image)
    assert identify(result).key == "shader"
    assert identify(result).progress == "77.08%"
    assert result.single("menu").point == (51, 42)
    assert result.single("menu").template_match
    assert engine.read(Image.new("RGB", (1280, 720))).scene == "black"


def test_loading_needs_context_for_bare_number():
    hits = [hit("UID:masked", 100, 700), hit("60", 1184, 660, 0.75)]
    view = View((1280, 720), hits)
    assert identify(view).key == "unknown"
    hits.append(Hit("加载场景时显示的很长一段提示文字", (70, 625, 505, 24)))
    assert identify(view) == State("world_loading", "加载游戏场景", "wait", "60%")
    hits.pop()
    hits[1] = hit("96%", 1184, 660)
    assert identify(view).progress == "96%"


@pytest.mark.parametrize(
    "bad",
    [
        {"events": []},
        {"groups": ["tutorial"]},
        {"claim_sign": 1},
        {"check_sign": 1},
        {"check_sign": True, "claim_sign": True},
        {"check_sign": True, "events": []},
        {"groups": ["daily", "daily"]},
        {"practice": True},
    ],
)
def test_invalid_options_fail_closed(bad):
    with pytest.raises((ValueError, TypeError)):
        TaskOptions.parse(bad)


def test_capture_fallback_and_focus(monkeypatch):
    instances = {"1": {"is_android_started": True, "adb_port": 16416, "index": "1"}}
    serial = "127.0.0.1:16416"
    assert instance_index(instances, serial) == 1
    assert instance_index(instances, "127.0.0.1:16384") is None
    assert instance_index({"1": instances["1"], "2": instances["1"]}, serial) is None
    monkeypatch.setattr("msa.adb.adb_path", lambda: "fake")
    device = Android(serial)
    monkeypatch.setattr(device, "foreground", lambda: True)
    monkeypatch.setattr(
        "msa.adb.connect_mumu", lambda *args: lambda: Image.new("RGB", (1280, 720))
    )
    sources = []
    device.capture_log = sources.append
    device.prefer_mumu()
    assert device.screenshot().size == (1280, 720)
    assert device.screenshot().size == (1280, 720)
    assert sources == ["实际截图方式 · MuMu 增强截图"]

    def broken():
        raise RuntimeError("disconnect")

    device._capture = broken
    monkeypatch.setattr(device, "_adb_screenshot", lambda: "fallback")
    assert device.screenshot() == "fallback"
    assert device.screenshot() == "fallback"
    assert len(sources) == 2 and "ADB" in sources[-1] and "回退" in sources[-1]
    foreground = iter([True, False])
    device.prefer_mumu()
    monkeypatch.setattr(device, "foreground", lambda: next(foreground))
    with pytest.raises(FocusLost):
        device.screenshot()
    monkeypatch.setattr(device, "foreground", lambda: False)
    with pytest.raises(FocusLost):
        device.short_press(1020, 540, 65)


def test_daylight_not_a_single_loose_icon():
    glow = {"home_anchor": 0.59, "bag": 0.745, "menu": 0.627}
    assert not vision.daylight_match(glow)
    assert vision.daylight_match(glow, reward=True)
    for key in glow:
        assert not vision.daylight_match({**glow, key: 0.54}, reward=True)
    pale = {"home_anchor": 0.434, "bag": 0.859, "menu": 0.716}
    assert vision.daylight_match(pale)
    assert vision.daylight_match({"home_anchor": 0.66, "bag": 0.73, "menu": 0.66})
    for k in pale:
        assert not vision.daylight_match({**pale, k: 0.1})
    assert not vision.daylight_match({**pale, "bag": 0.72})
    assert not vision.daylight_match({**pale, "menu": 0.66})
    sunset = {"home_anchor": 0.801, "bag": 0.690, "menu": 0.587}
    assert vision.daylight_match(sunset)
    assert vision.daylight_match({"home_anchor": 0.755, "bag": 0.702, "menu": 0.562})
    assert vision.daylight_match({"home_anchor": 0.375, "bag": 0.853, "menu": 0.704})
    for key in sunset:
        assert not vision.daylight_match({**sunset, key: 0.48})
    assert not vision.daylight_match({**sunset, "home_anchor": 0.64})


def test_scaled_world_menu_still_requires_reward_and_all_three_edges():
    # A synthetic outline, plus a deliberately unusable native edge reference.
    engine = Vision.__new__(Vision)
    engine.templates, engine.edges, engine.menu_icons = {}, {}, {}
    small = Image.new("RGB", (960, 540))
    screen = Viewport.detect(small).image(small)
    icon = Image.new("RGB", (32, 32))
    ImageDraw.Draw(icon).rectangle((6, 6, 25, 25), outline="white", width=4)
    blurred = icon.resize((24, 24), Image.Resampling.LANCZOS).resize(
        icon.size, Image.Resampling.LANCZOS
    )
    for index, key in enumerate(("home_anchor", "bag", "menu")):
        x = 80 + index * 100
        engine.templates[key] = (x, 16, x + 32, 48, 1280, 720)
        engine.menu_icons[key] = icon
        engine.edges[key] = vision.icon_edges(icon) * 0
        screen.paste(blurred, (x, 16))
    reward = Hit("领取奖励", (720, 369, 74, 20))

    def matched(image, *labels):
        hits = list(labels)
        engine.daylight_menu(image, hits, lambda b: b)
        return any(h.icon == "menu" for h in hits)

    assert matched(screen, reward)
    assert not matched(screen)
    assert not matched(screen, reward, reward)
    assert not matched(screen, reward, Hit("消耗30", (200, 200, 20, 20)))
    native = screen.copy()
    native.info.clear()
    assert not matched(native, reward)
    screen.paste("white", (80, 16, 112, 48))
    assert not matched(screen, reward)


def test_pale_sky_requires_five_anchors_and_no_confirmation():
    import numpy as np

    image = Image.new("RGB", (1280, 720))
    scores = {"home_anchor": 0.51, "bag": 0.655, "menu": 0.58}
    page = View(image.size, [])

    def add_pattern(origin, cell, text):
        data = np.zeros((cell * 8, cell * 8), dtype=np.uint8)
        for i, n in enumerate(text.replace(" ", "")):
            y, x = divmod(i, 8)
            patch = np.arange(cell**2).reshape(cell, cell) < int(n) * cell**2 / 9
            data[y * cell : (y + 1) * cell, x * cell : (x + 1) * cell] = patch * 248
        image.paste(Image.fromarray(data), origin)

    assert not vision.daylight_match(scores)
    add_pattern(
        (980, 500),
        10,
        "10000001 42133115 03500440 55045046 46034065 02511420 42012015 10000000",
    )
    assert not vision.bright_sky_home(image, scores, page)
    add_pattern(
        (1116, 585),
        8,
        "00013441 12336982 00148500 00495100 01540000 56632100 00013100 00000000",
    )
    assert vision.bright_sky_home(image, scores, page)
    for key in scores:
        assert not vision.bright_sky_home(image, {**scores, key: 0.3}, page)
    overlay = View(image.size, [Hit("确认", (640, 410, 60, 20))])
    assert not vision.bright_sky_home(image, scores, overlay)
    wall = {"home_anchor": .77, "bag": .80, "menu": .49}
    gate = Hit("开启历练", (722, 367, 74, 23))
    assert vision.bright_sky_home(image, wall, View(image.size, [gate]))
    for labels in ([], [gate, gate], [gate, Hit("领取奖励", (720, 367, 75, 22))],
                   [Hit("开启历练", (600, 367, 74, 23))], [gate, *overlay.hits]):
        assert not vision.bright_sky_home(image, wall, View(image.size, labels))
    for key in wall:
        assert not vision.bright_sky_home(
            image, {**wall, key: .38}, View(image.size, [gate])
        )
    # On pale paving the sprint button's translucent background reaches 180,
    # above the ordinary white-pixel cutoff. Both shapes must still match.
    bright = image.point(lambda v: 235 if v else 180)
    assert vision.bright_sky_home(bright, scores, page)
    assert not vision.bright_sky_home(bright, scores, overlay)
    bright.paste((235, 235, 235), (1116, 585, 1180, 649))
    assert not vision.bright_sky_home(bright, scores, page)
    image.paste("white", (980, 500, 1060, 580))
    assert not vision.bright_sky_home(image, scores, page)
