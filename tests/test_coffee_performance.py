"""Keep Android order recognition independent of reward and queue OCR."""

import sys
from types import SimpleNamespace

import numpy as np
import pytest

from msa import orders, vision


@pytest.fixture
def desktop(monkeypatch):
    monkeypatch.setenv("MSA_DESKTOP_PID", "123")
    monkeypatch.delenv("MSA_VISION_EP", raising=False)
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(vision, "ICONS", {})
    monkeypatch.setattr(vision.Vision, "_engine", staticmethod(lambda ep: (None, None, ep or "auto")))
    loads = []

    def load(self):
        loads.append(object())
        return loads[-1]

    monkeypatch.setattr(vision.Vision, "_load_batch", load)
    return loads


def test_peak_reuses_reader_but_restores_queue_on_failure(desktop):
    reader = vision.Vision()
    assert reader.backend == "auto" and not desktop
    with pytest.raises(RuntimeError, match="cancel"), reader.timed_ocr():
        assert reader.backend == "fast"
        raise RuntimeError("cancel")
    assert reader.backend == "auto"
    with reader.timed_ocr():
        assert reader.backend == "fast"
    assert len(desktop) == 1 and reader.backend == "auto"


@pytest.mark.parametrize("case", ["pc", "packaged", "external", "env", "explicit"])
def test_peak_respects_standard_mode(desktop, monkeypatch, case):
    if case == "packaged":
        monkeypatch.setattr(sys, "frozen", True)
    if case == "external":
        monkeypatch.delenv("MSA_DESKTOP_PID")
    if case == "env":
        monkeypatch.setenv("MSA_VISION_EP", "auto")
    reader = vision.Vision(pc=case == "pc", provider="auto" if case == "explicit" else None)
    with reader.timed_ocr():
        assert reader.backend == "auto"
    assert not desktop


def test_peak_never_reactivates_a_failed_batch_reader(desktop, monkeypatch):
    monkeypatch.setattr(vision.diagnostics, "exception", lambda *_: None)
    reader = vision.Vision()
    with reader.timed_ocr():
        reader._disable_batch(RuntimeError("device lost"))
    with reader.timed_ocr():
        assert reader.backend == "auto" and reader.fallback == "RuntimeError"
    assert len(desktop) == 1


def test_explicit_fast_stays_active_after_service(desktop):
    reader = vision.Vision(provider="fast")
    with reader.timed_ocr():
        assert reader.backend == "fast"
    assert reader.backend == "fast" and len(desktop) == 1


@pytest.mark.parametrize("enhanced,opencv", [(True, True), (True, False), (False, True)])
def test_normal_reader_can_scale_enhanced_frames(monkeypatch, enhanced, opencv):
    monkeypatch.setattr(orders, "_can_resize", lambda: opencv)
    device = SimpleNamespace(enhanced_capture=enhanced, screenshot=lambda **flags: flags)
    flags = orders.order_frame(SimpleNamespace(device=device, fast_frames=False))
    assert flags == ({"fast_android": True} if enhanced and opencv else {})


def test_strided_icon_scores_match_original_mean_pixel_error():
    rng = np.random.default_rng(37)
    source = rng.integers(0, 256, (64, 80, 3), dtype=np.int16)
    templates = rng.integers(0, 256, (3, 48, 36, 3), dtype=np.int16)[:, ::2, ::2]
    source[:48, :40] = 255
    templates[0] = 0
    centers = (19, 21)
    expected = [
        np.minimum.reduce([
            np.abs(source[y - 24:y + 24:2, x - 18:x + 18:2] - templates).mean(axis=(1, 2, 3))
            for x in centers
        ])
        for y in range(24, 41)
    ]
    np.testing.assert_array_equal(orders.find_icons(source, centers, templates, 24, 40), expected)
