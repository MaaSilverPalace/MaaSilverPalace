"""Offline navigation to a café menu and gift recipient. No paid actions."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from msa import coffee, gift_profile, gifting, screens
from msa.flow import Manual
from msa.viewport import ScreenDevice
from msa.vision import View
from tests.coffee_replay import h, menu
from tests.gift_replay import GUEST, OTHER, bag, client, grid, identity, profile, roles
from tests.msa_replay import Replay
from tests.test_pc_cafe import menu as pc_menu
from tests.test_pc_visitors import WHO, inventory
from tests.test_queue_options import gift_bag, gift_selected


def shift(view, icon, dx):
    return replace(view, hits=[
        replace(t, box=(t.box[0] + dx, *t.box[1:])) if t.icon == icon else t for t in view.hits
    ])


def without(view, icon):
    return replace(view, hits=[t for t in view.hits if t.icon != icon])


@pytest.mark.parametrize("case", ["missing", "animation", "moving", "dialog", "page"])
def test_cafe_close_requires_the_latest_pair(case):
    first = menu(coffee.STAGES["intro"])
    first.hits.append(h("关闭", 1185, 42, "close"))
    home = View(screens.BASE, [h("菜单", 1188, 47, "menu")])
    gap = {"missing": without(first, "close"), "animation": replace(first, transition=True),
           "dialog": replace(first, hits=[*first.hits, h("购买", 640, 390)]), "page": home}.get(case)
    frames = [first, gap, shift(first, "close", 6), shift(first, "close", 8), home]
    if case == "moving":
        frames = [first, shift(first, "close", 8)] * 3
    device = Replay(*frames)
    if case in ("missing", "animation"):
        coffee.exit_menu(client(device))
        assert device.inputs == [(1193, 42)]
    else:
        with pytest.raises(Manual):
            coffee.exit_menu(client(device))
        assert not device.inputs


def test_android_profile_grid_tracks_cells_and_waits_for_the_selected_border():
    original, chosen = grid(), grid(True)
    device = Replay(original, without(original, "profile_candidate"),
                    shift(original, "profile_selected", 2), shift(original, "profile_candidate", 3),
                    chosen, without(chosen, "profile_back"), shift(chosen, "profile_selected", 2),
                    shift(chosen, "profile_back", 3), profile(GUEST))
    assert gift_profile.name(gift_profile.choose(client(device), original, GUEST)) == GUEST
    assert device.inputs == [(241, 274), (1189, 41)]


def test_role_confirmation_does_not_bridge_missing_highlights():
    selected = roles(True)
    gap = without(selected, "profile_selected")
    device = Replay(selected, selected, *([selected, gap] * 5), identity("尔阁"))
    with pytest.raises(Manual):
        gift_profile.open_profile(client(device), selected, "尔阁")
    assert not device.inputs


@pytest.mark.parametrize("changed", [False, True])
def test_companion_shortcut_requires_same_recipient_after_missing_label(changed):
    first = identity(GUEST)
    gap = identity(OTHER if changed else GUEST)
    gap.hits = [t for t in gap.hits if t.text != "同谋"]
    latest = replace(first, hits=[
        replace(t, box=(t.box[0] + 8, *t.box[1:])) if t.text == "同谋" else t for t in first.hits
    ])
    device = Replay(first, first, gap, first, latest, profile(GUEST))
    if changed:
        with pytest.raises(Manual):
            gift_profile.open_profile(client(device), first, GUEST)
        assert not device.inputs
    else:
        assert gift_profile.name(gift_profile.open_profile(client(device), first, GUEST)) == GUEST
        assert device.inputs == [(1015, 662)]


@pytest.mark.parametrize("case", ["missing", "person", "quota", "blocked"])
def test_single_gift_bag_revalidates_visible_terms_before_selecting(case):
    first = bag(GUEST)
    gap = without(bag(OTHER if case == "person" else GUEST), "gift_choice")
    if case == "quota":
        gap.hits = [replace(t, text="1") if t.icon == "gift_limit" else t for t in gap.hits]
    if case == "blocked":
        gap.hits.append(h("花费60晶体", 640, 390))
    last = replace(shift(first, "gift_choice", 3), gift_origin=126)
    device = Replay(first, first, gap, first, last, bag(GUEST, selected=True))
    if case == "missing":
        assert gifting.prepare(client(device), GUEST) == GUEST
        assert device.inputs == [(126, 583)]
    else:
        with pytest.raises(Manual):
            gifting.prepare(client(device), GUEST)
        assert not device.inputs


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("case", ["ready", "blocked", "missing"])
def test_cafe_waits_for_the_stage_list_to_render(pc, case):
    stage = coffee.STAGES["cups"]
    shell = pc_menu() if pc else menu(coffee.STAGES["intro"])
    x, y = (148, 232) if pc else stage.menu
    first = replace(shell, hits=[*shell.hits, h(stage.name, x, y)])
    last = replace(shell, hits=[*shell.hits, h(stage.name, x + 8, y)])
    gap = shell
    if case == "blocked":
        gap = replace(shell, hits=[*shell.hits, h("购买", 640, 390)])
    device = Replay(shell, first, gap, first, last, gap) if case != "missing" else Replay(shell)
    if case == "ready":
        coffee.prepare(client(device), stage)
        assert device.inputs == [(x + 8, y)]
    else:
        with pytest.raises(Manual):
            coffee.prepare(client(device), stage)
        assert not device.inputs


@pytest.mark.parametrize("mode", ["single", "batch", "pc"])
@pytest.mark.parametrize("field", ["today", "personal"])
@pytest.mark.parametrize("case", ["recover", "empty", "conflict", "missing"])
def test_gift_allowance_requires_two_complete_readings_before_skipping(mode, field, case):
    def page(today, left):
        return inventory(today=today, quota=left) if mode == "pc" else gift_bag(today, left)

    zero = page(0, 2) if field == "today" else page(8, 0)
    full = page(8, 2)
    gap = without(zero, "gift_limit")
    frames = [zero, zero, gap, zero]
    if case == "recover":
        frames.extend([full, full])
        if mode == "batch":
            frames.append(gift_selected(8, 2, {1: (1, 3)}, "示例礼物", 200))
        else:
            frames.append(inventory(selected=True) if mode == "pc" else gift_bag(8, 2, True))
    elif case == "empty":
        frames.extend([zero, full, full])
    elif case == "conflict":
        frames = [full, full, gap, zero, zero]
    else:
        frames.extend([gap, zero, gap])
    device = Replay(*frames)
    runner = client(device)
    device.is_pc = mode == "pc"
    device.ensure_visible = Mock(return_value=True)
    runner.device = ScreenDevice(device)

    def prepare():
        if mode == "batch":
            return gifting._select_batch(runner, GUEST, 1, count=1)
        if mode == "pc":
            return gifting.prepare(runner, WHO, rarity="purple")
        return gifting.prepare(runner, GUEST, slot=1)

    if case == "recover":
        prepare()
        assert device.inputs == [(86 if mode == "pc" else 123, 583)]
        assert device.ensure_visible.call_args_list[0].args == device.inputs[0]
    else:
        with pytest.raises(gifting.NoGiftsLeft if case == "empty" else Manual):
            prepare()
        if case == "empty":
            assert device.frames == [full, full]
            device.ensure_visible.assert_not_called()
        assert not device.inputs
