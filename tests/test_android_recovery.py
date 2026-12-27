"""Update prompts, focus loss and safe resumption after an Android crash."""

from datetime import datetime

import pytest

from msa import combat
from msa.adb import (
    Android,
    FocusLost,
    recent_exit,
)
from msa.states import identify
from msa.vision import View
from tests.msa_replay import (
    DailyCrash,
    Replay,
    RestartReplay,
    activity,
    android_mailbox,
    android_title,
    configured,
    hit,
    page,
)


def update_notice():
    return View(
        (1280, 720),
        [
            hit("更新已完成，请重新启动游戏", 639, 355, 0.998),
            hit("提示", 643, 238),
            hit("确认", 643, 503, 0.999),
        ],
    )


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


def test_crash_after_opening_events_continues_only_current_daily():
    empty = page("邮件", "暂无邮件")
    menu = page("邮件", "城中大事")
    title = android_title()
    replay = DailyCrash(
        empty,
        empty,
        empty,  # Confirm the empty inbox before starting the next task.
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
