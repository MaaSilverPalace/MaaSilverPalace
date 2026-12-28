"""PC catalogue movement, ordinary reward settlement and same-stage returns."""

from unittest.mock import Mock

import pytest
from PIL import Image

from msa import combat, combat_cards, combat_nav, pc_hud, screens, training_grid
from msa.flow import Manual
from msa.ledger import Ledger
from msa.practice import Practice
from msa.vision_helpers import split_training_buttons
from msa.vision_view import Hit
from tests.test_pc_adaptation import replay, stage
from tests.test_pc_layout import city, hit, page, training
from tests.test_pc_settlement import pc_offer

NAME = "逃犯的计谋"
GRID = "亡者的谕示"


def difficulty():
    view = stage(65)
    view.hits[:2] = [hit(NAME, 113, 43), hit(NAME + "·三阶", 1035, 80)]
    view.unlocked_tier = 3
    return view


def prompt(label="开启历练", dx=0):
    view = city()
    pc_hud.enrich(view)
    view.hits.extend([hit("F", 630 + dx, 374), hit(label, 731 + dx, 375)])
    return view


def listing(x, name=NAME, cost=30):
    return training((name, x, 214), (str(cost), x + 97, 214), ("前往", x + 39, 557))


def test_claim_once_reconcile_debit_and_reuse_same_gate(tmp_path, monkeypatch):
    image = Image.new("RGB", screens.BASE)
    image.paste((240, 215, 106), (870, 312, 882, 324))
    offer = pc_offer()
    offer.hits.append(hit("95/240+", 1193, 38))
    win = page(("历练成功", 639, 159), ("获得", 639, 189),
               ("退出历练", 469, 658), ("再来一次", 809, 657))
    runner, taps = replay(
        prompt("领取奖励"), prompt("领取奖励", 2), image, image, image, win, win,
        prompt(), page(), prompt(dx=-3), prompt(dx=2), difficulty(), difficulty(), difficulty(),
    )
    runner.vision.read = lambda frame: offer if frame is image else frame
    runner.task, runner.battle_total, runner.same_next = "battle", 1, True
    runner.battle_name = runner.expected_name = NAME
    runner.battle_tier = "三阶"
    book = Ledger(runner.serial, runner.emit, tmp_path)
    row = book.save({
        "kind": "battle", "id": "repeat", "task": screens.battle_task("三阶", NAME),
        "before": {"cost": 30, "have": "95/240"}, "options": {},
    }, "pending", "已进场")
    monkeypatch.setattr(combat, "fight", lambda *_: {"普攻": 1})
    _, after = combat.finish_round(runner, book, row, Practice(reward="single"))
    assert after == "65/240" and book.latest("battle")["matched"]
    runner.round_number, runner.repeat_stage = 2, True
    assert NAME in combat_nav.locate(runner, tier=3)
    assert taps == ["F", (753, 507), (469, 658), "F"]


def test_gate_disagrees_after_f_never_enters_other_stage():
    runner, taps = replay(prompt(dx=3), stage(65))
    runner.battle_name = runner.expected_name = NAME
    with pytest.raises(Manual, match="原地入口"):
        combat_nav.pc_reopen_in_place(runner, prompt(), NAME)
    assert taps == ["F"]


def test_unstable_gate_defers_to_catalogue_without_interacting():
    runner, taps = replay(*[prompt(dx=d) for d in (6, -6, 6, -6, 6)])
    runner.battle_name = runner.expected_name = NAME
    assert combat_nav.pc_reopen_in_place(runner, prompt(dx=-6), NAME).scene == "home"
    assert not taps


def test_card_snap_and_missing_frame_require_new_pair_at_latest_position():
    target = difficulty()
    runner, taps = replay(listing(976), page(), listing(973), listing(976), target)
    assert combat_nav.select_stage(runner, listing(940), NAME) is target
    assert taps == [(1015, 557)]


@pytest.mark.parametrize("changed", [
    listing(976, cost=60), listing(976, name="英雄的道路"),
])
def test_conflicting_card_blocks_travel(changed):
    runner, taps = replay(changed)
    with pytest.raises(Manual):
        combat_nav.select_stage(runner, listing(940), NAME)
    assert not taps


