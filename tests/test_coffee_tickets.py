"""Cup, ticket, ingredient checks and timing of the preparation steps."""

from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from msa import coffee, orders
from msa.flow import Manual
from msa.viewport import BASE
from msa.vision import Hit, View
from tests.coffee_replay import h


def test_timed_heat_requires_both_markers_and_correct_scene_geometry():
    f = View(BASE, [h("火候控制", 1085, 682), h("精确火候", 994, 289)])
    assert f.scene == "coffee_heat" and orders.heat_target(f) == 289
    f.hits.append(h("精确火候", 994, 503))
    assert orders.heat_target(f) is None
    f.hits = f.hits[1:]
    assert orders.heat_target(f) is None
    f = View((700, 500), [h("火候控制", 1085, 682), h("精确火候", 994, 289)])
    assert orders.heat_target(f) is None


def test_clock_is_scoped_to_header_and_rejects_ambiguous_or_unbounded_time():
    first = View(BASE, [h("4:59", 638, 32), h("0:20", 166, 294)])
    assert coffee.round_seconds(first) == 299
    first.hits.append(h("4:39", 638, 32))
    assert coffee.round_seconds(first) is None
    assert coffee.round_seconds(View(BASE, [h("5:58", 636, 32)])) is None
    assert coffee.round_seconds(View(BASE, [h("0:14", 639, 32)]), minimum=1) == 14
    assert coffee.round_seconds(View(BASE, [h("0:36+4s", 689, 32)])) == 36
    assert coffee.round_seconds(View(BASE, [h("0.34", 639, 33)])) == 34
    assert coffee.round_seconds(View(BASE, [h("0.26", 639, 33)]), minimum=1) == 26
    faded = Hit("0.26", (600, 15, 78, 36), .868)
    assert coffee.round_seconds(View(BASE, [faded]), minimum=1) == 26
    assert coffee.round_seconds(View(BASE, [h("0.26", 432, 33)]), minimum=1) is None
    assert coffee.round_seconds(View(BASE, [h("0:36+9s", 689, 32)])) is None


def test_next_button_requires_text_contrast_during_fade():
    image = Image.new("RGB", BASE, (42, 42, 42))
    assert not orders.ready(image)
    for x in range(1030, 1076, 9):
        image.paste((165, 165, 165), (x, 640, x + 2, 648))
    assert orders.ready(image)
    image.paste("white", (1025, 634, 1082, 655))
    assert not orders.ready(image)


def test_cup_reuses_original_ticket_with_unobscured_reference(monkeypatch):
    original, selected = object(), object()
    reads = []

    def cups(image, y, is_mix, slots, reference=None):
        reads.append((image, y, is_mix, slots, reference))
        return [1] if reference is selected else []

    monkeypatch.setattr(orders, "ingredients", cups)
    assert orders.ticket_cup(original, (361, 1), selected) == 1
    assert reads == [(original, 361, False, (284,), ref) for ref in (None, selected)]


def test_faded_cup_uses_only_the_relocated_ticket(monkeypatch):
    original, selected = object(), object()
    monkeypatch.setattr(orders, "ingredients", lambda image, y, *_: [2] if image is selected and y == 220 else [])
    monkeypatch.setattr(orders, "locate_ticket", lambda *_: 220)
    assert orders.ticket_cup(original, (361, 1), selected) == 2


@pytest.mark.parametrize("cup,extras,points,description", [
    (None, [], [], "酒香型"),
    (None, [4], [(1057, 411)], "酒香型、馥郁榛果"),
    (None, [0, 3], [(937, 221), (937, 411)], "酒香型、牛奶、经典香草"),
    (0, [], [], "酒香型、小杯"),
    (1, [6], [(937, 580)], "酒香型、中杯、雪顶"),
    (2, [1], [(1057, 221)], "酒香型、大杯、冰块"),
])
def test_only_tap_requested_options(monkeypatch, cup, extras, points, description):
    taps, submissions, reports = [], [], []
    beans = [(1057, 221)]
    if cup is not None:
        beans.append((orders.COLUMNS[cup], 411))
    advance = (1055, 644)

    def read_icons(im, y, is_mix, slots, reference=None):
        if is_mix:
            assert slots == ((284, 368, 452) if cup is None else (368, 452))
            return extras
        assert slots == (284,)
        return [] if cup is None else [cup]

    def chosen(frame, index):
        if frame <= len(beans):
            return (frame >= 1 and index == 1) or (frame == 2 and index == cup + 3)
        return index in extras[:frame - len(beans) - 1]

    monkeypatch.setattr(orders, "ticket", lambda _: (221, 1))
    monkeypatch.setattr(orders, "locate_ticket", lambda *_, **kw: 221)
    monkeypatch.setattr(orders, "ingredients", read_icons)
    monkeypatch.setattr(orders, "slot_occupied", lambda *_: False)
    monkeypatch.setattr(orders, "panel", lambda frame: "coffee_beans" if frame <= len(beans) else "coffee_mix")
    monkeypatch.setattr(orders, "checked", chosen)
    monkeypatch.setattr(orders, "ready", bool)
    monkeypatch.setattr(orders, "after_step", lambda _: (SimpleNamespace(scene="coffee_score"), None))
    runner = SimpleNamespace(
        wait=lambda _: None, clock=lambda: 0, log=lambda _: None, report=reports.append,
        device=SimpleNamespace(screenshot=lambda: len(taps), tap=lambda *pt: taps.append(pt)),
    )
    orders.serve(runner, lambda *args: submissions.append(args))
    assert taps == [*beans, advance, *points, advance]
    assert submissions == [(1, description, None)]
    assert ("杯" in reports[0].amount) == (cup is not None)


