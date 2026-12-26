"""PC catalogue movement, ordinary reward settlement and same-stage returns."""

from unittest.mock import Mock

import pytest
from PIL import Image

from msa import combat, combat_nav, pc_hud, screens
from msa.flow import Manual
from msa.ledger import Ledger
from msa.practice import Practice
from tests.test_pc_adaptation import replay, stage
from tests.test_pc_layout import city, hit, page, training
from tests.test_pc_settlement import pc_offer


NAME = "逃犯的计谋"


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
