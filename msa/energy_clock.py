"""Read post-run energy without selecting or confirming a refill."""

from datetime import timedelta

from . import energy, entry, screens
from .adb import DeviceError
from .combat import read
from .combat_nav import training
from .flow import GUIDE_PAGES, Manual
from .pipeline.context import Stopped, is_stopped
from .recovery import RecoveryClock

CLOCK = RecoveryClock("精力", 240, 6 * 60)
PAGES = {"training", "battle_stage"}


def summary(have, now, seconds):
    message = CLOCK.summary(have, now, seconds)
    if seconds is not None:
        full = now + timedelta(seconds=seconds)
        times = []
        for target in (30, 60):
            if have < target:
                when = full - timedelta(seconds=(CLOCK.cap - target) * CLOCK.tick)
                times.append(f"{target} 点 {when:%m-%d %H:%M:%S}")
        if times:
            message += "\n预计恢复至 " + " · ".join(times)
    return message


def anchor(view):
    if (view.scene not in PAGES or view.size != screens.BASE or view.dark
            or view.transition or view.guard or screens.overlay(view)):
        raise Manual("未确认历练精力栏")
    have = energy.balance(screens.energy(view))
    stage = view.scene == "battle_stage"
    x = 1055 if stage else 1007
    icon = None
    if (not view.pc and screens.at(view, r"\d+/240[+＋]", x, 40, 16, 10, .91)
            and (not stage or screens.entrance(view, screens.tier(view), screens.stage_name(view)))):
        icon = (x + 42, 41)
    return (view.scene, have), icon


def cancel_point(view):
    if (view.pc or view.size != screens.BASE or view.dark or view.transition or view.guard
            or view.scene != "energy_refill"):
        return None
    button = screens.at(view, "取消", 495, 544, 16, 9, .95)
    return button.point if button else None


def popup_balance(view):
    try:
        return energy.balance(screens.energy(view))
    except Manual:
        return None


def wait_page(runner, scenes, seconds):
    # Training tabs and the open menu have more specific state keys than their scenes.
    end = runner.clock() + seconds
    pending = {"black", "unknown", "world_loading", "battle_success"}
    if scenes <= PAGES:
        pending.add("energy_refill")
    while runner.clock() < end:
        page = read(runner)
        if page.scene in scenes and not page.transition:
            return page
        if runner.last_state.key not in pending and not page.transition:
            break
        runner.wait(.45)
    raise Manual("未确认返回精力页面")


def read_clock(runner):
    page = wait_page(runner, entry.RETURN_PAGES | PAGES, 55)
    if page.scene not in PAGES:
        if page.scene not in GUIDE_PAGES | {"home"}:
            runner.return_home(page)
        page = training(runner)
    previous, icon = anchor(page)
    for _ in range(4):
        runner.wait(.25)
        current, point = anchor(read(runner))
        if current == previous:
            scene, have = current
            verified = point if point == icon else None
            reading = CLOCK.read(runner, have, verified, cancel_point, popup_balance)
            if verified and have < CLOCK.cap:
                wait_page(runner, {scene}, 7)
            return summary(*reading)
        previous, icon = current, point
    raise Manual("精力余额不稳定")


def report(runner):
    original = runner.task
    runner.task = "energy_report"
    try:
        runner.wait(0)
        runner.emit("energy_clock", message=read_clock(runner))
    except (Manual, DeviceError) as exc:
        if is_stopped(exc):
            raise Stopped() from exc
        runner.log(f"核对精力 · {exc}")
    finally:
        runner.task = original