def test_relocate_same_customer_after_shift_with_a_tinted_bean_tile():
    # A second-row ticket becomes the first while the cup is being selected.
    before = Image.new("RGB", BASE)
    rng = np.random.default_rng(22)
    card = Image.fromarray(rng.integers(45, 255, (48, 126, 3), dtype=np.uint8))
    before.paste(card, (94, 337))
    current = Image.new("RGB", BASE)
    current.paste(card.point(lambda p: p - 10), (94, 196))
    ticket = (361, 1)
    assert orders.locate_ticket(before, current, ticket) == 220
    # A different visitor with the same bean is not a match for this fallback.
    current.paste("black", (94, 196, 138, 244))
    assert orders.locate_ticket(before, current, ticket) is None
    before.paste(card, (94, 196))
    current = Image.new("RGB", BASE)
    current.paste(card, (94, 337))
    assert orders.locate_ticket(before, current, (220, 1)) is None


def test_order_transition_polls_locally_without_repeating_full_ocr(monkeypatch):
    frames = iter(["coffee_mix"] * 7 + ["coffee_beans"])
    reads = []
    monkeypatch.setattr(orders, "panel", lambda image: image)
    monkeypatch.setattr(orders, "ready", lambda _: False)
    monkeypatch.setattr(orders, "foam_offset", lambda _: None)
    runner = SimpleNamespace(
        wait=lambda _: None, device=SimpleNamespace(screenshot=lambda: next(frames)),
        observe=lambda image: reads.append(image) or SimpleNamespace(scene=image),
    )
    _, result = orders.after_step(runner)
    assert result == "coffee_beans"
    assert reads == ["coffee_mix", "coffee_mix", "coffee_beans"]


@pytest.mark.parametrize("lag", [0, 2, 8, 14])
def test_timed_selection_waits_for_checkmark_and_never_repeats_input(monkeypatch, lag):
    taps, waits = [], []
    pending, confirmed = object(), object()
    frames = iter([pending] * lag + [confirmed])
    monkeypatch.setattr(orders, "panel", lambda frame: "coffee_beans")
    monkeypatch.setattr(orders, "checked", lambda frame, index: frame is confirmed and index == 3)
    monkeypatch.setattr(orders, "ready", lambda frame: True)
    runner = SimpleNamespace(
        device=SimpleNamespace(tap=lambda *p: taps.append(p), screenshot=lambda: next(frames)),
        wait=waits.append, clock=lambda: sum(waits) + max(0, len(waits) - 1) * .1,
    )
    if lag < 14:
        assert orders.select_and_wait(runner, (937, 411), "coffee_beans", 3) is confirmed
        assert sum(waits) == pytest.approx(.025 + .025 * lag)
    else:
        with pytest.raises(Manual, match="未重复点击"):
            orders.select_and_wait(runner, (937, 411), "coffee_beans", 3)
    assert taps == [(937, 411)]


def test_heat_transition_does_not_reuse_old_controls(monkeypatch):
    waits = []
    frames = iter(["coffee_heat", "coffee_heat", "coffee_beans"])
    monkeypatch.setattr(orders, "panel", lambda image: image)
    monkeypatch.setattr(orders, "ready", lambda image: False)
    runner = SimpleNamespace(
        wait=waits.append, device=SimpleNamespace(screenshot=lambda: next(frames)),
        observe=lambda image: SimpleNamespace(scene=image),
    )
    assert orders.after_step(runner)[0].scene == "coffee_heat"
    view, image = orders.after_step(runner, heated=True)
    assert view.scene == image == "coffee_beans"
    assert sum(waits) < 1


