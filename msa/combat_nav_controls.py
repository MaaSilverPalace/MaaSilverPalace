"""Battle-world controls shared by stage selection and post-battle movement."""

from __future__ import annotations

from dataclasses import replace
from itertools import count

from . import screens as s
from .combat_read import read
from .flow import Manual
from .states import identify
from .ui_stability import near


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
    def checked(view):
        if view.pc != first.pc or view.size != s.BASE or s.overlay(view) or _tap_charge(view, which):
            raise Manual("未确认" + label + "，没有点击")
        if view.dark or view.transition:
            return None
        return which(view)

    a = checked(first)
    if which is s.squad_button and first.pc and a and settling is None:
        # The title can vanish between the initial panel and the final lineup.
        # A missing title invalidates the pair, even when both buttons stay put.
        settling = s.pc_squad_loading
    if which is open_gate and settling is None:
        settling = _gate_settling
    # Only an explicitly recognised settling state may extend the read window.
    # The tap itself is never retried.
    for attempt in count():
        runner.wait(0.22)
        view = read(runner)
        b = checked(view)
        if a and b and near(a.point, b.point, 8):
            runner.wait(0)
            if which is open_gate and getattr(runner.device, "is_pc", False) is True:
                runner.device.interact()
            else:
                runner.device.tap(*b.point)
            runner.log(("已按 F " if which is open_gate and view.pc else "已点击") + label)
            runner.wait(1.45)
            return True
        if not settling or not (view.dark or view.transition or settling(view)):
            break
        if settle_until is None:
            if attempt >= 8:
                break
        elif runner.clock() >= settle_until:
            return False
        if not attempt:
            runner.log(label + "尚未稳定，等待连续两帧确认")
        a = b
    raise Manual("未确认" + label + "，没有点击")


def world_motion(device, x, y, xx, yy, ms):
    """Only called after two matching world observations, never for UI scrolling."""
    if getattr(device, "is_pc", False) is not True:
        device.gesture(x, y, xx, yy, ms)
    elif (x, y) == (225, 570):
        device.walk(xx - x, yy - y, ms)
    else:
        device.turn(xx - x, yy - y, ms)
