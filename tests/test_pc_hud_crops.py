"""Pixel and input safety checks for deferred PC combat captures."""

from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from msa import pc_hud
from msa.adb import DeviceError, FocusLost
from msa.viewport import BASE, PCFrame, ScreenDevice
from msa.vision import View


def test_pc_crops_match_full_lanczos_without_materializing_the_frame(monkeypatch):
    y, x = np.ogrid[:1080, :1920]
    noise = np.random.default_rng(3).integers(0, 256, (1080, 1920, 3), dtype=np.uint8)
    noise[..., 0] = (x + 2 * y) % 256
    image = Image.fromarray(noise)
    raw = Mock(is_pc=True)
    raw.screenshot.return_value = image
    screen = ScreenDevice(raw)
    # Even with the flag, the initial capture must establish the viewport.
    reference = screen.screenshot(pc_crops=True)
    assert isinstance(reference, Image.Image)
    resize = Mock(wraps=image.resize)
    monkeypatch.setattr(image, "resize", resize)
    frame = screen.screenshot(pc_crops=True)
    assert isinstance(frame, PCFrame) and frame.size == reference.size == BASE
    resize.assert_not_called()
    for box in (
        (622, 112, 676, 125), (515, 610, 840, 668), (1225, 569, 1263, 603),
        (0, 0, 5, 7), (1259, 699, 1280, 720), (653, 323, 654, 324),
    ):
        assert frame.crop(box).tobytes() == reference.crop(box).tobytes()
    assert all(call.args[0] != BASE for call in resize.call_args_list)
    full = frame.full()
    assert full is frame.full() and full.info == reference.info
    assert full.tobytes() == reference.tobytes()
    assert frame.crop((80, 40, 235, 107)).tobytes() == reference.crop((80, 40, 235, 107)).tobytes()
    assert sum(call.args[0] == BASE for call in resize.call_args_list) == 1


@pytest.mark.parametrize(("pc", "size"), [(False, (1920, 1080)), (True, BASE), (True, (1600, 900))])
def test_non_target_captures_remain_pil(pc, size):
    raw = Mock(is_pc=pc)
    raw.screenshot.return_value = Image.new("RGB", size, "green")
    screen = ScreenDevice(raw)
    screen.screenshot()
    frame = screen.screenshot(pc_crops=True)
    assert isinstance(frame, Image.Image) and frame.size == BASE
    assert frame.getpixel((640, 360)) == (0, 128, 0)


def test_incompatible_aspect_cannot_reuse_a_previous_pc_transform():
    raw = Mock(is_pc=True)
    raw.screenshot.return_value = Image.new("RGB", (1920, 1080))
    screen = ScreenDevice(raw)
    screen.screenshot()
    raw.screenshot.return_value = Image.new("RGB", (1920, 1200), "red")
    assert screen.screenshot(pc_crops=True) is raw.screenshot.return_value
    with pytest.raises(DeviceError):
        screen.tap(10, 20)
    raw.tap.assert_not_called()


def test_missing_local_timer_falls_back_to_same_full_capture():
    source = Image.new("RGB", (1920, 1080), (52, 55, 57))
    image = PCFrame(source)
    vision = Mock()
    vision.read.return_value = View(BASE, [], pc=True, dark=True)
    cache = {}
    assert pc_hud.scan(vision, image, 1, view_out=cache) is None
    vision.read.assert_called_once_with(image.full())
    assert cache["view"] is vision.read.return_value


def test_focus_and_resolution_failures_invalidate_before_any_further_input():
    raw = Mock(is_pc=True)
    image = Image.new("RGB", (1920, 1080), "navy")
    raw.screenshot.side_effect = [image, image, FocusLost("focus"), Image.new("RGB", BASE)]
    screen = ScreenDevice(raw)
    screen.screenshot()
    invalidated = Mock()
    screen.set_invalidator(invalidated)
    assert isinstance(screen.screenshot(pc_crops=True), PCFrame)
    screen.tap(640, 360)
    for expected in (FocusLost, DeviceError):
        with pytest.raises(expected):
            screen.screenshot(pc_crops=True)
        assert screen.current is None
        with pytest.raises(DeviceError):
            screen.tap(640, 360)
    raw.tap.assert_called_once_with(960, 540)
    assert invalidated.call_count == 4