def grid_card(dx=0, *, name=GRID, price="30", button="前往"):
    return training((name, 558 + dx, 353), (price, 525 + dx, 445), (button, 580 + dx, 445))


def obscured(dx=0, *, name=GRID):
    # 1080p PC, normalized. Full-frame OCR joined the energy icon to 30.
    view = training((name, 558 + dx, 353), ("前往", 580 + dx, 445))
    view.hits.append(Hit("魏30", (481 + dx, 434, 85, 21), .722))
    return view


@pytest.mark.parametrize("name", [GRID, "腐化实验", "实战锻炼"])
def test_obscured_pc_grid_cost_uses_both_digits_and_latest_position(name):
    first, last = obscured(name=name), obscured(3, name=name)
    for view, dx in ((first, 0), (last, 3)):
        crops = {(501 + dx, 433, 29, 23): "30", (499 + dx, 432, 33, 25): "30"}
        assert training_grid.recover(view, lambda box, crops=crops: Hit(crops.pop(box), box, .984))
        assert not crops
    runner, taps = replay(page(), first, last)
    combat_cards.select_stage(runner, first, name, wait_for=Mock())
    assert taps == [(583, 445)]


def test_pc_strip_recovers_crest_and_price_using_current_title():
    first = listing(991)
    last = listing(994)
    last.hits[-2] = Hit("我30", (1067, 201, 49, 24), .76)
    crops = {(1089, 203, 29, 23): "30", (1087, 202, 33, 25): "30"}
    assert training_grid.recover(last, lambda box: Hit(crops.pop(box), box, .98))
    assert not crops
    runner, taps = replay(page(), first, last)
    combat_cards.select_stage(runner, first, NAME, wait_for=Mock())
    assert taps == [(1033, 557)]


@pytest.mark.parametrize("case", ["clipped", "other", "locked", "competing", "wrong"])
def test_pc_strip_does_not_synthesize_missing_or_conflicting_price(case):
    view = listing(1024 if case == "clipped" else 991)
    view.hits.pop(-2)
    if case == "other":
        view.hits.append(hit("60", 1089, 215))
    if case == "locked":
        view.hits[-1] = hit("未开放", 1030, 557)
    if case == "competing":
        view.hits.append(hit("飞驰的灯影", 992, 214))
    read = Mock(side_effect=lambda box: Hit("60", box, .99))
    training_grid.recover(view, read)
    if case == "wrong":
        assert read.call_count == 2
        assert any(h.text == "60" for h in view.hits)
    else:
        read.assert_not_called()
    assert not combat_nav.card(view, NAME)


@pytest.mark.parametrize("amounts", [("30", "3"), ("3", "3"), ("60", "60")])
def test_pc_grid_crop_never_assumes_the_expected_cost(amounts):
    view = obscured()
    reads = iter(amounts)
    training_grid.recover(view, lambda box: Hit(next(reads), box, .99))
    assert not combat_nav.card(view, GRID)
    runner, taps = replay(*([view] * 10))
    with pytest.raises(Manual):
        combat_nav.select_stage(runner, grid_card(), GRID)
    assert not taps


@pytest.mark.parametrize("extra", [("60", 514, 445), ("60前往", 547, 445),
                                   ("未开放", 580, 445), ("英雄的道路", 557, 352)])
def test_pc_grid_local_read_cannot_replace_a_conflict(extra):
    view = obscured()
    view.hits.append(hit(*extra))
    read = Mock()
    training_grid.recover(view, read)
    read.assert_not_called()
    runner, taps = replay(view, grid_card(), grid_card())
    with pytest.raises(Manual):
        combat_nav.select_stage(runner, grid_card(), GRID)
    assert not taps


