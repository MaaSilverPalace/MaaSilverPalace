"""Recognizing the end of combat and interacting with the field reward prompt."""

from dataclasses import replace

import pytest

from msa import combat, combat_nav, screens
from msa.dungeons import GROUP_BY_NAME
from msa.flow import Manual
from msa.practice import Practice
from msa.states import identify
from tests.combat_replay import (
    Replay,
    defeat_page,
    field_after_combat,
    hit,
    offer,
    panel,
)


def test_world_vs_confirmation():
    fr = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    assert identify(fr).key == "battle_arrived"
    assert screens.reward_button(fr)
    p = offer()
    assert identify(p).key == "battle_claim" and not screens.reward_button(p)
    for i in range(6):
        bad = offer()
        del bad.hits[i]
        assert not screens.reward_prompt(bad)
    p.hits.append(hit("确认购买", 540, 400))
    assert not screens.reward_prompt(p)


@pytest.mark.parametrize("extra", ["确认", "取消", "开启历练", "领取奖励", "消耗精力"])
def test_reward_beam_needs_a_unique_non_spending_prompt(extra):
    v = panel(("领取奖励", 758, 378))
    assert screens.world_reward_label(v) and not screens.reward_button(v)
    v.hits.append(hit(extra, 500, 540))
    assert not screens.world_reward_label(v)


def test_approach_stops_at_field_button(monkeypatch):
    start = panel(("菜单", 1188, 47, "menu"), ("18m", 773, 194))
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    monkeypatch.setattr(combat_nav, "marker", lambda *a: (773, 168))
    preview = Replay(start, start, end, end)
    assert combat_nav.follow_to_reward(preview.runner()) == ("arrived", 757, 379)
    assert preview.actions == [("gesture", 225, 570, 248, 460, 780)]
    replay = Replay(start, start, end, end, offer())
    combat_nav.follow(replay.runner())
    assert replay.actions == [("gesture", 225, 570, 248, 460, 780), ("tap", 757, 379)]


def test_reward_interaction_can_flicker_before_offer_without_a_second_tap():
    arrived = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    field = panel(("菜单", 1188, 47, "menu"))
    replay = Replay(arrived, arrived, field, arrived, offer())
    combat_nav.follow(replay.runner())
    assert replay.actions == [("tap", 757, 379)]


@pytest.mark.parametrize("pc", [False, True])
def test_reward_interaction_retries_only_the_stable_field_prompt_once(pc):
    if pc:
        arrived = replace(
            panel(("菜单", 1188, 47, "menu"), ("F", 682, 374), ("领取奖励", 733, 374)),
            pc=True,
        )
    else:
        arrived = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    replay = Replay(*([arrived] * 10), offer())
    replay.is_pc = pc
    replay.interact = lambda: replay.actions.append(("F",))
    combat_nav.follow(replay.runner())
    assert replay.actions == [("F",) if pc else ("tap", 757, 379)] * 2


def test_reward_interaction_times_out_without_repeating_confirmation():
    arrived = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    replay = Replay(*([arrived] * 50))
    with pytest.raises(Manual, match="领奖确认页超时"):
        combat_nav.follow(replay.runner())
    assert replay.actions == [("tap", 757, 379)] * 2
    partial = panel(("领取奖励", 782, 544), ("放弃奖励", 496, 544))
    replay = Replay(arrived, arrived, partial, *([arrived] * 8), offer())
    combat_nav.follow(replay.runner())
    assert replay.actions == [("tap", 757, 379)]
    replay = Replay(arrived, arrived, panel(("确认购买", 782, 544)))
    with pytest.raises(Manual, match="未提交领奖"):
        combat_nav.follow(replay.runner())
    assert replay.actions == [("tap", 757, 379)]


def test_living_hud_breaks_reward_pair_and_requires_new_combat_pair(monkeypatch):
    home = panel(("菜单", 1188, 47, "menu"))
    live = combat.Hud(0, 178, (1020, 540), "9085/9085", 1)
    replay = field_after_combat(monkeypatch, home, live, live, home, home)
    observations = []

    def marker(*_):
        observations.append(len(replay.actions))
        return 640, 160

    monkeypatch.setattr(combat_nav, "marker", marker)
    runner = replay.runner()
    combat.fight(runner, Practice(mode="basic"))
    assert runner.last_state.key == "battle_finished"
    assert observations == [1, 2, 2]
    assert replay.actions == [("press", 1020, 540, 65)] * 2


@pytest.mark.parametrize("total", [1, 7])
def test_missed_final_count_searches_then_follows_only_a_fresh_pair(monkeypatch, total):
    menu = ("菜单", 1188, 47, "menu")
    field = panel(menu)
    end = panel(menu, ("领取奖励", 757, 379))
    # The last observed kill count was zero. No completed objective is shown.
    # One flicker must stop rotation but cannot confirm completion.
    pin = (640, 160)
    points = iter([None] * 3 + [pin, None, pin, pin, pin, pin])
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(points))
    replay = field_after_combat(monkeypatch, *([field] * 9), end, end, total=total)
    runner = replay.runner()
    combat.fight(runner, Practice(mode="basic"))
    assert runner.last_state.key == "battle_finished"
    assert replay.actions == [("press", 1020, 540, 65), ("gesture", 735, 309, 837, 309, 402)]
    assert combat_nav.follow_to_reward(runner) == ("arrived", 757, 379)
    assert replay.actions[2:] == [("gesture", 225, 570, 225, 460, 780)]


