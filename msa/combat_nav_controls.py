"""Battle-world controls shared by stage selection and post-battle movement."""

from __future__ import annotations

from dataclasses import replace
from math import ceil

from . import screens as s
from .combat_read import read
from .flow import Manual
from .states import identify
from .ui_stability import near, stable_pair


class _GateExpired(Exception):
    """The repeat gate may fall back to the catalogue without an input."""


def _gate_settling(view):
    """Once a gate prompt appears, wait in place through brief HUD gaps."""
    return (not view.in_menu and identify(view).key in ("home", "unknown")
            and not any(h.text in ("对话", "领取奖励", "咖啡工坊", "解锁训练")
                        for h in view.hits))


def open_gate(view):
    if (identify(view).key != "home" or not view.single("menu") or s.overlay(view)
            or s.unexpected_charge(view)
            or any(h.text in ("对话", "领取奖励", "咖啡工坊", "解锁训练") for h in view.hits)):
        return None
    if view.pc:
        from .pc_hud import interaction

        return interaction(view, "开启历练")
    return s.at(view, "开启历练", 756, 379, 14, 9, 0.95)


def _menu_close(page):
    button = page.single("close")
    if (
        identify(page).key == "menu"
        and page.in_menu
        and not s.overlay(page)
        and button
        and abs(button.point[0] - 1185) <= 12
        and abs(button.point[1] - 42) <= 10
    ):
        return button
    return None


def _tap_charge(view, which):
    if which in (s.defeat, s.weekly_exit):
        # The defeat selectors verify the native hint and weekly retry price
        # at their own locations. A second occurrence still blocks the exit.
        expected = {"提示"}
        if which is s.weekly_exit:
            expected.add("消耗:60")
        other = []
        for h in view.hits:
            text = h.text.replace("：", ":")
            if not h.icon and text in expected:
                expected.remove(text)
            else:
                other.append(h)
        return s.unexpected_charge(replace(view, hits=other))
    return s.unexpected_charge(view, allow_cost=view.scene == "battle_stage")


def stable_tap(runner, first, which, label, *, settling=None, settle_until=None):
    """Confirm the same control on consecutive frames, then issue one input."""
    if settling is None:
        if which is s.squad_button and first.pc:
            settling = s.pc_squad_loading
        elif which is open_gate:
            settling = _gate_settling
    error = "未确认" + label + "，没有点击"
    attempts = 10
    if settle_until is not None:
        attempts = max(2, 1 + ceil((settle_until - runner.clock()) / .22))

    def observe(index):
        view = read(runner) if index else first
        if view.pc != first.pc or view.size != s.BASE or s.overlay(view) or _tap_charge(view, which):
            raise Manual(error)
        if settle_until is not None and runner.clock() >= settle_until:
            raise _GateExpired
        if view.dark or view.transition or (not view.hits and view.scene == "unknown"):
            return None
        hit = which(view)
        if not hit and not (settling and settling(view)):
            raise Manual(error)
        if not hit and index <= 1:
            runner.log(label + "尚未稳定，等待连续两帧确认")
        return hit

    def matches(a, b):
        if (a.text, a.icon) != (b.text, b.icon):
            raise Manual(error)
        return near(a.point, b.point, 8)

    try:
        pair = stable_pair(runner.wait, observe, matches, attempts=attempts, interval=.22)
    except _GateExpired:
        return False
    if not pair:
        if settle_until is not None:
            return False
        raise Manual(error)
    runner.wait(0)
    if which is open_gate and getattr(runner.device, "is_pc", False) is True:
        runner.device.interact()
        runner.log("已按 F " + label)
    else:
        runner.device.tap(*pair[1].point)
        runner.log("已点击" + label)
    runner.wait(1.45)
    return True


def world_motion(device, x, y, xx, yy, ms):
    """Only called after two matching world observations, never for UI scrolling."""
    if getattr(device, "is_pc", False) is not True:
        device.gesture(x, y, xx, yy, ms)
    elif (x, y) == (225, 570):
        device.walk(xx - x, yy - y, ms)
    else:
        device.turn(xx - x, yy - y, ms)
