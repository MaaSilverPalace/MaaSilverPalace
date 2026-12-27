"""Local approaches to a stage gate and repeat runs without map travel."""

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from msa import combat, combat_nav, screens
from msa.flow import Manual
from msa.ledger import Ledger
from msa.vision import View
from tests.combat_replay import Replay, hit, panel, stage, travel_panel


@pytest.mark.parametrize("start", ["nearby", "gate", "difficulty"])
def test_no_direct_travel_can_start_near_the_planned_gate(start):
    name = "凶手的执意"
    menu = ("菜单", 1188, 47, "menu")
    nearby = panel(menu, (name, 553, 160), ("手法积累", 553, 182))
    gate = panel(menu, ("开启历练", 756, 379))
    difficulty = stage()
    difficulty.unlocked_tier = 1
    difficulty.hits[0] = hit(name, 163, 44)
    difficulty.hits[3] = hit(name + "·一阶", 928, 91)
    replay = Replay(
        *([nearby] * 3 if start == "nearby" else []),
        *([gate] * 2 if start != "difficulty" else []),
        difficulty,
    )
    runner = replay.runner()
    runner.battle_name = name
    assert name + "一阶" in combat_nav.locate(runner)
    expected = []
    if start == "nearby":
        expected.append(("gesture", 225, 570, 225, 438, 1180))
    if start != "difficulty":
        expected.append(("tap", 756, 379))
    assert replay.actions == expected


def test_android_drill_uses_the_common_route_even_when_the_label_loads_late():
    menu = ("菜单", 1188, 47, "menu")
    home = panel(menu)
    target = travel_panel()
    target.hits[0] = hit(screens.DRILL, 876, 42)
    gate = panel(menu, ("开启历练", 756, 379))
    difficulty = stage()
    replay = Replay(target, home, home, home, gate, gate, difficulty)
    assert combat_nav.travel_to(replay.runner(), target, screens.DRILL) is difficulty
    assert replay.actions == [
        ("tap", 1002, 663), ("gesture", 225, 570, 225, 438, 440), ("tap", 756, 379)
    ]


def test_calibrated_drill_approach_does_not_repeat_a_stale_step(monkeypatch):
    # No second movement based on a vanished label after a calibrated step.
    home = panel(("菜单", 1188, 47, "menu"))
    replay = Replay(*([home] * 7))
    positions = iter(["far", "far", *([None] * 5)])
    monkeypatch.setattr(combat_nav, "gate_step", lambda *_: next(positions))
    with pytest.raises(Manual, match="沙漏"):
        combat_nav.approach(replay.runner())
    assert replay.actions == [("gesture", 225, 570, 225, 460, 400)]


def test_android_local_label_only_steers_and_the_open_menu_decides(monkeypatch):
    from msa.route import landmark

    menu = ("菜单", 1188, 47, "menu")
    page = panel(menu, ("狼王的狩猎", 550, 163), ("行装整顿", 550, 185))
    gate = panel(menu, ("开启历练", 756, 379))
    assert landmark(page, screens.DRILL) == (550, 163)
    assert landmark(panel(menu, ("行装整顿", 550, 185)), screens.DRILL) == (550, 163)
    wrong = stage()
    wrong.hits[0] = hit("狼王的狩猎", 163, 44)
    wrong.hits[3] = hit("狼王的狩猎·一阶", 928, 91)
    wrong.hits.append(hit("关闭", 1185, 42, "close"))
    right = stage()
    right.unlocked_tier = 1
    replay = Replay(page, page, page, gate, gate, wrong, wrong, wrong, gate)
    runner = replay.runner()
    runner.battle_name = screens.DRILL
    monkeypatch.setattr(combat_nav, "locate_training", lambda *_: right)
    assert "实战锻炼一阶" in combat_nav.locate(runner, 1)
    assert replay.actions == [
        ("gesture", 225, 570, 224, 438, 1180), ("tap", 756, 379), ("tap", 1185, 42)
    ]


