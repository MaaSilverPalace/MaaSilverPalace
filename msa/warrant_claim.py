"""Collect only completed Chronicle rows. Never touches the level reward rail."""

from datetime import datetime

from . import game_day, mission, screens, warrant
from .flow import Manual
from .ledger import Ledger, exclusive
from .ui_stability import near, stable_pair
from .vision import USER


def known(row):
    if not warrant.ratio(row.progress) or row.status != "可领取":
        return False
    done, goal = row.progress.split("/")
    name = row.name.replace(" ", "").replace("：", ":")
    return (
        done == goal
        and sum(
            g["Tab"] == row.tab
            and g["Task"].replace("{n}", goal) == name
            and ("{n}" in g["Task"] or goal == "1")
            for g in mission.GUIDES
        )
        == 1
    )


def anchor(view, row):
    """Require all three columns in the same visible row."""
    if (
        view.scene != "warrant_log"
        or view.active_warrant != row.tab
        or screens.overlay(view)
        or screens.free_claim_blocked(view)
        or not known(row)
        or [r for r in warrant.missions(view) if r.name == row.name] != [row]
    ):
        return None
    ys = [y for name, y in warrant.anchors(view) if name == row.name]
    if len(ys) != 1:
        return None
    y = ys[0]
    left, right, center, offset = (310, 660, 1126, 17) if view.pc else (515, 810, 1055, 20)
    if not any(
        not h.icon and left < h.point[0] < right and h.point[1] == y and h.score >= 0.90
        for h in view.hits
    ):
        return None
    if warrant.meters(view, y) != [row.progress]:
        return None
    buttons = [
        h
        for h in view.hits
        if not h.icon
        and h.score >= 0.55
        and (1070 < h.point[0] < 1190 if view.pc else 985 < h.point[0] < 1150)
        and abs(h.point[1] - y - offset) < 31
    ]
    if len(buttons) != 1:
        return None
    hit = buttons[0]
    if (
        hit.text not in ("领取", "可领取")
        or hit.score < 0.94
        or not warrant.inside(hit, (center, y + offset), 26, 13)
    ):
        return None
    return hit.point


def stats(info):
    if not all(info[key] for key in ("level", "xp", "weekly")):
        raise Manual("未读全行录等级与经验，停止领取纪事")
    return {key: info[key] for key in ("level", "xp", "weekly")}


def _window(tab, when=None):
    if tab == "season":
        return "season"
    return game_day.window(tab, when)


def _verify(book, entry, rows, info):
    tab = entry["before"]["tab"]
    task = entry["task"]
    if _window(tab) != entry["before"]["window"]:
        book.save(entry, "expired", "原纪事已换期，旧领取结果未核实")
        raise Manual("原纪事已换期，保留未核实的记录，请重新检查")
    found = [r for r in rows if r.tab == tab and r.name == task["name"]]
    if (
        len(found) != 1
        or found[0].progress != task["progress"]
        or found[0].status != "已领取"
    ):
        raise Manual("未识别到纪事领取结果，不重复点击")
    after = stats(info)
    before = entry["before"]
    old_level, level = int(before["level"]), int(after["level"])
    if level < old_level or (
        level == old_level
        and int(before["xp"].split("/")[0]) > int(after["xp"].split("/")[0])
    ):
        raise Manual("行录进度回退，已停止领取")
    book.save(
        entry,
        "complete",
        f"已核对「{task['name']}」已领取 · 行录 {level} 级 · 本周 {after['weekly']}",
        after=after,
    )


def pending_tab(runner, root=None):
    if not runner.serial or runner.options.claim_warrant is not True:
        raise Manual("未确认设备或纪事领取范围")
    root = USER if root is None else root
    with exclusive(root):
        last = Ledger(runner.serial, runner.emit, root).latest("warrant")
        if last and last["state"] == "pending":
            tab = last["before"]["tab"]
            if tab not in warrant.TABS:
                raise Manual("上次纪事领取范围不明确，未操作")
            return tab
    return None


def archive(book, entry):
    """Retire an old season row only on an explicit, device-matched request."""
    before = entry["before"]
    if entry["state"] != "pending" or before.get("tab") != "season" or before.get("window") != "season":
        raise Manual("请先核对上次结果，未归档")
    try:
        at = datetime.fromisoformat(entry.get("submitted_at") or entry["at"])
    except (KeyError, TypeError, ValueError) as exc:
        raise Manual("原纪事提交时间无效，未归档") from exc
    if game_day.start(at) >= game_day.start():
        raise Manual("仅可手动归档跨日未核实的本期纪事")
    book.save(entry, "expired", "手动归档 · 原本期纪事领取结果未核实，不计入收益")


def review(runner, book, entry):
    """Receipt check for the resource log. No claim input, even if still available."""
    tab = entry["before"]["tab"]
    if tab not in warrant.TABS:
        raise Manual("纪事范围不明确，未核对")
    runner.task = "warrant"
    report = warrant.inspect(runner, [tab])
    _verify(book, entry, report.rows, report.info)


def _find(runner, row):
    view = runner.observe()
    if view.scene != "warrant_log" or view.active_warrant != row.tab:
        raise Manual("纪事页签已变化，未点击领取")
    if any(r.name == row.name for r in warrant.missions(view)):
        return view
    for frame in warrant.walk_tab(runner, view, row.tab):
        if any(r.name == row.name for r in warrant.missions(frame)):
            return frame
    raise Manual("未能重新找到原纪事，未点击领取")


