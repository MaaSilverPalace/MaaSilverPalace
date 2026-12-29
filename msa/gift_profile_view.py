"""Read gift profile pages and controls on Android and PC without issuing input."""

import re

import numpy as np

from . import screens
from .pc_ultrawide import left_panel, left_reader
from .ui_stability import near
from .warrant import inside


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


def _verify_profile_labels(view, read, known_names):
    """Repair weak OCR only when a known name has independent supporting text."""
    from .vision import Hit

    title = screens.at(view, r"[\u4e00-\u9fff·]{1,10}", 170, 54, 58, 12, 0.76)
    body = screens.at(view, r"[\u4e00-\u9fff·]{1,10}", 350, 162, 85, 16, 0.76)
    if not title or not body or (title.score >= .94 and body.score >= .92 and title.text == body.text):
        return
    who = title.text.replace("厄什慄", "厄什栗")
    if who not in known_names or body.text.replace("厄什慄", "厄什栗") != who:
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
        # An ornament to the left can be joined to the two glyphs by OCR.
        if len(labels) > 1:
            return
        if labels and labels[0].text not in {"赠", "礼"}:
            label = labels[0]
            if label.box[0] >= 538 or not re.fullmatch(r"[^已不]赠礼", label.text):
                return
        if read((542, 150, 43, 25)) == read((544, 151, 39, 23)) == "赠礼":
            view.hits.append(Hit("赠礼", (542, 150, 43, 25)))


def enrich_page(view, screen, read, known_names) -> tuple[np.ndarray, bool] | None:
    """Read labels and controls. Return pixels and role-list flag only for a verified grid."""
    from .vision import Hit

    if not (
        screens.at(view, "侧写", 85 if view.pc else 139, 31, threshold=0.84)
        or grid(view)
        or identity(view)
        or role_grid(view)
    ) or screens.overlay(view):
        return

    if view.pc and grid(view):
        return np.asarray(left_panel(screen).convert("RGB")), False
    rgb = np.asarray(screen.convert("RGB"))

    def brightness(x, y):
        return rgb[y - 2 : y + 2, x - 2 : x + 2].min(2).mean()

    if view.pc:
        if role_grid(view):
            return
        if screens.at(view, "侧写", 85, 32, 16, 10):
            _pc_profile(view, left_reader(screen, read))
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
            _verify_profile_labels(view, read, known_names)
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
    return rgb, roles


def pc_gift_entry(view, target):
    """The small button is below the OCR label, inside the same profile tile."""
    from .flow import Manual

    title = screens.value(view, r"[\u4e00-\u9fff·]{1,10}", 128, 52, 55, 10, .94)
    body = screens.value(view, r"[\u4e00-\u9fff·]{1,10}", 265, 214, 82, 13, .90)
    if (title and title != target) or (body and body != target):
        raise Manual("侧写与指定收礼人不符，未打开赠礼")
    button = screens.at(view, "赠礼", 557, 162, 18, 12, .92)
    if title and body and button:
        x, y = button.point
        return target, (x - 10, y + 29)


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


def grid_back(view):
    if view.pc:
        return screens.at(view, "选择角色", 67, 31, 18, 10)
    back = view.single("profile_back")
    return back if back and near(back.point, (1186, 41), 4) else None


def grid_name(view, pattern):
    xy = (1118, 568) if view.pc else (1030, 550)
    return screens.value(view, pattern, *xy, 60, 18, .92)
