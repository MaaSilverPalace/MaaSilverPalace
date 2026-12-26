"""Android snow-top timing on sampled arrow trajectories."""

from types import SimpleNamespace

import pytest
from PIL import Image

from msa import orders


def play_gauge(monkeypatch, offsets):
    # Each input records the frame that triggered it. The dark end frames
    # stand in for the transition to the next order.
    frames = iter([*offsets, *([None] * 7)])
    taps = []
    monkeypatch.setattr(orders, "panel", lambda _: "")
    monkeypatch.setattr(orders, "foam_offset", lambda frame: frame)

    def read():
        nonlocal current
        current = next(frames)
        return current

    current = None
    device = SimpleNamespace(screenshot=read, tap=lambda x, y: taps.append((current, x, y)))
    runner = SimpleNamespace(device=device, clock=lambda: 0, wait=lambda _: None,
                             observe=lambda: "done", log=lambda _: None)
    assert orders.froth(runner) == ("done", None)
    return taps


@pytest.mark.parametrize("sign", [-1, 1])
def test_enter_band_early_and_ignore_shifted_success_freeze(monkeypatch, sign):
    # The frozen offset differs from the last sampled value before the tap.
    values = [73, 48, 38, None, -20, -24, -24, -23, -24]
    offsets = [sign * x if x is not None else None for x in values]
    assert play_gauge(monkeypatch, offsets) == [(sign * 38, 1083, 585)]


def test_second_pass_needs_fresh_motion_towards_the_target(monkeypatch):
    offsets = [-58, -35, None, 17, 27, 36, 67, 57, 45, 35, None, -5, -4, -5]
    assert play_gauge(monkeypatch, offsets) == [(-35, 1083, 585), (35, 1083, 585)]


def test_unrelated_frame_is_not_a_milk_target():
    assert orders.foam_offset(Image.new("RGB", (1280, 720))) is None


@pytest.mark.parametrize("sign", [-1, 1])
def test_foam_lead_tracks_speed_on_both_passes(sign):
    # Both pointers reach the same position. Only the faster one needs a tap now.
    assert orders.foam_delay(sign * 80, sign * 48, .10) == pytest.approx(.01)
    assert orders.foam_delay(sign * 60, sign * 48, .10) is None
    assert orders.foam_delay(sign * 44, sign * 32, .10) is None
    assert orders.foam_delay(sign * 32, sign * 20, .10) == pytest.approx(1/6 - .14)
    assert orders.foam_delay(sign * 16, sign * 35, .10) is None
    assert orders.foam_delay(sign * 10, sign * 8, .10) is None
    assert orders.foam_delay(sign * 48, sign * 10, .08) == 0


def test_fast_android_order_frame_keeps_input_transform_and_bgr_pixels():
    pytest.importorskip("cv2")
    import numpy as np

    from msa.viewport import ScreenDevice
    from msa.vision import as_bgr

    frame = Image.new("RGB", (1920, 1080), (31, 54, 121))
    frame.info["msa_bgr"] = as_bgr(frame)
    taps = []
    device = ScreenDevice(SimpleNamespace(screenshot=lambda: frame, tap=lambda *p: taps.append(p)))
    image = orders.order_frame(SimpleNamespace(fast_frames=True, device=device))
    assert image.size == (1280, 720) and image.getpixel((100, 100)) == (31, 54, 121)
    assert as_bgr(image) is image.info["msa_bgr"]
    assert np.array_equal(as_bgr(image)[100, 100], [121, 54, 31])
    device.tap(1083, 585)
    assert taps == [(1624, 878)]
