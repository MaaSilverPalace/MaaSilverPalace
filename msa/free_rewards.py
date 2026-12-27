"""Free item receipts. Never guess an item name from a count or inventory delta."""

import base64
import re
from uuid import uuid4

from . import screens

PREVIEW_SIZE = 40


def unsafe_prompt(view):
    return screens.free_claim_blocked(view) or len(view.find("dismiss")) > 1 or any(
        re.search("选择|购买|解锁|提交|兑换|消耗|继续挑战|再来|确定", h.text)
        for h in view.hits
        if not h.icon and h.score >= 0.55
    )


def dismissal_blocked(view):
    return screens.overlay(view, reward=True) or unsafe_prompt(view)


def close_button(view):
    if view.scene != "item_received" or screens.overlay(view):
        return None
    label = view.single("dismiss")
    if not label or label.text != "点击空白区域关闭" or label.score < 0.94:
        return None
    if abs(label.point[0] - 640) > 34 or abs(label.point[1] - 664) > 13:
        return None
    if unsafe_prompt(view):
        return None
    return label if screens.at(view, "已获得", 640, 156 if view.pc else 194, 22, 12, 0.92) else None


def read_center_count(view, image, read):
    """A lone digit is frequently omitted by the full-screen OCR detector."""
    if image.size != screens.BASE or not close_button(view):
        return
    import numpy as np
    from PIL import Image

    from .vision import Hit

    # One centred footer only. Reject extra digits, another slot or particles.
    view.reward_rgb = b""
    top = 437 if view.pc else 456
    band = np.asarray(image.crop((255, top, 1025, top + 17)).convert("RGB"))
    yy, xx = np.where(band.min(axis=2) > 165)
    minimum = 8 if view.pc else 10
    if len(xx) < 12 or not minimum <= int(yy.max() - yy.min()) <= 15:
        return
    left, right = int(xx.min()) + 255, int(xx.max()) + 255
    if abs((left + right) / 2 - 640) > 4 or right - left > 74:
        return
    width = right - left + 1
    # Only keep the centre of a single reward card. No screen, account text,
    # quantity label or input coordinates are included in this fixed-size crop.
    icon = image.crop((600, 354, 680, 434) if view.pc else (590, 352, 690, 452)).convert("RGB")
    thumb = icon.resize((PREVIEW_SIZE, PREVIEW_SIZE), Image.Resampling.LANCZOS)
    view.reward_rgb = thumb.tobytes()
    if any(abs(h.point[1] - top - 8) <= 13 and not h.icon for h in view.hits):
        return
    box = (left - 6, top - 1, width + 12, 19)
    amount = read(box)
    if (
        re.fullmatch("[1-9][0-9]{0,5}", amount)
        and (5 if view.pc else 7) * len(amount) <= width <= 15 * len(amount)
        and read((left - 10, top, width + 20, 17)) == amount
    ):
        view.hits.append(Hit(amount, box))


def confirmed_counts(first, second):
    if first.pc != second.pc:
        return []
    if first.pc and (first.rail_drops or second.rail_drops):
        if (not close_button(first) or not close_button(second)
                or not 1 <= len(first.rail_drops) == len(second.rail_drops) <= 8):
            return []
        pairs = zip(first.rail_drops, second.rail_drops)
        if not all(a == b and stable_icon(left, right) for (a, left), (b, right) in pairs):
            return []
        return [amount for amount, _ in first.rail_drops]

    def read(view):
        if view.reward_rgb == b"":
            return None
        hits = [
            h
            for h in view.hits
            if not h.icon
            and abs(h.point[1] - (445 if view.pc else 463)) <= 12
            and re.fullmatch(r"[1-9]\d{0,5}", h.text)
        ]
        if (
            len(hits) == 1
            and abs(hits[0].point[0] - 640) <= 20
            and hits[0].score >= 0.95
        ):
            return int(hits[0].text)

    count = read(first)
    return [count] if count and count == read(second) else []


def confirmed_icon(first, second):
    """Store pixels only for a stable card and an independently verified count."""
    a, b = first.reward_rgb, second.reward_rgb
    if not confirmed_counts(first, second) or not (
        close_button(first) and close_button(second)
    ):
        return None
    return stable_icon(a, b)


def stable_icon(a, b):
    if not a or not b or len(a) != len(b) or len(a) != PREVIEW_SIZE**2 * 3:
        return None
    import numpy as np

    left = np.frombuffer(a, dtype=np.uint8).astype(int)
    right = np.frombuffer(b, dtype=np.uint8)
    diff = np.abs(left - right)
    if (
        diff.mean() > 9
        or (diff > 32).mean() > 0.06
        or right.reshape(-1, 3).std(0).max() < 12
    ):
        return None
    return base64.b64encode(b).decode("ascii")


def record(book, name, counts, scope, icon=None):
    summary = "已核对「已获得」物品结果"
    if counts:
        summary += " · 弹窗数量 " + "、".join(map(str, counts)) + "，物品名称未确认"
    return book.save(
        {
            "kind": "free",
            "id": uuid4().hex,
            "task": {"name": name, "tab": scope, "progress": ""},
            "before": {"item": name},
            "after": {"confirmed": True},
        },
        "complete",
        f"{name} · {summary}",
        drops=counts,
        **({"icon": icon} if icon and len(counts) == 1 else {}),
    )
