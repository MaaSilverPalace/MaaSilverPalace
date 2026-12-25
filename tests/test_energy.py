"""Planner limits, real-time balance selection and verified stabilizer use."""

from dataclasses import asdict, replace
from datetime import datetime
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from msa import combat, combat_nav, energy, energy_clock
from msa import screens as s
from msa.flow import Manual
from msa.ledger import Ledger
from msa.practice import Practice
from msa.vision import Hit, View

AUTO = Practice(mode="skills", rounds=8, reward="auto")


@pytest.mark.parametrize(
    "have,reserve,remaining,selection",
    [
        (40, 0, 60, "single"),
        (29, 0, 240, None),
        (59, 0, 240, "single"),
        (60, 0, 240, "double"),
        (80, 30, 60, "single"),
        (80, 30, 20, None),
        (180, 10, 50, "single"),
        (100, 90, 240, None),
    ],
)
def test_choose(have, reserve, remaining, selection):
    assert energy.choose(replace(AUTO, reserve=reserve), have, remaining) == selection


@pytest.mark.parametrize(
    "key,bad",
    [
        ("refill", 1),
        ("refill", "true"),
        ("refill_limit", True),
        ("refill_limit", 0),
        ("refill_limit", -2),
        ("refill_limit", 100),
        ("refill_limit", 2),
        ("tier", 7),
        ("tier", True),
        ("cap", 30.0),
        ("cap", -1),
        ("cap", 250),
    ],
)
def test_invalid_plan(key, bad):
    with pytest.raises(ValueError):
        Practice.parse({**asdict(AUTO), key: bad})


def test_no_escalation():
    p = replace(AUTO, refill=True)
    with pytest.raises(ValueError):
        combat.validate(p, "fight_auto")
    combat.validate(p, "fight_auto_refill_once")
    assert energy.can_restore(p, 20, 60, False)
    assert not energy.can_restore(p, 20, 60, True)
    assert not energy.can_restore(p, 40, 60, False)
    assert not energy.can_restore(p, 20, 20, False)
    assert not energy.can_restore(AUTO, 20, 60, False)
    # Fixed doubles need 60. Auto can still run on 40 and must not upgrade with an item.
    assert energy.can_restore(replace(p, reward="double"), 40, 60, False)
    assert not energy.can_restore(replace(p, reward="double"), 40, 30, False)
    assert not energy.can_restore(replace(p, reserve=200), 20, 60, False)
    assert not energy.can_restore(replace(p, reserve=200), 181, 60, False)


def hit(name, x, y):
    return Hit(name, (x - 6, y - 6, 12, 12), 1.0)


def tier_panel(which):
    return View(
        (1280, 720),
        [
            hit("实战锻炼", 163, 44),
            hit("敌方情报", 896, 284),
            hit("阅历29" if which == 2 else "阅历5", 923, 351),
            hit("实战锻炼·" + s.TIERS[which], 928, 91),
            hit("消耗：30", 1039, 617),
            hit("进入历练", 1038, 663),
            hit("20/240+", 1055, 40),
            hit("实战锻炼·一阶", 154, 109),
            hit("实战锻炼·二阶", 154, 176),
        ],
        unlocked_tier=2,
    )


def test_highest_cross_checks_locks_and_tab():
    pic = Image.new("RGB", s.BASE)
    draw = ImageDraw.Draw(pic)
    draw.rectangle((226, 150, 325, 200), fill="white")
    for y in (246, 314, 382, 450):
        draw.rectangle((300, y - 7, 314, y + 7), fill=(78, 78, 78))
    assert s.unlocked_tier(tier_panel(2), pic) == 2
    assert not s.unlocked_tier(tier_panel(1), pic)
    draw.rectangle((290, 300, 324, 330), fill="black")
    assert not s.unlocked_tier(tier_panel(2), pic)


def mock_runner(*pages):
    clicks = []
    frames = iter(pages)
    r = SimpleNamespace(
        serial="offline",
        stabilizer_used=0,
        battle_budget=240,
        battle_tier="二阶",
        battle_name=s.DRILL,
        wait=lambda _: None,
        clock=lambda: 1,
        report=lambda state: setattr(r, "last_state", state),
        log=lambda *_: None,
        vision=SimpleNamespace(read=lambda frame: frame),
        device=SimpleNamespace(
            screenshot=lambda: next(frames), tap=lambda *xy: clicks.append(xy)
        ),
    )
    return r, clicks


