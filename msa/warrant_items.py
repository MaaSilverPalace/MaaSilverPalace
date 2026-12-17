"""Inventory evidence for the calibrated two-card level reward dialog."""

import base64

from . import screens
from .free_rewards import PREVIEW_SIZE
from .warrant import inside

SLOTS = (596, 684)


def detail_header(view):
    return (
        view.scene == "item_detail"
        and not screens.overlay(view)
        and screens.at(view, "道具详情", 294, 112, 20, 10, 0.94)
        and screens.at(view, "当前拥有数量", 379, 406, 19, 10, 0.94)
        and screens.at(view, "获得途径", 580, 350, 45, 100)
    )


def enrich(view, image):
    """Check the small ornate X, selection border and both adjacent thumbnails."""
    if not detail_header(view):
        return
    import numpy as np
    from PIL import Image

    from .vision import Hit

    rgb = np.asarray(image.convert("RGB"))
    corner = rgb[96:139, 1026:1069].min(2) > 125
    y, x = np.where(corner)
    if (
        not 165 <= len(x) <= 320
        or ((np.abs(x - y) < 6) | (np.abs(42 - x - y) < 6)).mean() < 0.90
        or min(corner[i : i + 14, j : j + 14].sum() for i in (4, 25) for j in (4, 25))
        < 30
    ):
        return
    view.hits.append(Hit("关闭道具详情", (1026, 96, 43, 43), 1, "item_x"))
    icons = []
    for center in SLOTS:
        if all(
            (rgb[609:671, x - 2 : x + 3].min(2) > 175).sum() >= 60
            for x in (center - 35, center + 35)
        ):
            view.hits.append(
                Hit("已选物品", (center - 31, 608, 62, 62), 1, "item_focus")
            )
        thumb = image.crop((center - 31, 608, center + 31, 670)).convert("RGB")
        icons.append(
            thumb.resize(
                (PREVIEW_SIZE, PREVIEW_SIZE), Image.Resampling.LANCZOS
            ).tobytes()
        )
    view.detail_icons = tuple(icons)


def close_button(view):
    close = view.single("item_x")
    if close and inside(close, (1047, 117), 4, 4) and detail_header(view):
        return close


def matching_slot(view, row, index):
    """Read an item only if both miniature icons agree with both receipt cards."""
    if (
        not close_button(view)
        or len(view.detail_icons) != 2
        or len(row.get("icons", ())) != 2
        or not (mark := view.single("item_focus"))
        or mark.point != (SLOTS[index], 639)
    ):
        return None
    import numpy as np

    for current, ref in zip(view.detail_icons, row["icons"]):
        a = np.frombuffer(current, dtype=np.uint8).astype(float)
        b = np.frombuffer(base64.b64decode(ref, validate=True), dtype=np.uint8)
        if (
            len(a) != PREVIEW_SIZE**2 * 3
            or len(a) != len(b)
            or min(a.std(), b.std()) < 12
            or np.abs(a - b).mean() > 19
            or np.corrcoef(a, b)[0, 1] < 0.86
        ):
            return None
    title = screens.value(view, r"[\u4e00-\u9fff·]{2,16}", 634, 169, 92, 11, 0.96)
    quantity = screens.value(view, screens.NUMBER, 379, 435, 20, 9, 0.96)
    if not title or not quantity:
        return None
    owned = int(quantity.replace(",", ""))
    return (title, owned) if owned >= row["drops"][index] else None


def resume_detail(runner, row, page):
    """Close a detail left by inspect_pair only when both reward icons still match."""
    from .flow import Manual

    if (
        row["state"] != "verified"
        or not row.get("receipt")
        or len(row.get("drops", ())) != 2
        or runner.last_state.mode != "ready"
    ):
        raise Manual("缺少本机行录物品记录，请手动关闭详情")
    for index in range(2):
        if matched := matching_slot(page, row, index):
            runner.wait(0.3)
            fresh = runner.observe()
            if (
                runner.last_state.mode == "ready"
                and matching_slot(fresh, row, index) == matched
                and (close := close_button(fresh))
            ):
                runner.wait(0)
                runner.device.tap(*close.point)
                runner.wait(0.75)
                return runner.until(
                    {"reward", "warrant_book"}, 8, "未确认返回行录物品弹窗"
                )
            break
    raise Manual("道具详情与已记录的行录回执不匹配，未操作")


def inspect_pair(runner, book, row):
    """Use only item icons and the verified X. Return whether the receipt is still open."""
    from .flow import Manual
    from .warrant_rewards import matches_receipt, receipt, receipt_button

    if len(row.get("icons", ())) != 2 or len(row.get("drops", ())) != 2:
        return True
    if (
        row != book.latest("level")
        or row["state"] != "verified"
        or not row.get("receipt")
    ):
        raise Manual("行录回执已变化，未查看物品")
    fresh = runner.observe()
    if (
        not receipt_button(fresh)
        or not matches_receipt(row, fresh)
        or runner.last_state.mode != "ready"
    ):
        raise Manual("等级奖励弹窗已变化，未查看物品")
    runner.wait(0)
    runner.device.tap(580, 297)
    runner.wait(1)
    page = runner.until(
        {"item_detail", "reward", "warrant_book"}, 8, "请关闭道具详情后核对行录"
    )
    if page.scene != "item_detail":
        return page.scene == "reward"
    details = []
    for index in range(2):
        first = matching_slot(page, row, index)
        runner.wait(0.28)
        page = runner.observe()
        if not first or first != matching_slot(page, row, index):
            break
        details.append(first)
        if index == 0:
            runner.wait(0)
            runner.device.tap(SLOTS[1], 639)
            runner.wait(0.85)
            page = runner.observe()
    if len(details) == 2 and details[0][0] != details[1][0]:
        labels = [d[0] for d in details]
        owned = [d[1] for d in details]
        note = "、".join(f"{label} ×{n}" for label, n in zip(labels, row["drops"]))
        book.save(
            row, "verified", "行录 · 已获得道具 · " + note, labels=labels, owned=owned
        )
    first_close = close_button(page)
    other_close = close_button(runner.observe())
    if not first_close or not other_close or first_close.point != other_close.point:
        raise Manual("请手动关闭道具详情，再核对行录")
    runner.wait(0)
    runner.device.tap(*other_close.point)
    runner.wait(0.75)
    again = runner.until({"reward", "warrant_book"}, 8, "未确认返回行录物品弹窗")
    if again.scene == "warrant_book":
        return False
    if (receipt(fresh, again) or {}).get("drops") != row["drops"]:
        raise Manual("返回后奖励物品不符，未点击确认")
    return True