def test_nearby_approach_stops_when_label_disappears_or_repeats():
    from msa.route import seek_gate

    menu = ("菜单", 1188, 47, "menu")
    name = "凶手的执意"
    nearby = panel(menu, (name, 553, 160), ("手法积累", 553, 182))
    other = panel(menu, (name, 553, 160))
    for remaining, steps in (([other], 1), ([nearby] * 7, 4)):
        replay = Replay(nearby, nearby, *remaining)
        with pytest.raises(Manual, match="入口"):
            seek_gate(replay.runner(), name)
        assert replay.actions == [("gesture", 225, 570, 225, 438, 1180)] * steps
        assert replay.t < 10


@pytest.mark.parametrize("name,group,y,ms", [
    ("狼王的狩猎", "行装整顿", 160, 440), ("燃烧实验", "潜质探索", 220, 660),
])
@pytest.mark.parametrize("gate_appears", [True, False])
def test_android_approach_checks_gate_after_short_step(name, group, y, ms, gate_appears):
    target = travel_panel()
    target.hits[0] = hit(name, 876, 42)
    menu = ("菜单", 1188, 47, "menu")
    home = panel(menu)
    nearby = panel(menu, (name, 553, y), (group, 553, y + 22))
    gate = panel(menu, ("开启历练", 756, 379))
    difficulty = stage()
    difficulty.hits[0] = hit(name, 163, 44)
    difficulty.hits[3] = hit(name + "·一阶", 928, 91)
    # The name can outlast the category after we move. Don't stop early or
    # move on the remaining name alone, even if the gate never appears.
    partial = panel(menu, (name, 553, y))
    after = [partial, gate, gate, difficulty] if gate_appears else [partial] * 80
    replay = Replay(target, home, nearby, nearby, *after)
    expected = [("tap", 1002, 663), ("gesture", 225, 570, 225, 438, ms)]
    if gate_appears:
        assert combat_nav.travel_to(replay.runner(), target, name) is difficulty
        expected.append(("tap", 756, 379))
    else:
        with pytest.raises(Manual, match="未确认.*入口"):
            combat_nav.travel_to(replay.runner(), target, name)
    assert replay.actions == expected


@pytest.mark.parametrize("reconfirmed", [True, False])
def test_android_high_gate_reframes_without_walking_on_stale_name(reconfirmed):
    from msa.route import landmark, seek_gate

    name = "狼王的狩猎"
    menu = ("菜单", 1188, 47, "menu")
    first = panel(menu, (name, 543, 109), ("行装整顿", 543, 129))
    high = panel(menu, (name, 525, 52), ("行装整顿", 525, 74))
    assert landmark(high, name) == (525, 52)
    assert landmark(replace(high, pc=True), name) is None
    assert landmark(panel(menu, (name, 870, 52), ("行装整顿", 870, 74)), name) is None
    recovered = panel(menu, (name, 534, 212), ("行装整顿", 534, 234))
    partial = panel(menu, (name, 534, 212))
    gate = panel(menu, ("开启历练", 759, 378))
    difficulty = stage()
    difficulty.hits[0] = hit(name, 163, 44)
    difficulty.hits[3] = hit(name + "·一阶", 928, 91)
    after = [recovered, recovered, gate, gate, difficulty] if reconfirmed else [partial] * 80
    replay = Replay(first, first, high, high, *after)
    expected = [("gesture", 225, 570, 222, 438, 660), ("gesture", 714, 219, 714, 144, 360)]
    if reconfirmed:
        assert seek_gate(replay.runner(), name) is difficulty
        expected.extend([("gesture", 225, 570, 220, 438, 1180), ("tap", 759, 378)])
    else:
        with pytest.raises(Manual, match="未确认.*入口"):
            seek_gate(replay.runner(), name)
    assert replay.actions == expected


