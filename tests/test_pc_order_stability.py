"""Fast PC order replays. No game or system input."""

from unittest.mock import Mock

import pytest
from PIL import Image

from msa import orders, pc_orders
from msa.flow import Manual
from msa.ui_stability import reset_observations
from tests.test_pc_adaptation import replay


def milk_replay(monkeypatch, offsets, *, read_time=.04, wide=False):
    """Feed timed gauge observations, then return to the counter."""
    runner, taps = replay()
    remaining = iter(offsets)
    active = []

    def sample(_):
        runner.wait(read_time)
        value = next(remaining, "end")
        active.append(value)
        return (False, None, "coffee_beans") if value == "end" else (value, None, "")

    monkeypatch.setattr(pc_orders, "read", sample)
    monkeypatch.setattr(pc_orders, "wide_field", lambda _: True if wide else None)
    monkeypatch.setattr(pc_orders, "foam_offset", lambda value: value)
    monkeypatch.setattr(pc_orders, "ready", bool)
    runner.device.coffee_space = lambda: taps.append(active[-1])
    assert pc_orders.after_submit(runner, milk=True)[2] == "coffee_beans"
    return taps


@pytest.mark.parametrize("sign", [-1, 1])
def test_pc_milk_only_hits_incoming_arrow_then_ignores_success_flash(monkeypatch, sign):
    # PC recording: a departing first sample can already be inside the band.
    path = [10, 24, 39, 51, 41, 30, 18, 9, 9, 9, 8, 9]
    assert milk_replay(monkeypatch, [sign * v for v in path]) == [sign * 30]


def test_pc_milk_needs_a_new_pass_to_press_again(monkeypatch):
    assert milk_replay(monkeypatch, [38, 23, None, 18, 9, -37, -24, -12]) == [23, -24]


@pytest.mark.parametrize("sign", [-1, 1])
def test_wide_milk_leads_a_slow_capture_only_on_verified_motion(monkeypatch, sign):
    path = [sign * n for n in (61, 38, 20, 8, 8, -11, -27, -58, -36, -20)]
    assert milk_replay(monkeypatch, path, read_time=.08, wide=True) == [sign * 38, -sign * 36]
    assert milk_replay(monkeypatch, path, read_time=.08) == [sign * 20, -sign * 20]


@pytest.mark.parametrize("sign", [-1, 1])
def test_wide_milk_short_return_swing_and_same_side_coast(monkeypatch, sign):
    # Live sequence at ~100 ms intervals. The next swing peaked at -43
    # then decayed, leaving the former 45 px threshold unmet for 5.75 s.
    def presses(path):
        offsets = [sign * x if x is not None else None for x in path]
        return milk_replay(monkeypatch, offsets, read_time=.09, wide=True)

    assert presses([42, 48, 48, 42, 33, 20, None, -42, -43, -40, -33, -23, -14, -6, 4]) == [
        sign * 20, -sign * 14,
    ]
    assert presses([65, 40, None, 38, 20, 12, 3, -12]) == [sign * 40]


def test_wide_milk_never_extrapolates_a_gap_or_stale_frame(monkeypatch):
    assert milk_replay(monkeypatch, [64, None, 39, 39, 41, 60], read_time=.08, wide=True) == []
    assert milk_replay(monkeypatch, [67, 41, 19, 0], read_time=.17, wide=True) == []


def test_pc_milk_reacquires_motion_after_blank_without_reusing_old_sample(monkeypatch):
    assert milk_replay(monkeypatch, [32, None, 16, 24, None, -34, -22, -9, None]) == [-22]


@pytest.mark.parametrize("path", [
    [2, 1, 2, 1, 0, -2, -1, 1, 2],
    [40, None, 14, None, 6, None, -2, None, 4],
    [-83, -9, 7, 19, 43, 16, 25, 36],
])
def test_pc_milk_never_hits_frozen_lost_or_jumping_arrow(monkeypatch, path):
    assert milk_replay(monkeypatch, path) == []


def ticket(y=222, bean=1, bottle=60, patron=10):
    frame = Image.new("RGB", (1280, 720))
    frame.paste((patron,) * 3, (98, y - 24, 134, y + 24))
    frame.paste((bottle,) * 3, (350, y - 24, 386, y + 24))
    frame.info["ticket"] = (y, bean)
    return frame, frame, "coffee_beans"


