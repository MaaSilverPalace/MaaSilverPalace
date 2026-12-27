"""Replay an Android difficulty panel whose labels appear before the lock column."""

from dataclasses import replace

import pytest
from PIL import Image, ImageDraw

from msa import combat_nav, screens
from msa.flow import Manual
from tests.combat_replay import Replay, hit, panel
from tests.pipeline_battle_replay import _stage_view

NAME = "亡者的谕示"


def difficulty(highest=4, *, selected=4, name=NAME, energy=75, cost=30, dx=0, row_dx=0):
    """An obscured lock leaves the price and entrance readable on the same frame."""
    view = _stage_view(name, screens.TIERS[selected], f"{energy}/240+", cost=cost)
    view.hits[4] = hit("进入历练", 1038 + dx, 663)
    image = Image.new("L", screens.BASE, 19)
    draw = ImageDraw.Draw(image)
    for i, tier in enumerate(screens.TIERS[1:], 1):
        y = screens.tier_row(name, i)
        view.hits.append(hit(f"{name}·{tier}", 174 + row_dx, y))
        if i == selected:
            draw.rectangle((225, y - 20, 325, y + 20), 196)
        elif i > (highest or selected):
            draw.rectangle((300, y - 7, 314, y + 7), 84)
    if not highest:
        # A partially visible last lock, as in the offline opening animation.
        y = screens.tier_row(name, 6)
        draw.rectangle((294, y - 12, 320, y + 15), 19)
        draw.rectangle((300, y - 4, 305, y + 4), 84)
    view.unlocked_tier = screens.unlocked_tier(view, image)
    return view


def test_price_is_visible_before_locks_and_entrance_settle():
    first = difficulty(0)
    assert screens.stage_price(first) and not first.unlocked_tier
    early, latest = difficulty(dx=-2, energy=76), difficulty(dx=2, energy=76)
    device = Replay(difficulty(), panel(), replace(first, transition=True), early, latest)
    runner = device.runner()
    page, tier = combat_nav.select_tier(runner, first, NAME, 0)
    assert page is latest and tier == runner.battle_tier == "四阶"
    assert not device.actions


def test_entry_moves_then_highest_is_selected_once_at_latest_row():
    first = difficulty(0, selected=3)
    entering = difficulty(selected=3)
    entering.hits.pop(4)
    entering.unlocked_tier = 0
    device = Replay(
        entering, difficulty(selected=3, dx=-8), difficulty(selected=3, dx=7),
        difficulty(selected=3, dx=5), difficulty(selected=3, row_dx=3), difficulty(),
    )
    _, tier = combat_nav.select_tier(device.runner(), first, NAME, 0)
    assert tier == "四阶"
    assert device.actions == [("tap", 177, screens.tier_row(NAME, 4))]


@pytest.mark.parametrize("changed", [
    difficulty(name="英雄的道路"), difficulty(selected=3), difficulty(cost=60),
    difficulty(5), difficulty(energy=74), difficulty(energy=77),
    panel(("确认", 640, 420)), panel(("购买60晶体", 640, 405)),
    replace(difficulty(), pc=True),
], ids=["stage", "selected", "price", "highest", "debit", "credit", "popup", "charge", "pc"])
def test_changed_terms_stop_even_if_the_original_panel_returns(changed):
    device = Replay(difficulty(), changed, difficulty(), difficulty())
    with pytest.raises(Manual):
        combat_nav.select_tier(device.runner(), difficulty(0), NAME, 0)
    assert not device.actions


@pytest.mark.parametrize("frames", [
    [difficulty(0)] * 5,
    [difficulty(), difficulty(0)] * 3,
    [difficulty(dx=-6), difficulty(dx=6)] * 3,
], ids=["locks", "gaps", "moving"])
def test_ambiguous_difficulty_never_falls_back_to_displayed_tier(frames):
    device = Replay(*frames)
    with pytest.raises(Manual, match="未确认最高已解锁阶数"):
        combat_nav.select_tier(device.runner(), difficulty(0), NAME, 0)
    assert not device.actions and device.t < 2


def test_requested_locked_tier_never_falls_back_to_highest():
    device = Replay(difficulty(), difficulty())
    with pytest.raises(Manual, match="五阶尚未解锁"):
        combat_nav.select_tier(device.runner(), difficulty(0), NAME, 5)
    assert not device.actions


def test_conflicting_cost_on_the_opening_frame_cannot_be_erased_by_a_recheck():
    device = Replay(difficulty(), difficulty())
    with pytest.raises(Manual, match="标价"):
        combat_nav.select_tier(device.runner(), difficulty(0, cost=60), NAME, 0)
    assert not device.actions and not device.t


def test_weekly_quota_change_during_animation_stops_selection():
    name = "永恒与瞬息"

    def weekly(left, highest):
        view = _stage_view(name, "四阶", cost=60, unlocked_tier=highest)
        view.hits.append(hit(f"本周可收取奖励次数：{left}/3", 157, 88))
        return view

    device = Replay(weekly(1, 4), weekly(2, 4), weekly(2, 4))
    with pytest.raises(Manual, match="本周奖励次数发生变化"):
        combat_nav.select_tier(device.runner(), weekly(2, 0), name, 0)
    assert not device.actions
