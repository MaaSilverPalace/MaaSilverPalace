"""Synthetic resource popup and energy receipt sequences on both clients."""

from dataclasses import replace

import pytest

from msa import energy, energy_clock, leisure, screens
from msa.flow import Manual
from msa.vision import View
from tests.pipeline_daily_replay import _make_runner
from tests.test_energy import chooser, clock_popup, gate_balance, hit, mock_runner
from tests.test_leisure import city, popup


def moved(view, label, dx):
    return replace(view, hits=[
        replace(t, box=(t.box[0] + dx, *t.box[1:])) if t.text == label else t for t in view.hits
    ])


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("case", ["missing", "animation", "moving", "charge", "amount", "amount_in_motion"])
def test_refill_receipt_closes_once_on_a_fresh_pair(pc, case):
    y = 660 if pc else 664
    first = View(screens.BASE, [
        hit("已获得", 640, 156 if pc else 194), hit("60", 640, 438 if pc else 465),
        hit("点击空白区域关闭", 640, y),
    ], pc=pc)
    gap = replace(first, hits=first.hits[:-1])
    if case == "animation":
        gap = replace(first, transition=True)
    elif case == "charge":
        gap.hits.append(hit("购买", 640, 388))
    elif case in ("amount", "amount_in_motion"):
        gap.hits[1] = replace(gap.hits[1], text="600")
        gap.transition = case == "amount_in_motion"
    shifted = moved(first, "点击空白区域关闭", 9)
    latest = moved(first, "点击空白区域关闭", 12)
    frames = [gap, shifted, latest] if case != "moving" else [shifted, first] * 3
    runner, taps = mock_runner(*frames)
    runner.refill_result_pending = True
    if case in ("missing", "animation"):
        energy.dismiss_refill_result(runner, first)
        assert not runner.refill_result_pending
        with pytest.raises(Manual):
            energy.dismiss_refill_result(runner, latest)
        assert taps == [(652, y)]
    else:
        with pytest.raises(Manual):
            energy.dismiss_refill_result(runner, first)
        assert runner.refill_result_pending and not taps


@pytest.mark.parametrize("transition", [False, True])
def test_missing_confirm_does_not_hide_changed_stabilizer_stock(transition):
    gap = replace(chooser(stock=5), transition=transition)
    gap.hits = [h for h in gap.hits if h.text != "确认"]
    runner, taps = mock_runner(gap, chooser(), chooser())
    with pytest.raises(Manual, match="库存"):
        energy._selector_pair(runner, chooser())
    assert not taps


@pytest.mark.parametrize("change", ["gap", "tick", "conflict", "decrease"])
def test_refill_rechecks_the_stage_after_a_gap_before_opening_the_selector(change):
    page = gate_balance(20)
    missing = replace(page, refill_plus=None)
    fresh = gate_balance(21 if change == "tick" else 20)
    if change == "conflict":
        missing = replace(missing, hits=[*missing.hits, hit("21/240", 1054, 39)])
    elif change == "decrease":
        missing = replace(gate_balance(19), refill_plus=None)
    latest = replace(fresh)
    runner, taps = mock_runner(missing, fresh, latest)
    if change in ("conflict", "decrease"):
        with pytest.raises(Manual):
            energy._refill_stage(runner, "20/240")
    else:
        result, have = energy._refill_stage(runner, "20/240")
        assert result is latest and have == screens.energy(latest)
    assert not taps


def test_energy_icon_and_cancel_reacquire_after_a_gap():
    page = gate_balance(13)
    refill = clock_popup()
    runner, taps = mock_runner(
        page, replace(page, refill_plus=None), page, page, refill,
        replace(refill, hits=[h for h in refill.hits if h.text != "取消"]),
        moved(refill, "取消", 6), moved(refill, "取消", 8), page,
    )
    assert "22:41:26" in energy_clock.read_clock(runner)
    assert taps == [(1097, 41), (504, 544)]


@pytest.mark.parametrize("case", ["tick", "lower", "jump", "platform"])
def test_leisure_retains_balance_and_platform_across_a_gap(case):
    first = city(247)
    next_page = city({"lower": 246, "jump": 250}.get(case, 248))
    if case == "platform":
        next_page.pc = True
    runner, device, _, _ = _make_runner([
        first, View(screens.BASE, []), next_page, next_page, popup(), popup(), city(248)
    ])
    if case == "tick":
        assert "248/300" in leisure.read_clock(runner)
        assert device.inputs == [(973, 40), (496, 544)]
    else:
        with pytest.raises(Manual):
            leisure.read_clock(runner)
        assert not device.inputs
