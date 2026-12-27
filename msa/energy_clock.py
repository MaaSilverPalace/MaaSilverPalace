"""Read post-run energy without selecting or confirming a refill."""

from datetime import timedelta

from . import energy, entry, screens
from .adb import DeviceError, FocusLost
from .combat import read
from .combat_nav import training
from .flow import GUIDE_PAGES, Manual
from .pipeline.context import Stopped, is_stopped
from .recovery import ENERGY as CLOCK
from .ui_stability import near, stable_pair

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
    have = energy.checked_balance(view)
    if have is None:
        return None
    return (view.scene, have), screens.refill_icon(view)


def cancel_point(view):
    button = screens.refill_cancel(view)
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
    identity = None

    def sample(index):
        nonlocal identity
        fresh = read(runner) if index else page
        if fresh.pc != page.pc or fresh.size != page.size or screens.overlay(fresh):
            raise Manual("历练页面已变化，未查看精力")
        if fresh.dark or fresh.transition or fresh.scene == "unknown":
            return None
        if fresh.scene != page.scene:
            raise Manual("历练页面已变化，未查看精力")
        if page.scene == "battle_stage":
            stage = screens.stage_name(fresh), screens.tier(fresh)
            if not all(stage):
                return None
            if identity and stage != identity:
                raise Manual("历练副本或难度已变化，未查看精力")
            identity = stage
        return anchor(fresh)

    def matches(a, b):
        # Two absent icons permit a balance-only estimate. A single missing
        # icon or a jump in position must not reuse the last visible control.
        if a[0] != b[0]:
            return False
        return (not a[1] and not b[1]) or (a[1] and b[1] and near(a[1], b[1], 4))

    pair = stable_pair(runner.wait, sample, matches, attempts=5)
    if not pair:
        raise Manual("精力余额不稳定")
    (scene, have), point = pair[1]
    reading = CLOCK.read(runner, have, point, cancel_point, popup_balance, pc=page.pc)
    if point and have < CLOCK.cap:
        wait_page(runner, {scene}, 7)
    return summary(*reading)


def report(runner) -> bool:
    original = runner.task
    runner.task = "energy_report"
    try:
        runner.wait(0)
        runner.emit("energy_clock", message=read_clock(runner))
        return True
    except (Manual, DeviceError) as exc:
        if is_stopped(exc):
            raise Stopped() from exc
        if isinstance(exc, FocusLost):
            raise
        runner.log(f"核对精力 · {exc}")
        return False
    finally:
        runner.task = original
