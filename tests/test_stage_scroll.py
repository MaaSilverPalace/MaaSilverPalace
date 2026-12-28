"""Offline checks for the two scrollable training catalogues."""

from dataclasses import replace

import pytest

from msa import combat_nav
from msa.flow import Manual
from tests.combat_replay import Replay, equipment_cards, hit, panel
from tests.test_pc_layout import training as pc_training


class CatalogueReplay(Replay):
    def scroll_training(self, size):
        self.actions.append(("scroll_training", size))

    def wheel_pc_cards(self, x, y, direction):
        self.actions.append(("wheel_pc_cards", x, y, direction))


def potential(pc, *rows):
    if pc:
        return pc_training(*rows)
    return panel(
        ("待办事项", 155, 31), ("历练", 144, 52),
        ("日常筹备", 137, 267, "daily"), ("潜质探索", 135, 348, "potential"),
        *rows,
    )


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_potential_scroll_rechecks_the_exposed_row(pc, reverse):
    top = potential(pc, ("燃烧实验", 565, 216), ("重力实验", 565, 357))
    bottom = potential(pc, ("重力实验", 565, 266), ("腐化实验", 565, 424))
    if reverse:
        name, first, last, y = "燃烧实验", bottom, top, 216
        action = ("gesture", 704, 340, 704, 553, 400)
    else:
        name, first, last, y = "腐化实验", top, bottom, 424
        action = ("scroll_training", first.size)
    cy = y + (90 if pc else 114)
    last.hits.extend([hit("30", 509, cy), hit("前往", 580, cy)])
    replay = CatalogueReplay(first, last)
    found = combat_nav._find_card(replay.runner(), first, name)
    assert combat_nav.card(found, name).point == (580, cy)
    assert replay.actions == [action]


@pytest.mark.parametrize("pc,edge_x", [(False, 1120), (True, 1030), (True, 1000)])
def test_equipment_clipped_price_requires_scroll_and_fresh_controls(pc, edge_x):
    name = "逃犯的计谋"
    if pc:
        edge = pc_training((name, edge_x, 214), ("前往", edge_x + 39, 557))
        if edge_x == 1000:
            # The final 30 was clipped on the 3440x1440 client.
            edge.hits.append(replace(hit("30", 1095, 213), score=.80))
        last = pc_training((name, 970, 214), ("30", 1067, 214), ("前往", 1009, 557))
    else:
        edge = equipment_cards(2)
        edge.hits.extend([hit(name, edge_x, 183), hit("前往", 1170, 613)])
        last = equipment_cards(4)
    assert not combat_nav.card(edge, name)
    replay = CatalogueReplay(edge, last)
    found = combat_nav._find_card(replay.runner(), edge, name)
    assert combat_nav.card(found, name)
    expected = ("wheel_pc_cards", edge_x + 39, 357, 1) if pc else ("gesture", 1000, 355, 508, 355, 600)
    assert replay.actions == [expected]


@pytest.mark.parametrize("pc,bottom_y", [(False, 536), (True, 505)])
def test_potential_clipped_bottom_and_missing_middle_have_different_actions(pc, bottom_y):
    page = potential(pc, ("燃烧实验", 547, 184), ("重力实验", 547, 360),
                     ("腐化实验", 547, bottom_y))
    assert not combat_nav.card(page, "腐化实验")
    assert combat_nav._scroll_direction(page, "腐化实验") == 1
    assert combat_nav._scroll_direction(page, "凝结实验") == 0
    assert combat_nav._scroll_direction(page, "重力实验") == 0


def test_titles_still_moving_prevent_a_swipe():
    page = equipment_cards(0)
    moving = replace(page, hits=page.hits[:4] + [
        hit(h.text, h.point[0] + 40, h.point[1]) for h in page.hits[4:]
    ])
    replay = CatalogueReplay(*([moving, page] * 3))
    with pytest.raises(Manual, match="未滑动"):
        combat_nav._find_card(replay.runner(), page, "逃犯的计谋")
    assert not replay.actions


@pytest.mark.parametrize("reverse", [False, True])
def test_missing_ocr_title_is_not_scroll_progress(reverse):
    page = equipment_cards(4 if reverse else 0)
    missing = replace(page, hits=[h for h in page.hits if h.point[0] != 586])
    name = "狼王的狩猎" if reverse else "逃犯的计谋"
    replay = CatalogueReplay(page, missing)
    assert combat_nav._find_card(replay.runner(), page, name) is missing
    assert len(replay.actions) == 1
