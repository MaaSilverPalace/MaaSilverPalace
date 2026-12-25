"""Locate a chosen visitor in Side Profiles. No story unlock or invitation inputs."""

import json
import re
from pathlib import Path

from . import screens
from .warrant import inside

# Colour samples are used only to locate a candidate on the visible grid.
# A portrait match alone never authorizes visiting or gifting.
SAMPLES = ((-26, -24), (13, -22), (-10, 6), (26, 10), (-28, 30), (10, 33))
# Each name owns a list of skin palettes, shared with the desktop picker.
PORTRAITS = json.loads(
    (Path(__file__).resolve().parents[1] / "assets" / "gift_portraits.json").read_text(
        "utf-8"
    )
)


def identity(view):
    if view.pc:
        return bool(
            screens.at(view, "角色身份", 97, 32, 22, 10)
            and (screens.at(view, "查看手法", 221, 407, 34, 14, .86)
                 or screens.at(view, "提升阅历|潜质突破", 280, 659, 36, 14))
            and not screens.overlay(view)
        )
    return bool(
        screens.at(view, "角色身份", 153, 31, 28, 13)
        and (
            screens.at(view, "查看手法", 310, 497, 55, 20, 0.84)
            or screens.at(view, "提升阅历|潜质突破", 384, 664, 50, 16)
            or screens.at(view, "同谋", 1007, 662, 35, 18)
        )
    )


def role_grid(view):
    if view.pc:
        return bool(screens.at(view, "角色列表", 67, 31, 19, 10)
                    and screens.at(view, "等级", 93, 658, 22, 12))
    return bool(
        screens.at(view, "角色列表", 116, 30, 25, 15)
        and screens.at(view, "等级", 144, 662, 35, 16)
    )


def portrait_name(samples):
    import numpy as np

    names = set()
    for who, skins in PORTRAITS.items():
        for palette in skins:
            delta = np.abs(samples - palette)
            if delta.mean() < 12 and delta.max() < 38:
                names.add(who)
                break
    return names.pop() if len(names) == 1 else ""


def locked(view):
    if view.pc:
        return bool(screens.at(view, "侧写", 85, 32, 16, 10)
                    and screens.at(view, "尚未解锁.{1,9}同谋", 318, 337, 185, 96, .9)
                    and screens.at(view, "提前揭示", 255, 450, 130, 95, .94))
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
    if view.pc:
        return bool(screens.at(view, "选择角色", 67, 31, 18, 10)
                    and screens.at(view, "默契度", 103, 657, 19, 12))
    return bool(
        screens.at(view, "选择角色", 116, 30) and screens.at(view, "默契度", 160, 662)
    )


def _verify_profile_labels(view, read):
    """Repair weak OCR only when a known name has independent supporting text."""
    from .vision import Hit

    title = screens.at(view, r"[\u4e00-\u9fff·]{1,10}", 170, 54, 58, 12, 0.76)
    body = screens.at(view, r"[\u4e00-\u9fff·]{1,10}", 350, 162, 85, 16, 0.76)
    if not title or not body or (title.score >= .94 and body.score >= .92 and title.text == body.text):
        return
    who = title.text.replace("厄什慄", "厄什栗")
    if who not in PORTRAITS or body.text.replace("厄什慄", "厄什栗") != who:
        return
    width = 20 * len(who)
    if read((120, 42, width + 8, 25)) != who or read((118, 42, width + 15, 26)) != who:
        return
    # The next trust reward changes with level. When it no longer names
    # the character, verify the large name itself in two separate crops.
    if not screens.at(view, rf"(?i:lv)[.。]?\d+解锁{re.escape(who)}的肖像.*", 345, 236, 105, 16, .94):
        body_width = 34 * len(who) + 2
        if read((281, 141, body_width, 45)) != who or read((281, 145, body_width, 38)) != who:
            return
    for h in (title, body):
        view.hits[view.hits.index(h)] = Hit(who, h.box)


