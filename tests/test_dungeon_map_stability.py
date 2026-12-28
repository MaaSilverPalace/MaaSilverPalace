"""Replays for map arrivals, animated panels and the PC catalogue probe."""

from dataclasses import replace

import pytest

from msa import combat_nav, route
from msa.flow import Manual
from tests.combat_replay import travel_panel
from tests.test_pc_adaptation import replay
from tests.test_pc_layout import hit, page, training
from tools import pc_probe_stages

NAME = "燃烧实验"


def map_panel(pc=True, dx=0):
    if not pc:
        return travel_panel(1002 + dx)
    return page(
        (NAME, 984, 42), ("可获得奖励：", 964, 513),
        ("消耗精力：30", 1083, 613), ("快速移动", 1083 + dx, 657),
    )


@pytest.mark.parametrize("pc", [True, False])
@pytest.mark.parametrize("missing", [0, 1, 2, 3])
def test_map_waits_for_fresh_title_cost_and_latest_button(monkeypatch, pc, missing):
    first = map_panel(pc)
    faded = map_panel(pc)
    faded.hits.pop(missing)
    latest = map_panel(pc, 4)
    runner, taps = replay(faded, map_panel(pc, -9), map_panel(pc, 2), latest)
    monkeypatch.setattr(route, "seek_gate", lambda r, name, **kw: name)
    monkeypatch.setattr(combat_nav, "wait_for", lambda *_: None)
    assert combat_nav.travel_to(runner, first, NAME) == NAME
    assert taps == [latest.hits[-1].point]


@pytest.mark.parametrize("close", [False, True])
@pytest.mark.parametrize("risk", ["target", "amount", "dialog", "motion", "second", "group"])
def test_map_changes_prevent_input_even_if_original_returns(close, risk):
    first, other = map_panel(), map_panel()
    if risk == "target":
        other.hits[0] = hit("纯化实验", 987, 40)
    elif risk == "amount":
        other.hits[2] = hit("消耗精力：60", 1082, 612)
    elif risk == "dialog":
        other.hits.append(hit("确认", 648, 388))
    elif risk == "second":
        other.hits.append(hit("消耗精力：30", 648, 388))
    elif risk == "group":
        other = training((NAME, 565, 216))
    else:
        other = map_panel(dx=12)
    runner, taps = replay(*([other, first] * 6))
    with pytest.raises(Manual):
        if close:
            combat_nav.close_map(runner, first)
        else:
            combat_nav.travel_to(runner, first, NAME)
    assert not taps


def test_probe_checks_card_opens_correct_map_and_recovers_after_gap():
    card = training((NAME, 565, 216), ("30", 514, 307), ("前往", 581, 305))
    latest = replace(card, hits=card.hits[:-1] + [hit("前往", 585, 305)])
    faded = map_panel()
    faded.hits.pop(2)
    runner, taps = replay(card, latest, map_panel(), faded, map_panel(), map_panel(dx=3), card)
    pc_probe_stages.check_stages(runner, [NAME], None)
    assert taps == [(585, 305), "Esc"]


def test_probe_stops_after_wrong_destination():
    card = training((NAME, 565, 216), ("30", 514, 307), ("前往", 581, 305))
    other = map_panel()
    other.hits[0] = hit("纯化实验", 984, 42)
    runner, taps = replay(card, card, other)
    with pytest.raises(Manual, match="未确认"):
        pc_probe_stages.check_stages(runner, [NAME, "纯化实验"], None)
    assert taps == [(581, 305)]


@pytest.mark.parametrize("names", [[], ["无效关卡"], [NAME, NAME]])
def test_probe_validates_all_targets_before_input(names):
    runner, taps = replay()
    with pytest.raises(ValueError):
        pc_probe_stages.check_stages(runner, names, None)
    assert not taps