def test_android_without_an_entrance_never_walks_indefinitely():
    from msa.route import seek_gate

    menu = ("菜单", 1188, 47, "menu")
    clipped = panel(menu, ("行装整顿", 545, 15))
    for after_travel, moves in ((True, 2), (False, 0)):
        replay = Replay(*[clipped] * 120)
        with pytest.raises(Manual, match="未确认.*入口"):
            seek_gate(replay.runner(), "逃犯的计谋", after_travel=after_travel)
        assert replay.actions == [("gesture", 225, 570, 225, 438, 440)] * moves


def test_android_late_gate_requires_the_glow_on_two_new_frames_and_stops_at_prompt():
    from msa.route import _lit_gate, seek_gate

    def scene(box=None):
        frame = Image.new("RGB", screens.BASE)
        if box:
            ImageDraw.Draw(frame).rectangle(box, fill=(205, 225, 251))
        return frame

    empty = scene()
    glow = scene((474, 76, 592, 438))
    assert _lit_gate(glow) == (533, 94)
    assert _lit_gate(scene((490, 182, 750, 264))) is None
    assert _lit_gate(scene((395, 50, 692, 445))) is None
    assert _lit_gate(scene((474, 76, 592, 438)).convert("L")) is None
    home = panel(("菜单", 1188, 47, "menu"))
    prompt = panel(("菜单", 1188, 47, "menu"), ("开启历练", 756, 379))
    difficulty = stage()
    replay = Replay(empty, empty, empty, empty, glow, empty, glow, glow, prompt, prompt, difficulty)
    replay.read = lambda image: home if isinstance(image, Image.Image) else image
    assert seek_gate(replay.runner(), screens.DRILL, after_travel=True) is difficulty
    assert replay.actions == [
        ("gesture", 225, 570, 225, 438, 440),
        ("gesture", 225, 570, 225, 438, 440),
        ("gesture", 225, 570, 220, 438, 440),
        ("tap", 756, 379),
    ]


def test_same_stage_reconciles_at_local_gate_without_map(tmp_path):
    gate = panel(("菜单", 1188, 47, "menu"), ("开启历练", 756, 379))
    difficulty = stage()
    difficulty.unlocked_tier = 1
    replay = Replay(gate, gate, difficulty, difficulty, difficulty)
    runner = replay.runner()
    runner.task = "battle"
    runner.battle_tier = "一阶"
    book = Ledger("test", runner.emit, tmp_path)
    row = book.save(
        {
            "id": "local",
            "kind": "battle",
            "task": screens.BATTLE,
            "options": {},
            "before": {"have": "149/240", "cost": 30},
        },
        "verified",
        "结算",
        receipt=True,
        claim="single",
    )
    assert combat.return_to_balance(runner, book, row, same_stage=True) == "119/240"
    assert book.latest("battle")["matched"]
    runner.repeat_stage = True
    assert "实战锻炼一阶" in combat_nav.locate(runner)
    assert replay.actions == [("tap", 756, 379)]


def test_repeat_never_teleports_when_gate_has_changed():
    replay = Replay(stage())
    runner = replay.runner()
    runner.battle_name = "凶手的执意"
    runner.repeat_stage = True
    with pytest.raises(Manual, match="未重新传送"):
        combat_nav.locate(runner)
    assert not replay.actions


def test_local_stage_waits_for_home_after_victory_transition():
    blank = View((1280, 720), [])
    gate = panel(("菜单", 1188, 47, "menu"), ("开启历练", 756, 379))
    difficulty = stage()
    difficulty.unlocked_tier = 1
    replay = Replay(blank, blank, gate, gate, gate, difficulty)
    runner = replay.runner()
    runner.battle_name = screens.DRILL
    runner.repeat_stage = True
    assert "实战锻炼一阶" in combat_nav.locate(runner)
    assert replay.actions == [("tap", 756, 379)]
