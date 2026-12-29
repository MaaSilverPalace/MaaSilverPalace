"""Small, height-scaled PC landmarks. The caller verifies the page and any action."""

from functools import cache

from PIL import Image

from .viewport import BASE


@cache
def _anchor(key):
    """Use built-in layout anchors independently of any user calibration."""
    import numpy as np

    from .capabilities import resolve_template

    resolved = resolve_template(key, pc=True)
    if not resolved:
        return None
    path, (x, y, *_), _ = resolved
    with Image.open(path) as icon:
        return x, y, np.asarray(icon.convert("L"))


def locate(frame, key, *, centered=False, threshold=.85, vertical_margin=6):
    """Return the observed box in normalized coordinates, or None."""
    import cv2
    import numpy as np

    anchor = _anchor(key)
    if not anchor:
        return None
    x, y, icon = anchor
    scale = frame.height / BASE[1]
    left = (x - 8) * scale
    if centered:
        left += (frame.width - BASE[0] * scale) / 2
    top = (y - vertical_margin) * scale
    w, h = icon.shape[1] + 16, icon.shape[0] + 2 * vertical_margin
    box = (left, top, left + w * scale, top + h * scale)
    patch = frame.resize((w, h), Image.Resampling.BOX, box=box).convert("L")
    scores = cv2.matchTemplate(np.asarray(patch), icon, cv2.TM_CCOEFF_NORMED)
    _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
    if score >= threshold:
        return x + dx - 8, y + dy - vertical_margin, icon.shape[1], icon.shape[0]
