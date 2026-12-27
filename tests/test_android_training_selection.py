"""Offline replay of the Android 手法积累 grid at 1280 × 720."""

from dataclasses import replace
from unittest.mock import Mock

import pytest
from PIL import Image

from msa import combat_cards, training_grid
from msa.flow import Manual
from msa.vision import Hit, Vision
from tests.combat_replay import Replay, panel

NAME = "亡者的谕示"


def grid(dx=0, dy=0, *, title=NAME, price="30", button="前往", energy=68, extra=()):
    # The card directly above the target also costs 30 and has its own button.
    card = ((title, 538, 357), (price, 475, 470), (button, 565, 470))
    return panel(
        ("待办事项", 155, 31), ("历练", 144, 52),
        ("日常筹备", 137, 267, "daily"), ("手法积累", 133, 509, "technique"),
        (f"{energy}/240+", 1007, 39),
        ("英雄的道路", 538, 185), ("30", 475, 298), ("前往", 565, 298),
        *((text, x + dx, y + dy) for text, x, y in card if text),
        *extra,
    )


def select(first, *frames):
    device = Replay(*frames)
    wait_for = Mock()
    result = combat_cards.select_stage(device.runner(), first, NAME, wait_for=wait_for)
    wait_for.assert_called_once()
    assert result is wait_for.return_value
    return device.actions


@pytest.mark.parametrize("missing", ["title", "price", "button"])
def test_missing_field_requires_a_fresh_pair_even_when_energy_regenerates(missing):
    actions = select(grid(), grid(**{missing: None}), grid(-2, 1), grid(3, -2, energy=69))
    assert actions == [("tap", 568, 468)]


def test_animation_invalidates_the_previous_position_until_the_card_settles():
    moving = replace(grid(5), transition=True)
    actions = select(grid(-10), grid(5), moving, grid(2, -2), grid(-3, 1))
    assert actions == [("tap", 562, 471)]


def assert_blocked(*frames):
    device = Replay(*frames)
    wait_for = Mock()
    with pytest.raises(Manual):
        combat_cards.select_stage(device.runner(), grid(), NAME, wait_for=wait_for)
    assert not device.actions
    wait_for.assert_not_called()


@pytest.mark.parametrize("changed", [
    grid(button="未解锁"),
    grid(button="暂未开放"),
    grid(price="60"),
    grid(price=None, button=None, extra=(("60前往", 520, 470),)),
    grid(title="英雄的道路"),
    grid(extra=(("英雄的道路", 541, 359),)),
    grid(extra=(("60", 479, 469),)),
    grid(extra=(("60前往", 538, 470),)),
    grid(extra=(("购买60晶体", 640, 380),)),
    grid(extra=(("提示", 640, 230),)),
    grid(extra=(("确认", 640, 504),)),
], ids=[
    "locked", "unavailable", "price", "merged-price", "replaced-title",
    "competing-title", "competing-price", "overlapping-price", "purchase", "prompt", "confirmation",
])
def test_conflict_stops_selection_even_if_the_original_card_returns(changed):
    assert_blocked(changed, grid(), grid())


def test_continuous_motion_never_selects_a_card():
    assert_blocked(*(grid(dx) for dx in (12, -12) * 6))


@pytest.mark.parametrize("duplicate", [
    (NAME, 540, 358), ("30", 478, 471), ("前往", 563, 471), ("30前往", 538, 470),
])
def test_persistent_duplicate_never_selects_a_card(duplicate):
    assert_blocked(*(grid(extra=(duplicate,)) for _ in range(12)))


# Two nested crops per field, measured on the normalized Android catalogue.
TITLE = ((482, 342, 112, 30), (480, 341, 116, 32))
PRICE = ((469, 458, 34, 25), (467, 457, 38, 27))
BUTTON = ((537, 456, 55, 28), (535, 455, 59, 30))


def test_android_ocr_with_icon_joined_to_button_uses_the_latest_verified_position():
    # Anonymized full-frame OCR sequence from MuMu. The leading glyph is
    # part of the icon, so the full-frame hit itself is not a tap target.
    vision = Vision.__new__(Vision)
    vision.templates = vision.edges = vision.menu_icons = {}
    vision.daylight_menu = lambda *_: None

    def frame(dx, dy):
        raw = grid(title=None, price=None, button=None).hits
        raw.extend([
            Hit(NAME, (488 + dx, 344 + dy, 100, 27), .998),
            Hit("30", (449 + dx, 457 + dy, 56, 26), .995),
            Hit("）前往", (493 + dx, 456 + dy, 97, 28), .843),
        ])
        crops = [(x + dx, y + dy, w, h) for x, y, w, h in BUTTON]
        calls = []

        def recognize(kind, params, data):
            if params.roi == (0, 0, 0, 0):
                return raw
            if params.roi in crops and params.only_rec:
                calls.append(params.roi)
                return [Hit("前往", params.roi, .998)]
            return []

        vision.recognize = recognize
        # Keep the two card bodies visible to the page readiness check.
        image = Image.new("RGB", (1280, 720), "white")
        image.paste("#646464", (398, 164, 654, 318))
        image.paste("#646464", (398 + dx, 336 + dy, 654 + dx, 490 + dy))
        view = vision.read(image)
        assert calls == crops
        return view

    assert select(frame(0, 0), frame(3, 1)) == [("tap", 567, 471)]


