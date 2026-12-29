"""Read the game's idle schedule after a run, without buying any refills."""

import re

from . import coffee, entry, screens
from .adb import DeviceError, FocusLost
from .flow import Manual
from .jobs import stable
from .pipeline.context import Stopped, is_stopped
from .recovery import SCHEDULE as CLOCK
from .warrant import inside

CAP = CLOCK.cap
PAGES = {"city_events", "coffee_menu", "coffee_peak"}


def balance(view, *, popup=False, strict=False):
    x = 1028 if view.scene == "city_events" and not popup else 1052
    if view.pc:
        x = 1098 if view.scene == "city_events" and not popup else 1122
    labels = [
        h.text for h in view.hits
        if h.score >= .9 and inside(h, (x, 40), 27, 12) and "/" in h.text
    ]
    values = {
        int(m[1]) for label in labels
        if (m := re.fullmatch(r"(\d{1,3})/300\+?", label))
    }
    if len(values) == 1 and (have := values.pop()) <= CAP:
        return have
    if strict and labels:
        raise Manual("空闲行程读数异常，未点击")


def check_change(previous, have):
    if previous is not None and have not in (previous, previous + 1):
        raise Manual("空闲行程读数变化，未点击")


def anchor(view):
    if (view.scene not in PAGES or view.size != (1280, 720) or view.dark
            or view.transition or screens.overlay(view)):
        raise Manual("未确认空闲行程图标")
    if view.pc and view.scene != "city_events":
        raise Manual("请在城中动向核对 PC 空闲行程")
    have = balance(view, strict=True)
    if have is None:
        return None  # jobs.stable discards the previous frame.
    if view.pc:
        return (view.scene, have), (1056, 40)
    return (view.scene, have), (973 if view.scene == "city_events" else 989, 40)


def cancel_point(view):
    if view.size != (1280, 720) or view.dark or view.transition or view.guard:
        return None
    if view.pc:
        if (screens.at(view, "选择空闲行程补充方式", 440, 232, 25, 12, .90)
                and screens.at(view, "空闲行程补充.*", 386, 193, 60, 12, .82)
                and sum(h.text == "取消" for h in view.hits) == 1):
            hit = screens.at(view, "取消", *screens.PC_REFILL.cancel, 16, 9, .95)
            return hit.point if hit else None
        return None
    if not any(h.text.startswith("空闲行程补充") and h.score > .8
               and inside(h, (350, 156), 85, 14) for h in view.hits):
        return None
    points = [h.point for h in view.hits if h.text == "取消" and h.score >= .92
              and inside(h, (496, 544), 20, 10)]
    return points[0] if len(points) == 1 else None


def read_clock(runner):
    origin = None
    last = None

    def blocked(view):
        return (view.size != screens.BASE or (origin and view.pc != origin[1])
                or screens.overlay(view) or screens.free_claim_blocked(view))

    def same_page(view):
        nonlocal origin, last
        if origin is None:
            origin = view.scene, view.pc
        elif (view.scene, view.pc) != origin:
            raise Manual("空闲行程页面已变化，未点击")
        reading = anchor(view)
        if reading:
            have = reading[0][1]
            check_change(last, have)
            last = have
        return reading

    (scene, have), icon = stable(runner, same_page, same=lambda a, b: a == b, blocked=blocked)
    reading = CLOCK.read(runner, have, icon, cancel_point, lambda view: balance(view, popup=True),
                         pc=origin[1])
    if icon and have < CAP:
        runner.until({scene}, 7, "未确认返回行程页面")
    return CLOCK.summary(*reading)


def report(runner) -> bool:
    task = runner.task
    runner.task = "enter"
    message = ""
    try:
        runner.wait(0)
        first = runner.observe(accepted_entrances={"battle_stage"})
        runner.task = "activity"
        if first.scene in {"unknown", "black", "world_loading"}:
            first = runner.until(entry.RETURN_PAGES | {"battle_stage"}, 3, "未确认空闲行程入口")
        if first.scene == "battle_stage":
            from .combat_nav import close_difficulty

            name, tier = screens.stage_name(first), screens.tier(first)
            if not name or not tier or not screens.entrance(first, tier, name):
                return False
            first = close_difficulty(runner, name, tier)
        navigate = first.scene not in PAGES or (first.pc and first.scene != "city_events")
        if navigate:
            if first.scene not in entry.RETURN_PAGES:
                return False
            if first.scene != "home":
                runner.return_home(first)
                first = runner.observe()
            if first.scene != "home":
                return False
            coffee.route_to_shop(runner, first, city_only=True)
        message = read_clock(runner)
        if navigate:
            current = runner.until({"city_events", "home"}, runner.timing.page_seconds,
                                   "已读取行程，未确认返回城中动向")
            if current.scene == "city_events":
                runner.return_home(current)
    except (Manual, DeviceError) as exc:
        if is_stopped(exc):
            raise Stopped() from exc
        if isinstance(exc, FocusLost):
            raise
        runner.log(f"核对空闲行程 · {exc}")
        if message:
            runner.emit("schedule", message=message)
            runner.log("已保留空闲行程读数，返程未完成，不自动关闭游戏")
        return False
    finally:
        runner.task = task
    if message:
        runner.emit("schedule", message=message)
    return bool(message)
