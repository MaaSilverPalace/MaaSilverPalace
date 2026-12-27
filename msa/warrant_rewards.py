"""Free rewards on the Detective Warrant level rail, separate from Chronicle XP."""

import base64
import re
from dataclasses import dataclass

from . import free_rewards, screens, warrant
from .flow import Manual
from .ledger import Ledger, exclusive
from .ui_stability import near, stable_pair
from .vision import USER, Hit

TASK = {"tab": "level", "name": "行录等级奖励", "progress": ""}
CLAIM = (819, 664)


def enrich(view, image, read):
    """Only the red dot on the rail (not the Chronicle tab) and the black collect button."""
    if view.size != screens.BASE or view.scene != "warrant_book":
        return
    if view.pc:
        from .pc_warrant import rail

        return rail(view, image, read)
    import numpy as np

    tile = np.asarray(image.crop((120, 89, 134, 103)).convert("RGB")).astype(int)
    r, g, b = tile.transpose(2, 0, 1)
    dots = ((r > 175) & (r - g > 95) & (b < 100)).sum()

    def shade(left, right):
        block = image.crop((left, 652, right, 677)).convert("RGB")
        return (np.asarray(block).max(axis=2) < 38).mean()

    strips = (shade(715, 766), shade(874, 916))
    labels = [
        h
        for h in view.hits
        if not h.icon
        and h.score >= 0.58
        and 686 < h.point[0] < 950
        and 632 < h.point[1] < 690
    ]
    if dots <= 4 and max(strips) < 0.22 and not labels:
        view.hits.append(Hit("无等级奖励", (120, 89, 14, 14), 1, "rail_empty"))
        return
    if not 45 <= dots <= 145 or min(strips) < 0.90:
        return
    if len(labels) > 1 or any(
        # At 854 px the first horizontal stroke can fall outside the
        # detector rectangle. Both independent full labels below are mandatory.
        not re.fullmatch("一?键收取", h.text)
        or abs(h.point[0] - CLAIM[0]) > 20
        or abs(h.point[1] - CLAIM[1]) > 10
        for h in labels
    ):
        return
    rect = (773, 647, 94, 35)
    if read(rect) == "一键收取" and read((779, 651, 84, 27)) == "一键收取":
        view.hits.append(Hit("一键收取", rect, 1, "rail_collect"))


@dataclass(frozen=True)
class Rail:
    level: str
    xp: str
    weekly: str
    ready: bool
    point: tuple[int, int] = CLAIM

    def balances(self):
        return {
            "item": TASK["name"],
            "level": self.level,
            "xp": self.xp,
            "weekly": self.weekly,
        }


def _unsafe(view):
    return screens.overlay(view) or screens.free_claim_blocked(view) or any(
        re.search("充值|购买等级|确认|取消|支付|兑换|解锁条件|选择奖励|返还|领取奖励|消耗|是否", h.text)
        for h in view.hits if not h.icon and h.score >= .55
    )


def inspect(view, *, require_stats=True):
    if (
        view.scene != "warrant_book"
        or view.size != screens.BASE
        or view.dark
        or view.transition
        or _unsafe(view)
        or not warrant.exit_button(view)
        or not screens.at(view, "等级购买", *( (919, 181) if view.pc else (796, 142) ), 28, 12, 0.9)
        or not view.single("warrant_log")
    ):
        return None
    meta = warrant.metadata(view)
    flags = [h for h in view.hits if h.icon in ("rail_collect", "rail_empty")]
    if len(flags) != 1 or (require_stats and not all(meta[k] for k in ("level", "xp", "weekly"))):
        return None
    mark = flags[0]
    ready = mark.icon == "rail_collect"
    if view.pc:
        from .pc_warrant import BADGE, collect_position

        if ready and not collect_position(mark):
            return None
        if not ready and mark.box != BADGE:
            return None
        return Rail(meta["level"], meta["xp"], meta["weekly"], ready, mark.point)
    if ready and (mark.text != "一键收取" or not warrant.inside(mark, CLAIM, 12, 10)):
        return None
    if not ready and not warrant.inside(mark, (127, 96), 3, 3):
        return None
    return Rail(meta["level"], meta["xp"], meta["weekly"], ready, mark.point)


