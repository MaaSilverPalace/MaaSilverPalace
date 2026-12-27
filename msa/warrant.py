"""Detective's Warrant navigation and per-tab inspection."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, replace

from PIL import ImageStat

from .probes import native_frame, regions_still, settled_list_frame
from .ui_stability import near, stable_pair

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


def button_position(view, key):
    if view.pc:
        from .pc_warrant import BUTTONS as pc_buttons

        return pc_buttons[key]
    return BUTTONS[key]


def exit_button(view):
    """The shared and Warrant-specific templates can both match the same X."""
    from . import screens

    if view.scene not in PAGES or screens.overlay(view):
        return None
    if view.pc:
        from .pc_ui import exit_anchor

        return exit_anchor(view)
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
    title = (97, 32) if view.pc else (154, 30)
    subtitle = (100, 52) if view.pc else (160, 54)
    if view.size != (1280, 720) or not any(
        t.text == "侦探行令" and inside(t, title, 40, 11) for t in view.hits
    ):
        return ""
    matches = [
        k
        for k, name in PAGES.items()
        if any(t.text == name and not t.icon and inside(t, subtitle, 48, 11) for t in view.hits)
    ]
    return matches[0] if len(matches) == 1 else ""


def _highlighted_tab(image):
    light = [
        ImageStat.Stat(image.crop((365, y, 409, y + 15)).convert("L")).mean[0]
        for y in (292, 372, 452)
    ]
    if sum(x > 160 for x in light) == 1 and sum(x < 105 for x in light) == 2:
        return list(TABS)[light.index(max(light))]
    return ""


def enrich(view, image, recognize):
    """Read ambiguous digits with a small ROI. Identify the actual highlighted tab."""
    if view.pc:
        from .pc_warrant import enrich as pc_enrich

        return pc_enrich(view, image, recognize)
    from .vision import Hit

    kind = page(view)
    if kind not in {"warrant_book", "warrant_log"}:
        return
    box = (168, 104, 46, 45)
    level = recognize(box)
    if re.fullmatch(r"[1-9]\d{0,2}", level):
        # The thin leading 1 can disappear in full-screen OCR. Discard a
        # right-hand suffix only when a wider crop confirms the whole number.
        if (
            level.startswith("1")
            and len(level) > 1
            and recognize((164, 103, 57, 46)) == level
        ):
            view.hits[:] = [
                h
                for h in view.hits
                if not (
                    not h.icon
                    and h.text == level[1:]
                    and 198 <= h.point[0] <= 216
                    and 110 <= h.point[1] <= 144
                )
            ]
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
    from . import screens

    if not screens.at(view, "一键收取", 818, 664, 24, 12):
        box = (773, 647, 94, 35)
        if recognize(box) == "一键收取" and recognize((779, 651, 84, 27)) == "一键收取":
            view.hits.append(Hit("一键收取", box))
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
    tab = _highlighted_tab(image)
    if not tab:
        return
    view.active_warrant = tab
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


def experience_ratio(text, *, pc):
    # The PC counters are unpadded. During tab changes 6600 can briefly
    # read as 0600, which must not be reported as a loss of weekly XP.
    if pc and re.match(r"0\d", text):
        return ""
    return ratio(text)


def metadata(view):
    labels = [t for t in view.hits if t.score >= 0.78]
    xp_pos = (116, 175) if view.pc else (273, 134)
    remain_pos = (90, 657) if view.pc else (240, 663)
    level = unique(
        t.text
        for t in labels
        if (t.icon == "warrant_level" if view.pc else inside(t, (192, 125), 32, 26))
        and re.fullmatch(r"[1-9]\d{0,2}", t.text)
    )
    xp = unique(experience_ratio(t.text, pc=view.pc) for t in labels if inside(t, xp_pos, 66, 18))
    weekly = unique(
        experience_ratio(t.text.removeprefix("本周经验上限").lstrip(":："), pc=view.pc)
        for t in labels
        if t.text.startswith("本周经验上限")
        and (700 < t.point[0] < 1080 and 158 < t.point[1] < 192 if view.pc
             else 475 < t.point[0] < 1020 and 116 < t.point[1] < 151)
    )
    remaining = unique(
        m[1].replace("小", "").replace("时", "小时")
        for t in labels
        if inside(t, remain_pos, 115, 23)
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
            (re.sub(r"^完成任务[一—–－-]{1,3}", "完成任务 · ", h.text), h.point[1])
            for h in view.hits
            if not h.icon
            and h.score >= 0.82
            and ((310 < h.point[0] < 660 and 254 < h.point[1] < 523) if view.pc
                 else (516 < h.point[0] < 810 and 221 < h.point[1] < 546))
            and 3 <= len(h.text) <= 42
            and re.search(r"[\u4e00-\u9fff]{2}", h.text)
            # Unconfirmed PC story fragments share a single progress bar.
            # A later scroll may show the complete title, never count halves.
            and not (view.pc and re.fullmatch(r"完成任务[一—–－-]{0,2}|[一—–－-]?重案追踪.*", h.text))
            and not re.search(r"UID|\d{9,}|账号|手机号|验证码", h.text, re.IGNORECASE)
        ],
        key=lambda p: p[1],
    )


def meters(view, y):
    # PC clips the fourth progress strip at y=541. A partial "03/5" may
    # otherwise conflict with the intact "3/5" on the next scroll.
    return [
        ratio(t.text)
        for t in view.hits
        if (320 < t.point[0] < 425 if view.pc else 520 < t.point[0] < 660)
        and abs(t.point[1] - y - (40 if view.pc else 48)) < 14
        and t.score >= (0.90 if view.pc and y + 49 > 541 else 0.72)
        and not (view.pc and re.match(r"0\d", t.text))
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
            if (1080 < t.point[0] < 1170 if view.pc else 992 < t.point[0] < 1120)
            and abs(t.point[1] - y - (17 if view.pc else 20)) < 13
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


def _list_still(first, second):
    """Check the tab and every title/progress row, excluding animated reward glints."""
    return regions_still(first, second, ((242, 270, 413, 475), (508, 215, 875, 606)))


def walk_tab(runner, view, tab, *, compact=False):
    """Yield settled frames only, stopping at confirmed list boundaries."""
    from . import screens
    from .flow import Manual

    def verify(v):
        if (v.size != view.size or v.pc != view.pc or screens.overlay(v)
                or screens.free_claim_blocked(v)
                or (v.active_warrant and v.active_warrant != tab)):
            raise Manual("纪事列表或选中页签不明确，已停止滚动")
        if v.dark or v.transition or v.scene == "unknown":
            return None
        if v.scene != "warrant_log":
            raise Manual("纪事列表或选中页签不明确，已停止滚动")
        if runner.last_state.mode != "ready" or v.active_warrant != tab or not missions(v):
            return None
        return v

    def unchanged(first, second):
        names, ys = zip(*anchors(first))
        other_names, other_ys = zip(*anchors(second))
        return names == other_names and near(ys, other_ys, 7)

    def settled(v):
        def read(index):
            if index > 1:
                runner.wait(.35)
            return verify(runner.observe() if index else v)

        pair = stable_pair(runner.wait, read, unchanged, interval=0)
        if not pair:
            raise Manual("纪事列表尚未稳定，已停止滚动")
        return pair[1]

    def swipe(up):
        if up and compact:
            runner.device.scroll_warrant(True, compact=True)
        else:
            runner.device.scroll_warrant(up)
        # The gesture has completed. Use two fresh crops to detect inertia;
        # only a full read of the latest frame can supply rows or authorize input.
        image = settled_list_frame(runner, _list_still, .65 if view.pc else 1.45)
        fresh = runner.observe(image=image)
        if image is not None and verify(fresh):
            return fresh
        # A blank crop can look still. Reacquire the list, never repeat the swipe.
        return settled(fresh)

    # Tab changes can retain the previous vertical offset.
    v = settled(view)
    if tab == "day":
        from .daily import progress

        # The standard four daily cards fit without scrolling. A complete,
        # stable pair avoids scrolling over the buttons before each receipt.
        rows = missions(v)
        positions = anchors(v)
        top, step = (270, 76) if v.pc else (255, 95)
        if (
            len(positions) == 4
            and progress(rows)
            and rows == missions(view)
            and all(abs(y - top - i * step) < 12 for i, (_, y) in enumerate(positions))
        ):
            yield v
            return
    for _ in range(9 if v.pc else 6):
        prev = v
        v = swipe(False)
        if unchanged(v, prev):
            if not v.pc or abs(anchors(v)[0][1] - 270) <= 6:
                break
            # PC can miss an entire drag. Do not accept a clipped top card
            # as the beginning of the list on a single unchanged gesture.
            again = swipe(False)
            if unchanged(v, again):
                break
            v = again
    else:
        raise Manual("未确认纪事列表顶部")

    for _ in range(12 if v.pc else 8):
        yield v
        following = swipe(True)
        if unchanged(v, following):
            if not v.pc or abs(anchors(following)[-1][1] - 476) <= 6:
                return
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


def switch_to_book(view, tabs):
    return view.scene == "warrant_preview" or (tabs == [] and view.scene == "warrant_log")


def page_ready(view, tabs, *, quick=False):
    if switch_to_book(view, tabs):
        return bool(view.single("warrant_book"))
    if not quick:
        info = metadata(view)
        if not all(info[k] for k in ("level", "xp", "weekly")):
            return False
    if tabs and view.scene == "warrant_book":
        return bool(view.single("warrant_log"))
    # The aggregate button covers every category. An unreadable highlighted
    # category or XP bar must not force a visit to each individual tab.
    if quick:
        return bool(exit_button(view))
    return not tabs or view.active_warrant in TABS


def open_warrant(runner, tabs, *, scope="", quick=False):
    def ready(view):
        return page_ready(view, tabs, quick=quick)

    def wait_for(kind, check):
        return runner.until(
            {kind},
            runner.timing.page_seconds,
            "未能确认侦探行令页面",
            check=check,
            arrival="warrant",
        )

    view = runner.open_page("warrant", "侦探行令", set(PAGES), ready=ready)
    if not ready(view):
        view = wait_for(view.scene, ready)
    if switch_to_book(view, tabs):
        runner.press(view, "warrant_book", "行录", scope=scope)
        view = wait_for("warrant_book", ready)
    info = metadata(view)
    if tabs and view.scene == "warrant_book":
        runner.press(view, "warrant_log", "行录纪事")
        view = wait_for("warrant_log", ready if quick else lambda f: f.active_warrant in TABS)
    return view, info


def open_tab(runner, view, tab):
    def sample():
        first = runner.device.screenshot()
        if not native_frame(first) or _highlighted_tab(first) != tab:
            return None
        runner.wait(0.16)
        second = runner.device.screenshot()
        if _list_still(first, second) and _highlighted_tab(second) == tab:
            return second
        return None

    def ready(current):
        # The highlight can switch before the list does. An unchanged or
        # incomplete set of titles must take the normal wait and a fresh read.
        if current.scene != "warrant_log" or current.active_warrant != tab:
            return False
        before = {row.name for row in missions(view)}
        after = {row.name for row in missions(current)}
        return bool(before and after and before.isdisjoint(after))

    if view.active_warrant != tab:
        runner.press(view, "warrant_" + tab, TABS[tab])
        early = runner.early_page(0.7, sample, ready)
        if early is not None:
            return early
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
    bulk: bool = False


def bulk_authorized(runner):
    return runner.options.claim_warrant is True and set(runner.options.warrant_tabs) == set(TABS)


def collect_all(runner, view) -> Inspection:
    """Submit the game's aggregate action once, without a post-claim row scan."""
    from . import screens, warrant_rewards
    from .flow import Manual, stable

    if runner.task != "warrant" or not runner.serial or not bulk_authorized(runner):
        raise Manual("本次未授权全部纪事收取")

    seen = False

    def read(index):
        nonlocal seen
        page = runner.observe() if index else view
        if (page.pc != view.pc or page.size != view.size or screens.overlay(page)
                or screens.free_claim_blocked(page)
                or page.scene not in {"warrant_log", "unknown", "black", "world_loading"}):
            raise Manual("未确认纪事页面，未领取")
        if (page.scene != "warrant_log" or not exit_button(page)
                or (index and runner.last_state.mode != "ready")):
            return None
        pos = (937, 658) if page.pc else (818, 664)
        button = screens.at(page, "一键收取", *pos, 18, 12, .92)
        if button:
            seen = True
        return (page, button) if button or not seen else None

    def same(a, b):
        if not a[1] or not b[1]:
            return a[1] is b[1] is None
        return stable(*a, *b)

    pair = stable_pair(runner.wait, read, same, interval=.3)
    if not pair:
        raise Manual("纪事一键收取位置已变化，未点击")
    fresh, other = pair[1]
    # The normal queue only wants the click. A daily drill still uses its
    # already visible goals. Never change tabs to reconstruct an XP receipt.
    rows = missions(fresh) if runner.daily_stage else []
    if other:
        warrant_rewards.click_once(runner, "纪事", other.point)
    else:
        runner.log("纪事 · 未显示一键收取")
    return Inspection(metadata(fresh), rows, int(bool(other)), False, bulk=True)


