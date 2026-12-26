"""Synthetic order transitions. No game screenshots or device input."""

from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from msa import orders, pc_orders
from msa.flow import Manual


def card(seed, y, light=0):
    frame = Image.new("RGB", (1280, 720))
    pixels = np.random.default_rng(seed).integers(30, 210, (48, 126, 3), dtype=np.uint8)
    frame.paste(Image.fromarray(pixels + light), (94, y - 24))
    return frame


def test_track_fading_order_through_confirmed_bean_frame():
    original = card(1, 361)
    selected = card(1, 361, 16)
    mix = card(1, 220, 32)
    ticket = (361, 0)
    assert orders.locate_ticket(original, mix, ticket) is None
    assert orders.locate_ticket(original, mix, ticket, selected=selected) == 220
    # No recovery via an unrelated customer or a changed destination.
    assert orders.locate_ticket(original, mix, ticket, selected=card(2, 361)) is None
    assert orders.locate_ticket(original, card(2, 220), ticket, selected=selected) is None


@pytest.mark.parametrize("dx", [-4, 4])
def test_ticket_moves_sideways_while_sliding_up(dx):
    original = card(1, 361)
    mix = Image.new("RGB", original.size)
    mix.paste(original.crop((94, 337, 220, 385)), (94 + dx, 196))
    assert orders.locate_ticket(original, mix, (361, 2)) == 220
    # A portrait and bean requiring opposite corrections are not one ticket.
    mix.paste(original.crop((178, 337, 220, 385)), (178 - dx, 196))
    assert orders.locate_ticket(original, mix, (361, 2)) is None


def recipe_frames():
    original = card(1, 361)
    mix = card(2, 220)
    rng = np.random.default_rng(42)
    for image, y, index, x in ((original, 222, 2, 200), (original, 411, 1, 284), (mix, 222, 0, 368)):
        icon = Image.fromarray(rng.integers(20, 240, (12, 10, 3), dtype=np.uint8)).resize((64, 72))
        image.paste(icon, (orders.COLUMNS[index] - 32, y - 36))
        small = icon.resize((48, 54))
        original.paste(small, (x - 24, 334))
        mix.paste(small, (x - 24, 193))
    return original, mix


def test_recover_by_full_recipe_even_when_portrait_is_hidden():
    original, mix = recipe_frames()
    choice = orders.ticket(original)
    assert choice == (361, 2)
    assert orders.ticket_cup(original, choice, original) == 1
    assert orders.locate_ticket(original, mix, choice, selected=original) is None
    assert orders.reread_recipe(original, choice, mix, 1, selected=original) == [0]
    for x in (200, 284, 368):
        changed = mix.copy()
        changed.paste("black", (x - 24, 193, x + 24, 247))
        assert orders.reread_recipe(original, choice, changed, 1, selected=original) is None


def test_cross_check_uses_selected_frame_only_for_the_same_customer():
    original, mix = recipe_frames()
    selected = original.copy()
    choice = orders.ticket(original)
    for col in range(344, 392, 4):
        original.paste("white", (col, 334, col + 2, 388))
    assert orders.reread_recipe(original, choice, mix, 1, selected=selected) == [0]
    selected.paste("black", (94, 337, 138, 385))
    assert orders.reread_recipe(original, choice, mix, 1, selected=selected) is None


def test_shifted_cup_and_extra_are_not_treated_as_empty_slots():
    original, mix = recipe_frames()
    for image, x, y, dx in ((original, 284, 361, -4), (mix, 368, 220, 4)):
        box = (x - 24, y - 27, x + 24, y + 27)
        icon = image.crop(box)
        image.paste("black", box)
        image.paste(icon, (box[0] + dx, box[1]))
    assert orders.ingredients(original, 361, False, (284,)) == [1]
    assert orders.ticket_extras(mix, 220, 1) == [0]


def test_peak_recovers_original_order_after_multiple_unreadable_frames(monkeypatch):
    original, mix = recipe_frames()
    obscured = mix.copy()
    obscured.paste("black", (344, 193, 392, 247))
    frames = iter([original, original, original, obscured, obscured, obscured, mix, mix])
    taps, submissions, logs = [], [], []
    monkeypatch.setattr(orders, "panel", lambda im: "coffee_beans" if im is original else "coffee_mix")
    monkeypatch.setattr(orders, "ready", lambda _: bool(taps))

    def checked(im, i):
        if im is original:
            return i in [2, 4][:len(taps)]
        return len(taps) == 4 and i == 0

    monkeypatch.setattr(orders, "checked", checked)
    monkeypatch.setattr(orders, "after_step", lambda _: (SimpleNamespace(scene="coffee_score"), None))
    waits = []
    runner = SimpleNamespace(
        wait=waits.append, clock=lambda: sum(waits), log=logs.append, report=lambda _: None,
        device=SimpleNamespace(tap=lambda *pt: taps.append(pt), screenshot=lambda: next(frames)),
        observe=lambda image: SimpleNamespace(scene="coffee_mix", hits=[], guard=False),
    )
    assert orders.serve(runner, lambda *args: submissions.append(args), goal=0, seconds=40) == 1
    assert taps == [(1179, 221), (1057, 411), (1055, 644), (937, 221), (1055, 644)]
    assert submissions == [(1, "木香型、中杯、牛奶", None)]
    assert any("重新确认原单" in message for message in logs)