def setup_ticket(monkeypatch, frames):
    runner, taps = replay()
    monkeypatch.setattr(orders, "ticket", lambda im: im.info["ticket"])
    monkeypatch.setattr(pc_orders, "read", Mock(side_effect=frames))
    return runner, taps


def test_pc_order_uses_latest_customer_after_gap_and_slide(monkeypatch):
    last = ticket(209)
    runner, taps = setup_ticket(monkeypatch, [(None, None, ""), ticket(227), ticket(211), last])
    image, choice = pc_orders._next_ticket(runner, ticket(), 1)
    assert image is last[1] and choice == (209, 1)
    assert not taps


@pytest.mark.parametrize("different", [ticket(240), ticket(bean=0), ticket(patron=90), ticket(bottle=120)])
def test_pc_moving_or_changed_ticket_does_not_start_a_drink(monkeypatch, different):
    runner, taps = setup_ticket(monkeypatch, [different, ticket()] * 2)
    assert pc_orders._next_ticket(runner, ticket(), 1) is None
    assert not taps


def test_pc_does_not_start_a_drink_after_panel_change(monkeypatch):
    runner, taps = setup_ticket(monkeypatch, [(None, None, "coffee_mix")])
    with pytest.raises(Manual, match="已离开"):
        pc_orders._next_ticket(runner, ticket(), 1)
    assert not taps


def confirmation(monkeypatch, frames):
    runner, taps = replay()
    runner.device.coffee_space = Mock()
    monkeypatch.setattr(orders, "panel", lambda icons: "coffee_mix")
    monkeypatch.setattr(orders, "checked", lambda icons, i: i in icons)
    monkeypatch.setattr(pc_orders, "ready", bool)
    monkeypatch.setattr(pc_orders, "read", Mock(side_effect=frames))
    return runner, taps


def test_pc_ingredient_confirmation_waits_through_blank_and_disabled_button(monkeypatch):
    ok = (True, {0, 4}, "coffee_mix")
    runner, taps = confirmation(monkeypatch, [
        (False, None, ""), ok, (False, {0, 4}, "coffee_mix"), ok, ok,
    ])
    pc_orders.confirm(runner, True, {0, 4}, "coffee_mix", [0, 4])
    assert pc_orders.read.call_count == 5 and not taps
    runner.device.coffee_space.assert_not_called()


@pytest.mark.parametrize("other", [
    (True, {0, 2}, "coffee_mix"), (True, {0, 4}, "coffee_beans"),
    (True, {0}, "coffee_mix"), (False, None, ""),
])
def test_pc_unconfirmed_ingredients_never_submit(monkeypatch, other):
    runner, taps = confirmation(monkeypatch, [other, (True, {0, 4}, "coffee_mix")] * 3)
    with pytest.raises(Manual):
        pc_orders.confirm(runner, True, {0, 4}, "coffee_mix", [0, 4])
    assert not taps
    runner.device.coffee_space.assert_not_called()


@pytest.mark.parametrize("scene,seconds,expected", [
    ("coffee_score", 12, 0), ("unknown", 6, 0), ("coffee_mix", 6, None),
    ("coffee_exit", 6, None), ("unknown", 42, None), ("ready", 6, 0),
])
def test_pc_order_interrupted_during_mix_drops_expired_submission(monkeypatch, scene, seconds, expected):
    runner, taps = replay()
    runner.device.coffee_space = Mock()
    runner.observe = Mock(return_value=Mock(scene=scene))
    monkeypatch.setattr(pc_orders, "read", Mock(return_value=ticket()))
    monkeypatch.setattr(pc_orders, "_next_ticket", Mock(return_value=(None, (222, 1))))

    def interrupted(*_):
        reset_observations()
        runner.wait(7.3)
        if scene == "ready":
            return "木香型", False
        raise Manual("未连续确认所选材料")

    monkeypatch.setattr(pc_orders, "prepare_ticket", interrupted)
    submitted = Mock()
    if expected is None:
        with pytest.raises(Manual, match="未连续确认"):
            pc_orders.serve(runner, submitted, 0, seconds=seconds)
    else:
        assert pc_orders.serve(runner, submitted, 0, seconds=seconds) == expected
    submitted.assert_not_called()
    runner.device.coffee_space.assert_not_called()
    assert not taps


def counter():
    image = Image.new("RGB", (1280, 720))
    for x, y in ((984, 109), (976, 259), (1004, 228), (1197, 229), (1198, 379)):
        image.paste((220,) * 3, (x - 13, y - 5, x + 13, y + 5))
    return image, None, "coffee_beans"