def inspect(runner, tabs, *, claim=False, root=None, opened=None) -> Inspection:
    from . import game_day
    from .flow import Manual

    day = game_day.start()
    pending = None
    order = list(tabs)
    if claim:
        from .warrant_claim import pending_tab

        if not order or not set(order).issubset(runner.options.warrant_tabs):
            raise Manual("本次未授权所选纪事范围，未领取")
        pending = pending_tab(runner, root)
        if pending and pending not in order:
            raise Manual("上次待核对的纪事不在本次授权范围，未领取")
        if pending in order:
            # Verify a late receipt before considering any new claims.
            order.remove(pending)
            order.insert(0, pending)
    bulk = claim and not pending and set(tabs) == set(TABS)
    view, info = opened or open_warrant(runner, tabs, quick=bulk or (not tabs and runner.options.claim_levels))
    found = []
    claimed = 0
    if bulk:
        return collect_all(runner, view)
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
            runner.claim_started = False
        found.extend(rows)
        runner.log(
            f"{TABS[tab]} · 识别 {len(rows)} 项，已领取 {sum(r.status == '已领取' for r in rows)} 项"
        )
        if tab != order[-1]:
            for attempt in range(5):
                if attempt:
                    runner.wait(.3)
                view = runner.observe()
                if not (view.dark or view.transition):
                    break
            if view.scene != "warrant_log" or view.active_warrant != tab:
                raise Manual("行令页签已变化，请重新检查")
    if "day" in tabs and day != game_day.start():
        raise Manual("行令在检查期间换日，旧进度不计入今天，请重新检查")
    if order != list(tabs):
        found.sort(key=lambda r: tabs.index(r.tab))
    return Inspection(info, found, claimed, pending is not None and pending in order)