def clock_popup():
    return View((1280, 720), [
        hit("选择精力补充方式", 376, 200), hit("13/240", 1056, 40),
        hit("下次恢复00:05:26完全恢复Q22:41:26", 623, 488),
        hit("取消", 496, 544), hit("确认", 781, 544),
    ])


def test_energy_recovery_uses_partial_tick():
    now = datetime(2026, 12, 22, 14, 2, 40)
    seconds = energy_clock.CLOCK.countdown(clock_popup(), 13)
    assert seconds == 81686
    assert energy_clock.CLOCK.countdown(clock_popup(), 14) is None
    message = energy_clock.summary(13, now, seconds)
    assert "12-23 12:44:06" in message and "22:41:26" in message
    assert "30 点 12-22 15:44:06" in message and "60 点 12-22 18:44:06" in message
    assert "30 点" not in energy_clock.summary(30, now, seconds - 17 * 360)
    assert "预计恢复至" not in energy_clock.summary(60, now, seconds - 47 * 360)


def test_energy_read_only_on_stable_stage():
    page = tier_panel(2)
    page.hits[6] = hit("13/240+", 1055, 40)
    r, clicks = mock_runner(tier_panel(2), page, page, clock_popup(), clock_popup(), page)
    assert "22:41:26" in energy_clock.read_clock(r)
    assert clicks == [(1097, 41), (496, 544)]


def test_energy_clock_waits_for_a_fresh_pair_after_missing_balance():
    page = tier_panel(2)
    page.hits[6] = hit("13/240+", 1055, 40)
    missing = tier_panel(2)
    missing.hits.pop(6)
    r, clicks = mock_runner(missing, page, missing, page, page, clock_popup(), clock_popup(), page)
    assert "22:41:26" in energy_clock.read_clock(r)
    assert clicks == [(1097, 41), (496, 544)]


@pytest.mark.parametrize("change", ["missing", "out_of_range", "conflict", "popup"])
def test_energy_clock_never_taps_across_a_gap_or_invalid_reading(change):
    page, other = tier_panel(2), tier_panel(2)
    if change == "missing":
        other.hits.pop(6)
        frames = [page, other, page, other, page]
    else:
        if change == "out_of_range":
            other.hits[6] = hit("241/240+", 1055, 40)
        elif change == "conflict":
            other.hits.append(hit("30/240+", 1055, 40))
        else:
            other = clock_popup()
        frames = [page, other, page, page]
    r, clicks = mock_runner(*frames)
    with pytest.raises(Manual):
        energy_clock.read_clock(r)
    assert not clicks


@pytest.mark.parametrize("value,expected", [("240/240+", "已回满"), ("20/240", "按余额估算")])
def test_energy_skip_unnecessary_taps(value, expected):
    page = tier_panel(2)
    page.hits[6] = hit(value, 1055, 40)
    r, clicks = mock_runner(page, page)
    assert expected in energy_clock.read_clock(r)
    assert not clicks


def test_energy_never_confirms_unknown_popup():
    page = tier_panel(2)
    popup = clock_popup()
    popup.hits[3] = hit("确认", 496, 544)
    r, clicks = mock_runner(page, page, *([popup] * 9), page)
    assert "按余额估算" in energy_clock.read_clock(r)
    assert clicks == [(1097, 41)]


def test_tier_selection():
    r, clicks = mock_runner(tier_panel(1), tier_panel(1), tier_panel(2))
    combat_nav.locate(r, 0)
    assert r.battle_tier == "二阶" and clicks == [(154, 176)]
    r, clicks = mock_runner(tier_panel(2))
    with pytest.raises(Manual, match="尚未解锁"):
        combat_nav.locate(r, 3)
    assert not clicks
    r, clicks = mock_runner(tier_panel(2), tier_panel(2), tier_panel(1))
    combat_nav.locate(r, 1)
    assert clicks == [(154, 109)] and r.battle_tier == "一阶"


def test_tier_animation_never_repeats_selection():
    r, clicks = mock_runner(*([tier_panel(1)] * 5), tier_panel(2))
    combat_nav.locate(r, 2)
    assert r.battle_tier == "二阶" and clicks == [(154, 176)]


