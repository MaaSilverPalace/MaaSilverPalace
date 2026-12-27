import json
import struct
from datetime import datetime

import pytest
from PIL import Image, ImageDraw, ImageFont

from msa import combat, combat_nav, mission, practice, vision, warrant
from msa.adb import (
    Android,
    DeviceError,
    FocusLost,
    decode_raw,
    local_address,
    recent_exit,
)
from msa.capture import instance_index
from msa.dungeons import GROUPS, catalogue
from msa.flow import Manual, Runner, TaskOptions, Timing, plan
from msa.growth import growth_view, scan_growth
from msa.states import Journal, State, identify
from msa.viewport import Viewport
from msa.vision import Hit, View, Vision, save_icon


def page(*labels):
    return View(
        (1280, 720),
        [Hit(label, (460 + 110 * i, 515, 80, 32)) for i, label in enumerate(labels)],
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


def android_title():
    title = page("进入游戏")
    title.hits += [Hit("公告", (1173, 50, 45, 30)), Hit("登出", (1173, 250, 45, 30))]
    return title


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


class Replay:
    def __init__(self, *frames):
        self.frames = list(frames)
        self.events = []
        self.inputs = []
        self.now = 0
        self.focus = True

    def foreground(self):
        return self.focus

    def exit_reason(self):
        return None

    def screenshot(self):
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    @staticmethod
    def read(frame):
        return frame

    def wait(self, seconds):
        self.now += seconds

    def tap(self, x, y):
        self.inputs.append((x, y))

    def back(self):
        self.inputs.append("back")

    def scroll_warrant(self, up, *, compact=False):
        self.inputs.append(("swipe", up))

    def run(self, *tasks, auto=True, restart=True):
        return Runner(
            self,
            self,
            lambda event, **data: self.events.append((event, data)),
            wait=self.wait,
            clock=lambda: self.now,
            timeout=10,
            auto_launch=auto,
            restart_after_update=restart,
        ).run(tasks)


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


def android_mailbox(label="领取全部"):
    return View((1280, 720), [
        hit("邮件", 118, 45), hit(label, 338, 661), hit("删除已读", 111, 661),
    ])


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


def hit(text, x, y, score=1):
    return Hit(text, (x - 20, y - 10, 40, 20), score)


def update_notice():
    return View(
        (1280, 720),
        [
            hit("更新已完成，请重新启动游戏", 639, 355, 0.998),
            hit("提示", 643, 238),
            hit("确认", 643, 503, 0.999),
        ],
    )


class RestartReplay(Replay):
    def __init__(self, *frames, launcher=True, self_start=None):
        super().__init__(*frames)
        self.launcher = launcher
        self.self_start = self_start
        self.exit_time = None
        self.launches = 0

    def tap(self, x, y):
        super().tap(x, y)
        if (x, y) == (643, 503):
            self.exit_time = self.now
            self.focus = False

    def screenshot(self):
        if not self.focus:
            if self.self_start is None or self.now - self.exit_time < self.self_start:
                raise FocusLost("Game restarting")
            self.focus = True
        return super().screenshot()

    def at_launcher(self):
        return self.launcher

    def launch(self):
        self.launches += 1
        self.focus = True


@pytest.mark.parametrize("self_start,launches", [(2, 0), (None, 1)])
def test_update_restart_continues_queue(self_start, launches):
    title = android_title()
    notice = update_notice()
    replay = RestartReplay(
        page("资源下载并解压中", "86%"),
        page("检查资源完整性", "100%"),
        notice,
        notice,
        View((1280, 720), [], dark=True),
        page("健康游戏忠告"),
        *[page("正在编译着色器", f"{n}%") for n in range(1, 23)],
        title,
        title,
        page("邮件", "暂无邮件"),
        self_start=self_start,
    )
    assert replay.run("mail") == "done"
    assert replay.inputs == [(643, 503), (500, 531)] and replay.launches == launches
    assert replay.events[-1][1]["status"] == "empty"
    assert any(
        "已完成更新重启" in data.get("message", "")
        for kind, data in replay.events
        if kind == "task"
    )
    assert any("等待自动重启" in data.get("message", "") for _, data in replay.events)


def test_update_after_title_and_slow_dialog_exit():
    title = android_title()
    notice = update_notice()
    replay = Replay(
        title,
        title,
        notice,
        notice,
        notice,
        notice,
        page("检查资源完整性"),
        title,
        title,
        page("邮件", "城中大事"),
    )
    assert replay.run("enter") == "done"
    assert replay.inputs == [(500, 531), (643, 503), (500, 531)]


@pytest.mark.parametrize(
    "case",
    [
        "disabled",
        "missing",
        "moved",
        "second",
        "extra",
        "ambiguous",
        "weak",
        "other",
        "wrong-size",
    ],
)
def test_update_ignores_uncertain_or_unapproved_prompt(case):
    first = update_notice()
    second = update_notice()
    if case == "missing":
        first.hits.pop(1)
    elif case == "moved":
        second.hits[-1] = hit("确认", 661, 503)
    elif case == "second":
        second = page("是否购买", "确认")
    elif case == "extra":
        first.hits.append(hit("取消", 500, 500))
    elif case == "ambiguous":
        first.hits.append(hit("确认", 640, 503))
    elif case == "weak":
        first.hits[-1] = hit("确认", 643, 503, 0.8)
    elif case == "other":
        first.hits[0] = hit("更新失败，请重新启动游戏", 639, 355)
    elif case == "wrong-size":
        first.size = (1440, 720)
    replay = Replay(first, second)
    assert (
        identify(update_notice()).mode == "manual"
    )  # Passive monitoring never acknowledges it.
    assert replay.run("enter", auto=case != "disabled") == "manual"
    assert not replay.inputs


def test_update_waits_for_moving_button_and_uses_the_last_verified_position():
    original, shifted, settled = update_notice(), update_notice(), update_notice()
    shifted.hits[-1] = hit("确认", 657, 503)
    settled.hits[-1] = hit("确认", 655, 505)
    replay = Replay(*([original, shifted] * 3))
    assert replay.run("enter") == "manual" and not replay.inputs
    replay = Replay(original, shifted, settled, page("健康游戏忠告"), page("邮件", "城中大事"))
    assert replay.run("enter") == "done"
    assert replay.inputs == [(655, 505)]


@pytest.mark.parametrize("enabled", [False, None, "yes", 1])
def test_update_requires_a_boolean_switch(enabled):
    replay = Replay(update_notice())
    assert replay.run("enter", restart=enabled) == "manual"
    assert replay.inputs == []


def test_update_does_not_restart_on_other_apps_or_after_running_tasks():
    notice = update_notice()
    replay = RestartReplay(notice, notice, launcher=False)
    assert replay.run("enter") == "manual"
    assert replay.launches == 0 and replay.inputs == [(643, 503)] and replay.now < 32
    replay = Replay(page("邮件", "城中大事"), notice)
    assert replay.run("mail") == "manual" and replay.inputs == []


def test_update_never_retries_confirm_or_accepts_followup():
    notice = update_notice()
    for frames in [
        [notice],
        [page("健康游戏忠告"), notice],
        [page("确认下载")],
        [page("请输入手机号")],
    ]:
        replay = Replay(notice, notice, *frames)
        assert replay.run("enter") == "manual"
        assert replay.inputs == [(643, 503)] and replay.now < 32


def test_focus_must_be_own_android_launcher(monkeypatch):
    monkeypatch.setattr("msa.adb.adb_path", lambda: "fake")
    phone = Android("test")
    for package, focus, expect in [
        ("app.lawnchair/.LawnchairLauncher", "app.lawnchair/.LawnchairLauncher", True),
        ("app.lawnchair/.LawnchairLauncher", "app.lawnchair.extra/.Other", False),
        ("app.lawnchair/.LawnchairLauncher", "com.android.settings/.Settings", False),
        ("android/com.android.internal.app.ResolverActivity", "android/.Other", False),
        ("No activity found", "app.lawnchair/.LawnchairLauncher", False),
    ]:

        def shell(command, package=package, focus=focus, **kwargs):
            return (
                "priority=0\n" + package
                if "resolve-activity" in command
                else f"displayId=0, name='abc {focus}'"
            )

        monkeypatch.setattr(phone, "shell", shell)
        assert phone.at_launcher() == expect

    for focus in ("", "FocusedWindow: <null>", "  <none>"):
        monkeypatch.setattr(
            phone,
            "shell",
            lambda cmd, focus=focus, **kw: (
                "app.lawnchair/.LawnchairLauncher"
                if "resolve-activity" in cmd
                else focus
            ),
        )
        assert phone.at_launcher() is None


def activity(title, *labels):
    return View(
        (1280, 720),
        [
            hit("城中大事", 167, 46),
            hit("十四日推演", 149, 167),
            hit("开幕签到", 134, 256),
            hit(title, 1150, 151),
            *[hit(t, 700 + 100 * i, 388) for i, t in enumerate(labels)],
        ],
    )


@pytest.mark.parametrize(
    "event,x,y", [("十四日推演", 1065, 385), ("开幕签到", 696, 629)]
)
def test_pending_sign_beats_historical_and_future_cards(event, x, y):
    live = activity(event, "已领取", "明日可领")
    live.hits.append(hit("待领取", x, y))
    assert live.sign_status == "available" and live.single("sign_take").point == (x, y)
    done = activity(event, "已领取", "明日可领")
    done.hits.append(hit("已领取", x, y))
    award = View(
        (1280, 720), [hit("已获得", 640, 194), hit("点击空白区域关闭", 640, 664)]
    )
    show = View(
        (1280, 720),
        [
            hit("馨西亚二世", 187, 278),
            hit("千金", 128, 252),
            hit("证人", 134, 344),
            hit("点击空白处继续", 646, 654),
        ],
    )
    extra = [show, show] if event == "十四日推演" else []
    replay = Replay(live, *extra, award, award, done)
    runner = configured(replay)
    runner.task = "sign"
    assert runner.claim(live, "sign_take", "今日签到", "sign_done")[0] == "done"
    assert replay.inputs == [(x, y)] + ([(646, 654)] if extra else []) + [(640, 664)]
    live.hits.append(hit("待领取", x + 90, y))
    assert live.sign_status == "ambiguous"
    live.hits.pop()
    live.hits.append(hit("付费补签", 710, 570))
    assert live.sign_status == "blocked"


def fortnight_week(second, labels):
    frame = activity("十四日推演")
    x, key = (631, "fortnight_prev") if second else (1220, "fortnight_next")
    frame.hits.append(Hit("翻页", (x - 15, 394, 30, 30), 1, key))
    short, long = (720, 858, 1065), (720, 858, 996, 1134)
    rows = (long, short) if second else (short, long)
    points = [(x, y) for y, cols in zip((385, 574), rows) for x in cols]
    frame.hits.extend(hit(t, *point) for t, point in zip(labels, points))
    return frame


@pytest.mark.parametrize("resume", [False, True])
def test_fortnight_future_week_allows_opening_and_resume(resume):
    first = fortnight_week(False, ["已领取"] * 5 + ["待签到"] * 2)
    first.hits.append(hit("明日可领", 970, 419))
    future = fortnight_week(True, ["待签到"] * 7)
    assert identify(future).mode == "ready"
    assert future.sign_status == "other_week" and not future.single("sign_take")
    a,b = (future,first) if resume else (first,future)
    opening = activity("开幕签到", "今日已领取")
    replay = Replay(a,a,a,a,b,b,b,opening)
    assert replay.run("sign") == "done"
    assert replay.inputs == [((631 if resume else 1220),409), (134,256)]
    assert replay.events[-1][1]["status"] == "empty"


def test_fortnight_future_week_alone_never_counts_as_a_claim():
    future = fortnight_week(True, ["待签到"] * 7)
    replay = Replay(future)
    assert replay.run("sign") == "manual"
    assert replay.inputs == [(631,409)]


def test_two_events_require_active_title_and_feedback():
    first = activity("十四日推演", "已领取", "明日可领")
    second = activity("开幕签到", "明日可领", "已领取")
    replay = Replay(first, first, first, first, first, activity(""), second)
    assert replay.run("sign") == "done"
    assert replay.inputs == [(134, 256)]
    assert replay.events[-1][1]["status"] == "empty"
    assert "十四日推演、开幕签到" in replay.events[-1][1]["message"]


def test_event_selector_never_accepts_previous_detail():
    first = activity("十四日推演", "已领取", "明日可领")
    replay = Replay(first)
    assert replay.run("sign") == "manual"
    assert replay.inputs == [(134, 256)]


@pytest.mark.parametrize("claim", [True, False])
def test_missing_selected_event_never_counts_as_all_checked(claim):
    one = activity("十四日推演", "已领取", "明日可领")
    one.hits = [h for h in one.hits if h.text != "开幕签到"]
    replay = Replay(one)
    mode = {"claim_sign": claim, "check_sign": not claim}
    assert configured(replay, mode).run(["sign"]) == "manual"
    assert not replay.inputs
    detail = replay.events[-1][1]["message"]
    assert "已核对十四日推演" in detail and "未确认开幕签到" in detail
    selected = Replay(one)
    assert (
        configured(selected, {"events": ["fortnight"], **mode}).run(
            ["sign"]
        )
        == "done"
    )
    assert not selected.inputs


@pytest.mark.parametrize("matching_card", [True, False])
def test_two_selected_event_rewards_must_return_to_each_original_card(matching_card):
    def card(name, x, y, claimed):
        frame = activity(name, "已领取", "明日可领")
        frame.hits.append(hit("已领取" if claimed else "待领取", x, y))
        return frame

    first = card("十四日推演", 1065, 385, False)
    first_done = card("十四日推演", 1065, 385, True)
    second = card("开幕签到", 696, 629, False)
    second_done = card("开幕签到", 696 if matching_card else 824, 629, True)
    award = View(
        (1280, 720), [hit("已获得", 640, 194), hit("点击空白区域关闭", 640, 664)]
    )
    replay = Replay(
        first,
        first,
        first,
        first,
        award,
        award,
        first_done,
        first_done,
        first_done,
        second,
        second,
        award,
        award,
        second_done,
    )
    assert replay.run("sign") == ("done" if matching_card else "manual")
    assert replay.inputs == [
        (1065, 385),
        (640, 664),
        (134, 256),
        (696, 629),
        (640, 664),
    ]
    if matching_card:
        assert "领取 2 项" in replay.events[-1][1]["message"]
        retry = Replay(first_done, first_done, first_done, first_done, second_done)
        assert retry.run("sign") == "done"
        assert retry.inputs == [(134, 256)]
        assert retry.events[-1][1]["status"] == "empty"


@pytest.mark.parametrize("confirmed", [True, False])
def test_crash_between_signs_restarts_only_after_confirmed_first_card(confirmed):
    first = activity("十四日推演", "已领取", "明日可领")
    first.hits.append(hit("待领取", 1065, 385))
    done = activity("十四日推演", "已领取", "明日可领")
    done.hits.append(hit("已领取", 1065, 385))
    award = View(
        (1280, 720), [hit("已获得", 640, 194), hit("点击空白区域关闭", 640, 664)]
    )
    other = activity("开幕签到", "今日已领取")
    # A restarted client could show a stale first card. Never send it twice.
    replay = DailyCrash(
        first,
        first,
        first,
        first,
        award,
        award,
        *([done] if confirmed else []),
        None,
        first,
        first,
        first,
        other,
    )
    r = configured(replay)
    result = r.run(["sign"])
    assert replay.launches == int(confirmed)
    assert result == ("done" if confirmed else "manual")
    assert replay.inputs == [(1065, 385), (640, 664)] + (
        [(134, 256)] if confirmed else []
    )
    if confirmed:
        assert "领取 1 项" in replay.events[-1][1]["message"]


def test_sign_waits_for_late_second_entry():
    one = activity("十四日推演", "今日已领取")
    one.hits = [h for h in one.hits if h.text != "开幕签到"]
    both = activity("十四日推演", "今日已领取")
    replay = Replay(one, one, one, one, both, both, activity("开幕签到", "今日已签到"))
    assert replay.run("sign") == "done"
    assert replay.inputs == [(134, 256)]
    assert "十四日推演、开幕签到" in replay.events[-1][1]["message"]


def test_no_unnamed_signin_or_unrelated_reward_as_evidence():
    unknown = Replay(page("每日签到", "今日签到", "累计登录"))
    assert unknown.run("sign") == "manual" and not unknown.inputs
    for last in (
        activity("十四日推演", "今日已领取"),
        activity("开幕签到", "今日可领"),
    ):
        card = activity("开幕签到", "今日可领")
        award = page("获得奖励", "点击空白处关闭")
        replay = Replay(card, card, card, card, award, award, last)
        assert configured(replay, {"events": ["opening"]}).run(["sign"]) == "manual"
        assert replay.inputs == [(700, 388), (610, 531)]


def test_event_claim_then_check_next():
    available = activity("十四日推演", "今日可领")
    done = activity("十四日推演", "已领取", "明日可领")
    opening = activity("开幕签到", "今日已签到")
    replay = Replay(
        available, available, available, available, done, done, done, opening
    )
    assert replay.run("sign") == "done"
    assert replay.inputs == [(700, 388), (134, 256)]
    assert replay.events[-1][1]["status"] == "done"


@pytest.mark.parametrize(
    "labels",
    [("可领取", "可领取"), ("可签到", "付费补签"), ("领取",), ("待签到",), ("已领取",)],
)
def test_never_claim_unclear_event(labels):
    replay = Replay(activity("十四日推演", *labels))
    assert replay.run("sign") == "manual"
    assert not replay.inputs


def mail_menu(*extra):
    return View(
        (1280, 720),
        [
            Hit("城中大事", (93, 265, 65, 60), 1, "events"),
            Hit("关闭", (1163, 19, 45, 46), 1, "close"),
            hit("待办事项", 304, 314),
            *extra,
        ],
    )


def test_mail_unread_badge_needs_both_folds_and_menu(tmp_path, monkeypatch):
    monkeypatch.setattr(vision, "USER", tmp_path)
    frame = Image.new("RGB", (1280, 720), "#18283E")
    ink = "#FFF5CC"
    draw = ImageDraw.Draw(frame)
    draw.rectangle((1000, 174, 1038, 199), outline=ink, width=2)
    draw.line([(1001, 175), (1019, 190), (1037, 175)], fill=ink, width=3)
    draw.line([(1001, 198), (1012, 187)], fill=ink, width=2)
    draw.line([(1026, 187), (1037, 198)], fill=ink, width=2)
    save_icon(frame, "mail", [998, 171, 43, 32])
    engine = Vision()
    draw.ellipse((1030, 165, 1046, 181), fill="#FF1515")
    data = vision.as_bgr(frame)
    envelope = engine.menu_mail(mail_menu(), data)
    assert envelope and envelope.point == (1019, 187) and envelope.score >= 0.93
    assert envelope.template_match
    assert not engine.menu_mail(mail_menu(envelope), data)
    assert not engine.menu_mail(mail_menu(hit("确认", 630, 440)), data)
    for i in range(3):
        partial = mail_menu()
        partial.hits.pop(i)
        assert not engine.menu_mail(partial, data)
    shifted = Image.new("RGB", frame.size)
    shifted.paste(frame, (9, 0))
    assert not engine.menu_mail(mail_menu(), vision.as_bgr(shifted))
    draw.rectangle((1029, 184, 1042, 204), fill="#18283E")
    assert not engine.menu_mail(mail_menu(), vision.as_bgr(frame))


def test_wait_for_mail_on_an_open_menu():
    missing = mail_menu()
    ready = mail_menu(Hit("邮箱", (998, 171, 43, 32), 1, "mail"))
    replay = Replay(missing, missing, ready, ready, page("删除已读", "暂无可领取附件"))
    assert replay.run("mail") == "done"
    assert replay.inputs == [(1019, 187)]
    replay = Replay(missing)
    assert replay.run("mail") == "manual"
    assert not replay.inputs
    assert "菜单中的邮箱入口" in replay.events[-1][1]["message"]


def test_estate_crest_and_separator_need_corresponding_local_reads():
    from msa import screens

    def board():
        return View(
            (1280, 720),
            [
                hit("臨城市地产", 139, 40, 0.83),
                hit("计划阶段", 639, 115),
                hit("里程碑", 121, 213),
                hit("115.992", 896, 37),
                hit("117,276", 1029, 40),
                hit("04:39后可领取收益", 293, 84),
                hit("协助完成，可领取奖励", 1041, 130),
            ],
        )

    def read(box):
        return {(121, 31, 88, 28): "城市地产", (857, 30, 80, 24): "115,992"}[box]

    view = board()
    assert not screens.income(view)
    vision.estate_fields(view, read)
    assert screens.income(view) == screens.Income(115992, 117276, None, "04:39")
    vision.estate_fields(view, lambda _: pytest.fail("valid fields already present"))
    view = board()
    vision.estate_fields(view, lambda box: read(box).replace("115", "215"))
    assert not screens.income(view)
    view = board()
    view.hits.append(hit("确认购买", 640, 420))
    vision.estate_fields(view, lambda _: pytest.fail("blocked by modal"))
    assert not screens.income(view)


@pytest.mark.parametrize("local", ["69,246", "69.246", "69,24", "69,245"])
def test_shifted_wallet_uses_full_figure_and_agrees_with_original_digits(local):
    from msa import screens

    view = View(
        (1280, 720),
        [
            hit("城市地产", 160, 42),
            hit("里程碑", 121, 212),
            hit("计划阶段", 640, 114),
            hit("69.246", 910, 39),
            hit("77,326", 1031, 40),
            hit("当前可领取", 329, 83),
        ],
    )
    vision.estate_fields(view, lambda box: {(870, 29, 80, 27): local}[box])
    assert bool(screens.income(view)) == (local == "69,246")


@pytest.mark.parametrize(
    "field,wide,expected",
    [
        ("bonds", (857, 30, 94, 24), 4),
        ("coins", (985, 27, 87, 29), 0),
    ],
)
def test_estate_missing_short_wallet_reads_local_crop(field, wide, expected):
    from msa import screens

    other = hit("217,020", 1028, 38) if field == "bonds" else hit("84,000", 899, 40)
    hits = [
        hit("城市地产", 154, 43),
        hit("里程碑", 123, 212),
        hit("计划阶段", 641, 114),
        hit("当前可领取", 324, 83),
        other,
    ]
    view = View((1280, 720), hits.copy())
    assert identify(view).mode == "wait"
    digits = str(expected)
    vision.estate_fields(view, {wide: digits}.__getitem__)
    assert getattr(screens.income(view), field) == expected
    assert identify(view).mode == "ready"

    for invalid in ("", "217,020", "020"):
        view = View((1280, 720), hits.copy())
        vision.estate_fields(view, {wide: invalid}.__getitem__)
        assert identify(view).mode == "wait"

    # A digit-bearing fragment in the balance slot is not a missed field.
    view = View((1280, 720), [*hits, hit("12?", wide[0] + wide[2] // 2, 40)])
    vision.estate_fields(view, lambda _: pytest.fail("ambiguous balance"))
    assert identify(view).mode == "wait"


def test_mail_all_disabled_compared_to_same_row():
    frame = Image.new("RGB", (1280, 720), "#202535")
    view = View(
        frame.size,
        [hit("邮件", 118, 45), hit("删除已读", 111, 661), hit("领取全部", 338, 661)],
    )
    draw = ImageDraw.Draw(frame)
    draw.rectangle((91, 651, 131, 671), fill="white")
    draw.rectangle((318, 651, 358, 671), fill="#777777")
    Vision.check_empty_mail(view, frame)
    replay = Replay(view)
    assert replay.run("mail") == "done"
    assert not replay.inputs
    assert identify(view).key == "mail_empty"


def test_loading_needs_context_for_bare_number():
    hits = [hit("UID:masked", 100, 700), hit("60", 1184, 660, 0.75)]
    view = View((1280, 720), hits)
    assert identify(view).key == "unknown"
    hits.append(Hit("加载场景时显示的很长一段提示文字", (70, 625, 505, 24)))
    assert identify(view) == State("world_loading", "加载游戏场景", "wait", "60%")
    hits.pop()
    hits[1] = hit("96%", 1184, 660)
    assert identify(view).progress == "96%"


def test_exit_info_uses_main_process_and_current_entry():
    history = """timestamp=2026-12-15 11:15:02.123 pid=13
        process=com.happyelements.silverpalace:helper reason=1 (EXIT_SELF)
        timestamp=2026-12-15 11:15:00.986 pid=14
        process=com.happyelements.silverpalace reason=5 (APP CRASH(NATIVE))"""
    assert recent_exit(history, datetime(2026, 12, 15, 11, 15, 3)) == 5
    assert recent_exit(history, datetime(2026, 12, 15, 13, 15, 3)) is None
    assert (
        recent_exit(
            history.replace("reason=5", "reason=1"), datetime(2026, 12, 15, 11, 15, 3)
        )
        == 1
    )


class DailyCrash(RestartReplay):
    reason = 5

    def screenshot(self):
        frame = super().screenshot()
        if frame is None:
            self.focus = False
            raise FocusLost()
        return frame

    def exit_reason(self):
        return self.reason if not self.focus else None


def test_crash_after_opening_events_continues_only_current_daily():
    empty = page("邮件", "暂无邮件")
    menu = page("邮件", "城中大事")
    title = android_title()
    replay = DailyCrash(
        empty,
        empty,
        empty,
        empty,
        menu,
        menu,
        menu,
        None,
        title,
        title,
        menu,
        menu,
        menu,
        activity("开幕签到", "今日已领取"),
    )
    assert configured(replay, {"events": ["opening"]}).run(["mail", "sign"]) == "done"
    assert replay.launches == 1
    assert replay.inputs == ["back", (610, 531), (500, 531), (610, 531)]
    assert [
        e["task"]
        for kind, e in replay.events
        if kind == "task" and e["status"] == "empty"
    ] == ["mail", "sign"]


@pytest.mark.parametrize(
    "reason,auto,launcher",
    [(None, True, True), (1, True, True), (5, False, True), (5, True, False)],
)
def test_no_recovery_on_manual_exit_or_other_app(reason, auto, launcher):
    menu = page("邮件", "城中大事")
    replay = DailyCrash(menu, menu, menu, None, launcher=launcher)
    replay.reason = reason
    assert replay.run("mail", auto=auto) == "manual"
    assert replay.inputs == [(500, 531)] and not replay.launches


@pytest.mark.parametrize(
    "focus,success",
    [
        ([None, None, None, True, True], True),
        ([None, False, True], False),
        ([None, True, False], False),
        ([None] * 30, False),
    ],
)
def test_daily_crash_waits_only_for_transient_focus(monkeypatch, focus, success):
    menu = page("邮件", "城中大事")
    replay = DailyCrash(menu, menu, menu, None, page("邮件", "暂无邮件"))
    sequence = iter(focus)
    monkeypatch.setattr(replay, "at_launcher", lambda: next(sequence))
    assert replay.run("mail") == ("done" if success else "manual")
    assert replay.launches == int(success)
    assert replay.inputs == [(500, 531)]
    assert replay.now < 16
    assert any("等待安卓桌面" in data.get("message", "") for _, data in replay.events)


def test_no_recovery_loop_or_repeated_claim():
    menu = page("邮件", "城中大事")
    replay = DailyCrash(menu, menu, menu, None, menu, menu, menu, None)
    assert replay.run("mail") == "manual"
    assert replay.launches == 1 and replay.inputs == [(500, 531)] * 2
    box = android_mailbox("全部领取")
    replay = DailyCrash(box, box, box, None)
    assert replay.run("mail") == "manual"
    assert not replay.launches and replay.inputs == [(338, 661)]
    assert "领取结果不明，不会重复点击" in replay.events[-1][1]["message"]


def test_crash_before_mail_submission_may_recover_once_even_with_combat_later(monkeypatch):
    monkeypatch.setattr(combat, "validate", lambda *args: None)
    menu = page("邮件", "城中大事")
    replay = DailyCrash(menu, menu, menu, None, menu, menu, menu, None)
    assert replay.run("mail", "battle") == "manual"
    assert replay.launches == 1 and replay.inputs == [(500, 531)] * 2
    assert replay.events[-1][1]["task"] == "mail"


def test_startup_crash_after_loading_can_restart_once():
    loading = page("正在加载", "67%")
    replay = DailyCrash(loading, None, page("邮件", "暂无邮件"))
    assert replay.run("mail") == "done"
    assert replay.launches == 1 and not replay.inputs
    replay = DailyCrash(loading, None, loading, None)
    assert replay.run("mail") == "manual"
    assert replay.launches == 1 and not replay.inputs


def test_login_elsewhere_during_entry_never_sends_start_or_restarts():
    view = page("账号已在其他设备登录", "进入游戏", "确认")
    replay = DailyCrash(view)
    assert replay.run("mail") == "manual" and not replay.inputs and not replay.launches
    assert "其他设备" in replay.events[-1][1]["message"]


def test_crash_cancels_resume_if_foreground_changes(monkeypatch):
    menu = page("邮件", "城中大事")
    replay = DailyCrash(menu, menu, menu, None)
    screens = iter([True, False])
    monkeypatch.setattr(replay, "at_launcher", lambda: next(screens))
    assert replay.run("mail") == "manual"
    assert not replay.launches and replay.inputs == [(500, 531)]
    assert "取消自动恢复" in replay.events[-1][1]["message"]


def test_crash_interrupts_input(monkeypatch):
    replay = Replay(page("进入游戏"))

    def lost():
        raise FocusLost()

    monkeypatch.setattr(replay, "screenshot", lost)
    monkeypatch.setattr(replay, "exit_reason", lambda: 5)
    assert replay.run("mail") == "manual"
    assert "崩溃" in replay.events[-1][1]["message"]
    assert not replay.inputs


def training(*extra, title="历练"):
    return View(
        (1280, 720),
        [
            hit("待办事项", 150, 30),
            hit(title, 149, 55),
            hit("城中漫游", 172, 114),
            hit("历练", 412, 114),
            hit("作战范式", 651, 114),
            hit("195/240+", 985, 40),
            *(
                hit(g["label"], 135, 267 + 81 * i)
                for i, g in enumerate(GROUPS.values())
            ),
            *extra,
        ],
    )


def combat_lesson(title, scale=1):
    def text(label, x, y):
        return Hit(label, ((x - 18) * scale, (y - 10) * scale, 36 * scale, 20 * scale))

    return View(
        (1280 * scale, 720 * scale),
        [
            text("教程百科", 155, 31),
            text("战斗", 144, 53),
            text("蓝光攻击", 225, 152),
            text("绝技", 205, 334),
            text(title, 865, 473),
        ],
    )


@pytest.mark.parametrize("scale", [1, 2])
def test_encyclopedia_uses_article_heading_and_never_plays(scale):
    view = combat_lesson("红光攻击", scale)
    view.hits.append(Hit("获得奖励", (845, 180, 70, 20)))
    state = identify(view)
    assert state.key == "combat_article" and state.mode == "manual"
    assert state.label == "战斗教程 · 红光攻击"
    assert "无法化解" in state.hint
    replay = Replay(view)
    assert replay.run("enter") == "manual"
    assert not replay.inputs


def test_encyclopedia_stores_known_headings_only(tmp_path):
    journal = Journal("sample", path=tmp_path / "events.jsonl")
    journal.observe(identify(combat_lesson("黄光攻击")))
    journal.observe(identify(combat_lesson("化解反击")))
    journal.observe(identify(combat_lesson("未校准文本123")))
    data = journal.path.read_text(encoding="utf-8")
    assert "黄光攻击" in data and "化解反击" in data
    assert "未校准文本123" not in data and "蓝光攻击" not in data
    assert identify(page("教程百科", "战斗", "蓝光攻击")).key != "combat_article"


def test_training_never_counts_tutorial_as_stage():
    view = training(hit("前往", 1150, 200), title="作战范式")
    assert identify(view).key == "tutorial"
    replay = Replay(view)
    with pytest.raises(Manual):
        combat_nav.training(configured(replay))
    assert replay.inputs == [(412, 114)]


@pytest.mark.parametrize(
    "prompt", ["确认挑战", "开始挑战", "扫荡", "购买精力", "精力不足", "出战"]
)
def test_challenge_or_energy_prompt_stops_before_input(prompt):
    view = training(hit(prompt, 640, 476))
    replay = Replay(view)
    assert replay.run("enter") == "manual"
    assert not replay.inputs


def test_grid_cost_must_belong_to_same_card():
    view = training(
        hit("实战锻炼", 547, 185),
        hit("前往", 565, 299),
        hit("动机分析", 862, 185),
        hit("30", 799, 300),
        hit("前往", 883, 298),
        hit("60", 484, 470),
    )
    result = catalogue(view)
    assert result.energy == "195/240" and result.group == "daily"
    assert [(s.name, s.cost, s.entry) for s in result.stages] == [
        ("实战锻炼", None, "前往"),
        ("动机分析", 30, "前往"),
    ]
    assert identify(view).summary == "历练 · 日常筹备 · 精力 195/240"


def test_passive_catalogue_and_queue_without_scan():
    costs = []
    for group in GROUPS.values():
        name = next(iter(group["stages"]))
        if group["layout"] == "vertical":
            frame = training(
                hit(name, 350, 183), hit("60", 470, 181), hit("前往", 400, 612)
            )
        else:
            frame = training(
                hit(name, 547, 184), hit("30", 495, 299), hit("前往", 564, 299)
            )
        costs.extend(s.cost for s in catalogue(frame).stages)
    assert costs == [30, 30, 60, 30, 60]
    with pytest.raises(ValueError):
        plan(["dungeon", "mail"])
    assert plan(["battle", "mail", "sign"]) == ["enter", "battle", "mail", "sign"]


def configured(replay, options=None):
    return Runner(
        replay,
        replay,
        lambda kind, **data: replay.events.append((kind, data)),
        wait=replay.wait,
        clock=lambda: replay.now,
        options=TaskOptions.parse(options),
    )


def warrant_frame(tab="day", subtitle="纪事"):
    return View(
        (1280, 720),
        [
            hit("侦探行令", 154, 30),
            hit(subtitle, 144, 54),
            hit("5", 192, 125),
            hit("600/1000", 268, 134),
            hit("本周经验上限：3600/12000", 930, 134),
            hit("剩余时间：63天11小时", 234, 662),
            hit("解锁「真理的信标」", 1082, 667),
            hit("等级购买", 350, 126),
            hit("当日纪事", 285, 289),
            hit("本周纪事", 285, 369),
            hit("本期纪事", 285, 449),
            hit("登录游戏1次", 585, 253),
            hit("1/1", 580, 302),
            hit("领取", 1054, 273),
            hit("累计消耗5点空闲行程", 586, 369),
            hit("0/5", 581, 417),
            hit("前往", 1054, 389),
            hit("消耗任意精力", 585, 485),
            hit("1/1", 580, 533),
            hit("已领取", 1054, 505),
        ],
        active_warrant=tab,
    )


def test_warrant_read_only_with_rewards_and_links_visible():
    replay = Replay(warrant_frame())
    r = configured(replay, {"warrant_tabs": ["day"]})
    assert r.run(["warrant"]) == "done"
    assert not replay.inputs
    (result,) = [data for kind, data in replay.events if kind == "warrant"]
    assert result["tabs"] == [] and result["items"] == [] and result["offer"]
    assert r.last_state.label == "侦探行令 · 当日纪事"
    for key in ("sign_take", "mail_all", "start", "dismiss", "purchase", "close"):
        with pytest.raises(Manual):
            r.press(warrant_frame(), key, key)
    assert not replay.inputs


def test_warrant_closes_when_verified_templates_alternate():
    first, second = warrant_frame("season"), warrant_frame("season")
    common = Hit("内页 · 关闭", (1179, 36, 12, 12), 0.99, "close")
    specific = Hit("侦探行令 · 关闭", (1179, 35, 12, 12), 0.93, "warrant_close")
    first.hits.extend([common, specific])
    second.hits.append(common)
    replay = Replay(second, page("邮件", "城中大事"))
    runner = configured(replay)
    runner.task = "enter"
    runner.return_home(first)
    assert replay.inputs == [(1185, 42)]
    first.hits.append(Hit("其他位置", (1168, 36, 12, 12), 0.95, "close"))
    assert not warrant.exit_button(first)
    second.hits.append(hit("确认", 750, 450))
    assert not warrant.exit_button(second)


def test_warrant_level_only_stays_in_book():
    replay = Replay(warrant_frame("", "行录"))
    assert configured(replay, {"warrant_tabs": []}).run(["warrant"]) == "done"
    (result,) = [data for kind, data in replay.events if kind == "warrant"]
    assert (result["level"], result["xp"], result["weekly"]) == (
        "5",
        "600/1000",
        "3600/12000",
    )
    assert result["remaining"] == "63天11小时"
    assert not replay.inputs and not result["tabs"] and not result["items"]
    assert plan(["battle", "warrant", "sign", "mail"]) == [
        "enter", "battle", "warrant", "sign", "mail",
    ]
    assert TaskOptions.parse({}).warrant_tabs == ("day", "week", "season")
    for bad in (["day", "day"], ["claim"], None, "week"):
        with pytest.raises(ValueError):
            TaskOptions.parse({"warrant_tabs": bad})


def test_warrant_guards_and_local_recognition():
    assert not warrant.page(page("侦探行令", "行录"))
    assert not page("侦探行令").single("warrant")
    f = warrant_frame("")
    f.hits = [h for h in f.hits if h.text not in ("0/5", "5", "剩余时间：63天11小时")]
    img = Image.new("RGB", f.size, "black")
    ImageDraw.Draw(img).rectangle((365, 372, 409, 387), fill="white")
    roi = {
        (168, 104, 46, 45): "5",
        (553, 405, 53, 24): "0/5",
        (154, 647, 169, 26): "剩余时间：63天11时",
    }
    warrant.enrich(f, img, lambda rect: roi.get(rect, ""))
    assert (
        warrant.metadata(f)["remaining"] == "63天11小时" and f.active_warrant == "week"
    )
    assert warrant.missions(f)[1].progress == "0/5"
    f.hits.append(hit("完成任务一—重案追踪", 616, 249))
    assert ("完成任务 · 重案追踪", 249) in warrant.anchors(f)
    f.hits.append(hit("行录", 143, 54))
    assert not warrant.page(f) and not warrant.missions(f)
    assert not warrant.ratio("2/1") and not warrant.ratio("0/0")


def test_warrant_stops_if_bulk_button_moves_before_click(tmp_path):
    from msa.pipeline import run_pipeline

    first = warrant_frame()
    first.hits.extend([
        Hit("侦探行令 · 关闭", (1179, 36, 12, 12), 0.99, "warrant_close"),
        hit("一键收取", 818, 664),
    ])
    moved = warrant_frame()
    moved.hits.extend([
        Hit("侦探行令 · 关闭", (1179, 36, 12, 12), 0.99, "warrant_close"),
        hit("一键收取", 845, 664),
    ])
    replay = Replay(first, first, moved)
    r = configured(replay, {"warrant_tabs": list(warrant.TABS), "claim_warrant": True})
    r.serial = "test"
    assert run_pipeline(r, {"op": "run", "tasks": ["warrant"]}, root=tmp_path) == "manual"
    assert not replay.inputs and not any(k == "warrant" for k, _ in replay.events)


LEISURE_REQUEST = {"name": "累计消耗5点空闲行程", "tab": "week", "progress": "0/5"}


@pytest.mark.parametrize(
    "change",
    ["reward", "shift", "other_tab", "meter", "disabled", "duplicate", "wrong_screen"],
)
def test_locate_stops_without_tapping_on_row_changes(change):
    view = warrant_frame("week")
    fresh = warrant_frame("week")
    if change == "reward":
        fresh.hits.append(hit("领取", 1054, 389))
    if change == "shift":
        fresh.hits = [
            hit("前往", 1054, 398) if h.text == "前往" else h for h in fresh.hits
        ]
    if change == "other_tab":
        fresh.active_warrant = "day"
    if change == "meter":
        fresh.hits = [
            hit("1/5", 581, 417) if h.text == "0/5" else h for h in fresh.hits
        ]
    if change == "disabled":
        fresh.hits = [h for h in fresh.hits if h.text != "前往"]
    if change == "duplicate":
        fresh.hits.append(hit("前往", 1055, 389))
    if change == "wrong_screen":
        fresh = page("是否购买")
    replay = Replay(view, view, fresh)
    with pytest.raises(Manual):
        mission.locate(configured(replay), LEISURE_REQUEST)
    assert replay.inputs == []


def test_locate_never_retries_after_navigation_and_rejects_other_requests():
    log = warrant_frame("week")
    weak = warrant_frame("week")
    weak.hits = [h for h in weak.hits if h.text != "前往"]
    replay = Replay(log, log, weak, log, log, page("未识别的结果"))
    with pytest.raises(Manual):
        mission.locate(configured(replay), LEISURE_REQUEST)
    assert replay.inputs == [(1054, 389)]
    for invalid in (
        {"progress": "5/5"},
        {"progress": "1/10"},
        {"tab": "season"},
        {"name": "购买等级"},
        {"x": 1030},
        {"name": "累计登录游戏5天"},
    ):
        untouched = Replay(log)
        with pytest.raises(ValueError):
            mission.locate(configured(untouched), {**LEISURE_REQUEST, **invalid})
        assert not untouched.inputs


def test_gift_title_must_be_confirmed_by_ocr():
    w = warrant_frame("week")
    w.hits.append(hit("赠送任意色5次礼物", 583, 346))
    img = Image.new("RGB", w.size, "black")
    ImageDraw.Draw(img).rectangle((365, 372, 409, 387), fill="white")
    warrant.enrich(w, img, lambda box: "赠送任意角色6次礼物")
    assert not any("角色" in m.text for m in w.hits)
    warrant.enrich(w, img, lambda box: "赠送任意角色5次礼物")
    assert ("赠送任意角色5次礼物", 346) in warrant.anchors(w)


@pytest.mark.parametrize(
    "title,key", [("咖啡工坊", "coffee_map"), ("红藤秘弈", "cards_map")]
)
def test_activity_location_does_not_use_quick_travel(title, key):
    view = View(
        (1280, 720),
        [
            hit("相关活动地点", 123, 128),
            hit(title, 140, 225),
            hit("快速移动", 996, 663),
            hit("奖励预览", 840, 507),
        ],
    )
    assert view.scene == key
    log = warrant_frame("season")
    name = "通关5次" + title
    log.hits = [
        hit(name, 590, 369) if h.text == LEISURE_REQUEST["name"] else h for h in log.hits
    ]
    replay = Replay(log, log, log, view)
    assert (
        mission.locate(
            configured(replay), {"name": name, "tab": "season", "progress": "0/5"}
        )
        == "done"
    )
    assert replay.inputs == [(1054, 389)]
    view.hits.pop()
    assert view.scene != key


def test_other_mission_destinations():
    city = View(
        (1280, 720),
        [
            hit("万能事务", 640, 324),
            hit("内幕交换", 1007, 402),
            hit("知名度", 639, 664),
            hit("300/300", 1026, 40),
        ],
    )
    assert identify(city).amount == "空闲行程 300/300"
    profile = View(
        (1280, 720),
        [hit("侧写", 139, 31), hit("默契等级", 600, 122), hit("赠礼", 732, 96)],
    )
    assert identify(profile).key == "profile_gift"
    assert not mission.scene(
        page("城中动向", "侧写", "赠礼")
    )
    assert len(mission.GUIDES) == 14
    assert {g.get("Route") for g in mission.GUIDES if g.get("Route")} == set(
        mission.DESTINATIONS
    )


def test_check_only_and_filtered_activities():
    replay = Replay(android_mailbox("一键领取"))
    assert configured(replay, {"claim_mail": False}).run(["mail"]) == "done"
    assert replay.events[-1][1]["status"] == "available"
    assert not replay.inputs and "未领取" in replay.events[-1][1]["message"]

    first = activity("十四日推演", "今日可领")
    second = activity("开幕签到", "今日可领")
    replay = Replay(first, first, first, second)
    assert (
        configured(replay, {"events": ["opening"], "check_sign": True}).run(["sign"])
        == "done"
    )
    assert replay.inputs == [(134, 256)]
    assert "开幕签到可签" in replay.events[-1][1]["message"]
    assert replay.events[-1][1]["status"] == "available"

    replay = Replay(page("每日签到", "今日签到", "累计登录"))
    assert configured(replay, {"events": ["opening"]}).run(["sign"]) == "manual"
    assert not replay.inputs


@pytest.mark.parametrize("tasks", [["sign"], ["enter", "sign"]])
@pytest.mark.parametrize("options", [{"claim_sign": False}, {"claim_sign": False, "events": []}])
def test_disabled_sign_never_starts_game_or_reads_a_frame(tasks, options):
    from msa.__main__ import handle

    replay = Replay()
    runner = configured(replay, options)
    assert runner.run(tasks) == "done"
    assert runner.sign()[0] == "skip"
    assert not replay.events and not replay.inputs and replay.now == 0
    # No serial or device needed, even for an older sign-only request.
    assert handle({"op": "run", "tasks": tasks, "options": options, "closeAfterRun": True}) == "done"


def test_scheduled_check_returns_home_and_hands_off_to_battle(monkeypatch):
    home = page("邮件", "城中大事", "背包", "设置")
    home.hits.append(hit("待办事项", 310, 290))
    mail = android_mailbox("一键领取")
    first = activity("十四日推演", "今日可领")
    second = activity("开幕签到", "今日可领")
    second.hits.append(Hit("", (1170, 44, 40, 40), 0.99, "close"))
    # One frame to navigate, a second to validate and a third for the next step.
    frames = [home, mail, home, first, second, home]
    replay = Replay(*(frame for frame in frames for _ in range(3)))
    runner = configured(
        replay,
        {
            "claim_mail": False,
            "claim_sign": False,
            "check_sign": True,
            "events": ["fortnight", "opening"],
        },
    )
    config = practice.Practice(mode="skills")

    def fight(active, settings, root):
        assert active is runner and active.task == "battle" and settings == config
        assert active.observe().scene in ("menu", "home")
        active.round_cost = 30
        return "已核账", "90/240"

    monkeypatch.setattr(combat, "once", fight)
    assert (
        runner.run(
            ["enter", "mail", "sign", "battle"], battle=config, intent="fight_single"
        )
        == "done"
    )
    assert replay.inputs == [
        (500, 531),  # mail
        "back",
        (610, 531),  # event menu
        (134, 256),  # second event
        (1190, 64),  # close
    ]
    results = {
        row["task"]: row["message"]
        for kind, row in replay.events
        if kind == "task" and row["status"] in ("done", "available")
    }
    assert [
        row["task"]
        for k, row in replay.events
        if k == "task" and row["status"] == "available"
    ] == ["mail", "sign"]
    assert "未领取" in results["mail"]
    assert "十四日推演、开幕签到可签，未领取" in results["sign"]
    assert results["battle"] == "已完成 1 局 · 合计 30 精力 · 已核账"


def goal(*labels, name="雾宁"):
    return training(
        hit("培养目标", 130, 185),
        hit(name, 109, 208),
        hit("培养还需获取资源", 381, 178),
        hit("更换培养目标", 1067, 608),
        *labels,
    )


def test_goal_is_not_catalogue_or_tutorial():
    first = goal(
        hit("通用材料", 339, 208),
        hit("资金筹集", 386, 288),
        hit("1962530", 893, 308),
        hit("30", 982, 289),
        hit("前往", 1109, 289),
        hit("实战锻炼", 386, 451),
        hit("307", 904, 473),
        hit("前往", 1109, 453),
        hit("重力实验", 386, 563),
    )
    state = identify(first)
    assert state.key == "growth" and state.amount == "精力 195/240"
    assert state.label == "培养目标 · 雾宁"
    assert state.hint == "资金筹集、实战锻炼"
    assert not catalogue(first).stages
    assert [r.cost for r in growth_view(first).rows] == [30, None]
    assert growth_view(training(hit("培养目标", 130, 185))) is None
    assert growth_view(training(*first.hits[11:], title="作战范式")) is None
    assert growth_view(goal(name="UID123456")) is None
    first.hits.append(hit("60", 984, 289))
    assert growth_view(first).rows[0].cost is None


def test_growth_scans_only_the_list_and_returns_to_top():
    first = goal(
        hit("通用材料", 339, 208),
        hit("重力实验", 387, 371),
        hit("30", 981, 373),
        hit("前往", 1109, 374),
        hit("于采集区获取", 410, 493),
        hit("78", 990, 513),
        hit("前往", 1109, 494),
    )
    last = goal(
        hit("大世界击败【狼人】类敌人后获取", 463, 214),
        hit("前往", 1107, 214),
        hit("英雄的道路", 398, 379),
        hit("46", 832, 400),
        hit("66", 909, 400),
        hit("30", 983, 380),
        hit("前往", 1109, 380),
        hit("本周剩余收取奖励次数：3/3", 435, 458),
        hit("告别与焚毁", 398, 499),
        hit("60", 983, 499),
        hit("前往", 1109, 499),
    )
    replay = Replay(first, first, last, last, last, last, first)
    replay.scroll_growth = lambda up: replay.inputs.append("up" if up else "down")
    assert scan_growth(configured(replay)) == "done"
    assert replay.inputs == ["up", "up", "down"]
    result = next(row for kind, row in replay.events if kind == "growth")
    assert [(r["kind"], r["cost"]) for r in result["sources"]] == [
        ("stage", 30),
        ("world", None),
        ("world", None),
        ("stage", 30),
        ("weekly", 60),
    ]
    assert result["sources"][-1]["weekly"] == "3/3"


def test_growth_stops_before_input_if_target_changes():
    for other in (goal(name="其他角色"), training(), page("邮件", "暂无邮件")):
        replay = Replay(goal(), other)
        with pytest.raises(Manual):
            scan_growth(configured(replay))
        assert not replay.inputs and all(k != "growth" for k, _ in replay.events)


def test_single_category_can_still_be_identified():
    result = catalogue(
        training(
            hit("永恒与瞬息", 350, 183), hit("60", 470, 181), hit("前往", 400, 612)
        )
    )
    assert [stage.category for stage in result.stages] == ["重案回顾"]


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


def practice_view():
    frame = View((1280, 720), [hit("角色教学·侦探", 155, 226), hit("短按", 678, 53)])
    for key, (x, y) in practice.LANDMARKS.items():
        frame.hits.append(Hit(key, (x - 15, y - 15, 30, 30), 0.98, key))
    return frame


def test_practice_not_queued_or_blind():
    with pytest.raises(ValueError):
        plan(["practice"])
    with pytest.raises(ValueError):
        practice.Practice.parse({"presses": 999, "interval_ms": 500, "hold_ms": 65})
    assert (
        practice.Practice.parse({"presses": 8, "interval_ms": 500, "hold_ms": 65})
        == practice.Practice()
    )
    for other in [
        training(),
        combat_lesson("绝技"),
        page("邮件", "城中大事"),
        page("暂停中"),
        page("将退出当前挑战，是否确认？"),
    ]:
        replay = Replay(other)
        assert configured(replay).practice(practice.Practice()) == "manual"
        assert not replay.inputs
    for key in practice.LANDMARKS:
        frame = practice_view()
        frame.hits = [h for h in frame.hits if h.icon != key]
        assert practice.target(frame) is None
    frame = practice_view()
    frame.hits.append(hit("确认挑战", 640, 405))
    replay = Replay(frame)
    assert configured(replay).practice(practice.Practice()) == "manual"
    assert not replay.inputs


def test_practice_stops_on_change(monkeypatch):
    ready = practice_view()
    assert identify(ready).key == "practice"
    assert practice.target(ready) == (1020, 540)
    charge = practice_view()
    charge.hits.append(hit("蓄力攻击·双刃剑·真与诡教学", 199, 260))
    assert identify(charge).key == "practice_hold"
    assert practice.target(charge) is None
    monkeypatch.setattr(practice, "local_view", lambda _v, img: img)
    replay = Replay(ready, ready, ready, charge, charge)
    replay.short_press = lambda x, y, ms: replay.inputs.append((x, y, ms, replay.now))
    assert configured(replay).practice(practice.Practice()) == "done"
    assert replay.inputs == [(1020, 540, 65, 0), (1020, 540, 65, 0.5)]
    assert "蓄力" in replay.events[-1][1]["message"]
    replay = Replay(ready, ready, page("暂停中"))
    replay.short_press = lambda *_: replay.inputs.append("press")
    assert configured(replay).practice(practice.Practice()) == "manual"
    assert replay.inputs == ["press"]


def test_practice_dark_roi_and_wrong_position():
    frame = practice_view()
    frame.hits[-1] = Hit("普攻", (890, 470, 50, 50), 0.99, "battle_attack")
    assert practice.target(frame) is None

    class Dark:
        def __init__(self):
            self.templates = {"battle_exit": [74, 33, 108, 67, 1280, 720]}

    assert not practice.local_view(Dark(), Image.new("RGB", (1280, 720))).hits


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


def test_sign_grid_delayed_after_event_list():
    frame = activity("十四日推演", "已领取", "明日可领")
    replay = Replay(activity(""), activity(""), activity("十四日推演"), frame)
    assert configured(replay, {"events": ["fortnight"]}).run(["sign"]) == "done"
    assert not replay.inputs


def test_weekly_cards_keep_separate_prices_and_buttons():
    from msa.combat_nav import card
    view = training(
        hit("永恒与瞬息", 350, 183), hit("60", 471, 181), hit("前往", 399, 611),
        hit("告别与焚毁", 590, 183), hit("建60", 706, 181), hit("前往", 635, 610),
    )
    assert card(view, "告别与焚毁") is None
    view.hits.append(hit("60", 723, 184))
    assert card(view, "告别与焚毁").point == (635, 610)
    assert card(view, "永恒与瞬息").point == (399, 611)
    assert catalogue(view).stages[1].material == "不灭的淬火链剑"