def stable(runner, *, initial=None, quick=False):
    pc = getattr(runner.device, "is_pc", False) is True
    known = initial.balances() if initial else {}

    def read(index):
        if index == 0 and initial:
            return initial
        page = runner.observe()
        if (page.pc != pc or page.size != screens.BASE or _unsafe(page)
                or page.scene not in {"warrant_book", "unknown", "black", "world_loading"}):
            raise Manual("未确认行录页，未收取等级奖励")
        current = inspect(page, require_stats=not quick)
        if not current or runner.last_state.mode != "ready":
            return None
        if initial and initial.ready and not current.ready:
            raise Manual("行录领取状态已变化，未提交")
        # A compact header can omit stats, but two legible readings must agree.
        balances = current.balances()
        for field, value in balances.items():
            if known.get(field) and value and value != known[field]:
                raise Manual("行录等级或经验已变化，未提交")
            if value:
                known[field] = value
        return current if all(balances[k] for k in known if known[k]) else None

    pair = stable_pair(
        runner.wait, read,
        lambda a, b: a.ready == b.ready and a.balances() == b.balances() and near(a.point, b.point, 10),
        interval=.25,
    )
    if pair:
        return pair[1]
    raise Manual("等级、行录红点或一键收取按钮不明确，未点击")


def submit(runner, book, state, *, quick=False):
    """Called with the resource lock held. Persist before the only collection input."""
    if (
        runner.options.claim_levels is not True
        or runner.task != "warrant"
        or not runner.serial
        or runner.serial != book.serial
        or not state.ready
    ):
        raise Manual("未启用行录等级奖励领取")
    state = stable(runner, initial=state, quick=quick)
    before = state.balances()
    entry = book.preview(
        "level",
        TASK,
        before,
        "等级奖励 · 已确认一键收取" if quick else f"行录 {state.level} 级 · 已确认一键收取",
        {"claim_levels": True},
        replay=True,
    )
    _reserve_click(runner, "等级奖励")
    return book.boundary(entry, runner, state.point, "正在领取等级奖励")


def receipt_button(view):
    """Only the right-hand close button on this specific post-claim receipt."""
    if (
        view.scene != "reward"
        or view.guard
        or view.transition
        or not screens.at(view, "获得道具", 640, 194, 18, 10, 0.93)
        or not screens.at(view, "解锁「真相的通途」可额外获取", 640, 412, 26, 12)
        or not screens.at(view, "解锁「真理的信标」", 495, 654, 24, 12)
    ):
        return None
    button = screens.at(view, "确认", 779, 654, 14, 9, 0.94)
    if button and not any(
        not h.icon
        and h is not button
        and h.score >= 0.55
        and (
            re.search(
                "购买|支付|是否|选择|取消|追加|兑换|消耗|重新|确认|确定|花费|充值|不足|补充|领取|登录|返回|重试|挑战|立即",
                h.text,
            )
            or (
                "解锁" in h.text
                and h.text not in ("解锁「真理的信标」", "解锁「真相的通途」可额外获取")
            )
            or (
                633 <= h.point[1] <= 686
                and 652 <= h.point[0] <= 904
                and not (h.point[0] >= 883 and h.text in ("。", "+", "·"))
            )
        )
        for h in view.hits
    ):
        return button