def test_travel_waits_for_observed_loading_progress_only(monkeypatch):
    from msa.states import State

    clock = [0.0]
    runner = SimpleNamespace(clock=lambda: clock[0], wait=lambda _: None)

    def read(_):
        clock[0] += 10
        runner.last_state = next(sequence)
        return runner.last_state

    monkeypatch.setattr(combat_nav, "read", read)
    loading = State("world_loading", "加载游戏场景", "wait", "12%")
    home = State("home", "主界面")
    sequence = iter([loading, loading, replace(loading, progress="30%"), loading, home])
    assert combat_nav.wait_for(runner, {"home"}, 25) == home
    clock[0] = 0
    sequence = iter([loading] * 8)
    with pytest.raises(Manual, match="加载游戏场景"):
        combat_nav.wait_for(runner, {"home"}, 25)
    assert clock[0] == 40
    clock[0] = 0
    sequence = iter([replace(loading, progress=f"{n}%") for n in range(1, 15)])
    with pytest.raises(Manual):
        combat_nav.wait_for(runner, {"home"}, 25)
    assert clock[0] == 80


def chooser(label="消耗1稳定剂补充60精力", stock=6):
    return View(
        s.BASE,
        [
            hit("选择精力补充方式", 375, 200),
            hit("确认", 782, 544),
            hit("取消", 495, 544),
            hit("20/240", 1050, 40),
            hit(str(stock), 580, 343),
            hit("62", 700, 343),
            hit("62", 1175, 40),
            hit(label, 640, 399),
        ],
        stabilizer_selected=True,
    )


def test_refill_requires_exact_item():
    assert energy.offer(chooser()).held == 6
    for view in (
        chooser("消耗60反应釜晶体补充60精力"),
        chooser("消耗2稳定剂补充120精力"),
        replace(chooser(), stabilizer_selected=False),
    ):
        with pytest.raises(Manual):
            energy.offer(view)


def test_item_boundary_and_reconcile(tmp_path):
    book = Ledger("offline", lambda *a, **kw: None, tmp_path)
    after = tier_panel(2)
    after.hits[6] = hit("80/240+", 1055, 40)
    r, clicks = mock_runner(tier_panel(2), chooser(), chooser(), after, after, after)
    assert energy.restore(r, book, "20/240", replace(AUTO, refill=True)) == "80/240"
    assert book.latest("refill")["state"] == "complete"
    assert clicks == [(1097, 41), (782, 544)]
    with pytest.raises(Manual):
        energy.restore(r, book, "20/240", replace(AUTO, refill=True))
    assert len(clicks) == 2


def test_item_stops_on_change(tmp_path):
    book = Ledger("offline", lambda *a, **kw: None, tmp_path)
    r, clicks = mock_runner(
        tier_panel(2), chooser(), chooser("消耗60反应釜晶体补充60精力")
    )
    with pytest.raises(Manual):
        energy.restore(r, book, "20/240", replace(AUTO, refill=True))
    assert clicks == [(1097, 41)] and not book.latest("refill")


@pytest.mark.parametrize("limit,tag", [(2, "2"), (-1, "all")])
def test_refill_limit_must_match_run_intent(limit, tag):
    settings = replace(AUTO, refill=True, refill_limit=limit, rounds=12)
    combat.validate(settings, "fight_auto_refill_" + tag)
    with pytest.raises(ValueError):
        combat.validate(settings, "fight_auto_refill_once")
    assert energy.budget(replace(settings, cap=90)) == 90
    assert energy.budget(replace(settings, reserve=220)) == 20
    if limit == 2:
        assert energy.budget(settings) == 360
        with pytest.raises(ValueError):
            combat.validate(replace(settings, rounds=13), settings.fight_intent)


def refill_frames(stock):
    after = tier_panel(2)
    after.hits[6] = hit("80/240+", 1055, 40)
    return (
        tier_panel(2),
        chooser(stock=stock),
        chooser(stock=stock),
        after,
        after,
        after,
    )


