"""Locate a chosen visitor in Side Profiles. No story unlock or invitation inputs."""

import re

from . import screens
from .warrant import inside

# Colour samples are used only to locate a candidate on the visible grid.
# A portrait match alone never authorizes visiting or gifting.
SAMPLES = ((-26, -24), (13, -22), (-10, 6), (26, 10), (-28, 30), (10, 33))
PORTRAITS = {
    "灰姑娘": (
        (212, 145, 105),
        (248, 237, 228),
        (231, 192, 179),
        (201, 163, 155),
        (214, 162, 130),
        (242, 214, 199),
    ),
    "馨西亚二世": (
        (215, 175, 127),
        (221, 159, 102),
        (237, 214, 166),
        (217, 150, 85),
        (176, 122, 68),
        (223, 155, 88),
    ),
}


def locked(view):
    return bool(
        screens.at(view, "侧写", 139, 31, threshold=0.84)
        and screens.at(view, "尚未解锁.{1,9}同谋", 370, 331, 46, 15, 0.86)
        and screens.at(view, "提前揭示", 226, 451, 24, 12)
    )


def condition(view):
    if not locked(view):
        return ""
    if view.single("cinder_story") or screens.at(
        view, "完成重案追踪[-·—]焚尽灰姑娘(?:后解锁)?", 275, 389, 60, 16, 0.88
    ):
        return "灰姑娘 · 需完成「重案追踪·焚尽灰姑娘」，未提前揭示，未赠礼"
    return "角色侧写尚未解锁，未提前揭示，未赠礼"


def grid(view):
    return bool(
        screens.at(view, "选择角色", 116, 30) and screens.at(view, "默契度", 160, 662)
    )


def enrich(view, screen, read):
    """Recover the small label and recognize controls on the two distinct screens."""
    from .vision import Hit

    if not (
        screens.at(view, "侧写", 139, 31, threshold=0.84) or grid(view)
    ) or screens.overlay(view):
        return
    import numpy as np

    rgb = np.asarray(screen.convert("RGB"))

    def brightness(x, y):
        return rgb[y - 2 : y + 2, x - 2 : x + 2].min(2).mean()

    if not grid(view):
        if locked(view):
            if (
                read((186, 377, 195, 30)) == "重案追踪-焚尽灰姑娘"
                and read((276, 378, 104, 26)) == "焚尽灰姑娘"
            ):
                view.hits.append(
                    Hit("焚尽灰姑娘", (276, 378, 104, 26), 1, "cinder_story")
                )
            return
        if not screens.at(view, "默契等级", 600, 122):
            return
        if (
            not any(inside(h, (734, 97), 26, 12) for h in view.hits)
            and read((710, 84, 52, 29)) == read((712, 85, 48, 26)) == "赠礼"
        ):
            view.hits.append(Hit("赠礼", (710, 84, 52, 29)))
        if (
            min(brightness(1181, 659), brightness(1190, 659), brightness(1181, 668))
            > 145
            and brightness(1190, 668) < 55
            and brightness(1186, 664) < 96
        ):
            view.hits.append(Hit("选择角色", (1166, 644, 40, 40), 1, "profile_grid"))
        return
    if not (
        brightness(1183, 30) > 120
        and brightness(1180, 54) > 100
        and brightness(1186, 42) < 42
        and brightness(1203, 42) > 45
    ):
        return
    view.hits.append(Hit("返回侧写", (1166, 21, 40, 40), 1, "profile_back"))
    for y in (136, 274, 412, 550):
        for x in (118, 238, 358, 478):
            samples = np.array(
                [
                    rgb[y + dy - 5 : y + dy + 5, x + dx - 5 : x + dx + 5].mean((0, 1))
                    for dx, dy in SAMPLES
                ]
            )
            for who, palette in PORTRAITS.items():
                delta = np.abs(samples - palette)
                if delta.mean() < 12 and delta.max() < 38:
                    view.hits.append(
                        Hit(who, (x - 50, y - 50, 100, 100), 1, "profile_candidate")
                    )
            if all(
                (rgb[y - 40 : y + 40, col - 1 : col + 2].min(2) > 170).sum() >= 65
                for col in (x - 55, x + 55)
            ):
                view.hits.append(
                    Hit("选中", (x - 50, y - 50, 100, 100), 1, "profile_selected")
                )


def name(view):
    if view.scene != "profile_gift" or screens.overlay(view):
        return ""
    return screens.value(view, r"[\u4e00-\u9fff·]{1,10}", 170, 54, 58, 12, 0.94)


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
            and initial
            and close
            and inside(initial, (1185, 42), 8, 8)
            and inside(close, initial.point, 3, 3)
        ):
            runner.log(hint)
            runner.device.tap(*close.point)
            runner.wait(0.8)
            runner.until({"home", *PAGES}, 24, hint + "。请返回行令")
    raise Manual(hint or "角色未解锁，未赠礼")


def choose(runner, first, target):
    from .flow import Manual
    from .jobs import stable

    def profile(view):
        who = name(view)
        mark = view.single("profile_grid")
        if (
            not who
            or who != name(first)
            or not mark
            or not inside(mark, (1186, 664), 3, 3)
            or not screens.at(view, re.escape(who), 350, 162, 85, 16, 0.92)
        ):
            raise Manual("未确认侧写角色或角色列表入口，未切换")
        return who, mark.point

    def card(view):
        candidates = [
            h for h in view.hits if h.icon == "profile_candidate" and h.text == target
        ]
        selected = view.single("profile_selected")
        back = view.single("profile_back")
        if (
            view.scene != "gift_grid"
            or screens.overlay(view)
            or not back
            or not inside(back, (1186, 41), 3, 3)
            or not selected
            or len(candidates) != 1
            or candidates[0].point[0] not in (118, 238, 358, 478)
            or candidates[0].point[1] not in (136, 274, 412, 550)
        ):
            raise Manual(f"未唯一识别「{target}」，请在侧写中选好角色再预览")
        return selected.point, candidates[0].point

    switched = first.scene == "profile_gift" and bool(target) and name(first) != target
    if switched:
        _, pt = stable(runner, profile)
        runner.log(f"赠礼 · 正在角色列表中查找{target}")
        runner.device.tap(*pt)
        first = runner.until({"gift_grid"}, 12, "未识别侧写角色列表")
    if first.scene == "gift_grid":
        if not target:
            raise Manual("请先返回想要赠礼的角色侧写")
        active, pt = stable(runner, card)
        if active != pt:
            runner.device.tap(*pt)
            runner.wait(0.7)
            active2, pt2 = stable(runner, card)
            if active2 != pt or pt2 != pt:
                raise Manual("未确认角色选框，未继续操作")
        runner.device.tap(1186, 41)
        first = runner.until(
            {"profile_gift", "gift_locked"},
            25,
            "未确认所选角色侧写",
            check=lambda f: locked(f) or name(f) == target,
        )
    if first.scene == "gift_locked":
        stop_locked(runner, first, leave=switched)
    return first