def read_drops(view, image, read):
    """Read the granted row only. Never include the locked paid-track preview."""
    plain = view.scene == "item_received"
    if not level_popup(view) or image.size != screens.BASE:
        return
    import numpy as np
    from PIL import Image

    from .free_rewards import PREVIEW_SIZE

    view.rail_drops = ()
    compact = view.pc and plain
    top = (436 if compact else 455) if plain else 353
    half_step = 48 if compact else 60
    strip = np.asarray(image.crop((120, top, 1160, top + 20)).convert("RGB"))
    y, x = np.where(strip.min(axis=2) > 155)
    columns = np.unique(x)
    groups = np.split(columns, np.where(np.diff(columns) > 16)[0] + 1)
    if not len(columns) or len(groups) > 8:
        return
    drops = []
    labels = [
        h
        for h in view.hits
        if not h.icon and h.score >= 0.6 and abs(h.point[1] - top - 9) <= 10
    ]
    for i, group in enumerate(groups):
        center = 640 + (2 * i + 1 - len(groups)) * half_step
        rows = y[(x >= group.min()) & (x <= group.max())]
        width = int(group.max() - group.min()) + 1
        if (
            abs(120 + (int(group.min()) + int(group.max())) / 2 - center) > 4
            or not (8 if compact else 10) <= int(rows.max() - rows.min()) <= 15
            or not (5 if compact else 6) <= width <= 78
        ):
            return
        half = max(12, (width + 13) // 2)
        value = read((center - half, top, half * 2, 20))
        if (
            not re.fullmatch("[1-9][0-9]{0,5}", value)
            or not (5 if compact else 6) * len(value) <= width <= 15 * len(value)
            or read((center - half - 4, top, half * 2 + 8, 19)) != value
        ):
            return
        matches = [h for h in labels if abs(h.point[0] - center) <= 16]
        if len(matches) > 1 or any(h.text != value for h in matches):
            return
        if matches:
            labels.remove(matches[0])
        bottom = (434 if compact else 452) if plain else 351
        radius = 40 if compact else 50
        icon = image.crop((center - radius, bottom - radius * 2, center + radius, bottom)).convert("RGB")
        thumb = icon.resize((PREVIEW_SIZE, PREVIEW_SIZE), Image.Resampling.LANCZOS)
        drops.append((int(value), thumb.tobytes()))
    if not labels:
        view.rail_drops = tuple(drops)


def level_popup(view):
    # Some free levels only show a centered item and a blank-area close.
    if view.scene == "item_received":
        return free_rewards.close_button(view)
    return receipt_button(view)


def receipt(first, second):
    from .free_rewards import stable_icon

    if first.pc != second.pc:
        return None
    plain = first.scene == "item_received"
    if plain and not (first.rail_drops or second.rail_drops):
        icon = free_rewards.confirmed_icon(first, second)
        if icon:
            return {
                "plain": True,
                "drops": free_rewards.confirmed_counts(first, second),
                "icons": [icon],
            }
        return None
    if first.scene != second.scene or not level_popup(first) or not level_popup(second):
        return None
    counts = [n for n, _ in first.rail_drops]
    if not counts or counts != [n for n, _ in second.rail_drops]:
        return {"drops": []}
    icons = [
        stable_icon(a[1], b[1]) for a, b in zip(first.rail_drops, second.rail_drops)
    ]
    if not all(icons):
        return {"drops": []}
    return {"drops": counts, "icons": icons, **({"plain": True} if plain else {})}


def record_receipt(book, row, first, second):
    proof = receipt(first, second)
    if (
        not proof
        or (not proof["drops"] and (first.rail_drops or second.rail_drops))
        or row["state"] != "pending"
        or row != book.latest("level")
    ):
        raise Manual("行录物品回执不匹配，请核对原记录")
    text = "、".join(f"×{n}" for n in proof["drops"])
    return book.save(
        row,
        "verified",
        "行录 · 已获得道具" + (" · " + text if text else ""),
        receipt=True,
        **proof,
    )


def _has_details(view):
    return bool(view.rail_drops or view.reward_rgb) or any(
        h.text.isdecimal() and 420 <= h.point[1] <= 490 for h in view.hits
    )


def _unitemized(view):
    return bool(free_rewards.close_button(view)) and not _has_details(view)


def matches_receipt(row, view):
    """The quantity alone is insufficient if a saved icon is available."""
    from .free_rewards import stable_icon

    if row.get("unitemized"):
        return not row.get("drops") and not row.get("icons") and _unitemized(view)
    if row.get("plain") and not view.rail_drops:
        icons = row.get("icons")
        if not isinstance(icons, list) or len(icons) != 1:
            return False
        try:
            return bool(
                free_rewards.close_button(view)
                and row.get("drops") == free_rewards.confirmed_counts(view, view)
                and stable_icon(
                    base64.b64decode(icons[0], validate=True), view.reward_rgb
                )
            )
        except (ValueError, TypeError):
            return False
    if (view.scene == "item_received") != bool(row.get("plain")):
        return False
    if row.get("drops") == []:
        return not view.rail_drops and not row.get("icons")
    if row.get("drops") != [n for n, _ in view.rail_drops]:
        return False
    icons = row.get("icons")
    if not isinstance(icons, list):
        return False
    try:
        return len(icons) == len(view.rail_drops) and all(
            stable_icon(base64.b64decode(icon, validate=True), raw)
            for icon, (_, raw) in zip(icons, view.rail_drops)
        )
    except (ValueError, TypeError):
        return False


_POPUP_TRANSIENT = {"unknown", "black", "world_loading"}


def _other_prompt(view):
    return any(
        re.search("购买|支付|消耗|是否|取消|充值|兑换|选择", h.text)
        for h in view.hits if not h.icon and h.score >= .55
    )


def _popup_control(runner, view, origin, expected):
    if (view.pc != origin.pc or view.size != origin.size or view.guard
            or screens.free_claim_blocked(view) or _other_prompt(view)
            or view.scene not in _POPUP_TRANSIENT | {expected}):
        raise Manual("行录物品弹窗已变化，未操作")
    if view.scene == expected and runner.last_state.mode == "ready":
        return level_popup(view)
    return None


def finish(runner, book, row, *, popup=False):
    if (
        row != book.latest("level")
        or row["state"] != "verified"
        or not row.get("receipt")
    ):
        raise Manual("缺少行录领取回执，不会重复提交")
    if popup:
        first = runner.observe()
        expected = "item_received" if row.get("plain") else "reward"

        def read(index):
            view = runner.observe() if index else first
            button = _popup_control(runner, view, first, expected)
            if (button or view.rail_drops or view.reward_rgb) and not matches_receipt(row, view):
                raise Manual("物品弹窗已变化，未操作")
            return button

        pair = stable_pair(runner.wait, read, lambda a, b: near(a.point, b.point, 6))
        if not pair or row != book.latest("level"):
            raise Manual("物品弹窗已变化，未操作")
        runner.wait(0)
        runner.device.tap(*pair[1].point)
        runner.wait(0.8)
        runner.until(
            {"warrant_book"},
            runner.timing.page_seconds,
            "确认后未回到行录",
            check=lambda v: bool((page := inspect(v)) and not page.ready),
        )
    after = stable(runner)
    if after.ready or after.balances() != row["before"]:
        raise Manual("行录、等级或经验有变化，未核实收取，不会重复点击")
    note = row["message"] + " · 一键收取和红点已消失"
    book.save(row, "complete", note, after=after.balances())
    return True


def verify_popup(runner, book, row, *, inspect_items=False):
    from .warrant_items import inspect_pair

    first = runner.until(
        {"reward", "item_received"},
        runner.timing.page_seconds,
        "未识别到等级奖励弹窗，已停止",
        check=level_popup,
    )
    # A quantity becoming visible is not the same as two contradictory
    # receipts. Require a consecutive matching pair before saving or closing.
    attempts = 8 if first.scene == "item_received" else 5
    seen_drops = False
    unitemized = first.scene == "item_received"

    def read(index):
        nonlocal seen_drops, unitemized
        view = runner.observe() if index else first
        button = _popup_control(runner, view, first, first.scene)
        seen_drops |= bool(view.rail_drops)
        unitemized = unitemized and not _has_details(view)
        return (view, button, index) if button else None

    def same(a, b):
        if not near(a[1].point, b[1].point, 6):
            return False
        proof = receipt(a[0], b[0])
        return bool(proof and (proof["drops"] or not seen_drops)) or (
            unitemized and b[2] == attempts - 1
        )

    pair = stable_pair(runner.wait, read, same, attempts=attempts, interval=.4)
    if not pair:
        raise Manual("已提交等级奖励领取，物品数量或图标不一致，未重复领取")
    if not unitemized:
        row = record_receipt(book, row, pair[0][0], pair[1][0])
    else:
        if row["state"] != "pending" or row != book.latest("level"):
            raise Manual("已提交等级奖励领取，物品数量或图标不一致，未重复领取")
        # Only acknowledge the stable receipt. finish still requires the same
        # level and XP, with the claim button and notification dot both gone.
        row = book.save(row, "verified", "行录 · 已获得，未识别物品明细",
                        receipt=True, plain=True, drops=[], unitemized=True)
    popup = row.get("plain") or not inspect_items or inspect_pair(runner, book, row)
    return finish(runner, book, book.latest("level"), popup=popup)


def archive(runner, book, row):
    """Explicit local disposition of an old, unverifiable rail. No navigation."""
    if (
        row != book.latest("level")
        or row.get("task") != TASK
        or row.get("state") not in ("pending", "verified")
        or row.get("options") != {"claim_levels": True}
    ):
        raise Manual("无法匹配原行录记录，未归档")
    current = stable(runner)
    if current.balances() == row["before"]:
        raise Manual("行录等级与经验未变化，请先核对上次结果，未归档")
    runner.wait(0)
    book.save(
        row,
        "expired",
        "手动归档 · 行录等级或经验已变化，原领取未核实",
        observed=current.balances(),
    )


def review(runner, book, row):
    """Resume an interrupted receipt, never the collection input itself."""
    from datetime import datetime

    if (
        not runner.serial
        or book.serial != runner.serial
        or row != book.latest("level")
        or row.get("task") != TASK
        or row.get("state") not in ("pending", "verified")
        or row.get("options") != {"claim_levels": True}
    ):
        raise Manual("无法匹配原行录领取记录")
    runner.claim_started = True
    now = runner.observe()
    if runner.last_state.mode != "ready":
        raise Manual("正在等待行录画面稳定，未操作")
    if now.scene in ("reward", "item_detail", "item_received"):
        age = (datetime.now() - datetime.fromisoformat(row["at"])).total_seconds()
        if not 0 <= age <= 180:
            raise Manual("物品回执已超时或不符，请手动回到行录核对")
        if now.scene == "item_detail":
            from .warrant_items import resume_detail

            now = resume_detail(runner, row, now)
            if now.scene == "warrant_book":
                return finish(runner, book, row)
        if not level_popup(now):
            raise Manual("物品回执不符，请手动回到行录核对")
        if row["state"] == "pending":
            return verify_popup(runner, book, row)
        return finish(runner, book, row, popup=True)
    if now.scene not in {"home", *warrant.PAGES}:
        raise Manual("请回到侦探行令核对等级奖励")
    if now.scene != "warrant_book":
        warrant.open_warrant(runner, [], scope="核对上次行录")
    if row["state"] == "verified":
        return finish(runner, book, row)
    state = stable(runner)
    if state.ready or state.balances() != row["before"]:
        raise Manual("上次行录领取尚未核实，不会重复点击")
    book.save(row, "expired", "已无可领取等级奖励，但未记录到原回执，物品待人工核对")
    raise Manual("原回执缺失，未计入物品收支。当前已无可领取等级奖励")


def resume(runner, root=None):
    """Review before claiming any new XP, while the original header can still match."""
    if (
        not runner.serial
        or runner.task != "warrant"
        or runner.options.claim_levels is not True
    ):
        raise Manual("未授权此设备核对行录等级奖励")
    root = USER if root is None else root
    with exclusive(root):
        book = Ledger(runner.serial, runner.emit, root)
        previous = book.latest("level")
        if previous and previous["state"] in ("pending", "verified"):
            return review(runner, book, previous)
    return False


def _reserve_click(runner, name):
    token = ("warrant", runner.round_number, name, "collect_all")
    if runner.sent[token]:
        raise Manual(name + "一键收取已点击过，不重复提交")
    runner.wait(0)
    runner.sent[token] += 1
    runner.claim_started = True


def _dismiss_if_present(runner):
    """Close a free award once, allowing its first frame to be incomplete."""
    from .flow import stable as same_button

    runner.wait(1.1)
    view = runner.observe()
    receipts = {"reward", "item_received"}
    # The old Chronicle button can survive the tap for several frames. A settled
    # page without a popup needs no additional screenshot or receipt check.
    pos = (937, 658) if view.pc else (818, 664)

    def old_log(page):
        return page.scene == "warrant_log" and screens.at(page, "一键收取", *pos, 18, 12, .92)

    if not old_log(view) and view.scene not in receipts | _POPUP_TRANSIENT:
        return
    receipt = None

    def read(index):
        nonlocal receipt
        fresh = runner.observe() if index else view
        if (fresh.pc != view.pc or fresh.size != view.size or fresh.guard
                or screens.free_claim_blocked(fresh)):
            raise Manual("行令奖励弹窗已变化，未点击确认")
        if receipt is None and fresh.scene in warrant.PAGES and not screens.overlay(fresh):
            return None if old_log(fresh) else (fresh, None)
        if (fresh.scene not in _POPUP_TRANSIENT | ({receipt} if receipt else receipts)
                or _other_prompt(fresh)):
            raise Manual("行令奖励弹窗已变化，未点击确认")
        if fresh.scene in receipts:
            receipt = fresh.scene
        close = level_popup(fresh)
        return (fresh, close) if close and runner.last_state.mode == "ready" else None

    def same(a, b):
        if not a[1] or not b[1]:
            return a[1] is b[1] is None
        return same_button(*a, *b)

    pair = stable_pair(runner.wait, read, same, interval=.2)
    if not pair or not pair[1][1]:
        return
    runner.wait(0)
    runner.device.tap(*pair[1][1].point)
    runner.wait(runner.timing.post_tap_ms / 1000)


def click_once(runner, name, point):
    _reserve_click(runner, name)
    runner.device.tap(*point)
    runner.log(f"侦探行令 · 已点击{name}一键收取")
    _dismiss_if_present(runner)


def run(runner, *, root=None):
    if (
        not runner.serial
        or runner.task != "warrant"
        or runner.options.claim_levels is not True
    ):
        raise Manual("未授权此设备领取行录等级奖励")
    root = USER if root is None else root
    with exclusive(root):
        book = Ledger(runner.serial, runner.emit, root)
        previous = book.latest("level")
        if previous and previous["state"] in ("pending", "verified"):
            return review(runner, book, previous)
        view, _ = warrant.open_warrant(runner, [], quick=True)
        state = inspect(view, require_stats=False)
        if _unsafe(view):
            raise Manual("行录有弹窗或消耗提示，未收取等级奖励")
        if not state or not state.ready:
            state = stable(runner, initial=state, quick=True)
        if not state.ready:
            runner.log("行录 · 暂无可领取的等级奖励")
            return False
        entry = submit(runner, book, state, quick=True)
        book.save(entry, "complete", "行录 · 已点击等级奖励一键收取", submitted=True)
    # The completed ledger entry already emits this exact message to the desktop.
    _dismiss_if_present(runner)
    return True