@pytest.mark.parametrize("limit,stock", [(2, 6), (-1, 2), (5, 2)])
def test_each_refill_rechecks_item_and_stops_on_limit_or_empty(tmp_path, limit, stock):
    settings = replace(AUTO, refill=True, refill_limit=limit)
    book = Ledger("offline", lambda *a, **kw: None, tmp_path)
    runner, clicks = mock_runner(*refill_frames(stock), *refill_frames(stock - 1))
    for used in (1, 2):
        assert energy.restore(runner, book, "20/240", settings) == "80/240"
        assert runner.stabilizer_used == used
        assert runner.stabilizer_stock == stock - used
        assert book.latest("refill")["state"] == "complete"
    assert not energy.may_restore(runner, settings, 20, 90)
    with pytest.raises(Manual):
        energy.restore(runner, book, "20/240", settings)
    assert clicks == [(1097, 41), (782, 544)] * 2


def test_refill_stops_if_stock_did_not_decrease_or_confirmation_is_pending(tmp_path):
    book = Ledger("offline", lambda *a, **kw: None, tmp_path)
    settings = replace(AUTO, refill=True, refill_limit=-1)
    runner, clicks = mock_runner(*refill_frames(3), *refill_frames(3))
    energy.restore(runner, book, "20/240", settings)
    with pytest.raises(Manual, match="库存"):
        energy.restore(runner, book, "20/240", settings)
    assert clicks.count((782, 544)) == 1
    book.save(book.latest("refill"), "pending", "pending")
    runner, clicks = mock_runner(*refill_frames(2))
    with pytest.raises(Manual, match="已经提交"):
        energy.restore(runner, book, "20/240", settings)
    assert clicks == [(1097, 41)]


def test_empty_inventory_cancels_without_confirming(tmp_path):
    book = Ledger("offline", lambda *a, **kw: None, tmp_path)
    settings = replace(AUTO, refill=True, refill_limit=-1)
    runner, clicks = mock_runner(
        tier_panel(2), chooser(stock=0), chooser(stock=0), tier_panel(2)
    )
    with pytest.raises(energy.Insufficient, match="已用完"):
        energy.restore(runner, book, "20/240", settings)
    assert clicks == [(1097, 41), (495, 544)] and not book.latest("refill")


def test_refill_waits_for_dialog_to_open(tmp_path):
    book = Ledger("offline", lambda *a, **kw: None, tmp_path)
    after = tier_panel(2)
    after.hits[6] = hit("80/240+", 1055, 40)
    r, clicks = mock_runner(
        tier_panel(2), tier_panel(2), chooser(), chooser(), after, after, after
    )
    assert energy.restore(r, book, "20/240", replace(AUTO, refill=True)) == "80/240"
    assert book.latest("refill")["state"] == "complete"
    assert clicks == [(1097, 41), (782, 544)]


def test_android_refill_handles_exchange_confirmation(tmp_path):
    book = Ledger("offline", lambda *a, **kw: None, tmp_path)
    fading = View(s.BASE, [hit("精力补充", 443, 192)])
    exchange = View(
        s.BASE,
        [
            replace(hit("精力补充SUH", 443, 192), score=0.875),
            hit("取消", 496, 507),
            hit("稳定剂", 539, 357),
            hit("1/6", 557, 328),
            hit("兑换次数：1", 640, 403),
            hit("精力", 738, 358),
            hit("60", 767, 327),
            hit("确认", 780, 506),
            hit("6", 794, 443),
            hit("20/240", 1174, 40),
        ],
    )
    after_refill = chooser(stock=5)
    after_refill.hits[3] = hit("80/240", 1050, 40)
    after = tier_panel(2)
    after.hits[6] = hit("80/240+", 1055, 40)
    r, clicks = mock_runner(
        tier_panel(2),
        fading,
        chooser(stock=6),
        chooser(stock=6),
        fading,
        exchange,
        exchange,
        after_refill,
        after_refill,
        after,
        after,
        after,
    )
    assert energy.restore(r, book, "20/240", replace(AUTO, refill=True)) == "80/240"
    assert book.latest("refill")["state"] == "complete"
    assert book.latest("refill")["after"] == {"have": "80/240", "held": 5, "crystals": 62}
    assert clicks == [(1097, 41), (782, 544), (780, 506), (495, 544)]


def test_android_dismiss_refill_result():
    receipt = View(
        s.BASE,
        [
            hit("已获得", 640, 194),
            hit("60", 640, 465),
            hit("点击空白区域关闭", 640, 664),
        ],
    )
    r, clicks = mock_runner(receipt)
    r.refill_result_pending = True
    energy.dismiss_refill_result(r, receipt)
    assert clicks == [(640, 664)]
    assert r.refill_result_pending is False
