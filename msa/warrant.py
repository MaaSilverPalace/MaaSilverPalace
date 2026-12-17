"""Detective's Warrant navigation and per-tab inspection."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, replace

from PIL import ImageStat

TABS = {"day": "当日纪事", "week": "本周纪事", "season": "本期纪事"}
PAGES = {"warrant_book": "行录", "warrant_log": "纪事", "warrant_preview": "动机预览"}
BUTTONS = {
    "warrant": (1060, 314),
    "warrant_log": (100, 210),
    "warrant_book": (100, 126),
    "warrant_close": (1185, 42),
    **{f"warrant_{key}": (285, 289 + 80 * i) for i, key in enumerate(TABS)},
}


def inside(hit, pos, dx=24, dy=17):
    x, y = hit.point
    return hit.score >= 0.84 and abs(x - pos[0]) < dx and abs(y - pos[1]) < dy


def exit_button(view):
    """The shared and Warrant-specific templates can both match the same X."""
    from . import screens

    if view.scene not in PAGES or screens.overlay(view):
        return None
    hits = [h for h in view.hits if h.icon in ("close", "warrant_close")]
    if not hits or any(not inside(h, BUTTONS["warrant_close"], 12, 10) for h in hits):
        return None
    best = max(hits, key=lambda h: h.score)
    if best.score < 0.90:
        return None
    if any(max(abs(a - b) for a, b in zip(h.point, best.point)) > 5 for h in hits):
        return None
    return replace(best, text="关闭侦探行令", icon="warrant_close")


def page(view):
    if view.size != (1280, 720) or not any(
        t.text == "侦探行令" and inside(t, (154, 30), 40, 11) for t in view.hits
    ):
        return ""
    matches = [
        k
        for k, name in PAGES.items()
        if any(t.text == name and inside(t, (160, 54), 48, 11) for t in view.hits)
    ]
    return matches[0] if len(matches) == 1 else ""


def enrich(view, image, recognize):
    """Read ambiguous digits with a small ROI. Identify the actual highlighted tab."""
    from .vision import Hit

    kind = page(view)
    if kind not in {"warrant_book", "warrant_log"}:
        return
    box = (168, 104, 46, 45)
    level = recognize(box)
    if re.fullmatch(r"[1-9]\d{0,2}", level):
        view.hits.append(Hit(level, box, 1, "warrant_level"))
    info = metadata(view)
    if not info["remaining"]:
        box = (154, 647, 169, 26)
        remaining = recognize(box)
        if remaining.startswith("剩余时间"):
            view.hits.append(Hit(remaining, box, 1))
    if not info["weekly"]:
        box = (836, 122, 194, 28) if kind == "warrant_log" else (520, 122, 194, 28)
        weekly = recognize(box)
        if weekly.startswith("本周经验上限"):
            view.hits.append(Hit(weekly, box, 1))
    if kind != "warrant_log":
        return
    if (
        not view.find("warrant_day")
        and view.single("warrant_week")
        and view.single("warrant_season")
    ):
        candidates = [
            h
            for h in view.hits
            if not h.icon
            and h.text == "当目纪事"
            and h.score >= 0.90
            and inside(h, BUTTONS["warrant_day"])
        ]
        if len(candidates) == 1 and recognize((244, 277, 86, 28)) == TABS["day"]:
            view.hits.append(replace(candidates[0], text=TABS["day"]))
    if not all(view.single("warrant_" + k) for k in TABS):
        return
    light = [
        ImageStat.Stat(image.crop((365, y, 409, y + 15)).convert("L")).mean[0]
        for y in (292, 372, 452)
    ]
    if sum(x > 160 for x in light) != 1 or sum(x < 105 for x in light) != 2:
        return
    view.active_warrant = list(TABS)[light.index(max(light))]
    # The full-frame pass can drop 角 or 角色 in this narrow title. Confirm against
    # the actual pixels and the same count, never fill in a guessed target.
    for i, h in enumerate(view.hits):
        if (
            not h.icon
            and 516 < h.point[0] < 700
            and 221 < h.point[1] < 546
            and view.active_warrant == "week"
            and (missing := re.fullmatch(r"赠送任意色?(\d+)次礼物", h.text))
        ):
            expected = f"赠送任意角色{missing[1]}次礼物"
            corrected = recognize((513, h.point[1] - 13, 182, 26))
            if 225 <= h.point[1] <= 232:
                # After reordering, the clipped first line sometimes starts
                # exactly on the top mask. Read two independent title crops.
                if corrected != expected or "意色" not in h.text:
                    corrected = recognize((510, 214, 181, 30))
                    if corrected != recognize((511, 213, 183, 32)):
                        continue
            elif "意色" not in h.text and corrected != recognize(
                (511, h.point[1] - 15, 181, 30)
            ):
                continue
            if corrected == expected:
                view.hits[i] = replace(h, text=corrected)
    for _, y in anchors(view):
        if y + 61 < 607 and not meters(view, y):
            rect = (514, y + 36, 134, 25)
            text = recognize(rect)
            if not ratio(text):
                rect = (553, y + 36, 53, 24)
                text = recognize(rect)
                if not ratio(text) and view.active_warrant == "day" and 535 <= y <= 543:
                    # The footer clips the last strip of the fourth meter.
                    # Accept only the same legible fraction in two tight crops.
                    rect = (558, 580, 46, 12)
                    text = recognize(rect)
                    if text != recognize((552, 580, 58, 13)):
                        continue
                if not re.fullmatch(r"\d/\d", text):
                    continue
            if ratio(text):
                view.hits.append(Hit(text, rect, 1))


def ratio(value):
    match = re.fullmatch(r"(\d{1,8})/([1-9]\d{0,7})", value)
    return value if match and int(match[1]) <= int(match[2]) else ""


def unique(values):
    items = set(filter(None, values))
    return items.pop() if len(items) == 1 else ""


def metadata(view):
    labels = [t for t in view.hits if t.score >= 0.78]
    level = unique(
        t.text
        for t in labels
        if inside(t, (192, 125), 32, 26) and re.fullmatch(r"[1-9]\d{0,2}", t.text)
    )
    xp = unique(ratio(t.text) for t in labels if inside(t, (273, 134), 66, 18))
    weekly = unique(
        ratio(t.text.removeprefix("本周经验上限").lstrip(":："))
        for t in labels
        if t.text.startswith("本周经验上限")
        and 475 < t.point[0] < 1020
        and 116 < t.point[1] < 151
    )
    remaining = unique(
        m[1].replace("小", "").replace("时", "小时")
        for t in labels
        if inside(t, (240, 663), 115, 23)
        and (
            m := re.fullmatch(
                r"剩余时间[:：]((?:\d{1,3}天)?(?:\d{1,2}小?时)?(?:\d{1,2}分)?)", t.text
            )
        )
    )
    offer = any(
        "解锁" in t.text and "真理的信标" in t.text and inside(t, (1080, 667), 134, 25)
        for t in labels
    )
    return {
        "level": level,
        "xp": xp,
        "weekly": weekly,
        "remaining": remaining,
        "offer": offer,
    }


def anchors(view):
    return sorted(
        [
            (re.sub(r"^完成任务[一—–－-]{1,3}", "完成任务 · ", h.text), y)
            for h in view.hits
            if not h.icon
            and h.score >= 0.82
            and 516 < h.point[0] < 810
            and 221 < (y := h.point[1]) < 546
            and 3 <= len(h.text) <= 42
            and re.search(r"[\u4e00-\u9fff]{2}", h.text)
            and not re.search(r"UID|\d{9,}|账号|手机号|验证码", h.text, re.IGNORECASE)
        ],
        key=lambda p: p[1],
    )


def meters(view, y):
    return [
        ratio(t.text)
        for t in view.hits
        if 520 < t.point[0] < 660
        and abs(t.point[1] - y - 48) < 14
        and t.score >= 0.72
        and ratio(t.text)
    ]


@dataclass(frozen=True)
class Mission:
    tab: str
    name: str
    progress: str
    status: str


def missions(view):
    if page(view) != "warrant_log" or view.active_warrant not in TABS:
        return []
    rows = []
    for name, y in anchors(view):
        meter = unique(meters(view, y))
        button = unique(
            t.text
            for t in view.hits
            if 992 < t.point[0] < 1120
            and abs(t.point[1] - y - 20) < 13
            and t.score >= 0.82
            and t.text in ("已领取", "前往", "进行中", "领取", "可领取", "已完成")
        )
        if not meter and not button:
            continue
        status = {"领取": "可领取", "前往": "进行中"}.get(button, button or "待核对")
        if meter:
            a, b = map(int, meter.split("/"))
            if status in ("可领取", "已领取", "已完成") and a < b:
                status = "待核对"
            if not button and a < b:
                status = "进行中"
        rows.append(Mission(view.active_warrant, name, meter, status))
    return rows


def walk_tab(runner, view, tab, *, compact=False):
    """Yield settled frames only, stopping at confirmed list boundaries."""
    from .flow import Manual

    def verify(v):
        from . import screens

        if (
            runner.last_state.mode != "ready"
            or screens.overlay(v)
            or v.scene != "warrant_log"
            or v.active_warrant != tab
            or not missions(v)
        ):
            raise Manual("纪事列表或选中页签不明确，已停止滚动")
        return v

    def signature(v):
        return tuple(name for name, _ in anchors(v))

    def unchanged(first, second):
        return signature(first) == signature(second) and all(
            abs(a[1] - b[1]) < 8 for a, b in zip(anchors(first), anchors(second))
        )

    def settled(v):
        for _ in range(3):
            guard = verify(runner.observe())
            if unchanged(v, guard):
                return guard
            runner.wait(0.35)
            v = guard
        raise Manual("纪事列表尚未稳定，已停止滚动")

    def swipe(up):
        if up and compact:
            runner.device.scroll_warrant(True, compact=True)
        else:
            runner.device.scroll_warrant(up)
        runner.wait(1.45)
        return settled(verify(runner.observe()))

    # Tab changes can retain the previous vertical offset.
    v = settled(verify(view))
    if tab == "day":
        from .daily import progress

        # The standard four daily cards fit without scrolling. A complete,
        # stable pair avoids scrolling over the buttons before each receipt.
        rows = missions(v)
        positions = anchors(v)
        if (
            len(positions) == 4
            and progress(rows)
            and rows == missions(view)
            and all(abs(y - 255 - i * 95) < 12 for i, (_, y) in enumerate(positions))
        ):
            yield v
            return
    for _ in range(6):
        prev = v
        v = swipe(False)
        if unchanged(v, prev):
            break
    else:
        raise Manual("未确认纪事列表顶部")

    for _ in range(8):
        yield v
        following = swipe(True)
        if unchanged(v, following):
            return
        v = following
    raise Manual("未能确认纪事列表末尾")


def scan_tab(runner, view, tab, *, expected=(), compact=False):
    from .flow import Manual

    found = {}
    last = view
    preceding = set()
    seam = False
    for v in walk_tab(runner, view, tab, compact=compact):
        last = v
        rows = missions(v)
        names = {row.name for row in rows}
        if preceding and not preceding.intersection(names):
            seam = True
        preceding = names
        for row in rows:
            previous = found.get(row.name)
            if previous:
                if (
                    row.progress
                    and previous.progress
                    and previous.progress != row.progress
                ) or (
                    previous.status != row.status
                    and "待核对" not in (previous.status, row.status)
                ):
                    raise Manual("纪事进度发生变化，请重新检查")
                row = replace(
                    row,
                    progress=row.progress or previous.progress,
                    status=previous.status if row.status == "待核对" else row.status,
                )
            found[row.name] = row
    # A fast scroll can put the same card just under the bottom mask and
    # just above the next frame. Do a fresh, overlapping pass. Never fill in
    # a missing row from the pre-claim list, as its position or status may change.
    if seam or not set(expected).issubset(found):
        if compact:
            raise Manual("纪事翻页后仍有缺项，请重新检查")
        runner.log("纪事行重新排列或翻页缺少重叠，缩短滑动距离重新核对")
        return scan_tab(
            runner, last, tab, expected=set(expected).union(found), compact=True
        )
    return list(found.values())


def open_warrant(runner, tabs, *, scope=""):
    def wait_for(kind, check):
        return runner.until(
            {kind}, runner.timing.page_seconds, "未能确认侦探行令页面", check=check
        )

    view = runner.open_page("warrant", "侦探行令", set(PAGES))
    if view.scene == "warrant_preview" or (not tabs and view.scene == "warrant_log"):
        runner.press(view, "warrant_book", "行录", scope=scope)
        view = wait_for("warrant_book", lambda f: bool(metadata(f)["xp"]))
    info = metadata(view)
    required = ("level", "xp", "weekly")
    if not all(info[k] for k in required):
        view = wait_for(view.scene, lambda f: all(metadata(f)[k] for k in required))
        info = metadata(view)
    if tabs and view.scene == "warrant_book":
        runner.press(view, "warrant_log", "行录纪事")
        view = wait_for("warrant_log", lambda f: f.active_warrant in TABS)
    return view, info


def open_tab(runner, view, tab):
    if view.active_warrant != tab:
        runner.press(view, "warrant_" + tab, TABS[tab])
        runner.wait(0.7)
    return runner.until(
        {"warrant_log"},
        runner.timing.page_seconds,
        "未能确认纪事页签",
        check=lambda f: f.active_warrant == tab and bool(missions(f)),
    )


@dataclass(frozen=True)
class Inspection:
    info: dict[str, str | bool]
    rows: list[Mission]
    claimed: int
    reconciled: bool


def inspect(runner, tabs, *, claim=False, root=None) -> Inspection:
    from . import game_day
    from .flow import Manual

    day = game_day.start()
    pending = None
    order = list(tabs)
    if claim:
        from .warrant_claim import pending_tab

        pending = pending_tab(runner, root)
        if pending in order:
            # Verify a late receipt before considering any new claims.
            order.remove(pending)
            order.insert(0, pending)
    view, info = open_warrant(runner, tabs)
    found = []
    claimed = 0
    for tab in order:
        view = open_tab(runner, view, tab)
        current = metadata(view)
        info["remaining"] = current["remaining"] or info["remaining"]
        info["offer"] |= current["offer"]
        for field in ("level", "xp", "weekly"):
            if info[field] and current[field] and info[field] != current[field]:
                raise Manual("行令进度发生变化，已停止检查")
            info[field] = info[field] or current[field]
        rows = scan_tab(runner, view, tab)
        if "day" in tabs and day != game_day.start():
            raise Manual("行令在检查期间换日，旧进度不计入今天，请重新检查")
        if claim and (tab == pending or any(row.status == "可领取" for row in rows)):
            from .warrant_claim import collect

            rows, info, count = collect(runner, rows, info, root=root)
            claimed += count
        found.extend(rows)
        runner.log(
            f"{TABS[tab]} · 识别 {len(rows)} 项，已领取 {sum(r.status == '已领取' for r in rows)} 项"
        )
        if tab != order[-1]:
            view = runner.observe()
            if view.scene != "warrant_log" or view.active_warrant != tab:
                raise Manual("行令页签已变化，请重新检查")
    if "day" in tabs and day != game_day.start():
        raise Manual("行令在检查期间换日，旧进度不计入今天，请重新检查")
    if order != list(tabs):
        found.sort(key=lambda r: tabs.index(r.tab))
    return Inspection(info, found, claimed, pending is not None and pending in order)


def run_warrant(runner, root=None):
    tabs = runner.options.warrant_tabs
    claim = runner.options.claim_warrant
    resumed = False
    if runner.options.claim_levels:
        from . import warrant_rewards

        resumed = warrant_rewards.resume(runner, root) or runner.level_reviewed
        runner.level_reviewed = False
    report = inspect(runner, tabs, claim=claim, root=root)
    info, found, claimed = report.info, report.rows, report.claimed
    runner.emit("warrant", **info, tabs=list(tabs), items=[asdict(t) for t in found])
    # Claim Chronicle XP first. A level earned in this run can then be collected.
    level_done = False
    tail = f" · 已核对领取 {claimed} 项" if claimed else ""
    if report.reconciled:
        tail += " · 已核对上次纪事领取"
    if runner.options.claim_levels:
        level_done = warrant_rewards.run(runner, info, root=root)
        tail += (
            " · 已领等级奖励"
            if level_done
            else " · 已核对上次等级奖励"
            if resumed
            else " · 暂无等级奖励"
        )
    summary = (
        f"行录 {info['level']} 级 · 本周 {info['weekly']} · 已检查 {len(found)} 项纪事"
    )
    if runner.daily_stage:
        from .daily import verdict

        result, note = verdict(found)
        if result == "manual":
            return result, note + tail
        summary = note + f" · 行录 {info['level']} 级"
    ready = sum(m.status == "可领取" for m in found)
    if ready:
        return "available", f"{summary}{tail} · {ready} 项纪事待领取"
    if claimed or level_done:
        return "claimed", summary + tail
    if resumed or report.reconciled:
        return "reconciled", summary + tail
    if claim or runner.options.claim_levels:
        return "empty", summary + (" · 暂无可领取纪事" if claim else "") + tail
    return "done", summary + " · 仅检查，未领奖"
