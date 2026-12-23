"""Read the game's idle schedule after a run, without buying any refills."""

import re

from . import coffee, entry, screens
from .adb import DeviceError, FocusLost
from .flow import Manual
from .jobs import stable
from .pipeline.context import Stopped, is_stopped
from .recovery import RecoveryClock
from .warrant import inside

CAP = 300
CLOCK = RecoveryClock("空闲行程", CAP, 24 * 60)
PAGES = {"city_events", "coffee_menu", "coffee_peak"}


def balance(view, *, popup=False):
    x = 1028 if view.scene == "city_events" and not popup else 1052
    if view.pc:
        x = 1098 if view.scene == "city_events" and not popup else 1122
    values = {
        int(m[1]) for h in view.hits
        if h.score >= .9 and inside(h, (x, 40), 27, 12)
        and (m := re.fullmatch(r"(\d{1,3})/300\+?", h.text))
    }
    if len(values) == 1 and (have := values.pop()) <= CAP:
        return have


def anchor(view):
    have = balance(view)
    if (view.scene not in PAGES or view.size != (1280, 720) or view.dark
            or view.transition or screens.overlay(view) or have is None):
        raise Manual("未确认空闲行程图标")
    if view.pc:
        if view.scene != "city_events":
            raise Manual("请在城中动向核对 PC 空闲行程")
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
    (scene, have), icon = stable(runner, anchor)
    reading = CLOCK.read(runner, have, icon, cancel_point, lambda view: balance(view, popup=True))
    if icon and have < CAP:
        runner.until({scene}, 7, "未确认返回行程页面")
    return CLOCK.summary(*reading)


def report(runner):
    """Best effort only. Never follow a failed or cancelled task with navigation."""
    task = runner.task
    runner.task = "enter"
    message = ""
    try:
        runner.wait(0)
        first = runner.observe(accepted_entrances={"battle_stage"})
        runner.task = "activity"
        if first.scene == "battle_stage":
            from .combat_nav import close_difficulty

            name, tier = screens.stage_name(first), screens.tier(first)
            if not name or not tier or not screens.entrance(first, tier, name):
                return
            first = close_difficulty(runner, name, tier)
        navigate = first.scene not in PAGES or (first.pc and first.scene != "city_events")
        if navigate:
            if first.scene not in entry.RETURN_PAGES:
                return
            if first.scene != "home":
                runner.return_home(first)
                first = runner.observe()
            if first.scene != "home":
                return
            coffee.route_to_shop(runner, first, city_only=True)
        message = read_clock(runner)
        if navigate:
            current = runner.observe()
            if current.scene == "city_events":
                runner.return_home(current)
    except (Manual, DeviceError) as exc:
        if is_stopped(exc):
            raise Stopped() from exc
        if isinstance(exc, FocusLost):
            raise
        runner.log(f"核对空闲行程 · {exc}")
    finally:
        runner.task = task
    if message:
        runner.emit("schedule", message=message)