@pytest.mark.parametrize("outcome", ["confirmed", "expired", "score", "overlay"])
def test_peak_late_feedback_does_not_toggle_twice(monkeypatch, outcome):
    taps, waits = [], []
    monkeypatch.setattr(orders, "panel", lambda _: "coffee_mix")
    monkeypatch.setattr(orders, "ready", lambda _: True)
    monkeypatch.setattr(orders, "checked", lambda t, i: t >= 20 and outcome == "confirmed")
    runner = SimpleNamespace(
        wait=waits.append, clock=lambda: sum(waits), log=lambda _: None,
        device=SimpleNamespace(tap=lambda *pt: taps.append(pt), screenshot=lambda: sum(waits)),
        observe=lambda image: SimpleNamespace(
            scene="coffee_score" if outcome == "score" else "coffee_mix", hits=[], guard=outcome == "overlay",
        ),
    )
    if outcome == "overlay":
        with pytest.raises(Manual, match="弹窗"):
            orders.select_and_wait(runner, (1179, 221), "coffee_mix", 2, peak_end=23)
    else:
        image = orders.select_and_wait(runner, (1179, 221), "coffee_mix", 2, peak_end=23)
        if outcome == "confirmed":
            assert 20 <= image < 23
        else:
            assert image is None
            assert (sum(waits) >= 23) == (outcome == "expired")
    assert taps == [(1179, 221)]


def test_same_bean_on_new_ticket_does_not_hide_the_original_customer():
    original = card(3, 361)
    current = card(3, 220, 6)
    current.paste(original.crop((94, 337, 220, 385)), (94, 337))
    # With two similar rows the original position wins.
    assert orders.locate_ticket(original, current, (361, 1)) == 361
    # A new portrait at the old position is still below the loose match
    # threshold, but the first row is a substantially better match.
    current.paste("black", (98, 343, 108, 379))
    assert orders.locate_ticket(original, current, (361, 1)) == 220


def test_faded_intermediate_portrait_cannot_degrade_to_a_bean_only_match():
    original = card(1, 361)
    original.paste((80, 80, 80), (98, 337, 134, 385))
    original.paste((120, 120, 120), (116, 337, 134, 385))
    selected = original.copy()
    selected.paste((100, 100, 100), (98, 337, 134, 385))
    mix = card(1, 220)
    mix.paste("white", (98, 196, 134, 244))
    assert orders.locate_ticket(original, selected, (361, 0)) == 361
    assert orders.locate_ticket(original, mix, (361, 0), selected=selected) is None


def test_peak_skips_flash_and_fading_syrup_then_uses_latest_row(monkeypatch):
    # A real second order first matched at y=337 with only 81% bean contrast.
    # The bright first row stayed on screen as the new ticket slid up.
    initial = card(1, 337)
    initial.paste((245, 207, 143), (80, 160, 500, 265))
    initial.paste(initial.crop((182, 313, 218, 361)).point(lambda p: p * .81), (182, 313))
    stable = card(1, 341)
    stable.paste((245, 207, 143), (80, 160, 500, 265))
    shifted, latest = card(1, 220), card(1, 222)
    reference = np.asarray(stable.crop((182, 317, 218, 365)))[::2, ::2]
    monkeypatch.setattr(orders, "choices", lambda *_: [reference])
    monkeypatch.setattr(orders, "ticket", lambda im: (positions[id(im)], 0))
    positions = {id(im): y for im, y in [(initial, 337), (stable, 341), (shifted, 220), (latest, 222)]}
    monkeypatch.setattr(orders, "panel", lambda im: "coffee_beans" if im else "")
    monkeypatch.setattr(orders, "ready", lambda _: False)
    monkeypatch.setattr(orders, "checked", lambda *_: False)

    def check(first, *frames):
        queue = iter(frames)
        runner = SimpleNamespace(clock=lambda: 0, wait=lambda _: None,
                                 device=SimpleNamespace(screenshot=lambda: next(queue)))
        return orders.settled_ticket(runner, first, 60)

    assert check(initial, initial, stable, shifted, latest) == (latest, (222, 0))
    assert check(stable, None, shifted, latest)[0] is latest
    assert check(stable, stable)[0] is stable
    assert check(*([initial] * 5)) is None
    assert check(stable, shifted, stable, shifted, stable) is None
    for x in (116, 284):
        changed = shifted.copy()
        changed.paste("white", (x - 18, 196, x + 18, 244))
        positions[id(changed)] = 220
        assert check(shifted, changed, shifted, changed, shifted) is None
    gold = shifted.copy()
    gold.paste((253, 209, 145), (80, 160, 500, 265))
    positions[id(gold)] = 220
    assert check(*([gold] * 5)) is None


