"""Convert landscape captures and input coordinates as one reversible operation."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from time import perf_counter

from PIL import Image

from . import failure_trace, profiling

BASE = (1280, 720)
_combat_deadline = ContextVar("combat_deadline", default=None)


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


def control_visible(device, point):
    """Check the client pixel before accepting a pair, never replay a covered tap."""
    if not isinstance(device, ScreenDevice) or not point or point == (0, 0):
        return True
    check = getattr(device.raw, "ensure_visible", None)
    # Batch gift observations prefix the tap coordinates with the carousel origin.
    return check is None or check(*device.point(*point[-2:]))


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


@dataclass(frozen=True)
class WideViewport(Viewport):
    """The PC client keeps the UI scale tied to height, with three horizontal anchors."""

    sides: bool

    @property
    def extra(self):
        return round(self.width * BASE[1] / self.height) - BASE[0]

    @classmethod
    def from_frame(cls, frame):
        import cv2
        import numpy as np

        # Centred dialogs and the guide blur both outer margins. The HUD and
        # full-width panels put sharp controls in one or both of those margins.
        w, h = frame.size
        scale = h / BASE[1]
        margin, end = round(15 * scale), round(205 * scale)

        def details(left, right):
            strip = frame.crop((left, round(130 * scale), right, round(620 * scale))).convert("L")
            gray = np.asarray(strip.resize((190, 490), Image.Resampling.BOX))
            return cv2.countNonZero(cv2.Canny(gray, 110, 220)) > 130

        return cls(frame.size, 0, 0, w, h, details(margin, end) or details(w - end, w - margin))

    def _bands(self):
        # Coordinates in the height-normalized image. Keep the top navigation bar
        # at the edges even when the rest of the window is a centred panel.
        height = BASE[1] if self.sides else 100
        return ((0, 324, height, 0), (852, BASE[0], height, self.extra))

    def image(self, frame, *, fast_resize=False):
        import cv2

        from .vision_helpers import as_bgr

        if frame.size != self.frame:
            raise ValueError("画面大小发生变化")
        mid = self.extra // 2
        wide = cv2.resize(as_bgr(frame), (BASE[0] + self.extra, BASE[1]), interpolation=cv2.INTER_AREA)
        data = wide[:, mid:mid + BASE[0]].copy()
        for x, end, height, offset in self._bands():
            data[:height, x:end] = wide[:height, x + offset:end + offset]
        result = Image.frombytes("RGB", BASE, data, "raw", "BGR")
        result.info["msa_bgr"] = data
        if self.sides:
            # The reward pin moves across the whole scene, including the
            # columns omitted when we align the edge controls for OCR.
            result.info["msa_field_bgr"] = wide
        result.info["msa_content_height"] = self.height
        return result

    def _offset(self, x, y):
        for start, end, height, offset in self._bands():
            if y < height and start <= x < end:
                return offset
        return self.extra // 2

    def point(self, x, y):
        if not 0 <= x < BASE[0] or not 0 <= y < BASE[1]:
            raise ValueError("输入坐标超出游戏画面")
        return (min(round((x + self._offset(x, y)) * self.width / (BASE[0] + self.extra)), self.width - 1),
                min(round(y * self.height / BASE[1]), self.height - 1))

    def rect(self, box):
        x, y, w, h = box
        sx, sy = (BASE[0] + self.extra) / self.width, BASE[1] / self.height
        for offset in (0, self.extra // 2, self.extra):
            a, b, width, height = round(x * sx) - offset, round(y * sy), round(w * sx), round(h * sy)
            if not (0 <= a < a + width <= BASE[0] and 0 <= b < b + height <= BASE[1]):
                continue
            if all(self._offset(px, py) == offset
                   for px in (a, a + width - 1) for py in (b, b + height - 1)):
                return [a, b, width, height]
        raise ValueError("请在同一游戏区域内选择图标")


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
        if (isinstance(self.current, WideViewport) and isinstance(self.bound, WideViewport)
                and self.current.frame == self.bound.frame and self.current.sides != self.bound.sides):
            from .ui_stability import reset_observations

            reset_observations()
            self.bound = None
        if self.current and self.bound and self.current != self.bound:
            from .adb import DeviceError

            self.current = None
            raise DeviceError("运行中分辨率发生变化，已停止输入。请重新运行。")
        if self.current:
            deferred = pc_crops and platform == "PC" and self.bound == PCFrame.viewport
            self.bound = self.current
            fast = isinstance(self.current, WideViewport) or (
                image.size == (1920, 1080) and (fast_pc if platform == "PC" else fast_android)
            )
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

    def point(self, x, y):
        from .adb import DeviceError

        if not self.current:
            raise DeviceError("未确认支持的横屏游戏区域，已停止输入")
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