def _confirm(runner, row, info):
    view = _find(runner, row)
    expected = stats(info)

    def read(index):
        page = runner.observe() if index else view
        if (page.pc != view.pc or page.size != view.size or screens.overlay(page)
                or screens.free_claim_blocked(page)
                or page.scene not in {"warrant_log", "unknown", "black", "world_loading"}
                or (page.active_warrant and page.active_warrant != row.tab)):
            raise Manual("纪事页签已变化，未点击领取")
        if page.scene != "warrant_log" or runner.last_state.mode != "ready":
            return None
        meta = warrant.metadata(page)
        if any(meta[key] and meta[key] != value for key, value in expected.items()):
            raise Manual("纪事进度已变化，未点击领取")
        if not all(meta[key] for key in expected):
            return None
        matches = [item for item in warrant.missions(page) if item.name == row.name]
        if any((item.progress and item.progress != row.progress)
               or item.status not in ("可领取", "待核对") for item in matches):
            raise Manual("纪事状态已变化，未点击领取")
        return anchor(page, row)

    pair = stable_pair(runner.wait, read, lambda a, b: near(a, b, 8), interval=.3)
    if not pair:
        raise Manual(f"「{row.name}」名称、进度或领取按钮不明确")
    return pair[1]


def _receipt(runner, row, expected):
    # After claiming the game can move the completed entry to the bottom.
    runner.wait(1)
    view = runner.until(
        {"warrant_log"},
        runner.timing.page_seconds,
        "未能返回原纪事，暂停领取",
        check=lambda v: (
            v.active_warrant == row.tab
            and not screens.overlay(v)
            and bool(warrant.missions(v))
        ),
    )
    if row.tab == "day":
        from .daily import GOALS

        if {name for name, _ in warrant.anchors(view)} == GOALS.keys():
            return _day_receipt(runner, row, view)
    rows = warrant.scan_tab(runner, view, row.tab, expected=expected)
    previous = None
    for _ in range(4):
        current = runner.observe()
        if (
            current.scene != "warrant_log"
            or current.active_warrant != row.tab
            or screens.overlay(current)
            or runner.last_state.mode != "ready"
        ):
            raise Manual("领取后页面已变化，已停止")
        info = warrant.metadata(current)
        if previous and all(
            info[key] and info[key] == previous[key]
            for key in ("level", "xp", "weekly")
        ):
            return rows, info
        previous = info
        runner.wait(0.4)
    raise Manual("领取后经验仍在变化，已停止")


def _day_receipt(runner, row, view):
    """Four cards fit on one screen. The list and the XP header refresh separately."""
    from .daily import progress

    previous = None
    credited = False
    for attempt in range(7):
        if attempt:
            runner.wait(0.45)
            view = runner.observe()
        if (
            view.scene != "warrant_log"
            or view.active_warrant != row.tab
            or screens.overlay(view)
            or runner.last_state.mode != "ready"
        ):
            raise Manual("领取后页面已变化，已停止")
        rows = warrant.missions(view)
        card = (progress(rows) or {}).get(row.name)
        if not card or card.status != "已领取" or card.progress != row.progress:
            previous = None
            continue
        credited = True
        info = warrant.metadata(view)
        header = tuple(info[k] for k in ("level", "xp", "weekly"))
        if all(header) and previous == (rows, header):
            return rows, info
        previous = (rows, header)
    if not credited:
        raise Manual("未识别到纪事领取结果，不重复点击")
    raise Manual("领取后任务列表或经验仍在变化，已停止")


def collect(runner, rows, info, *, root=None):
    """Use a flushed intent for each row and require a fresh receipt before the next."""
    if (
        not runner.serial
        or runner.task != "warrant"
        or runner.options.claim_warrant is not True
        or not rows
        or rows[0].tab not in runner.options.warrant_tabs
        or any(m.tab != rows[0].tab for m in rows)
    ):
        raise Manual("未确认设备或纪事领取范围")
    root = USER if root is None else root
    tab = rows[0].tab
    ready = [m for m in rows if m.status == "可领取"]
    if len({m.name for m in ready}) != len(ready) or len(ready) > len(mission.GUIDES):
        raise Manual("可领取纪事列表不明确")
    window = _window(tab)
    collected = 0
    with exclusive(root):
        book = Ledger(runner.serial, runner.emit, root)
        last = book.latest("warrant")
        if last and last["state"] == "pending":
            if last["before"]["tab"] != tab:
                raise Manual("本次已提交纪事领取，不重复点击")
            _verify(book, last, rows, info)
        for row in ready:
            if row not in rows:
                if any(
                    m.name == row.name
                    and m.status == "已领取"
                    and m.progress == row.progress
                    for m in rows
                ):
                    continue
                raise Manual("可领取纪事发生变化，请重新检查")
            point = _confirm(runner, row, info)
            task = {"tab": "warrant", "name": row.name, "progress": row.progress}
            before = {**stats(info), "item": row.name, "tab": tab, "window": window}
            entry = book.preview(
                "warrant",
                task,
                before,
                f"{warrant.TABS[tab]} · {row.name} · {row.progress}",
                {},
            )
            runner.wait(0)
            if window != _window(tab):
                raise Manual("纪事刚刚换期，请重新检查")
            runner.claim_started = True
            entry = book.boundary(
                entry, runner, point, "正在领取纪事奖励"
            )
            rows, current = _receipt(runner, row, {item.name for item in rows})
            _verify(book, entry, rows, current)
            info.update(stats(current))
            collected += 1
    return rows, info, collected
