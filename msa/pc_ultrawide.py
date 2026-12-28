"""21:9 PC layout. Keep UI detection and its inverse transform together."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

from PIL import Image

from .viewport import BASE, Viewport


def wide_field(image):
    return getattr(image, "info", {}).get("msa_field_bgr")


def field_image(image):
    """Use the uninterrupted scene for steering, keeping the HUD for interaction."""
    wide = wide_field(image)
    if wide is None:
        return image
    field = Image.frombytes("RGB", (wide.shape[1], wide.shape[0]), wide, "raw", "BGR")
    field.info["msa_bgr"] = wide
    return field


@cache
def _menu_anchor():
    """Reuse the packaged Esc envelope, independent of the user's calibrated controls."""
    import numpy as np

    from .capabilities import resolve_template

    resolved = resolve_template("mail", pc=True)
    if not resolved:
        return None
    path, (x, y, *_), _ = resolved
    with Image.open(path) as icon:
        return x, y, np.asarray(icon.convert("L"))


def _centered_menu(frame):
    """A decorative backdrop can be sharp even though both tile banks are centred."""
    import cv2
    import numpy as np

    anchor = _menu_anchor()
    if not anchor:
        return False
    x, y, icon = anchor
    scale = frame.height / BASE[1]
    left = frame.width / 2 + (x - BASE[0] / 2 - 8) * scale
    top = (y - 6) * scale
    w, h = icon.shape[1] + 16, icon.shape[0] + 12
    box = (left, top, left + w * scale, top + h * scale)
    patch = frame.resize((w, h), Image.Resampling.BOX, box=box).convert("L")
    # This only selects a layout. pc_ui.menu and target still verify each action.
    score = cv2.matchTemplate(np.asarray(patch), icon, cv2.TM_CCOEFF_NORMED).max()
    return bool(score >= .85)


@dataclass(frozen=True)
class WideViewport(Viewport):
    """The PC client keeps the UI scale tied to height, with three horizontal anchors."""

    wide = True
    sides: bool
    split: bool = False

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
            return cv2.countNonZero(cv2.Canny(gray, 110, 220)) > 130

        sides = not _centered_menu(frame) and (details(margin, end) or details(w - end, w - margin))
        split = False
        if sides:
            from .pc_warrant import active_tab

            # The Warrant's top tabs stay centred. Its counters and mission
            # columns move with the two edges, even inside the central band.
            left = w / 2 - 132 * scale
            icons = frame.resize((169, 49), Image.Resampling.BOX,
                                 box=(left, 18 * scale, left + 169 * scale, 67 * scale))
            # Bright scenery can mimic a ring. The bar itself has a dark backplate.
            split = np.asarray(icons).mean() < 85 and bool(active_tab(icons))
        return cls(frame.size, 0, 0, w, h, sides, split)

    def _bands(self):
        # Coordinates in the height-normalized image. Keep the top navigation bar
        # at the edges even when the rest of the window is a centred panel.
        height = BASE[1] if self.sides and not self.split else 100
        bands = ((0, 324, 0, height, 0), (852, BASE[0], 0, height, self.extra))
        if self.split:
            bands += ((0, 680, height, BASE[1], 0), (680, BASE[0], height, BASE[1], self.extra))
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
