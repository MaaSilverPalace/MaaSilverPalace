"""Convert landscape captures and input coordinates as one reversible operation."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from time import perf_counter

from PIL import Image

from . import failure_trace, profiling

BASE = (1280, 720)
_combat_deadline = ContextVar("combat_deadline", default=None)


def android_warrant_swipe(up, compact):
    # Android inertia can skip every common row on a 191 px swipe. The
    # measured 117 px swipe keeps overlap; a retry moves one card height.
    if up:
        return 756, 526, 756, 431 if compact else 409, 680
    return 756, 317, 756, 532, 680


def pc_aspect(size):
    """Classify the actual client, allowing rounded widths and common ultrawide ratios."""
    width, height = size
    ratio = width / height if height > 0 else 0
    if abs(ratio - 16 / 9) <= .01:
        return "16:9"
    # 21:9 monitors also ship as 64:27, 43:18 and 12:5.
    if 21 / 9 - .01 <= ratio <= 12 / 5 + .01:
        return "21:9"
    return None


class StaleFrame(Exception):
    """Interrupted or stale combat decision. Reacquire the HUD before a new action."""


def control_visible(device, point, *, left_panel=False):
    """Check the client pixel before accepting a pair, never replay a covered tap."""
    if not isinstance(device, ScreenDevice) or not point or point == (0, 0):
        return True
    check = getattr(device.raw, "ensure_visible", None)
    # Batch gift observations prefix the tap coordinates with the carousel origin.
    if check is None or check(*device.point(*point[-2:], left_panel=left_panel)):
        return True
    # Resuming a covered control requires a fresh frame in every pipeline branch.
    device.invalidate()
    return False


def check_combat_frame():
    current = _combat_deadline.get()
    if current is not None:
        deadline, clock = current
        if clock() > deadline:
            raise StaleFrame("战斗画面已过期，等待下一帧")


def upscaled_from(image):
    """Actual content height, only for small 16:9 frames normalized by Viewport."""
    height = getattr(image, "info", {}).get("msa_content_height")
    if type(height) is int and 480 <= height < BASE[1] and image.size == BASE:
        return height
    return None


@dataclass(frozen=True)
class Viewport:
    wide = False
    frame: tuple[int, int]
    left: int
    top: int
    width: int
    height: int

    @classmethod
    def detect(cls, frame, *, pc=False):
        w, h = frame.size
        aspect = pc_aspect(frame.size) if pc else None
        if aspect == "21:9":
            from .pc_ultrawide import WideViewport

            return WideViewport.from_frame(frame)
        if w <= h:
            return None
        if aspect == "16:9" or abs(w - h * 16 / 9) <= 1.1:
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

    def image(self, frame, *, fast_resize=False):
        if frame.size != self.frame:
            raise ValueError("画面大小发生变化")
        if self.frame == BASE:
            return frame
        if self.left or self.top:
            frame = frame.crop(
                (self.left, self.top, self.left + self.width, self.top + self.height)
            )
        if fast_resize:
            import cv2

            from .vision_helpers import as_bgr

            # FramePool and MuMu supply contiguous BGR frames. Keep the scaled
            # pixels for the next OCR pass as well as the RGB ticket reader.
            bgr = cv2.resize(as_bgr(frame), BASE, interpolation=cv2.INTER_AREA)
            result = Image.frombytes("RGB", BASE, bgr, "raw", "BGR")
            result.info["msa_bgr"] = bgr
        else:
            result = frame.resize(BASE, Image.Resampling.LANCZOS)
            # Pillow copies info on resize. The native buffer no longer
            # corresponds to this image and should not outlive the capture.
            result.info.pop("msa_bgr", None)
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


class PCFrame:
    """Lazily normalize a bound 1080p combat capture, keeping every source pixel."""

    size = BASE
    viewport = Viewport((1920, 1080), 0, 0, 1920, 1080)

    def __init__(self, image):
        if image.size != self.viewport.frame:
            raise ValueError("画面大小发生变化")
        self._source = image
        self._full = None

    def crop(self, box):
        if self._full is not None:
            return self._full.crop(box)
        left, top, right, bottom = map(round, box)
        if not (0 <= left < right <= BASE[0] and 0 <= top < bottom <= BASE[1]):
            return self.full().crop(box)
        # Resize from the intact frame, not a clipped source rectangle. The
        # Lanczos filter needs pixels beyond the crop, including at half pixels.
        source = tuple(v * 1.5 for v in (left, top, right, bottom))
        return self._source.resize(
            (right - left, bottom - top), Image.Resampling.LANCZOS, box=source
        )

    def full(self):
        if self._full is None:
            self._full = self.viewport.image(self._source)
            self._source = None
        return self._full


class ScreenDevice:
    """All runner input uses the exact transform of the most recent capture."""

    _PASS_THROUGH_INPUTS = frozenset({"interact", "next_interaction", "combat_action", "walk", "turn"})

    def __init__(self, device):
        self.raw = device
        self.current = None
        self.bound = None
        self._on_invalidate = None

    @contextmanager
    def combat_deadline(self, deadline, clock):
        """Limit one synchronous input, including its focus and transport checks."""
        token = _combat_deadline.set((deadline, clock))
        try:
            check_combat_frame()
            yield
        finally:
            _combat_deadline.reset(token)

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
        failure_trace.before_input(name)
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

    def screenshot(self, *, fast_pc=False, fast_android=False, pc_crops=False):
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
        self.current = Viewport.detect(image, pc=platform == "PC")
        if (platform == "PC" and self.bound and self.bound.frame != image.size
                and isinstance(image, Image.Image) and image.info.get("msa_startup_from") == self.bound.frame):
            self.bound = None
        if (self.current and self.bound and self.current.wide and self.bound.wide
                and self.current.frame == self.bound.frame and self.current != self.bound):
            from .ui_stability import reset_observations

            reset_observations(layout_only=True)
            self.bound = None
        if self.current and self.bound and self.current != self.bound:
            from .adb import DeviceError

            self.current = None
            raise DeviceError("运行中分辨率发生变化，已停止输入。请重新运行。")
        if self.current:
            deferred = pc_crops and platform == "PC" and self.bound == PCFrame.viewport
            self.bound = self.current
            if platform == "PC":
                # Only the order reader opts into fast downsampling on full 16:9 frames.
                fast = self.current.wide or (
                    fast_pc and image.height > BASE[1] and not (self.current.left or self.current.top)
                )
            else:
                fast = fast_android and image.size == (1920, 1080)
            result = PCFrame(image) if deferred else self.current.image(image, fast_resize=fast)
            if profiled:
                resample = "INTER_AREA" if fast else "LANCZOS" if image.size != BASE else "none"
                profiling.record(
                    "capture.normalize",
                    (perf_counter() - normalizing) * 1000,
                    platform=platform,
                    capture=profiling.capture_source(raw, fast_pc),
                    resample="deferred" if deferred else resample,
                )
            return result
        return image

    def point(self, x, y, *, left_panel=False):
        from .adb import DeviceError

        if not self.current:
            raise DeviceError("未确认支持的横屏游戏区域，已停止输入")
        self.bound = self.current
        if left_panel and self.current.wide:
            return self.current.point(x, y, left_panel=True)
        return self.current.point(x, y)

    def tap(self, x, y, *, left_panel=False):
        target = self.point(x, y, left_panel=left_panel)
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

    def wheel_pc_cards(self, x, y, direction):
        point = self.point(x, y)
        self.invalidate()
        self._timed("wheel_pc_cards", self.raw.wheel_cards, *point, direction)

    def scroll_pc_cards(self, direction, distance, *, flick):
        # Centre both motions within the measured x=350..1115 card strip.
        start = 732 + direction * (distance // 2)
        end = start - direction * distance
        origin, target = self.point(start, 355), self.point(end, 355)
        self.invalidate()
        self._timed("scroll_pc_cards", self.raw.drag_cards, *origin, *target, flick)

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
        self.gesture(*android_warrant_swipe(up, compact))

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
