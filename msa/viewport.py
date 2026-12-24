"""Convert landscape captures and input coordinates as one reversible operation."""

from dataclasses import dataclass
from time import perf_counter

from PIL import Image

from . import profiling

BASE = (1280, 720)


def upscaled_from(image):
    """Actual content height, only for small 16:9 frames normalized by Viewport."""
    height = getattr(image, "info", {}).get("msa_content_height")
    if type(height) is int and 480 <= height < BASE[1] and image.size == BASE:
        return height
    return None


@dataclass(frozen=True)
class Viewport:
    frame: tuple[int, int]
    left: int
    top: int
    width: int
    height: int

    @classmethod
    def detect(cls, frame):
        w, h = frame.size
        if w <= h:
            return None
        if abs(w - h * 16 / 9) <= 1.1:
            return cls(frame.size, 0, 0, w, h)
        # Only strip actual symmetric black bars. A full-width UI may reanchor
        # controls and must never be coerced to a different aspect ratio.
        width, height = min(w, round(h * 16 / 9)), min(h, round(w * 9 / 16))
        x, y = (w - width) // 2, (h - height) // 2
        if max(x, y) < 3:
            return None
        if x:
            bars = ((0, 0, x, h), (x + width, 0, w, h))
            edges = ((x, 0, x + 4, h), (x + width - 4, 0, x + width, h))
        else:
            bars = ((0, 0, w, y), (0, y + height, w, h))
            edges = ((0, y, w, y + 4), (0, y + height - 4, w, y + height))
        if any(frame.crop(r).convert("L").getextrema()[1] > 6 for r in bars):
            return None
        if any(frame.crop(r).convert("L").getextrema()[1] < 20 for r in edges):
            return None
        return cls(frame.size, x, y, width, height)

    def image(self, frame):
        if frame.size != self.frame:
            raise ValueError("画面大小发生变化")
        if self.frame == BASE:
            return frame
        if self.left or self.top:
            frame = frame.crop(
                (self.left, self.top, self.left + self.width, self.top + self.height)
            )
        result = frame.resize(BASE, Image.Resampling.LANCZOS)
        result.info["msa_content_height"] = self.height
        return result

    def point(self, x, y):
        if not 0 <= x < 1280 or not 0 <= y < 720:
            raise ValueError("输入坐标超出游戏画面")
        return self.left + min(
            round(x * self.width / 1280), self.width - 1
        ), self.top + min(round(y * self.height / 720), self.height - 1)

    def rect(self, box):
        x, y, w, h = box
        if (
            x < self.left
            or y < self.top
            or x + w > self.left + self.width
            or y + h > self.top + self.height
        ):
            raise ValueError("请在游戏有效画面内选择图标")
        return [
            round((x - self.left) * 1280 / self.width),
            round((y - self.top) * 720 / self.height),
            round(w * 1280 / self.width),
            round(h * 720 / self.height),
        ]


