"""Planner limits, real-time balance selection and the one-shot item boundary."""

from dataclasses import asdict, replace
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from msa import combat, combat_nav, energy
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
    assert not energy.can_restore(replace(p, reward="double"), 40, 60, False)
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
        stabilizer_used=False,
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


def chooser(label="消耗1稳定剂补充60精力"):
    return View(
        s.BASE,
        [
            hit("选择精力补充方式", 375, 200),
            hit("确认", 782, 544),
            hit("取消", 495, 544),
            hit("20/240", 1050, 40),
            hit("6", 580, 343),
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
    assert energy.restore(r, book, "20/240") == "80/240"
    assert book.latest("refill")["state"] == "complete"
    assert clicks == [(1097, 41), (782, 544)]
    with pytest.raises(Manual):
        energy.restore(r, book, "20/240")
    assert len(clicks) == 2


def test_item_stops_on_change(tmp_path):
    book = Ledger("offline", lambda *a, **kw: None, tmp_path)
    r, clicks = mock_runner(
        tier_panel(2), chooser(), chooser("消耗60反应釜晶体补充60精力")
    )
    with pytest.raises(Manual):
        energy.restore(r, book, "20/240")
    assert clicks == [(1097, 41)] and not book.latest("refill")