def _pc_profile(view, read):
    """An animated portrait may hide one glyph. Verify it on two tight crops."""
    from .vision import Hit

    if not screens.at(view, "默契等级", 455, 182, 20, 12, .92):
        return
    title = screens.value(view, r"[\u4e00-\u9fff·]{1,10}", 128, 52, 55, 10, .94)
    if not title:
        return
    # The full-frame reader sometimes renders 栗 as 慄 over the animated
    # portrait. Only correct it when the title and both crops match exactly.
    pattern = "厄什[栗慄]" if title == "厄什栗" else re.escape(title)
    body = screens.at(view, pattern, 265, 214, 82, 13, .78)
    if body and (body.score < .92 or body.text != title):
        width = 27 * len(title)
        if (read((192, 198, width + 14, 36)) == title
                and read((193, 197, width + 11, 37), threshold=.90) == title):
            view.hits[view.hits.index(body)] = Hit(title, body.box)
    if not screens.at(view, "赠礼", 557, 162, 18, 12):
        labels = [h for h in view.hits if not h.icon and inside(h, (557, 162), 18, 12)]
        if (all(h.text in {"赠", "礼"} for h in labels) and len(labels) <= 1
                and read((542, 150, 43, 25)) == read((544, 151, 39, 23)) == "赠礼"):
            view.hits.append(Hit("赠礼", (542, 150, 43, 25)))


def _pc_grid(view, rgb):
    import numpy as np

    from .vision import Hit

    # The portraits have the same artwork as mobile, at 80% scale. The
    # offsets are measured from the artwork, excluding the level footer.
    for y in (118, 228, 339, 449):
        for x in (68, 164, 260, 356):
            points = [(x + round(.8 * dx), y + round(.8 * dy)) for dx, dy in SAMPLES]
            samples = np.array([rgb[j-4:j+4, i-4:i+4].mean((0, 1)) for i, j in points])
            box = (x - 40, y - 40, 80, 80)
            if who := portrait_name(samples):
                view.hits.append(Hit(who, box, 1, "profile_candidate"))
            if all((rgb[y-28:y+33, k-1:k+2].min(2) > 170).any(axis=1).sum() >= 54
                   for k in (x-44, x+44)):
                view.hits.append(Hit("选中", box, 1, "profile_selected"))


