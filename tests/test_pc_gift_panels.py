"""Replay the wide profile at the real desktop input boundary, without game input."""

from dataclasses import replace
from unittest.mock import Mock, call

import pytest
from PIL import Image, ImageDraw

from msa import gift_profile, gifting, pc_gift
from msa.flow import Manual
from msa.ui_stability import reset_observations
from msa.viewport import ScreenDevice
from msa.vision import Hit
from tests.test_pc_adaptation import replay
from tests.test_pc_layout import hit, page
from tests.test_pc_visitors import WHO, _profile_frame, inventory


def client(image, scale=1):
    raw = Mock(is_pc=True)
    raw.screenshot.return_value = image.resize((image.width * scale, image.height * scale))
    return ScreenDevice(raw)


def bind(device, *views):
    runner, _ = replay()
    runner.device = device
    runner.vision.read = Mock(side_effect=views)
    return runner


@pytest.mark.parametrize("width,scale", [(1680, 1), (1720, 2), (1728, 1)])
def test_profile_uses_latest_left_panel_position_after_gap(width, scale):
    # The two 3440x1440 frames had the level at 454,183 and the label at
    # 560,162. The HUD lost the former and placed the latter at 340,161.
    image = Image.new("RGB", (width, 720), "#101010")
    image.paste("white", (45, 150, 112, 389))
    image.paste("red", (423, 171, 486, 196))
    image.paste("blue", (543, 152, 578, 172))
    device = client(image, scale)
    screen = device.screenshot()

    def profile(x, who=WHO):
        view = page(("侧写", 85, 33), (WHO, 91, 51), (who, 237, 215), ("赠礼", 340, 161))

        def detect(box, *, source):
            assert tuple(source[183, 454]) == (0, 0, 255)
            assert tuple(source[162, 560]) == (255, 0, 0)
            return [hit("默契等级", 454, 183), hit("赠礼", x, 162)]

        pc_gift.recover_panel(view, screen, detect)
        gift_profile.enrich(view, screen, lambda *a, **k: "")
        return view

    start, bag = profile(560), inventory()
    runner = bind(device, start, profile(553), page(), profile(557), profile(561), bag)
    assert gifting._open_bag(runner, WHO) == (bag, WHO)
    device.raw.ensure_visible.assert_called_once_with(551 * scale, 191 * scale)
    device.raw.tap.assert_called_once_with(551 * scale, 191 * scale)
    device.raw.tap.reset_mock()
    with pytest.raises(Manual):
        gifting._open_bag(bind(device, start, start, profile(560, "法索")), WHO)
    device.raw.tap.assert_not_called()


@pytest.mark.parametrize("recovers", [True, False])
def test_covered_gift_requires_a_new_pair_at_the_actual_tap(recovers):
    image = Image.new("RGB", (1720, 720))
    image.paste("white", (45, 150, 112, 389))
    device = client(image, 2)

    def visible(x, y):
        if not recovers or x == 1094:
            reset_observations()
            return False
        return True

    device.raw.ensure_visible.side_effect = visible
    frames = [_profile_frame()] * 3 + [_profile_frame(2)] * 9
    if recovers:
        runner = bind(device, *frames[:4], _profile_frame(4), inventory())
        gifting._open_bag(runner, WHO)
        assert device.raw.ensure_visible.call_args_list == [call(1094, 382), call(1102, 382)]
        device.raw.tap.assert_called_once_with(1102, 382)
    else:
        with pytest.raises(Manual):
            gifting._open_bag(bind(device, *frames, _profile_frame()), WHO)
        device.raw.tap.assert_not_called()


@pytest.mark.parametrize("text,second,valid", [
    ("淼赠礼", "赠礼", True), ("淼赠礼", "礼", False),
    ("已赠礼", "赠礼", False), ("领取", "赠礼", False),
])
def test_pc_ornament_needs_two_exact_crops(text, second, valid):
    view = page(("侧写", 85, 33), (WHO, 91, 51), (WHO, 237, 215), ("默契等级", 454, 183))
    view.hits.append(Hit(text, (521, 150, 57, 24), .918))
    crops = {(542, 150, 43, 25): "赠礼", (544, 151, 39, 23): second}
    gift_profile._pc_profile(view, crops.get)
    assert (view.scene == "profile_gift") is valid


