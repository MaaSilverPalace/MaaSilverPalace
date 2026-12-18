"""Free activity on the City Stroll page. Ready rows and chests collect in batches."""

from . import screens
from .flow import Manual, stable
from .vision import Hit


def mark_chests(view, image):
    for index in range(5):
        y = 488 - 72 * index
        red = sum(r > 170 and g < 115 and b < 92 for r, g, b in
                  image.crop((128, y-23, 141, y-10)).convert("RGB").getdata())
        if red >= 40:
            view.hits.append(Hit(str(20*(index+1)), (99, y-15, 30, 30), 1, "roam_gift"))


def target(view):
    if view.scene != "guide" or screens.overlay(view) or not screens.at(view, "城中漫游", 164, 53):
        return None
    for y in (219, 359, 499):
        button = screens.at(view, "领取", 1125, y)
        if button and screens.at(view, r"进度([1-9]\d*)/\1", 350, y+35, 48, 10, .85):
            return button
    return next((h for h in view.hits if h.icon=="roam_gift"), None)


def collect(runner):
    runner.open_page("guide", "待办事项", {"guide"})
    runner.wait(1.2)
    taken = set()
    for _ in range(4):
        view = runner.until({"guide"}, 10, "未回到城中漫游")
        button = target(view)
        if not button:
            break
        runner.wait(.32)
        fresh = runner.observe()
        if not stable(view, button, fresh, target(fresh)) or button.text in taken:
            raise Manual("城中漫游领取结果待核对")
        taken.add(button.text)
        runner.claim_started = True
        runner.device.tap(*button.point)
        runner.log("城中漫游 · " + ("领取达标任务" if not button.icon else "领取活跃度奖励"))
        runner.wait(2)
        result = runner.until({"guide", "item_received"}, 10, "未确认漫游领取结果")
        if result.scene == "item_received":
            runner.dismiss_award(result, "城中漫游", "roam_"+button.text)
        runner.claim_started = False
    score = screens.value(view, r"\d{1,3}", 150, 593, 22, 14, .85)
    note = "城中漫游 · " + (f"活跃度 {score}" if score else "已检查可领奖励")
    runner.log(note)
    return note