def test_milk_requires_pitcher_gauge_and_arrow_before_each_tap():
    a = np.zeros((720, 1280, 3), dtype=np.uint8)
    a[230:317, 910] = (170, 130, 80)
    a[270:277, 889:899] = (255, 252, 230)
    assert orders.foam_offset(Image.fromarray(a)) is None
    for x, y, red in [(1026,575,227), (1093,608,61), (1123,581,193),
                      (1070,555,139), (1072,537,223)]:
        a[y:y+10, x:x+10, 0] = red
    aligned = Image.fromarray(a.copy())
    assert orders.foam_offset(aligned) == 0
    a[270:277, 889:899] = 0
    assert orders.foam_offset(Image.fromarray(a)) is None
    a[335:342, 889:899] = (255, 252, 230)
    off = Image.fromarray(a)
    assert orders.foam_offset(off) == 65
    frames = iter([off, aligned, aligned, *[Image.new("RGB", BASE)] * 7])
    taps = []
    runner = SimpleNamespace(
        wait=lambda _: None, clock=lambda: 0, log=lambda _: None, observe=lambda: "end",
        device=SimpleNamespace(screenshot=lambda: next(frames), tap=lambda *pt: taps.append(pt)),
    )
    assert orders.froth(runner) == ("end", None)
    assert taps == [(1083, 585)]


def test_failure_is_not_a_claim_or_generic_reward():
    view = View(BASE, [h("营业失败", 640, 156), h("经营评分", 556, 230),
                       h("营业失败，确认后退出", 639, 465), h("退出", 427, 664),
                       h("重新挑战", 851, 663), h("获得道具", 639, 267)])
    assert view.scene == "coffee_failed"
    with pytest.raises(Manual):
        coffee.settlement(view, 15, claim=True)


def test_clipped_topping_and_syrup_are_distinct_choices():
    frame = Image.new("RGB", BASE)
    rng = np.random.default_rng(77)
    topping = Image.fromarray(rng.integers(0, 255, (12, 10, 3), dtype=np.uint8)).resize(
        (64, 72)
    )
    frame.paste(topping, (905, 564))
    frame.paste("black", (900, 613, 980, 642))
    frame.paste(topping.resize((48, 54)), (428, 194))
    assert orders.ingredients(frame, 221, True) == [6]
    assert not orders.checked(frame, 6)
    frame.paste("white", (966, 560, 976, 570))
    assert orders.checked(frame, 6)
    frame.paste("black", (905, 564, 969, 635))
    assert 6 not in orders.ingredients(frame, 221, True)
    assert orders.ticket_extras(frame, 221, None) is None
    for x, color in zip(
        orders.COLUMNS, [(50, 133, 215), (230, 189, 39), (205, 59, 14)]
    ):
        frame.paste(color, (x - 9, 392, x + 9, 430))
    frame.paste((220, 175, 35), (360, 207, 376, 236))
    assert orders.syrup(np.asarray(frame, np.int16), 368, 221) == 4
    assert orders.syrup(np.asarray(frame, np.int16), 284, 221) is None


def test_faded_vanilla_does_not_hide_caramel_on_a_moving_ticket():
    source = np.zeros((720, 1280, 3), dtype=np.int16)
    source[229:251, 362:374] = (186, 75, 38)
    source[399:408, 931:936] = (143, 186, 223)  # Only 45 blue pixels in this frame.
    source[399:421, 1051:1063] = (210, 158, 42)
    source[399:421, 1173:1185] = (195, 71, 37)
    assert orders.syrup(source, 368, 241) == 5
    source[229:251, 362:374] = (143, 186, 223)
    assert orders.syrup(source, 368, 241) is None


@pytest.mark.parametrize("direction", [-1, 1])
def test_moving_bottle_does_not_switch_to_a_similar_syrup(direction):
    frame = Image.new("RGB", BASE, (31, 31, 31))
    for x, color in zip(orders.COLUMNS, [(50, 133, 215), (230, 189, 39), (205, 85, 14)]):
        # The neighbouring bottle's silhouette aligns before its colour does.
        if x == orders.COLUMNS[2]:
            x += 5 * direction
        frame.paste((180, 180, 180), (x - 17, 381, x + 17, 441))
        frame.paste(color, (x - 8, 392, x + 8, 430))
    x = orders.COLUMNS[1]
    ref = (x - 32, 375, x + 32, 447)
    bottle = frame.crop(ref).resize((48, 54))
    for offset in (6, 4, 2, 0):
        frame.paste(bottle, (260 + offset * direction, 194))
        assert orders.ticket_extras(frame, 221, None) == [4]

    # Colour alone must not authorize a different or obscured bottle.
    frame.paste(bottle, (260 + 6 * direction, 194))
    frame.paste((31, 31, 31), ref)
    frame.paste((230, 189, 39), (x - 8, 392, x + 8, 430))
    assert orders.ticket_extras(frame, 221, None) is None
