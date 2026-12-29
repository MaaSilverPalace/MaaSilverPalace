"""Free activity on the City Stroll page. Ready rows and chests collect in batches."""

import re

from . import screens
from .flow import Manual
from .vision import Hit


def mark_chests(view, image):
    if view.pc:
        if not screens.at(view, "城中漫游", 104, 51) or screens.overlay(view):
            return
        for index in range(5):
            y = round(457 - 57.6 * index)
            score = str(20 * (index + 1))
            if not screens.at(view, score, 269, y, 12, 9):
                continue
            red = sum(
                r > 170 and g < 115 and b < 92
                for r, g, b in image.crop((228, y - 20, 241, y - 8))
                .convert("RGB")
                .getdata()
            )
            if red >= 34:
                view.hits.append(Hit(score, (207, y - 12, 24, 24), 1, "roam_gift"))
        return
    for index in range(5):
        y = 488 - 72 * index
        red = sum(
            r > 170 and g < 115 and b < 92
            for r, g, b in image.crop((128, y - 23, 141, y - 10))
            .convert("RGB")
            .getdata()
        )
        if red >= 40:
            view.hits.append(
                Hit(str(20 * (index + 1)), (99, y - 15, 30, 30), 1, "roam_gift")
            )


def _row_centers(view):
    return (243, 355, 467) if view.pc else (219, 359, 499)


def claim_key(view, button):
    """Use the same stable slot for both the tap and its receipt dismissal."""
    if button.icon == "roam_gift":
        return "roam_gift_" + button.text
    for index, y in enumerate(_row_centers(view)):
        if abs(button.point[1] - y) <= 10:
            return f"roam_row_{index}"
    raise Manual("未确认城中漫游奖励所在行")


def _progress(view, y):
    x, dy = (401, 27) if view.pc else (350, 35)
    return screens.value(view, r"进度\d+/\d+", x, y + dy, 48, 10, .85)


def _blocked(view):
    return screens.overlay(view) or screens.free_claim_blocked(view)


def _targets(view):
    x, y = (104, 51) if view.pc else (164, 53)
    if (
        view.scene != "guide"
        or _blocked(view)
        or not screens.at(view, "城中漫游", x, y)
    ):
        return {}
    ready = {}
    bx = 1028 if view.pc else 1125
    for y in _row_centers(view):
        button = screens.at(view, "领取", bx, y)
        if button and re.fullmatch(r"进度([1-9]\d*)/\1", progress := _progress(view, y)):
            ready[y, progress] = button
    for chest in view.find("roam_gift"):
        ready.setdefault(("chest", chest.text), chest)
    return ready


def target(view):
    return next(iter(_targets(view).values()), None)


def next_target(runner):
    """Rows and chest markers may render after the guide heading."""
    view = runner.until({"guide"}, 10, "未回到城中漫游")
    pc = view.pc
    empty = False
    for attempt in range(6):
        if attempt:
            runner.wait(.32)
            view = runner.observe()
        if view.pc != pc or view.size != screens.BASE or _blocked(view):
            raise Manual("城中漫游页面已变化，未领取")
        if view.dark or view.transition or view.scene == "unknown":
            empty = False
            continue
        if view.scene != "guide":
            raise Manual("城中漫游页面已变化，未领取")
        if runner.last_state.mode != "ready":
            empty = False
            continue
        button = target(view)
        if button or (empty and attempt >= 2):
            return view, button
        empty = True
    raise Manual("未确认城中漫游页面，未领取")


def claim_once(runner, view, button, taken):
    key = claim_key(view, button)
    if key in taken:
        raise Manual("城中漫游奖励已点击过，不重复领取")
    if not button.icon:
        row = min(_row_centers(view), key=lambda y: abs(button.point[1] - y))
        progress = _progress(view, row)

    def same_target(page):
        if not button.icon and _progress(page, row) not in ("", progress):
            raise Manual("城中漫游任务进度已变化，未领取")
        current = target(page)
        # Keep the original row or chest, but compare positions only between
        # consecutive samples. The list can finish sliding after the first hit.
        if current and claim_key(page, current) != key:
            # Losing one PC label can expose an already visible reward.
            # Reset the pair only if no new row, progress or chest appeared.
            if view.pc and _targets(page).keys() < _targets(view).keys():
                return None
            raise Manual("城中漫游奖励目标已变化，未领取")
        return current

    _, _, confirmed = runner.confirm_control(
        view, same_target, "未连续确认城中漫游奖励，未领取", interval=.32, blocked=_blocked
    )
    runner.wait(0)
    taken.add(key)
    runner.claim_started = True
    runner.device.tap(*confirmed.point)
    runner.log("城中漫游 · " + ("领取达标任务" if not confirmed.icon else "领取活跃度奖励"))
    return key


def tab_button(page, scene):
    if page.guide_header and page.scene == scene and scene in {"training", "tutorial"}:
        point = (251, 158) if page.pc else (172, 114)
        return screens.at(page, "城中漫游", *point, 25, 14)
    return None


def open_guide(runner):
    from .flow import GUIDE_PAGES

    view = runner.open_page("guide", "待办事项", GUIDE_PAGES)
    if view.scene != "guide":
        _, _, button = runner.confirm_control(
            view, lambda page: tab_button(page, view.scene),
            "未确认城中漫游页签，未点击", sliding=True, blocked=_blocked,
        )
        runner.wait(0)
        runner.device.tap(*button.point)
        runner.log("已点击城中漫游")
    runner.wait(1.2)


MAX_CLAIMS = 4


def check_iteration(runner, count):
    # Limit inputs, never the read after the last submission.
    view, button = next_target(runner)
    if button and count >= MAX_CLAIMS:
        raise Manual("城中漫游仍显示可领取奖励，已达领取次数上限，未重复点击")
    return view, button


def collect(runner):
    open_guide(runner)
    taken = set()
    while True:
        view, button = check_iteration(runner, len(taken))
        if not button:
            break
        key = claim_once(runner, view, button, taken)
        runner.wait(2)
        result = runner.until({"guide", "item_received"}, 10, "未确认漫游领取结果")
        if result.scene == "item_received":
            runner.dismiss_award(result, "城中漫游", key)
        runner.claim_started = False
    x, y = (251, 542) if view.pc else (150, 593)
    score = screens.value(view, r"\d{1,3}", x, y, 22, 14, 0.85)
    note = "城中漫游 · " + (f"活跃度 {score}" if score else "已检查可领奖励")
    runner.log(note)
    return note
