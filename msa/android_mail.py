"""Android mailbox evidence in 1280 × 720 coordinates. Keep hits in source pixels."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import screens
from .ui_stability import near
from .vision_data import RULES

if TYPE_CHECKING:
    from .vision_view import Hit


@dataclass(frozen=True)
class Footer:
    claim: Hit | None = None
    reference: Hit | None = None
    reason: str = ""


def _inside(view, hit, x, y, dx, dy):
    scale = view.size[1] / 720
    px, py = hit.point
    return abs(px / scale - x) <= dx and abs(py / scale - y) <= dy


def _anchors(view):
    titles = [h for h in view.find("mail") if not h.icon and _inside(view, h, 118, 45, 55, 23)]
    # mail_context also matches ordinary text such as 删除已读 and 邮件详情.
    badges = [
        h for h in view.find("mail_context")
        if h.template_match and h.score >= RULES["template_score"]
        and _inside(view, h, 120, 44, 36, 22)
    ]
    deletes = [
        h for h in view.find("mail_context")
        if not h.icon and "删除" in h.text
    ]
    title = titles[0] if len(titles) == 1 else None
    badge = badges[0] if len(badges) == 1 else None
    return title, badge, deletes


def _claim_threshold(deletes):
    return .85 if deletes else .90


def recover(view, detect):
    """Re-read missing labels on this frame. Only a detected box can become a tap."""
    if view.find("mail_empty") or screens.overlay(view) or screens.free_claim_blocked(view):
        return
    title, badge, deletes = _anchors(view)
    targets = view.find("mail_all", bottom=.42)
    if len(deletes) > 1 or len(targets) > 1:
        return
    recheck = None
    if ((not targets or targets[0].score < _claim_threshold(deletes))
            and (title or badge) and (deletes or (title and badge))):
        recheck = targets[0] if targets else None
        region, pattern = (230, 610, 220, 100), RULES["match"]["mail_all"]
    elif not deletes and (title or badge) and targets:
        region, pattern = (15, 610, 192, 100), "删除已读|一键删除|全部删除|批量删除"
    elif not (title or badge) and deletes and targets:
        region, pattern = (60, 10, 145, 70), RULES["match"]["mail"]
    else:
        return
    rows = detect(region)
    if not rows and badge and not title and not deletes and targets:
        # Full-frame OCR can join the envelope icon and 邮件 into one word.
        # The title occupies the right 47 × 29 of the 98 × 37 header template.
        x, y, w, h = (v * 720 / view.size[1] for v in badge.box)
        roi = (round(x + w * .52), round(y + h * .11), round(w * .48), round(h * .78))
        rows = detect(roi, line=True)
        pattern = RULES["match"]["mail"]
    if not rows:
        return
    if len(rows) != 1 or not re.fullmatch(pattern, rows[0].text):
        # A dialog or conflicting controls in the crop must reach the usual
        # overlay and price guards, even if the full-frame OCR missed them.
        view.hits.extend(rows)
        view.mail_issue = "邮箱局部识别结果有冲突"
    elif recheck:
        if (rows[0].text == recheck.text and rows[0].score >= _claim_threshold(deletes)
                and near(rows[0].point, recheck.point, round(12 * view.size[1] / 720))):
            view.hits[view.hits.index(recheck)] = rows[0]
    elif rows[0].score >= .85:
        view.hits.append(rows[0])
    else:
        view.mail_issue = "邮箱局部识别置信度偏低"


def footer(view) -> Footer:
    """A label quoted in a letter or a misplaced delete control is never a fallback."""
    width, height = view.size
    if not height or round(width * 720 / height) != 1280:
        return Footer(reason="邮箱画面比例不匹配")
    if view.dark or view.transition or screens.overlay(view) or screens.free_claim_blocked(view):
        return Footer(reason="邮箱画面被遮挡或有其他操作提示")
    if view.mail_issue:
        return Footer(reason=view.mail_issue)
    targets = view.find("mail_all", bottom=.42)
    if len(targets) != 1:
        return Footer(reason="领取按钮不唯一" if targets else "未读到领取按钮")
    target = targets[0]
    if not _inside(view, target, 338, 661, 64, 30):
        return Footer(reason="领取文字不在邮箱底栏")
    title, badge, deletes = _anchors(view)
    if not (title or badge):
        return Footer(reason="未确认邮箱标题或图标")
    if deletes:
        if (len(deletes) != 1 or not _inside(view, deletes[0], 111, 661, 48, 30)
                or abs(target.point[1] - deletes[0].point[1]) > 22 * height / 720):
            return Footer(reason="删除与领取按钮未在同一底栏")
        reference = deletes[0]
    elif title and badge:
        # Require both the calibrated header and its text when the neighbouring
        # control is absent. The title can still establish a bright reference.
        reference = title
    else:
        return Footer(reason="未确认删除按钮或邮箱标题标志")
    if target.score < _claim_threshold(deletes):
        return Footer(reason="领取按钮识别置信度偏低")
    return Footer(target, reference)
