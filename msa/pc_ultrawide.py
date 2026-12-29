"""21:9 PC layout. Keep UI detection and its inverse transform together."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial

from PIL import Image

from .pc_anchors import locate
from .viewport import BASE, Viewport


def wide_field(image):
    return getattr(image, "info", {}).get("msa_field_bgr")


def left_panel(image):
    """Return continuous pixels in coordinates measured from the left edge."""
    source = image.info.get("msa_wide_bgr")
    if source is None:
        return image
    return Image.frombytes("RGB", BASE, source[:, :BASE[0]].copy(), "raw", "BGR")


def left_reader(image, read):
    """Read only the requested region of that same panel, without copying a frame."""
    source = image.info.get("msa_wide_bgr")
    return read if source is None else partial(read, source=source)


def refresh_left(view, image, detect, box, matches):
    """Replace only a panel's own OCR fields, keeping unrelated warnings intact."""
    source = image.info.get("msa_wide_bgr")
    if source is None:
        return
    x, y, w, h = box
    observed = detect(box, source=source)
    view.hits[:] = [hit for hit in view.hits if hit.icon or not (
        x <= hit.point[0] < x + w and y <= hit.point[1] < y + h and matches(hit.text)
    )]
    # Newly visible warnings must reach the normal overlay and cost guards.
    view.hits.extend(hit for hit in observed if hit not in view.hits)


def tap_left(device, point):
    """Resolve controls measured from the left edge, including those outside the HUD."""
    if isinstance(getattr(device, "current", None), WideViewport):
        return device.tap(*point, left_panel=True)
    return device.tap(*point)


def field_image(image):
    """Use the uninterrupted scene for steering, keeping the HUD for interaction."""
    wide = wide_field(image)
    if wide is None:
        return image
    field = Image.frombytes("RGB", (wide.shape[1], wide.shape[0]), wide, "raw", "BGR")
    field.info["msa_bgr"] = wide
    return field


def field_crop(image, box, *, centered=False):
    """Read a continuous part of the scene without converting the entire wide frame."""
    wide = wide_field(image)
    if wide is None:
        return image.crop(box)
    left, top, right, bottom = box
    shift = (wide.shape[1] - BASE[0]) // 2 if centered else 0
    pixels = wide[top:bottom, left + shift:right + shift].copy()
    return Image.frombytes("RGB", (right - left, bottom - top), pixels, "raw", "BGR")


def coffee_gauge(image):
    """Keep the gauge and its badge centred, with the action button on the right."""
    if wide_field(image) is None:
        return image
    box = (832, 160, 992, 560)
    aligned = image.copy()
    aligned.paste(field_crop(image, box, centered=True), box)
    aligned.info.pop("msa_bgr", None)
    return aligned


@dataclass(frozen=True)
class WideViewport(Viewport):
    """The PC client keeps the UI scale tied to height, with three horizontal anchors."""

    wide = True
    sides: bool
    split: int = 0

    @property
    def extra(self):
        return round(self.width * BASE[1] / self.height) - BASE[0]

    @classmethod
    def from_frame(cls, frame):
        import cv2
        import numpy as np

        # The HUD and edge panels put controls outside the centred 16:9 area.
        w, h = frame.size
        scale = h / BASE[1]
        margin, end = round(15 * scale), round(205 * scale)

        def details(left, right):
            strip = frame.crop((left, round(130 * scale), right, round(620 * scale))).convert("L")
            gray = np.asarray(strip.resize((190, 490), Image.Resampling.BOX))
            edges = cv2.Canny(gray, 110, 220)
            # The centred training panel has a full-width divider. Its shimmer
            # can cross the pixel threshold but covers only 12–16 rows.
            return cv2.countNonZero(edges) > 130 and np.count_nonzero(edges.any(axis=1)) >= 20

        sides = not locate(frame, "mail", centered=True) and (
            details(margin, end) or details(w - end, w - margin))
        split = 0
        if sides and locate(frame, "coffee_header"):
            # The same heading stays put on both tabs. Daily history ends
            # left of the split, while Peak history starts on the right.
            split = 750
        elif sides:
            from .pc_warrant import active_tab

            # The Warrant's top tabs stay centred. Its counters and mission
            # columns move with the two edges, even inside the central band.
            left = w / 2 - 132 * scale
            icons = frame.resize((169, 49), Image.Resampling.BOX,
                                 box=(left, 18 * scale, left + 169 * scale, 67 * scale))
            # Bright scenery can mimic a ring. The bar itself has a dark backplate.
            if np.asarray(icons).mean() < 85 and active_tab(icons):
                split = 680
        return cls(frame.size, 0, 0, w, h, sides, split)

    def _bands(self):
        # Coordinates in the height-normalized image. Keep the top navigation bar
        # at the edges even when the rest of the window is a centred panel.
        height = BASE[1] if self.sides and not self.split else 100
        bands = ((0, 324, 0, height, 0), (852, BASE[0], 0, height, self.extra))
        if self.split:
            bands += ((0, self.split, height, BASE[1], 0), (self.split, BASE[0], height, BASE[1], self.extra))
        return bands

    def image(self, frame, *, fast_resize=False):
        import cv2

        from .vision_helpers import as_bgr

        if frame.size != self.frame:
            raise ValueError("画面大小发生变化")
        mid = self.extra // 2
        wide = cv2.resize(as_bgr(frame), (BASE[0] + self.extra, BASE[1]), interpolation=cv2.INTER_AREA)
        data = wide[:, mid:mid + BASE[0]].copy()
        for x, end, top, bottom, offset in self._bands():
            data[top:bottom, x:end] = wide[top:bottom, x + offset:end + offset]
        result = Image.frombytes("RGB", BASE, data, "raw", "BGR")
        result.info["msa_bgr"] = data
        # The panel source is independent of HUD detection. Both keys share
        # one array, but a centred page must not enable field steering.
        result.info["msa_wide_bgr"] = wide
        if self.sides:
            # The reward pin moves across the whole scene, including the
            # columns omitted when we align the edge controls for OCR.
            result.info["msa_field_bgr"] = wide
        result.info["msa_content_height"] = self.height
        return result

    def _offset(self, x, y):
        for start, end, top, bottom, offset in self._bands():
            if top <= y < bottom and start <= x < end:
                return offset
        return self.extra // 2

    def point(self, x, y, *, left_panel=False):
        if not 0 <= x < BASE[0] or not 0 <= y < BASE[1]:
            raise ValueError("输入坐标超出游戏画面")
        offset = 0 if left_panel else self._offset(x, y)
        return (min(round((x + offset) * self.width / (BASE[0] + self.extra)), self.width - 1),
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