class ScreenDevice:
    """All runner input uses the exact transform of the most recent capture."""

    _PASS_THROUGH_INPUTS = frozenset({"interact", "next_interaction", "combat_action", "walk", "turn"})

    def __init__(self, device):
        self.raw = device
        self.current = None
        self.bound = None
        self._on_invalidate = None

    def set_invalidator(self, callback):
        previous = self._on_invalidate
        self._on_invalidate = callback
        return previous

    def invalidate(self):
        callback = self._on_invalidate
        if callback is not None:
            callback()

    def __getattr__(self, name):
        value = getattr(self.raw, name)
        if name in self._PASS_THROUGH_INPUTS and callable(value):
            def wrapped(*args, **kwargs):
                self.invalidate()
                try:
                    return self._timed(name, value, *args, **kwargs)
                finally:
                    self.invalidate()

            return wrapped
        return value

    def _timed(self, name, call, *args, **kwargs):
        if not profiling.enabled():
            return call(*args, **kwargs)
        started = perf_counter()
        try:
            return call(*args, **kwargs)
        finally:
            profiling.record(
                "input",
                (perf_counter() - started) * 1000,
                platform="PC" if getattr(self.raw, "is_pc", False) is True else "Android",
                capture=profiling.capture_source(self.raw),
                action=name,
            )

    def screenshot(self, *, fast_pc=False):
        self.invalidate()
        self.current = None
        raw = self.raw
        platform = "PC" if getattr(raw, "is_pc", False) is True else "Android"
        profiled = profiling.enabled()
        started = perf_counter() if profiled else 0.0
        image = raw.screenshot()
        if profiled:
            profiling.record(
                "capture.raw",
                (perf_counter() - started) * 1000,
                platform=platform,
                capture=profiling.capture_source(raw, fast_pc),
            )
        normalizing = perf_counter() if profiled else 0.0
        self.current = Viewport.detect(image)
        if self.current and self.bound and self.current != self.bound:
            from .adb import DeviceError

            self.current = None
            raise DeviceError("运行中分辨率发生变化，已停止输入。请重新运行。")
        if self.current:
            self.bound = self.current
            if fast_pc and image.size == (1920, 1080) and getattr(self.raw, "is_pc", False) is True:
                # The fast OCR backend has OpenCV loaded. Keep the same crop
                # and point transform for the timed PC café controls.
                import cv2
                import numpy as np

                result = Image.fromarray(cv2.resize(np.asarray(image), BASE, interpolation=cv2.INTER_AREA))
                result.info["msa_content_height"] = self.current.height
                if profiled:
                    profiling.record(
                        "capture.normalize",
                        (perf_counter() - normalizing) * 1000,
                        platform=platform,
                        capture=profiling.capture_source(raw, fast_pc),
                        resample="INTER_AREA",
                    )
                return result
            result = self.current.image(image)
            if profiled:
                profiling.record(
                    "capture.normalize",
                    (perf_counter() - normalizing) * 1000,
                    platform=platform,
                    capture=profiling.capture_source(raw, fast_pc),
                    resample="LANCZOS" if image.size != BASE else "none",
                )
            return result
        return image

    def point(self, x, y):
        from .adb import DeviceError

        if not self.current:
            raise DeviceError("未确认横屏 16:9 游戏区域，已停止输入")
        self.bound = self.current
        return self.current.point(x, y)

    def tap(self, x, y):
        target = self.point(x, y)
        self.invalidate()
        self._timed("tap", self.raw.tap, *target)

    def short_press(self, x, y, duration_ms):
        target = self.point(x, y)
        self.invalidate()
        self._timed("short_press", self.raw.short_press, *target, duration_ms)

    def back(self):
        self.point(0, 0)
        self.invalidate()
        self._timed("back", self.raw.back)

    def shortcut(self, name):
        self.point(0, 0)
        self.invalidate()
        self._timed("shortcut", self.raw.shortcut, name)

    def coffee_space(self, ms=65):
        self.point(0, 0)
        self.invalidate()
        self._timed("coffee_space", self.raw.coffee_space, ms)

    def gesture(self, x, y, xx, yy, ms):
        start = self.point(x, y)
        end = self.point(xx, yy)
        self.invalidate()
        self._timed("gesture", self.raw.gesture, *start, *end, ms)

    def scroll_warrant(self, up, *, compact=False):
        if getattr(self.raw, "is_pc", False) is True:
            # A wheel message can succeed without moving the PC list. Drag the
            # empty centre of the card, keeping at least one overlapping row.
            top = 426 if compact else 350
            start = self.point(735, 502 if up else top)
            end = self.point(735, top if up else 502)
            self.invalidate()
            self._timed("scroll_warrant", self.raw.drag_list, *start, *end)
            return
        end = (409 if compact else 335) if up else 532
        self.gesture(756, 526 if up else 317, 756, end, 680)

    def scroll_growth(self, up):
        if getattr(self.raw, "is_pc", False) is True:
            self.gesture(696, 493 if up else 252, 696, 345 if up else 485, 420)
            return
        self.gesture(697, 465 if up else 265, 697, 320 if up else 546, 730)

    def scroll_training(self, size):
        if size != BASE:
            raise ValueError("历练画面未适配")
        if getattr(self.raw, "is_pc", False) is True:
            self.gesture(710, 542, 710, 290, 400)
            return
        self.gesture(704, 553, 704, 340, 400)
