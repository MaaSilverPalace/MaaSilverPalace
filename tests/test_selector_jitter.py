from dataclasses import replace

import pytest

from msa import energy
from msa.flow import Manual
from msa.ledger import Ledger
from msa.vision import View
from tests.test_energy import (
    AUTO,
    android_quantity,
    chooser,
    gate_balance,
    hit,
    mock_runner,
    refill_balance,
)


def shifted(page, label, dx):
    i = next(i for i, h in enumerate(page.hits) if h.text == label)
    x, y = page.hits[i].point
    page.hits[i] = hit(label, x + dx, y)
    return page


@pytest.mark.parametrize("dx", [1, -2, 3, -4, 5])
def test_refill_taps_latest_verified_controls(tmp_path, dx):
    returned = chooser(stock=5)
    returned.hits[3] = hit("80/240", 1050, 40)
    fresh = shifted(replace(returned, hits=list(returned.hits)), "取消", dx)
    runner, clicks = mock_runner(
        gate_balance(20), chooser(), shifted(chooser(), "确认", dx),
        android_quantity(), shifted(android_quantity(), "确认", -dx),
        returned, fresh, *([gate_balance(80)] * 3),
    )
    book = Ledger("offline", lambda *a, **kw: None, tmp_path)
    assert energy.restore(runner, book, "20/240", replace(AUTO, refill=True)) == "80/240"
    assert clicks == [(1097, 41), (782 + dx, 544), (780 - dx, 506), (495 + dx, 544)]


@pytest.mark.parametrize("step", ["cancel", "confirm", "exchange", "stock"])
def test_refill_rejects_persistent_motion_or_changed_stock(tmp_path, step):
    fresh = chooser(stock=5 if step == "stock" else 6)
    if step in ("cancel", "confirm"):
        shifted(fresh, "取消" if step == "cancel" else "确认", 6)
    frames = [chooser(), fresh] * 3
    if step == "exchange":
        frames = [chooser(), fresh] + [android_quantity(), shifted(android_quantity(), "确认", 6)] * 3
    runner, clicks = mock_runner(gate_balance(20), *frames)
    book = Ledger("offline", lambda *a, **kw: None, tmp_path)
    with pytest.raises(Manual):
        energy.restore(runner, book, "20/240", replace(AUTO, refill=True))
    assert clicks == ([(1097, 41), (782, 544)] if step == "exchange" else [(1097, 41)])


def test_recorded_cancel_jitter_does_not_change_inventory(tmp_path):
    def popup(x):
        page = refill_balance(3)
        page.hits[1:3] = [hit("确认", 781, 544), hit("取消", x, 544)]
        page.hits[4:7] = [hit("9", 579, 342), hit("12924", 700, 343), hit("12924", 1176, 39)]
        return page

    runner, clicks = mock_runner(gate_balance(3), popup(496), popup(497), *[gate_balance(63)] * 3)
    book = Ledger("offline", lambda *a, **kw: None, tmp_path)
    assert energy.restore(runner, book, "3/240", replace(AUTO, refill=True)) == "63/240"
    assert clicks == [(1097, 41), (781, 544)]
    assert book.latest("refill")["before"]["held"] == 9


@pytest.mark.parametrize("missing", ["blank", "取消", "确认", "6", "20/240", "selected", "moving"])
def test_wait_for_two_fresh_frames_after_gap(tmp_path, missing):
    gap = chooser()
    if missing == "blank":
        gap = View(gap.size, [])
    elif missing == "selected":
        gap.stabilizer_selected = False
    elif missing == "moving":
        gap = shifted(gap, "确认", -8)
    else:
        gap.hits = [h for h in gap.hits if h.text != missing]
    runner, clicks = mock_runner(
        gate_balance(20), chooser(), gap, chooser(), shifted(chooser(), "确认", 1),
        android_quantity(), View(gap.size, []), android_quantity(), shifted(android_quantity(), "确认", 2),
        *[gate_balance(80)] * 3,
    )
    book = Ledger("offline", lambda *a, **kw: None, tmp_path)
    assert energy.restore(runner, book, "20/240", replace(AUTO, refill=True)) == "80/240"
    assert clicks == [(1097, 41), (783, 544), (782, 506)]


def test_gap_does_not_erase_previous_stock(tmp_path):
    runner, clicks = mock_runner(gate_balance(20), chooser(), View((1280, 720), []), chooser(stock=5))
    with pytest.raises(Manual, match="库存"):
        energy.restore(runner, None, "20/240", replace(AUTO, refill=True))
    assert clicks == [(1097, 41)]
