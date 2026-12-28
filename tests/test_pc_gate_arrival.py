"""PC gate navigation after the map has already confirmed fast travel."""

from dataclasses import replace
from unittest.mock import Mock

import pytest
from PIL import Image

from msa import pc_hud, pc_ui, route
from msa.flow import Manual
from msa.states import identify
from tests.test_pc_adaptation import replay, stage
from tests.test_pc_layout import city, hit, page

NAME = "证人的裁决"
STEP = (0, -132, 440)


def world(*labels):
    view = city()
    view.hits.extend(hit(*label) for label in labels)
    pc_hud.enrich(view)
    return view


def gate(dx=0):
    return world(("F", 630 + dx, 374), ("开启历练", 731 + dx, 375))


def difficulty():
    target = stage()
    target.hits[:2] = [hit(NAME, 113, 43), hit(NAME + "·三阶", 1035, 80)]
    return target


def arrival(*frames):
    runner, actions = replay(*frames)
    reads = Mock(wraps=runner.device.screenshot)
    runner.device.screenshot = reads
    runner.device.walk = lambda *step: actions.append((reads.call_count, step))
    runner.device.interact = lambda: actions.append((reads.call_count, "F"))
    return runner, actions


def bright_landing(*, dx=0, horse=.73, walk=.91, missing=""):
    # Normalized OCR from the pale paving at the fast-travel destination.
    view = page()
    for text, x, y, score in (
        ("Enter", 69, 687, .92), ("Alt", 1225, 68, .98),
        ("功能轮盘Tab", 1203, 689, .98), ("缓行Ctrl", 1213, 662, walk),
        ("冲刺Shift", 1211, 635, .97), ("跳跃一", 1209, 606, .63),
        ("召唤马匹V", 1212, 578, horse), ("观絮", 1223, 550, .66),
    ):
        if text != missing:
            view.hits.append(replace(hit(text, x + dx, y), score=score))
    crops = {(1185, 655): "缓行", (1183, 653): "缓行"}
    pc_ui.enrich(view, Image.new("RGB", view.size), lambda box, *_: crops.get(box[:2], ""))
    pc_hud.enrich(view)
    return view


def test_bright_landing_recovers_after_fade_and_waits_for_two_world_frames():
    first, second = bright_landing(walk=.84), bright_landing(dx=3)
    assert identify(first).key == identify(second).key == "home"
    target = difficulty()
    runner, actions = arrival(
        first, replace(first, transition=True), bright_landing(missing="Alt"),
        first, second, gate(-2), gate(3), target,
    )
    assert route.seek_gate(runner, NAME, after_travel=True) is target
    assert actions == [(5, STEP), (7, "F")]


@pytest.mark.parametrize("missing", ["Enter", "Alt"])
def test_faint_horse_needs_both_distant_legends_before_walking(missing):
    partial = bright_landing(missing=missing)
    assert identify(partial).key == "unknown"
    assert identify(bright_landing(missing=missing, horse=.85)).key == "home"
    runner, actions = arrival(*[bright_landing(), partial] * 120)
    with pytest.raises(Manual):
        route.seek_gate(runner, NAME, after_travel=True)
    assert not actions


def test_walk_after_two_clear_frames_without_reading_floating_title(monkeypatch):
    monkeypatch.setattr(route, "landmark", Mock(side_effect=AssertionError("门牌识别")))
    target = difficulty()
    runner, actions = arrival(
        world(), replace(world(), transition=True), world(), page(), world(), world(),
        gate(), gate(3), gate(), replace(page(), transition=True), target,
    )
    assert route.seek_gate(runner, NAME, after_travel=True) is target
    assert actions == [(6, STEP), (8, "F")]


def test_pale_gate_uses_title_and_clock_without_any_keyboard_text():
    image = Image.new("RGB", (1280, 720))
    image.paste((190, 210, 248), (503, 127, 611, 434))
    for x, expected in [(556, "home"), (632, "unknown")]:
        view = page(("行装整顿", x, 62))
        pc_ui.enrich(view, image)
        pc_hud.enrich(view)
        assert identify(view).key == expected
        assert not pc_hud.interaction(view, "开启历练")


def test_pc_arrival_never_walks_past_a_key_on_an_unclassified_frame():
    runner, actions = arrival(page(("开启历练", 731, 375)), *[world()] * 6)
    with pytest.raises(Manual):
        route.seek_gate(runner, NAME, after_travel=True)
    assert not actions


def test_arrival_waits_for_f_to_return_and_settle_without_walking_past_gate():
    partial = world(("开启历练", 732, 375))
    target = difficulty()
    runner, actions = arrival(world(), partial, gate(), partial, gate(-2), gate(3), target)
    assert route.seek_gate(runner, NAME, after_travel=True) is target
    assert actions == [(6, "F")]


def test_knight_entrance_keeps_the_verified_prompt_when_mount_flickers():
    def arrival_frame(score, dx=0):
        view = page(("Alt", 1225, 68), ("冲刺Shit", 1212, 634), ("缓行Ctrl", 1214, 662),
                    ("F", 630+dx, 374), ("开启历练", 731+dx, 375))
        view.hits.append(replace(hit("召唤马匹V", 1211, 578), score=score))
        pc_hud.enrich(view)
        return view

    target = difficulty()
    runner, actions = arrival(arrival_frame(.72), page(), arrival_frame(.69), arrival_frame(.71, 3), target)
    assert route.seek_gate(runner, NAME, after_travel=True) is target
    assert actions == [(4, "F")]


def test_vanished_prompt_never_restarts_movement_or_reuses_first_key():
    target = difficulty()
    runner, actions = arrival(gate(), world(), world(), gate(-2), gate(3), target)
    assert route.seek_gate(runner, NAME, after_travel=True) is target
    assert actions == [(5, "F")]


def test_interaction_is_not_repeated_when_difficulty_page_never_opens():
    runner, actions = arrival(*[gate()] * 70)
    with pytest.raises(Manual):
        route.seek_gate(runner, NAME, after_travel=True)
    assert actions == [(2, "F")]


@pytest.mark.parametrize("frames", [
    [world(), page()] * 120,
    [gate(-6), gate(6)] * 120,
    [world(("开启历练", 732, 375))] * 240,
    [world(("F", 630, 375))] * 240,
])
def test_unstable_or_partial_arrival_issues_no_input(frames):
    runner, actions = arrival(*frames)
    with pytest.raises(Manual):
        route.seek_gate(runner, NAME, after_travel=True)
    assert not actions


@pytest.mark.parametrize("label", ["对话", "咖啡工坊", "领取奖励", "解锁训练"])
def test_another_interaction_interrupts_approach(label):
    other = world(("F", 630, 374), (label, 731, 375))
    runner, actions = arrival(world(), other, gate(), gate(), difficulty())
    with pytest.raises(Manual):
        route.seek_gate(runner, NAME, after_travel=True)
    assert not actions


def test_fourth_step_can_reach_gate_but_no_fifth_step_is_allowed():
    target = difficulty()
    clear = [world()] * 8
    expected = [(index, STEP) for index in (2, 4, 6, 8)]
    runner, actions = arrival(*clear, gate(), gate(2), target)
    assert route.seek_gate(runner, NAME, after_travel=True) is target
    assert actions == [*expected, (10, "F")]

    runner, actions = arrival(*[world()] * 240)
    with pytest.raises(Manual):
        route.seek_gate(runner, NAME, after_travel=True)
    assert actions == expected


def test_no_blind_step_without_verified_fast_travel():
    runner, actions = arrival(*[world()] * 240)
    with pytest.raises(Manual):
        route.seek_gate(runner, NAME)
    assert not actions