@pytest.mark.parametrize("field, boxes, expected", [
    ("title", TITLE, NAME), ("price", PRICE, "30"), ("button", BUTTON, "前往"),
])
@pytest.mark.parametrize("weak", [True, False])
def test_recovers_missing_or_low_confidence_fields_on_the_same_card(field, boxes, expected, weak):
    view = grid(**{field: None})
    if weak:
        view.hits.append(Hit(expected, boxes[0], .80))
    calls = []

    def read(box):
        calls.append(box)
        return Hit(expected, box, .98)

    assert training_grid.recover(view, read)
    assert calls == list(boxes)
    assert select(view, grid(1, 1)) == [("tap", 566, 471)]


@pytest.mark.parametrize("offset", [(0, 0), (-6, -6), (0, 10)])
def test_merged_price_and_button_are_read_from_the_row_even_if_the_title_shifts(offset):
    view = grid(*offset, price=None, button=None)
    view.hits.append(Hit("30前往", (448, 457, 141, 27), .92))
    crops = {
        (469, 458, 36, 25): "30", (467, 457, 40, 27): "30",
        (534, 456, 55, 28): "前往", (532, 455, 59, 30): "前往",
    }
    training_grid.recover(view, lambda box: Hit(crops.pop(box), box, .98))
    assert not crops
    assert select(grid(), view) == [("tap", 561, 470)]


def test_recovered_title_does_not_hide_an_overlapping_conflicting_price():
    view = grid(title=None, extra=(("60前往", 538, 470),))
    training_grid.recover(view, lambda box: Hit(NAME, box))
    assert not combat_cards.card(view, NAME)
    assert_blocked(view, grid(), grid())


def test_another_title_inside_the_card_prevents_button_recovery_and_selection():
    view = grid(button=None, extra=(("英雄的道路", 555, 357),))
    read = Mock()
    training_grid.recover(view, read)
    read.assert_not_called()
    assert_blocked(view, grid(), grid())


@pytest.mark.parametrize("field, text", [("price", "60"), ("button", "未解锁")])
def test_verified_local_conflict_stops_selection_even_if_the_original_card_returns(field, text):
    view = grid(**{field: None})
    training_grid.recover(view, lambda box: Hit(text, box, .99))
    assert_blocked(view, grid(), grid())


@pytest.mark.parametrize("field, second, score", [
    ("title", "英雄的道路", .99), ("price", "60", .99), ("button", "未解锁", .99),
    ("button", "前往", .89), ("button", "", .99),
])
def test_local_disagreement_or_uncertainty_never_completes_a_card(field, second, score):
    view = grid(**{field: None})
    expected = {"title": NAME, "price": "30", "button": "前往"}[field]
    values = iter([(expected, .99), (second, score)])

    def read(box):
        text, confidence = next(values)
        return Hit(text, box, confidence) if text else None

    before = list(view.hits)
    training_grid.recover(view, read)
    assert view.hits == before
    assert_blocked(*([view] * 10))


@pytest.mark.parametrize("view", [
    grid(price="60", button=None), grid(price=None, button="未解锁"),
    grid(button=None, extra=(("60", 477, 470),)), grid(button=None, extra=(("确认", 640, 504),)),
    grid(price=None, button=None, extra=(("60前往", 520, 470),)),
    grid(price=None, button=None), replace(grid(button=None), pc=True),
])
def test_no_crops_on_ambiguous_or_unrelated_cards(view):
    read = Mock()
    training_grid.recover(view, read)
    read.assert_not_called()


def test_repeated_detection_gaps_report_each_missing_field_once():
    device = Replay(grid(title=None), grid(price=None), grid(button=None), grid(button=None),
                    grid(), grid(1))
    runner = device.runner()
    messages = []
    runner.log = messages.append
    combat_cards.select_stage(runner, grid(), NAME, wait_for=Mock())
    for label in ("关卡标题", "精力标价", "前往按钮"):
        assert sum(label in message for message in messages) == 1
    assert device.actions == [("tap", 566, 470)]