@pytest.mark.parametrize("x", [284, 368, 452])
def test_unreadable_option_is_not_a_blank_slot(x):
    image = Image.new("RGB", (1280, 720), (31, 31, 31))
    assert orders.ticket_extras(image, 220, None) == []
    # A detailed icon without a readable reference must not disappear from
    # the recipe, even when the next slot can still be read.
    if x < 452:
        icon = card(4, 220).crop((120, 196, 128, 205)).resize((64, 72))
        image.paste(icon, (905, 186))
        image.paste(icon.resize((48, 54)), (x + 60, 193))
        assert orders.ingredients(image, 220, True, (x + 84,)) == [0]
        assert orders.ticket_extras(image, 220, None) is None
    for col in range(x - 10, x + 10, 4):
        image.paste("white", (col, 200, col + 2, 240))
    assert orders.ticket_extras(image, 220, None) is None


def test_bean_check_can_precede_the_next_button(monkeypatch):
    taps = []
    frames = iter(["checked", "ready"])
    monkeypatch.setattr(orders, "panel", lambda _: "coffee_beans")
    monkeypatch.setattr(orders, "checked", lambda _, index: index == 1)
    monkeypatch.setattr(orders, "ready", lambda frame: frame == "ready")
    runner = SimpleNamespace(
        wait=lambda _: None, clock=lambda: 0,
        device=SimpleNamespace(tap=lambda *point: taps.append(point), screenshot=lambda: next(frames)),
    )
    assert orders.select_and_wait(runner, (1057, 221), "coffee_beans", 1) == "ready"
    assert taps == [(1057, 221)]


@pytest.mark.parametrize("partial,unexpected", [(True, False), (False, True), (False, False)])
def test_android_rechecks_only_an_incomplete_recipe_without_retapping(monkeypatch, partial, unexpected):
    taps, submissions = [], []
    readings = iter([None, None if partial else [0]])
    monkeypatch.setattr(orders, "ticket", lambda _: (361, 1))
    monkeypatch.setattr(orders, "ticket_cup", lambda *_: None)
    monkeypatch.setattr(orders, "locate_ticket", lambda *_, **kw: 220)
    monkeypatch.setattr(orders, "ticket_extras", lambda *_: next(readings))
    monkeypatch.setattr(orders, "panel", lambda n: "coffee_beans" if n < 2 else "coffee_mix")
    monkeypatch.setattr(orders, "ready", bool)
    monkeypatch.setattr(orders, "after_step", lambda _: (SimpleNamespace(scene="coffee_score"), None))

    def checked(n, i):
        if n == 1:
            return i == 1
        return n == 3 and (i == 0 or (unexpected and i == 4))

    monkeypatch.setattr(orders, "checked", checked)
    runner = SimpleNamespace(
        wait=lambda _: None, clock=lambda: 0, log=lambda _: None, report=lambda _: None,
        device=SimpleNamespace(tap=lambda *point: taps.append(point), screenshot=lambda: len(taps)),
    )
    if partial or unexpected:
        with pytest.raises(Manual, match="完整识别|所选材料"):
            orders.serve(runner, lambda *args: submissions.append(args))
        assert not submissions
    else:
        orders.serve(runner, lambda *args: submissions.append(args))
        assert submissions == [(1, "酒香型、牛奶", None)]
    expected = [(1057, 221), (1055, 644)]
    if not partial:
        expected.append((937, 221))
        if not unexpected:
            expected.append((1055, 644))
    assert taps == expected


def test_pc_unreadable_slot_reuses_the_existing_reread(monkeypatch):
    actions = []
    image = Image.new("RGB", (1280, 720))
    readings = iter([None, [4]])
    monkeypatch.setattr(orders, "ticket_cup", lambda *_: None)
    monkeypatch.setattr(orders, "locate_ticket", lambda *_, **kw: 220)
    monkeypatch.setattr(orders, "ticket_extras", lambda *_: next(readings))
    monkeypatch.setattr(pc_orders, "confirm", lambda *_: None)
    monkeypatch.setattr(pc_orders, "read", lambda _: (image, image, "coffee_mix"))

    def select(_, i, panel):
        actions.append(i)
        return image, image

    monkeypatch.setattr(pc_orders, "select", select)
    assert pc_orders.prepare_ticket(SimpleNamespace(wait=lambda _: None), image, (361, 2)) == (
        "木香型、馥郁榛果", False,
    )
    assert actions == [2, None, 4]