def outcome(
    runner,
    info: dict[str, str | bool],
    found: list[Mission],
    *,
    claimed: int,
    bulk: bool,
    reconciled: bool,
    level_done: bool,
    resumed: bool,
    claim: bool,
    claim_levels: bool,
) -> tuple[str, str]:
    tail = f" · 已核对领取 {claimed} 项" if claimed else ""
    if bulk:
        tail = " · 已点击纪事一键收取" if claimed else " · 纪事未显示一键收取"
    if reconciled:
        tail += " · 已核对上次纪事领取"
    if claim_levels:
        tail += (
            " · 已点击等级奖励一键收取"
            if level_done
            else " · 已核对上次等级奖励"
            if resumed
            else " · 暂无等级奖励"
        )
    if bulk or (not found and claim_levels):
        summary = "侦探行令"
    else:
        summary = f"行录 {info['level']} 级 · 本周 {info['weekly']} · 已检查 {len(found)} 项纪事"
    if runner.daily_stage:
        from .daily import verdict

        result, note = verdict(found)
        if result == "manual":
            msg = note + tail
            return result, msg
        summary = note + f" · 行录 {info['level']} 级"

    ready = sum(m.status == "可领取" for m in found)
    if ready and not bulk:
        status, msg = "available", f"{summary}{tail} · {ready} 项纪事待领取"
    elif level_done or (bulk and claimed):
        status, msg = "clicked", summary + tail
    elif claimed:
        status, msg = "claimed", summary + tail
    elif resumed or reconciled:
        status, msg = "reconciled", summary + tail
    elif claim or claim_levels:
        status, msg = (
            "empty",
            summary + (" · 暂无可领取纪事" if claim and not bulk else "") + tail,
        )
    else:
        status, msg = "done", summary + " · 仅检查，未领奖"
    return status, msg


