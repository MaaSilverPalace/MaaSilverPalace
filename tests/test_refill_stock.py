"""PC refill replay with an isolated digit missed by whole-screen OCR."""

from dataclasses import replace
from unittest.mock import Mock

import pytest
from PIL import Image

from msa import energy, vision_fields
from msa.flow import Manual
from msa.ledger import Ledger
from msa.practice import Practice
from tests.test_pc_adaptation import quantity, refill, replay, stage
from tests.test_pc_layout import hit


def selector(digits=("5", "5"), *, weak=None, neighbor=None, shift=0, have=27):
    view = refill(have, 5, 13269)
    view.hits = [h for h in view.hits if h.point != (592, 345) and h.text != "确认"]
    view.hits.append(hit("确认", 754 + shift, 508))
    if weak:
        view.hits.append(replace(hit(weak, 592, 345), score=.726))
    image = Image.new("L", view.size)
    if neighbor:
        image.putpixel((592 + neighbor, 346), 230)
    readings = dict(zip(((577, 339, 30, 17), (580, 338, 24, 18)), digits, strict=True))

    def read_lines(box, threshold):
        return [replace(hit(d, 592, 346), score=.996) for d in readings[box].split()]

    vision_fields.recover_refill_stock(view, image, read_lines)
    return view


def setup_run(tmp_path, *frames):
    runner, taps = replay(stage(27), *frames)
    runner.battle_name, runner.battle_tier = "实战锻炼", "三阶"
    runner.battle_budget, runner.stabilizer_used = 100, 0
    return runner, taps, Ledger(runner.serial, Mock(), tmp_path)


def test_refill_recovers_after_gap_and_submits_latest_once(tmp_path):
    exchange = quantity(27, 5)
    receipt = selector(("4", "4"), have=87)
    runner, taps, book = setup_run(
        tmp_path, selector(), selector(("", "")), selector(weak="5"), selector(shift=2),
        exchange, exchange, receipt, receipt, *[stage(87)] * 3,
    )
    assert energy.restore(runner, book, "27/240", Practice(refill=True, mode="party")) == "87/240"
    assert taps == [(1159, 41), (756, 508), (754, 479), (525, 508)]
    assert book.latest("refill")["after"] == {"held": 4, "crystals": 13269, "have": "87/240"}


@pytest.mark.parametrize("kwargs", [
    {"neighbor": -9}, {"neighbor": 9}, {"weak": "6"}, {"digits": ("5", "6")},
    {"digits": ("15", "15")}, {"digits": ("5 5", "5")}, {"digits": ("5", "")},
])
def test_ambiguous_or_occluded_stock_never_confirms(tmp_path, kwargs):
    blocked = selector(**kwargs)
    runner, taps, book = setup_run(tmp_path, selector(), *[blocked] * 5)
    with pytest.raises(Manual, match="库存"):
        energy.restore(runner, book, "27/240", Practice(refill=True, mode="party"))
    assert taps == [(1159, 41)]
    assert not book.latest("refill")