def test_counter_requires_common_slide_and_disallows_global_dimming():
    import numpy as np

    labels = pc_orders._bean_labels(counter()[0])
    shifted = np.roll(labels, 3, axis=2)
    shifted[3] -= 38  # cursor tint on one product only
    assert pc_orders._same_counter(labels, shifted)
    shifted[2] = labels[2]
    assert not pc_orders._same_counter(labels, shifted)
    assert not pc_orders._same_counter(labels, labels * .6)
    assert not pc_orders._same_counter(labels, np.roll(labels, 8, axis=2))
    assert not pc_orders._same_counter(labels, labels - 25)
    assert not pc_orders._same_counter(labels, labels * 0)


def test_peak_only_reuses_verified_labels_and_reads_current_digits(monkeypatch):
    runner = Mock()
    runner.observe.return_value.scene = "coffee_beans"
    monkeypatch.setattr(orders, "revenue", Mock(side_effect=[120, 240]))
    monkeypatch.setattr(pc_orders, "peak_seconds", Mock(return_value=42))
    monkeypatch.setattr(pc_orders, "_read_clock", Mock(return_value=40))
    first, later = counter(), counter()
    sales, seconds, reference = pc_orders._sale(runner, first, None, 0, 0, True)
    assert (sales, seconds) == (120, 42) and reference is not None
    result = pc_orders._sale(runner, later, reference, sales, 0, True)
    assert result[:2] == (240, 40)
    runner.observe.assert_called_once_with(image=first[0])
    pc_orders._read_clock.assert_called_once_with(later[0], runner.vision)
    assert orders.revenue.call_args.args[0] is later[0]


@pytest.mark.parametrize("pages,total", [
    (["unknown", "unknown", "coffee_beans"], 25050),
    (["unknown", "unknown", "unknown"], None),
    (["coffee_score"], None),
])
def test_sale_transition_rereads_without_submitting_twice(monkeypatch, pages, total):
    runner, taps = replay()
    runner.device.coffee_space = Mock()
    runner.observe = Mock(side_effect=[Mock(scene=name) for name in pages])
    menu, blank = counter(), (Image.new("RGB", (1280, 720)), None, "")
    frames = [menu if name == "coffee_beans" else blank for name in pages]
    monkeypatch.setattr(pc_orders, "read", Mock(side_effect=[menu, *frames[1:]]))
    monkeypatch.setattr(pc_orders, "_next_ticket", Mock(return_value=(menu[0], (220, 0))))
    monkeypatch.setattr(pc_orders, "prepare_ticket", Mock(return_value=("果香型", False)))
    monkeypatch.setattr(pc_orders, "after_submit", Mock(return_value=frames[0]))
    monkeypatch.setattr(pc_orders, "peak_seconds", Mock(return_value=30))
    monkeypatch.setattr(orders, "revenue", Mock(return_value=total))
    submitted = Mock()
    assert pc_orders.serve(runner, submitted, 0, seconds=45) == 1
    submitted.assert_called_once_with(1, "果香型", total)
    runner.device.coffee_space.assert_called_once_with()
    assert runner.observe.call_count == len(pages) and not taps


@pytest.mark.parametrize("change", [
    "label", "panel", "missing", "stalled", "clock", "ready", "ordinary", "previous_miss",
])
def test_peak_uses_full_observation_on_change_or_uncertainty(monkeypatch, change):
    runner = Mock()
    runner.observe.side_effect = Manual("弹窗")
    reference = pc_orders._bean_labels(counter()[0])
    frame = counter()
    if change == "label":
        frame[0].paste((0, 0, 0), (1168, 370, 1224, 389))
    if change == "panel":
        frame = frame[0], None, "coffee_mix"
    monkeypatch.setattr(orders, "revenue", Mock(return_value={"missing": None, "stalled": 120}.get(change, 240)))
    monkeypatch.setattr(pc_orders, "_read_clock", Mock(return_value=None if change == "clock" else 35))
    monkeypatch.setattr(pc_orders, "ready", Mock(return_value=change == "ready"))
    with pytest.raises(Manual, match="弹窗"):
        pc_orders._sale(runner, frame, reference, 120, int(change == "previous_miss"), change != "ordinary")
    runner.observe.assert_called_once_with(image=frame[0])
    runner.device.tap.assert_not_called()
    runner.device.coffee_space.assert_not_called()