@pytest.mark.parametrize("box", [(480, 434, 121, 22), (468, 434, 133, 22), (453, 434, 148, 22)])
def test_grid_splits_merged_price_and_button_from_the_same_title(box):
    view = training((GRID, 558, 353), ("英雄的道路", 557, 216))
    joined = Hit("30前往", box, .998)
    view.hits.append(joined)
    crops = {
        (501, 433, 29, 23): "30", (499, 432, 33, 25): "30",
        (553, 432, 49, 25): "前往", (551, 431, 53, 27): "前往",
    }
    read = Mock(side_effect=lambda rect: Hit(crops[rect], rect))
    split_training_buttons(view, read)
    assert joined not in view.hits and read.call_count == 4
    assert combat_nav.card(view, GRID).point == (577, 444)
    assert not combat_nav.card(view, "英雄的道路")


@pytest.mark.parametrize("values", [("30", "60"), ("30", "30", "前往", "未解锁")])
def test_grid_conflicting_crop_never_supplies_a_tap(values):
    view = training((GRID, 558, 353))
    joined = Hit("30前往", (453, 434, 148, 22))
    view.hits.append(joined)
    readings = iter(values)
    split_training_buttons(view, lambda rect: Hit(next(readings), rect))
    assert joined in view.hits and not combat_nav.card(view, GRID)


def test_wide_merged_grid_row_rechecks_after_gap_and_uses_latest_button():
    def merged(dx):
        view = training((GRID, 558 + dx, 353))
        view.hits.append(Hit("30前往", (453 + dx, 434, 148, 22), .9982))
        split_training_buttons(view, lambda box: Hit("30" if box[2] < 40 else "前往", box))
        return view

    runner, taps = replay(page(), merged(-2), merged(2))
    combat_cards.select_stage(runner, merged(-1), GRID, wait_for=Mock())
    assert taps == [(579, 444)]


def test_grid_missing_button_and_animation_discard_stale_positions():
    target = stage(95)
    target.hits[:2] = [hit(GRID, 113, 43), hit(GRID + "·三阶", 1035, 80)]
    moving = grid_card(1)
    moving.transition = True
    missing = training((GRID, 558, 353), ("30", 525, 445))
    runner, taps = replay(moving, grid_card(), missing, grid_card(-3), grid_card(3), target)
    assert combat_nav.select_stage(runner, grid_card(), GRID) is target
    assert taps == [(583, 445)]


@pytest.mark.parametrize("changed", [
    grid_card(price="60"), grid_card(name="英雄的道路"), grid_card(button="未解锁"),
    training((GRID, 558, 353), ("60前往", 540, 445)),
])
def test_grid_conflict_stops_even_if_original_card_returns(changed):
    runner, taps = replay(changed, grid_card(), grid_card())
    with pytest.raises(Manual):
        combat_nav.select_stage(runner, grid_card(), GRID)
    assert not taps


@pytest.mark.parametrize("conflict", [("60", 511, 445), ("英雄的道路", 555, 353)])
def test_grid_rejects_conflicting_labels_in_the_confirmation_frame(conflict):
    changed = grid_card()
    changed.hits.append(hit(*conflict))
    runner, taps = replay(changed, grid_card(), grid_card())
    with pytest.raises(Manual):
        combat_nav.select_stage(runner, grid_card(), GRID)
    assert not taps


def test_grid_continuous_motion_never_taps():
    runner, taps = replay(*[grid_card(dx) for dx in (7, -7) * 5])
    with pytest.raises(Manual):
        combat_nav.select_stage(runner, grid_card(-7), GRID)
    assert not taps


@pytest.mark.parametrize("diagnostic", [False, True])
def test_scroll_coordinates_only_appear_in_diagnostic_mode(diagnostic):
    first = "狼王的狩猎"
    target = listing(976)
    runner, taps = replay(listing(412, first), target)
    runner.device.scroll_pc_cards = Mock()
    runner.log = Mock()
    if diagnostic:
        runner.pc_scroll_mode = "auto"
    assert combat_nav._find_card(runner, listing(409, first), NAME) is target
    runner.device.scroll_pc_cards.assert_called_once()
    assert not taps
    assert any(" x=" in call.args[0] for call in runner.log.call_args_list) is diagnostic
