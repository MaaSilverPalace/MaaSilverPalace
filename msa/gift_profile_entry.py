"""Confirmed menu transitions for entering and leaving gift profiles."""

import re

from . import screens
from .gift_profile_view import condition, identity_name, locked, name
from .warrant import inside


class NoCompanion(Exception):
    """The selected protagonist cannot receive gifts; never choose a substitute."""


def stop_locked(runner, view, *, leave=False):
    from .flow import Manual
    from .warrant import PAGES

    hint = condition(view)
    if leave and hint and not screens.overlay(view):
        # Return only when we opened this profile ourselves. A user-owned
        # profile should be left untouched, even if it is locked.
        initial = view.single("close")
        runner.wait(0.4)
        other = runner.observe()
        close = other.single("close")
        if (
            other.scene == "gift_locked"
            and condition(other) == hint
            and not screens.overlay(other)
            and other.pc == view.pc
            and (view.pc or (initial and close and inside(initial, (1185, 42), 8, 8)
                 and inside(close, initial.point, 3, 3)))
        ):
            runner.log(hint)
            if view.pc:
                runner.device.back()
            else:
                runner.device.tap(*close.point)
            runner.wait(0.8)
            runner.until({"home", "gift_identity", *PAGES}, 24, hint + "。请返回角色页")
    if hint:
        from .flow import ActivityLocked

        raise ActivityLocked(hint + "。请在游戏中完成剧情或手动揭示侧写")
    raise Manual("角色未解锁，未赠礼")


def open_role_menu(runner, first):
    """Confirm the current platform's home shortcut before tapping it once."""
    from .flow import Manual
    from .jobs import stable

    pc = first.pc
    label = "同谋" if pc else "角色"

    def same_menu(view):
        return (
            view.pc == pc
            and view.size == first.size
            and view.scene == "home"
            and view.in_menu
            and not screens.overlay(view)
        )

    def role_button(view):
        x, y = (757, 399) if pc else (396, 315)
        if same_menu(view):
            return screens.at(view, label, x, y, 21, 13, 0.94)

    if not first.in_menu:
        # Gift and coffee share runner.task == "activity", not a menu visit.
        runner.press(first, "menu", "菜单", scope="赠礼")
    runner.until({"home"}, 15, f"未识别菜单中的{label}入口", check=role_button)

    def menu(view):
        button = role_button(view)
        if not button:
            # A missing label resets the pair. A misplaced or duplicate one is unsafe.
            if same_menu(view) and not any(
                h.text == label and h.score >= .94 for h in view.hits
            ):
                return None
            raise Manual(f"{label}入口已变化")
        return label, button.point

    _, point = stable(runner, menu)
    runner.device.tap(*point)
    runner.log("赠礼 · 打开" + label)


def open_role_list(runner):
    """Open the roster only from a verified character identity page."""
    from .flow import Manual
    from .jobs import stable

    def list_button(view):
        mark = view.single("profile_grid")
        if (
            view.scene != "gift_identity"
            or screens.overlay(view)
            or not mark
            or not inside(mark, (1186, 664), 4, 4)
        ):
            raise Manual("未确认角色列表入口")
        return "角色列表", mark.point

    runner.until(
        {"gift_identity"},
        10,
        "未确认角色列表入口",
        check=lambda v: v.single("profile_grid"),
    )
    _, point = stable(runner, list_button)
    runner.device.tap(*point)
    return runner.until({"gift_roles"}, 15, "未打开角色列表")


def open_companion(runner, target, recipient):
    """Recheck the chosen identity before tapping the companion shortcut."""
    from .flow import Manual
    from .jobs import stable

    def companion(view):
        if not recipient(view):
            return None
        return screens.at(view, "同谋", 1007, 662, 32, 14, 0.94)

    def verified(view):
        button = companion(view)
        if not button:
            raise Manual("角色姓名或同谋入口已变化")
        return recipient(view), button.point

    def ready(view):
        button = companion(view)
        who = identity_name(view) if not target and not view.pc and not button else ""
        if who and screens.at(view, re.escape(who) + "·侦探", 180, 53, 68, 12, .9):
            raise NoCompanion("当前角色为侦探，无法收礼。请在赠礼设置中指定收礼人，已跳过")
        return button

    runner.until({"gift_identity"}, 12, "角色姓名不符或未开放同谋", check=ready)
    who, point = stable(runner, verified)
    runner.log(f"赠礼 · {who} → 同谋")
    runner.device.tap(*point)
    profile = runner.until(
        {"profile_gift", "gift_locked"},
        30,
        "未确认同谋侧写姓名",
        check=lambda v: locked(v) or name(v) == who,
    )
    return profile, who
