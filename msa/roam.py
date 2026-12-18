"""Free activity on the City Stroll page. Ready rows and chests collect in batches."""

from . import screens
from .flow import Manual, stable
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


def target(view):
    x, y = (104, 51) if view.pc else (164, 53)
    if (
        view.scene != "guide"
        or screens.overlay(view)
        or not screens.at(view, "城中漫游", x, y)
    ):
        return None
    bx, px, dy = (1028, 401, 27) if view.pc else (1125, 350, 35)
    for y in _row_centers(view):
        button = screens.at(view, "领取", bx, y)
        if button and screens.at(view, r"进度([1-9]\d*)/\1", px, y + dy, 48, 10, 0.85):
            return button
    return next((h for h in view.hits if h.icon == "roam_gift"), None)


def collect(runner):
    if getattr(runner.device, "is_pc", False) is True:
        from .combat_nav import stable_tap
        from .flow import GUIDE_PAGES

        view = runner.open_page("guide", "待办事项", GUIDE_PAGES)
        if view.scene != "guide":

            def tab(page):
                if page.pc and page.guide_header and page.scene == view.scene:
                    return screens.at(page, "城中漫游", 251, 158, 25, 12)

            stable_tap(runner, view, tab, "城中漫游")
    else:
        runner.open_page("guide", "待办事项", {"guide"})
    runner.wait(1.2)
    taken = set()
    for _ in range(4):
        view = runner.until({"guide"}, 10, "未回到城中漫游")
        button = target(view)
        if not button:
            break
        runner.wait(0.32)
        fresh = runner.observe()
        key = claim_key(view, button)
        if not stable(view, button, fresh, target(fresh)) or key in taken:
            raise Manual("未识别到城中漫游领取结果")
        taken.add(key)
        runner.claim_started = True
        runner.device.tap(*button.point)
        runner.log(
            "城中漫游 · " + ("领取达标任务" if not button.icon else "领取活跃度奖励")
        )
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
