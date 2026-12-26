from datetime import datetime
from types import SimpleNamespace

import pytest

from msa import energy_clock, leisure
from msa.adb import DeviceError, FocusLost
from msa.flow import Manual
from msa.pipeline.context import Stopped
from msa.pipeline.runtime import _report_schedule
from msa.vision import Hit, View


def hit(label, x, y):
    return Hit(label, (x - 8, y - 8, 16, 16), 1)


def city(have):
    return View((1280, 720), [
        hit("万能事务", 640, 324), hit("内幕交换", 1007, 402),
        hit("知名度", 639, 664), hit(f"{have}/300", 1028, 39),
    ])


def popup():
    return View((1280, 720), [
        hit("空闲行程补充SUIHI", 367, 156), hit("取消", 496, 544), hit("确认", 782, 544),
        hit("248/300", 1052, 39), hit("下次恢复00:22:46完全恢复20:46:46", 623, 488),
    ])


def test_date_uses_partial_tick_and_rolls_over():
    now = datetime(2026, 12, 22, 11, 38, 43)
    seconds = leisure.CLOCK.countdown(popup(), 248)
    assert seconds == 74806
    assert "12-23 08:25:29" in leisure.CLOCK.summary(248, now, seconds)
    assert "12-25 00:25:29" in leisure.CLOCK.summary(148, now, seconds + 100 * leisure.CLOCK.tick)
    assert "按余额估算" in leisure.CLOCK.summary(248, now)
    assert "已回满" in leisure.CLOCK.summary(300, now)
    assert leisure.CLOCK.countdown(popup(), 247) is None
    view = popup()
    view.hits[-1] = hit("下次恢复00:24:00完全恢复120:00:00", 623, 488)
    assert leisure.CLOCK.countdown(view, 0) == 432000


@pytest.mark.parametrize("have", [248, 300])
def test_only_icon_and_cancel_are_tapped(have):
    taps = []
    runner = SimpleNamespace(
        observe=lambda: city(have), last_state=SimpleNamespace(mode="ready"),
        device=SimpleNamespace(tap=lambda *pt: taps.append(pt), screenshot=popup),
        vision=SimpleNamespace(read=lambda im: im), wait=lambda _: None,
        until=lambda *_: city(have),
    )
    assert f"{have}/300" in leisure.read_clock(runner)
    assert taps == ([(973, 40), (496, 544)] if have < 300 else [])


def test_leisure_waits_for_fresh_pair_after_missing_balance():
    missing = city(248)
    missing.hits.pop()
    page = city(248)
    frames = [missing, page, missing, page, page]
    taps = []
    runner = SimpleNamespace(
        observe=lambda: frames.pop(0), last_state=SimpleNamespace(mode="ready"),
        device=SimpleNamespace(tap=lambda *pt: taps.append(pt), screenshot=popup),
        vision=SimpleNamespace(read=lambda im: im), wait=lambda _: None,
        until=lambda *_: page,
    )
    assert "248/300" in leisure.read_clock(runner)
    assert not frames and taps == [(973, 40), (496, 544)]


@pytest.mark.parametrize("change", ["missing", "out_of_range", "conflict", "popup", "platform"])
def test_leisure_never_taps_across_a_gap_or_invalid_reading(change):
    page, other = city(248), city(248)
    if change == "missing":
        other.hits.pop()
        frames = iter([page, other] * 3)
    elif change == "platform":
        other.hits.pop()
        pc = View((1280, 720), [
            hit("万能事务", 640, 268), hit("内幕交换", 934, 391), hit("248/300", 1098, 40),
        ], pc=True)
        frames = iter([page, other, pc, pc])
    else:
        if change == "out_of_range":
            other = city(301)
        elif change == "conflict":
            other.hits.append(hit("247/300", 1028, 39))
        else:
            other = popup()
        frames = iter([page, other, page, page])
    runner = SimpleNamespace(
        observe=lambda: next(frames), last_state=SimpleNamespace(mode="ready"),
        wait=lambda _: None, device=SimpleNamespace(tap=lambda *_: pytest.fail("unexpected tap")),
    )
    with pytest.raises(Manual):
        leisure.read_clock(runner)


def test_unknown_popup_does_not_allow_input():
    bad = popup()
    bad.hits[0] = hit("精力补充", 367, 156)
    assert leisure.cancel_point(bad) is None
    with pytest.raises(Manual):
        leisure.anchor(bad)
    with pytest.raises(Manual):
        leisure.anchor(city(301))


def test_summary_returns_to_menu_from_another_task():
    from msa.flow import Runner

    menu = View((1280, 720), [
        Hit("邮箱", (1009, 178, 20, 20), 1, "mail"), hit("城中动向", 215, 413)
    ])
    page = city(248)
    page.hits.append(Hit("关闭", (1175, 32, 20, 20), 1, "close"))
    frames = iter([menu] * 3 + [page] * 3 + [popup()] * 2 + [page] * 3 + [menu])
    taps, logs = [], []
    runner = Runner(
        SimpleNamespace(screenshot=lambda: next(frames), tap=lambda *pt: taps.append(pt)),
        SimpleNamespace(read=lambda frame: frame),
        lambda kind, **data: logs.append((kind, data.get("message"))), wait=lambda _: None,
    )
    runner.task = "mail"
    leisure.report(runner)
    assert runner.task == "mail"
    assert taps == [(215, 413), (973, 40), (496, 544), (1185, 42)]
    assert logs[-1][0] == "schedule" and "20:46:46" in logs[-1][1]


@pytest.mark.parametrize("op,mode,result,expected", [
    ("run", None, "done", True), ("activity", "run", "done", True),
    ("practice", None, "done", True), ("activity", "check", "done", False),
    ("run", None, "manual", False), ("run", None, "failed", False),
])
def test_end_of_run_only(monkeypatch, op, mode, result, expected):
    calls = []
    session = SimpleNamespace(op=op, runner=object(), request={"reportSchedule": True, "mode": mode})
    monkeypatch.setattr(leisure, "report", calls.append)
    assert _report_schedule(session, result) == result
    assert calls == ([session.runner] if expected else [])


@pytest.mark.parametrize("result,expected", [("done", ["energy", "schedule"]), ("failed", []),
                                            ("stopped", [])])
def test_battle_summary_order(monkeypatch, result, expected):
    calls = []
    session = SimpleNamespace(op="run", runner=object(),
                              request={"reportSchedule": True, "tasks": ["enter", "battle", "mail"]})
    monkeypatch.setattr(energy_clock, "report", lambda _: calls.append("energy"))
    monkeypatch.setattr(leisure, "report", lambda _: calls.append("schedule"))
    assert _report_schedule(session, result) == result
    assert calls == expected


def test_cancel_prevents_summary_navigation():
    def stop(_):
        raise Stopped()

    runner = SimpleNamespace(task="battle", wait=stop, device=object())
    with pytest.raises(Stopped):
        leisure.report(runner)
    assert runner.task == "battle"


@pytest.mark.parametrize("report", [leisure.report, energy_clock.report])
@pytest.mark.parametrize("error,expected", [(DeviceError("已按 F10，停止 PC 输入"), Stopped),
                                            (FocusLost("窗口被遮挡"), FocusLost)])
def test_pc_stop_during_recovery_clock_prevents_further_navigation_or_shutdown(report, error, expected):
    def interrupt(_):
        raise error

    runner = SimpleNamespace(task="battle", wait=interrupt, device=object())
    with pytest.raises(expected):
        report(runner)
    assert runner.task == "battle"