def test_missed_final_count_at_reward_needs_no_turn_or_tap(monkeypatch):
    end = panel(("菜单", 1188, 47, "menu"), ("领取奖励", 757, 379))
    replay = field_after_combat(monkeypatch, end, end)
    runner = replay.runner()
    combat.fight(runner, Practice(mode="basic"))
    assert runner.last_state.key == "battle_finished"
    assert replay.actions == [("press", 1020, 540, 65)]


def test_field_search_never_treats_empty_world_as_won(monkeypatch):
    field = panel(("菜单", 1188, 47, "menu"))
    monkeypatch.setattr(combat_nav, "marker", lambda *_: None)
    replay = field_after_combat(monkeypatch, *([field] * 20))
    runner = replay.runner()
    with pytest.raises(Manual, match="搜索一轮"):
        combat.fight(runner, Practice(mode="basic"))
    assert runner.last_state.key != "battle_finished"
    assert replay.actions[1:] == [("gesture", 735, 309, 837, 309, 402)] * 8


def test_sweep_budget_shared_after_a_pin_is_lost(monkeypatch):
    field = panel(("菜单", 1188, 47, "menu"))
    pins = iter([None] * 3 + [(620, 150)] * 2 + [None] * 20)
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(pins))
    replay = field_after_combat(monkeypatch, *([field] * 25))
    runner = replay.runner()
    combat.fight(runner, Practice(mode="basic"))
    with pytest.raises(Manual, match="搜索一轮"):
        combat_nav.follow_to_reward(runner)
    assert replay.actions[1:] == [("gesture", 735, 309, 837, 309, 402)] * 8


def test_android_lost_pin_turns_in_place_and_uses_only_the_new_heading(monkeypatch):
    menu = ("菜单", 1188, 47, "menu")
    field = panel(menu)
    end = panel(menu, ("领取奖励", 757, 378))
    # A real approach lost its high pin, then found it left of centre.
    pins = iter([(700, 116)] * 2 + [(690, 116)] + [None] * 3 + [(492, 126)] * 2)
    monkeypatch.setattr(combat_nav, "marker", lambda *_: next(pins))
    replay = Replay(*([field] * 8), end, end)
    assert combat_nav.follow_to_reward(replay.runner()) == ("arrived", 757, 378)
    assert replay.actions == [
        ("gesture", 225, 570, 235, 460, 480),
        ("gesture", 735, 309, 837, 309, 402),
        ("gesture", 225, 570, 200, 460, 480),
    ]


@pytest.mark.parametrize("context", ["before_entry", "pc", "weekly"])
def test_field_search_only_follows_a_live_ordinary_android_battle(monkeypatch, context):
    home = panel(("菜单", 1188, 47, "menu"))
    replay = field_after_combat(monkeypatch, *([home] * 4))
    if context == "before_entry":
        next(replay.frames)
    if context == "pc":
        replay.is_pc = True
        replay.combat_action = lambda move, ms: replay.short_press(1020, 540, ms)
    runner = replay.runner()
    if context == "weekly":
        runner.battle_name = next(k for k, group in GROUP_BY_NAME.items() if group == "cases")
    monkeypatch.setattr(combat_nav, "marker", lambda *_: pytest.fail("unexpected search"))
    with pytest.raises(Manual, match="停止战斗输入"):
        combat.fight(runner, Practice(mode="basic"))
    assert all(action[0] == "press" for action in replay.actions)


@pytest.mark.parametrize("interrupt", ["defeat", "gate", "claim", "menu"])
def test_field_search_interruptions_never_authorize_an_action(monkeypatch, interrupt):
    menu = ("菜单", 1188, 47, "menu")
    other = {"defeat": defeat_page(), "gate": panel(menu, ("开启历练", 756, 379)),
             "claim": offer(), "menu": panel(menu, ("邮件", 78, 248, "mail"))}
    monkeypatch.setattr(combat_nav, "marker", lambda *_: (640, 155))
    replay = field_after_combat(monkeypatch, panel(menu), other[interrupt])
    with pytest.raises(combat.Defeated if interrupt == "defeat" else Manual):
        combat.fight(replay.runner(), Practice(mode="basic"))
    assert replay.actions == [("press", 1020, 540, 65)]


@pytest.mark.parametrize("prompt", [True, False])
def test_pc_missed_final_count_requires_two_fresh_field_frames(monkeypatch, prompt):
    menu = ("菜单", 1188, 47, "menu")
    labels = [("F", 682, 374), ("领取奖励", 733, 374)] if prompt else []
    field = replace(panel(menu, *labels), pc=True)
    blank = replace(panel(), pc=True, dark=True)
    # After a black frame the full-screen classifier is debounced again.
    replay = field_after_combat(monkeypatch, field, blank, field, field, field)
    replay.is_pc = True
    replay.combat_action = lambda move, duration: replay.actions.append(move.name)
    monkeypatch.setattr(combat_nav, "marker", lambda *_: (530, 160))
    runner = replay.runner()
    combat.fight(runner, Practice(mode="basic"))
    assert runner.last_state.key == "battle_finished"
    assert replay.actions == ["普攻"]
    assert next(replay.frames, None) is None