def run_warrant(runner, root=None):
    claim = runner.options.claim_warrant is True
    resumed = False
    if runner.options.claim_levels:
        from . import warrant_rewards

        resumed = warrant_rewards.resume(runner, root) or runner.level_reviewed
        runner.level_reviewed = False
    if claim:
        tabs = list(runner.options.warrant_tabs)
    elif runner.options.claim_levels:
        tabs = []
    elif runner.daily_stage:
        tabs = ["day"]
    else:
        tabs = None
    if claim:
        report = inspect(runner, tabs, claim=True, root=root)
        info, found, claimed, bulk = report.info, report.rows, report.claimed, report.bulk
    else:
        view, info = open_warrant(runner, tabs, quick=not tabs and runner.options.claim_levels)
        found = missions(view) if runner.daily_stage else []
        claimed, bulk = 0, False
        if not runner.options.claim_levels and all(
            info[k] for k in ("level", "xp", "weekly")
        ):
            observed = ["day"] if found else []
            runner.emit("warrant", **info, tabs=observed, items=[asdict(t) for t in found])
    # Claim Chronicle XP first. A level earned in this run can then be collected.
    level_done = warrant_rewards.run(runner, root=root) if runner.options.claim_levels else False
    return outcome(
        runner, info, found, claimed=claimed, bulk=bulk,
        reconciled=claim and report.reconciled, level_done=level_done, resumed=resumed,
        claim=claim, claim_levels=runner.options.claim_levels,
    )
