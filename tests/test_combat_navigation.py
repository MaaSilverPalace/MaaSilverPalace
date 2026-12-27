"""Stage selection, energy checks and travel from the training directory."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from msa import combat, combat_nav, screens
from msa.dungeons import GROUP_BY_NAME, GROUPS, energy_cost
from msa.flow import Manual
from msa.practice import Practice
from msa.states import identify
from msa.vision import Hit, split_training_buttons, verify_stage_energy
from tests.combat_replay import Replay, equipment_cards, hit, panel, stage, travel_panel


def test_stage_energy_needs_matching_crops_and_unambiguous_entrance():
    page = stage()
    image = Image.new("RGB", screens.BASE)
    draw = ImageDraw.Draw(image)
    draw.line((1090, 41, 1104, 41), fill=(209, 199, 159), width=2)
    draw.line((1097, 34, 1097, 48), fill=(209, 199, 159), width=2)
    page.hits[-1] = replace(page.hits[-1], text="86/240+", score=0.885)
    assert not screens.energy(page)
    cases = ("conflict", "empty", "duplicate", "confirm", "price", "moved", "ok")
    for condition in cases:
        view = replace(page, hits=list(page.hits))
        second = {"conflict": "36/240", "empty": ""}.get(condition, "86/240")
        reads = iter(["86/240", second])
        if condition == "duplicate":
            view.hits.append(replace(hit("36/240", 1151, 40), score=0.82))
        elif condition == "confirm":
            view.hits.append(hit("确认", 640, 500))
        elif condition == "price":
            view.hits.pop(-2)
        elif condition == "moved":
            view.hits[-1] = replace(hit("86/240+", 1151, 40), score=0.885)
        verify_stage_energy(view, lambda box, reads=reads: next(reads), image)
        assert screens.energy(view) == ("86/240" if condition == "ok" else "")
        assert screens.refill_icon(view) == ((1097, 41) if condition == "ok" else None)


def test_entrance_and_reserve(tmp_path):
    v = stage()
    v.unlocked_tier = 1
    assert identify(v).key == "battle_stage"
    assert screens.entrance(v).point == (1038, 663)
    replay = Replay(v, v, v)
    with pytest.raises(Manual, match="预留"):
        combat.once(
            replay.runner(),
            Practice(mode="skills", reward="double", reserve=60),
            tmp_path,
        )
    assert not replay.actions
    for i, new in [
        (2, "阅历29"),
        (3, "实战锻炼·二阶"),
        (4, "快速挑战"),
        (5, "消耗：60"),
    ]:
        bad = stage()
        bad.hits[i] = replace(bad.hits[i], text=new)
        assert not screens.entrance(bad)
    v.hits.append(hit("取消", 500, 540))
    assert not screens.entrance(v)


def test_merged_price_requires_separate_matching_controls_on_one_card():
    view = panel(
        ("待办事项", 155, 31),
        ("历练", 144, 52),
        ("日常筹备", 137, 267, "daily"),
        ("行装整顿", 124, 290, "equipment"),
        ("燃烧实验", 547, 184),
    )
    joined = Hit("30前往", (445, 285, 144, 27), 0.99)
    view.hits.append(joined)
    controls = {(468, 286, 36, 25): "30", (533, 284, 55, 28): "前往"}

    def read(rect):
        return Hit(controls[rect], rect)

    for key, text in (("price", "60"), ("button", "确认")):
        rect = list(controls)[0 if key == "price" else 1]
        old, controls[rect] = controls[rect], text
        split_training_buttons(view, read)
        assert joined in view.hits and not combat_nav.card(view, "燃烧实验")
        controls[rect] = old
    view.hits.append(hit("60", 492, 298))
    split_training_buttons(view, read)
    assert joined in view.hits
    view.hits.pop()
    split_training_buttons(view, read)
    assert joined not in view.hits
    assert combat_nav.card(view, "燃烧实验").point == (560, 298)
    assert not combat_nav.card(view, "凝结实验")


@pytest.mark.parametrize("name", tuple(GROUP_BY_NAME))
def test_plan_selects_only_named_destination_and_cost(name):
    group = GROUPS[GROUP_BY_NAME[name]]
    grid = group["layout"] == "grid"
    cost = energy_cost(name)
    title = panel(
        ("待办事项", 155, 31),
        ("历练", 144, 52),
        ("日常筹备", 137, 267, "daily"),
        ("行装整顿", 124, 290, "equipment"),
        (name, 505, 182),
        (str(cost), 447 if grid else 627, 296 if grid else 182),
        ("前往", 527 if grid else 555, 296 if grid else 612),
    )
    assert combat_nav.card(title, name)
    title.hits[-2] = hit("90", *title.hits[-2].point)
    assert not combat_nav.card(title, name)
    target = panel(
        (name, 876, 42),
        ("可获得奖励：", 853, 483),
        (f"消耗精力：{cost}", 1001, 607),
        ("前往", 890, 663),
        ("追踪", 1107, 663),
    )
    assert screens.map_action(target, name).text == "前往"
    replay = Replay()
    with pytest.raises(Manual, match="快速移动"):
        combat_nav.travel_to(replay.runner(), target, name)
    assert not replay.actions and replay.t == 0
    target.hits[-2:] = [hit("快速移动", 1002, 663)]
    assert screens.map_action(target, name).text == "快速移动"
    target.hits[2] = hit("消耗精力：99", 1001, 607)
    assert not screens.map_action(target, name)
    gate = panel(
        (name, 163, 42),
        ("敌方情报", 896, 308),
        ("阅历32", 923, 375),
        (name + "·三阶", 928, 91),
        ("进入历练", 1038, 663),
        (f"消耗：{cost}", 1039, 617),
        ("119/240+", 1055, 40),
    )
    if cost == 60:
        assert not screens.entrance(gate, "三阶", name)
        gate.hits.append(hit("本周可收取奖励次数：3/3", 157, 88))
    assert screens.entrance(gate, "三阶", name)
    assert not screens.entrance(gate, "一阶", name)
    assert not screens.entrance(gate, "三阶", "其他副本")
    assert screens.is_battle(screens.battle_task("三阶", name))


@pytest.mark.parametrize("index", range(8))
def test_equipment_scrolls_to_exact_card_from_opposite_end(index):
    names = tuple(GROUPS["equipment"]["stages"])
    assert names[0] == "狼王的狩猎" and names[7] == "逃犯的计谋"
    name = names[index]
    reverse = index < 4
    pages = [equipment_cards(i) for i in ((4, 2, 0) if reverse else (0, 2, 4))]
    if 2 <= index < 6:
        pages.pop()
    target = travel_panel()
    target.hits[0] = hit(name, 876, 42)
    replay = Replay(*(page for page in pages for _ in range(2)), target)
    assert combat_nav.select_stage(replay.runner(), pages[0], name) is target
    a, b = (508, 1000) if reverse else (1000, 508)
    assert replay.actions[:-1] == [("gesture", a, 355, b, 355, 600)] * (len(pages) - 1)
    assert replay.actions[-1] == ("tap", *combat_nav.card(pages[-1], name).point)


def test_equipment_scroll_stops_on_stale_conflicting_or_covered_cards():
    page = equipment_cards(0)
    name = "逃犯的计谋"
    replay = Replay(*[page] * 8)
    with pytest.raises(Manual, match="没有点击"):
        combat_nav.select_stage(replay.runner(), page, name)
    assert replay.actions == [("gesture", 1000, 355, 508, 355, 600)]
    for changed in (
        equipment_cards(2),
        replace(page, hits=page.hits + [hit("确认", 640, 410)]),
        replace(page, hits=page.hits + [hit("实战锻炼", 504, 182)]),
    ):
        replay = Replay(page, changed)
        with pytest.raises(Manual, match="未滑动"):
            combat_nav.select_stage(replay.runner(), page, name)
        assert not replay.actions
    end = equipment_cards(4)
    for extra in (hit("60", 1180, 181), hit("未开放", 1108, 612), hit(name, 1058, 185)):
        assert not combat_nav.card(replace(end, hits=end.hits + [extra]), name)


def test_direct_travel_rechecks_label_before_tap(monkeypatch):
    from msa import route

    name = "燃烧实验"
    target = panel(
        (name, 876, 42),
        ("可获得奖励：", 853, 483),
        ("消耗精力：30", 1001, 607),
        ("快速移动", 1002, 663),
    )
    monkeypatch.setattr(combat_nav, "wait_for", lambda *args: None)
    monkeypatch.setattr(route, "seek_gate", lambda runner, gate, **kw: gate)
    replay = Replay(target)
    assert combat_nav.travel_to(replay.runner(), target, name) == name
    assert replay.actions == [("tap", 1002, 663)]
    changed = panel(("前往", 890, 663), ("追踪", 1107, 663))
    replay = Replay(changed)
    with pytest.raises(Manual, match="没有点击"):
        combat_nav.travel_to(replay.runner(), target, name)
    assert not replay.actions


def test_travel_waits_for_two_stable_reads_after_animation(monkeypatch):
    from msa import route

    monkeypatch.setattr(route, "seek_gate", lambda runner, gate, **kw: gate)
    partial = travel_panel()
    partial.hits.pop()
    home = panel(("菜单", 1188, 47, "menu"))
    replay = Replay(
        travel_panel(1017), partial, travel_panel(1016), travel_panel(1014), home
    )
    assert (
        combat_nav.travel_to(replay.runner(), travel_panel(), "燃烧实验") == "燃烧实验"
    )
    assert replay.actions == [("tap", 1014, 663)]


@pytest.mark.parametrize(
    "risk", ["target", "cost", "duplicate_cost", "popup", "pin", "never_settles"]
)
def test_travel_does_not_retry_an_unsafe_or_moving_button(risk):
    frame = travel_panel(1017)
    if risk == "target":
        frame.hits[0] = hit("实战锻炼", 876, 42)
    elif risk == "cost":
        frame.hits[2] = hit("消耗精力：60", 1001, 607)
    elif risk == "duplicate_cost":
        frame.hits.append(hit("消耗精力：60", 1001, 607))
    elif risk == "popup":
        frame.hits.append(hit("确认购买", 645, 442))
    elif risk == "pin":
        frame.hits[-1:] = [hit("前往", 890, 663), hit("追踪", 1107, 663)]
    replay = Replay(*([frame, travel_panel()] * 20))
    with pytest.raises(Manual, match="没有点击"):
        combat_nav.travel_to(replay.runner(), travel_panel(), "燃烧实验")
    assert not replay.actions and replay.t < 5
    if risk != "never_settles":
        assert replay.t < 0.5


def test_stage_price_can_fade_in_after_the_title_only_on_the_same_difficulty():
    opening = stage()
    opening.hits.pop(5)
    ready = stage()
    ready.unlocked_tier = 1
    replay = Replay(ready, ready)
    assert combat_nav.select_tier(replay.runner(), opening, screens.DRILL, 1) == (ready, "一阶")
    assert not replay.actions

    changed = stage()
    changed.hits[3] = hit("实战锻炼·二阶", 928, 91)
    for page in (opening, changed, panel(("确认", 640, 400))):
        replay = Replay(*([page] * 5))
        with pytest.raises(Manual):
            combat_nav.select_tier(replay.runner(), opening, screens.DRILL, 1)
        assert not replay.actions


def test_travel_confirmations_are_not_interchangeable():
    v = panel(
        ("当前位置更接近目标点，是否确认使用快速移动？", 635, 349),
        ("提示", 640, 256),
        ("取消", 496, 443),
        ("确认", 782, 443),
    )
    assert screens.closer_confirm(v) and not screens.pin_confirm(v)
    v.hits.append(hit("购买", 340, 365))
    assert not screens.closer_confirm(v)


def test_both_refills_are_preview_only():
    def page(choice):
        return panel(
            ("选择精力补充方式", 375, 200),
            (choice, 640, 399),
            ("取消", 495, 544),
            ("确认", 782, 544),
            ("115/240", 1050, 40),
            ("6", 580, 343),
            ("62", 700, 343),
        )

    directory = SimpleNamespace(
        scene="training",
        size=(1280, 720),
        hits=[hit("115/240", 1000, 39)],
        refill_plus=(1049, 41),
        dark=False,
        guard="",
    )
    first = page("消耗1稳定剂补充60精力")
    second = page("消耗60反应釜晶体补充60精力")
    assert (
        "稳定剂 6" in identify(first).amount and "反应釜晶体" in identify(second).amount
    )
    assert identify(first).mode == "manual"
    directory.find = lambda *a, **k: []
    replay = Replay(directory, directory, first, first, second, second, directory)
    assert "已取消" in combat_nav.refill(replay.runner())
    assert replay.actions == [("tap", 1049, 41), ("tap", 700, 281), ("tap", 495, 544)]