def test_warning_in_the_original_panel_still_blocks_the_entry():
    device = client(Image.new("RGB", (1720, 720)))
    view = page(("侧写", 85, 33), (WHO, 91, 51), (WHO, 237, 215))
    labels = [hit("默契等级", 454, 183), hit("赠礼", 560, 162), hit("立即购买", 420, 200)]
    pc_gift.recover_panel(view, device.screenshot(), lambda *a, **k: labels)
    assert view.scene != "profile_gift"
    assert not gift_profile.name(view)
    device.raw.tap.assert_not_called()


def test_fourth_portrait_is_read_and_tapped_in_the_same_panel():
    image = Image.new("RGB", (1720, 720))
    image.paste("white", (45, 150, 112, 389))
    for x in (312, 400):
        image.paste("white", (x - 1, 90, x + 1, 152))
    device = client(image, 2)
    screen = device.screenshot()
    grid = page(("选择角色", 67, 31), ("默契度", 103, 657), (WHO, 1118, 568))
    gift_profile.enrich(grid, screen, lambda *_: "")
    assert grid.single("profile_selected").point == (356, 118)
    grid.hits.append(hit(WHO, 356, 118, "profile_candidate"))
    before = replace(grid, hits=[h for h in grid.hits if h.icon != "profile_selected"]
                     + [hit("选中", 68, 118, "profile_selected")])
    done = page(("侧写", 85, 33), (WHO, 91, 51), (WHO, 237, 215),
                ("默契等级", 454, 183), ("赠礼", 560, 162))
    runner = bind(device, before, before, before, grid, grid, done)
    assert gift_profile.choose(runner, before, WHO) is done
    assert call(712, 236) in device.raw.ensure_visible.call_args_list
    device.raw.tap.assert_called_once_with(712, 236)
    device.raw.back.assert_called_once()


def test_inventory_row_remains_contiguous_and_submit_stays_right_anchored():
    image = Image.new("RGB", (1720, 720))
    draw = ImageDraw.Draw(image)
    for x in range(86, 86 + 64 * 14, 64):
        draw.rectangle((x - 27, 556, x + 27, 610), outline="white", width=2)
    device = client(image, 2)
    screen = device.screenshot()
    bag = inventory()
    bag.hits[:] = [h for h in bag.hits if not h.icon]
    gifting.add_fields(bag, screen, lambda *a, **k: "")
    assert gifting.candidate(bag, 14) == (WHO, (918, 583))
    runner = bind(device, bag, bag, bag, inventory(selected=True))
    assert gifting.prepare(runner, WHO, 14) == WHO
    device.raw.ensure_visible.assert_called_once_with(1836, 1166)
    device.raw.tap.assert_called_once_with(1836, 1166)
    assert device.point(1147, 655) == (3174, 1310)


@pytest.mark.parametrize("amount", ["1/6", "2/6", ""])
def test_overlapping_hud_amount_cannot_authorize_a_different_gift(amount):
    image = Image.new("RGB", (1720, 720))
    draw = ImageDraw.Draw(image)
    for x in range(86, 86 + 64 * 8, 64):
        draw.rectangle((x - 27, 556, x + 27, 610), outline="white", width=2)
    # Slot 6 is within the region omitted by the HUD. An apparent quantity
    # in the normalized view must never override the actual inventory.
    x = 406
    draw.rectangle((x + 11, 557, x + 33, 574), fill="white")
    draw.rectangle((x + 19, 564, x + 25, 568), fill="black")
    device = client(image)
    screen = device.screenshot()
    selected = inventory(selected=True)
    selected.hits[:] = [h for h in selected.hits if not h.icon and h.text != "1/6"]
    selected.hits.append(hit("1/6", x + 10, 601))
    pc_gift.recover_panel(selected, screen, lambda *a, **k: [hit(amount, x + 10, 601)] if amount else [])
    gifting.add_fields(selected, screen, lambda *a, **k: "")
    if amount == "1/6":
        before, _ = gifting.selected(selected, 6)
        assert before["have"] == 6 and before["slot"] == x
    else:
        with pytest.raises(Manual):
            gifting._single_selection(bind(device, *([selected] * 10)), 6, "", WHO, None)
    device.raw.tap.assert_not_called()