def enrich(view, screen, read):
    """Recover the small label and recognize controls on the two distinct screens."""
    from .vision import Hit

    if not (
        screens.at(view, "侧写", 85 if view.pc else 139, 31, threshold=0.84)
        or grid(view)
        or identity(view)
        or role_grid(view)
    ) or screens.overlay(view):
        return
    import numpy as np

    rgb = np.asarray(screen.convert("RGB"))

    def brightness(x, y):
        return rgb[y - 2 : y + 2, x - 2 : x + 2].min(2).mean()

    if view.pc:
        if grid(view):
            _pc_grid(view, rgb)
            return
        if role_grid(view):
            return
        if screens.at(view, "侧写", 85, 32, 16, 10):
            _pc_profile(view, read)
        # Three solid squares, a hollow fourth one, and the dark centre seam.
        x = 1120 if identity(view) else 1073
        if (min(brightness(x - 4, 37), brightness(x + 4, 37), brightness(x - 4, 45)) > 145
                and brightness(x + 4, 45) < 88 and brightness(x - 11, 40) < 70):
            view.hits.append(Hit("选择角色", (x - 15, 25, 30, 30), 1, "profile_grid"))
        return

    roles = role_grid(view)
    if not grid(view) and not roles:
        if locked(view):
            if (
                read((186, 377, 195, 30)) == "重案追踪-焚尽灰姑娘"
                and read((276, 378, 104, 26)) == "焚尽灰姑娘"
            ):
                view.hits.append(
                    Hit("焚尽灰姑娘", (276, 378, 104, 26), 1, "cinder_story")
                )
            return
        if not identity(view) and not screens.at(view, "默契等级", 600, 122):
            return
        if not identity(view):
            _verify_profile_labels(view, read)
        if (
            not identity(view)
            and not any(inside(h, (734, 97), 26, 12) for h in view.hits)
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
    if not roles and not (
        brightness(1183, 30) > 120
        and brightness(1180, 54) > 100
        and brightness(1186, 42) < 42
        and brightness(1203, 42) > 45
    ):
        return
    if not roles:
        view.hits.append(Hit("返回侧写", (1166, 21, 40, 40), 1, "profile_back"))
    offset = 6 if roles else 0
    for row in range(4):
        y = 136 + offset + 138 * row
        for col in range(4):
            x = 118 + offset + 120 * col
            samples = np.array(
                [
                    rgb[y + dy - 5 : y + dy + 5, x + dx - 5 : x + dx + 5].mean((0, 1))
                    for dx, dy in SAMPLES
                ]
            )
            if who := portrait_name(samples):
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
    if view.pc:
        title = screens.value(view, r"[\u4e00-\u9fff·]{1,10}", 128, 52, 55, 10, .94)
        if title and matching_body(view, title):
            return title
        return ""
    return screens.value(view, r"[\u4e00-\u9fff·]{1,10}", 170, 54, 58, 12, 0.94)


def matching_body(view, who):
    if view.pc:
        return screens.at(view, re.escape(who), 265, 214, 82, 13, .90)
    body = android_body(view)
    return body if body and body.text == who else None


def android_body(view):
    return screens.at(view, r"[\u4e00-\u9fff·]{1,10}", 350, 162, 85, 16, .92)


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


def identity_name(view):
    if view.scene != "gift_identity" or screens.overlay(view):
        return ""
    x = 130 if view.pc else 180
    title = screens.value(view, r"[\u4e00-\u9fff·]{1,20}", x, 53, 68, 12, 0.9)
    who = title.split("·")[0]
    position = (231, 263) if view.pc else (314, 318)
    if who and screens.at(view, re.escape(who), *position, 62, 16, 0.9):
        return who
    return ""


def open_profile(runner, first, target):
    """Open the character list, verify identity, then enter the companion profile."""
    from .flow import Manual
    from .jobs import stable
    from .warrant import PAGES

    if first.scene in PAGES or (first.pc and first.scene in {"gift_roles", "gift_identity"}):
        runner.return_home(first)
        first = runner.until({"home"}, 18, "未返回主界面")
    if first.scene == "home":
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
            runner.press(first, "menu", "菜单")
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
        if pc:
            # PC has a separate companion shortcut. The identity page has no
            # labelled 同谋 button and its top bar is a different character list.
            first = runner.until({"profile_gift", "gift_locked"}, 35, "未确认同谋侧写")
            if first.scene == "gift_locked":
                stop_locked(runner, first, leave=True)
            return first
        first = runner.until({"gift_identity"}, 30, "未打开角色身份页")

    if first.scene == "gift_identity" and target and identity_name(first) != target:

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
        first = runner.until({"gift_roles"}, 15, "未打开角色列表")
    if first.scene == "gift_roles":
        def card(view, *, require_portrait=False):
            found = [
                h
                for h in view.hits
                if h.icon == "profile_candidate" and h.text == target
            ]
            active = view.single("profile_selected")
            if (
                view.scene != "gift_roles"
                or screens.overlay(view)
                or not active
                or active.point[0] not in (124, 244, 364, 484)
                or active.point[1] not in (142, 280, 418, 556)
            ):
                raise Manual("未确认唯一的角色选框，请先选好收礼人")
            if target and len(found) > 1:
                raise Manual(f"「{target}」的头像有多个匹配，未切换角色")
            if require_portrait and not found:
                raise Manual("切换后的头像未确认，未进入同谋")
            # A skin can change the portrait. Closing the list is reversible.
            # Only the two matching names on the identity page authorize 同谋.
            return active.point, found[0].point if target and found else active.point

        active, point = stable(runner, card)
        if active != point:
            runner.device.tap(*point)
            runner.wait(0.8)
        else:
            runner.log("赠礼 · 已定位当前选框，返回身份页核对姓名")

        def selected(view):
            if view.scene != "gift_roles" or screens.overlay(view):
                return None
            found = [
                h
                for h in view.hits
                if h.icon == "profile_candidate" and h.text == target
            ]
            marker = view.single("profile_selected")
            if target and len(found) > 1:
                raise Manual(f"「{target}」的头像有多个匹配，未切换角色")
            if (
                not marker
                or marker.point[0] not in (124, 244, 364, 484)
                or marker.point[1] not in (142, 280, 418, 556)
                or marker.point != point
            ):
                return None
            if active != point and not any(h.point == point for h in found):
                return None
            # Tapping the empty area outside the list reveals the identity and name.
            return target, (666, 160)

        _, outside = stable(runner, selected, attempts=16, keep=True)
        runner.wait(1.0)
        runner.device.tap(*outside)
        try:
            first = runner.until({"gift_identity"}, 5, "未返回角色身份页")
        except Manual:
            current = runner.observe()
            if current.scene != "gift_roles" or screens.overlay(current):
                raise
            if stable(runner, selected, attempts=4, keep=True)[1] != outside:
                raise
            runner.wait(0.5)
            runner.device.tap(*outside)
            first = runner.until({"gift_identity"}, 12, "未返回角色身份页")
        current_name = identity_name(first)
        if target and current_name and current_name != target:
            raise Manual(f"当前角色为「{current_name}」，未确认「{target}」，未赠礼")

    if first.scene != "gift_identity":
        return first

    def companion(view):
        who = identity_name(view)
        if not who or (target and who != target):
            return None
        return screens.at(view, "同谋", 1007, 662, 32, 14, 0.94)

    def verified(view):
        button = companion(view)
        if not button:
            raise Manual("角色姓名或同谋入口已变化")
        return identity_name(view), button.point

    runner.until({"gift_identity"}, 12, "角色姓名不符或未开放同谋", check=companion)
    who, point = stable(runner, verified)
    runner.log(f"赠礼 · {who} → 同谋")
    runner.device.tap(*point)
    return runner.until(
        {"profile_gift", "gift_locked"},
        30,
        "未确认同谋侧写姓名",
        check=lambda v: locked(v) or name(v) == who,
    )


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
            or not inside(mark, (1073, 40) if view.pc else (1186, 664), 3, 3)
            or not matching_body(view, who)
        ):
            raise Manual("未确认侧写角色或角色列表入口，未切换")
        return who, mark.point

    def grid_back(view):
        if view.pc:
            return screens.at(view, "选择角色", 67, 31, 18, 10)
        back = view.single("profile_back")
        return back if back and inside(back, (1186, 41), 3, 3) else None

    def leave_grid(point):
        if first.pc:
            runner.device.back()
        else:
            runner.device.tap(*point)

    def grid_name(view, pattern):
        xy = (1118, 568) if view.pc else (1030, 550)
        return screens.value(view, pattern, *xy, 60, 18, .92)

    def card(view):
        candidates = [
            h for h in view.hits if h.icon == "profile_candidate" and h.text == target
        ]
        selected = view.single("profile_selected")
        back = grid_back(view)
        xs = (68, 164, 260, 356) if view.pc else (118, 238, 358, 478)
        ys = (118, 228, 339, 449) if view.pc else (136, 274, 412, 550)
        if (
            view.scene != "gift_grid"
            or view.pc != first.pc
            or screens.overlay(view)
            or not back
            or not selected
            or len(candidates) != 1
            or candidates[0].point[0] not in xs
            or candidates[0].point[1] not in ys
            or selected.point[0] not in xs or selected.point[1] not in ys
        ):
            raise Manual(f"未唯一识别「{target}」，请在侧写中选好角色")
        return selected.point, candidates[0].point

    switched = first.scene == "profile_gift" and bool(target) and name(first) != target
    if switched:
        _, pt = stable(runner, profile)
        runner.log(f"赠礼 · 正在角色列表中查找{target}")
        runner.device.tap(*pt)
        first = runner.until({"gift_grid"}, 12, "未识别侧写角色列表")
    if first.scene == "gift_grid" and not target:
        def current(view):
            selected = view.single("profile_selected")
            back = grid_back(view)
            who = grid_name(view, r"[\u4e00-\u9fff·]{1,10}")
            if (
                view.scene != "gift_grid" or screens.overlay(view) or not selected
                or not who or not back or view.pc != first.pc
            ):
                raise Manual("未确认侧写列表的选框和姓名，未赠礼")
            return (who, selected.point), back.point

        (who, _), back = stable(runner, current)
        leave_grid(back)
        first = runner.until(
            {"profile_gift", "gift_locked"}, 25, "未确认当前角色侧写",
            check=lambda f: locked(f) or name(f) == who,
        )
    elif first.scene == "gift_grid":
        active, pt = stable(runner, card)
        if active != pt:
            runner.device.tap(*pt)
            runner.wait(0.7)
            active2, pt2 = stable(runner, card)
            if active2 != pt or pt2 != pt:
                raise Manual("未确认角色选框，未继续操作")

        def same_name(view):
            return grid_name(view, re.escape(target))

        def checked_back(view):
            if card(view) != (pt, pt) or not same_name(view):
                raise Manual("选中头像与角色名不符")
            return target, grid_back(view).point

        runner.until({"gift_grid"}, 12, "未识别选中角色的姓名", check=same_name)
        _, back = stable(runner, checked_back)
        leave_grid(back)
        first = runner.until(
            {"profile_gift", "gift_locked"},
            25,
            "未确认所选角色侧写",
            check=lambda f: locked(f) or name(f) == target,
        )
    if first.scene == "gift_locked":
        stop_locked(runner, first, leave=switched)
    return first
