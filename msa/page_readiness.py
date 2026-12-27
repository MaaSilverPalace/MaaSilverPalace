"""Reject incomplete page bodies after enrichment, before tasks see controls."""

from __future__ import annotations

from PIL import Image

from . import screens, warrant
from .dungeons import catalogue
from .vision_view import PendingContent, View

# Normalized regions exclude persistent tabs, balances and bottom actions.
# Do not apply this to dialogs, the live combat HUD or timed coffee orders.
_TABBED = {"event_list", "signin", "training", "guide", "tutorial", *warrant.PAGES}
_PANELS = {
    "mailbox": (70, 110, 1210, 570),
    "estate": (350, 140, 1020, 565),
    "city_events": (165, 150, 1110, 560),
    "city_tasks": (100, 125, 1170, 500),
    "coffee_map": (330, 125, 910, 565),
    "coffee_menu": (405, 145, 1170, 555),
    "coffee_peak": (390, 145, 1170, 555),
    "gift_identity": (345, 120, 920, 570),
    "profile_gift": (300, 150, 1090, 570),
    "gift_grid": (90, 130, 1150, 565),
    "gift_roles": (75, 130, 585, 580),
}


def _blank(screen, box, *, halves=False):
    """Ignore a lone spinner and small labels on otherwise empty panels."""
    import numpy as np

    sample = screen.crop(box).convert("L").resize((88, 54), Image.Resampling.BOX)
    bands = np.asarray(sample).reshape(2 if halves else 1, -1)
    low, high = np.percentile(bands, (2, 98), axis=1)
    return bool((high < 24).any() or (high - low < 8).any())


def _training_content(view):
    # A character's growth plan and the dungeon catalogue share a sidebar.
    labels = {
        h.text for h in view.hits if not h.icon and h.score >= .8
        and h.point[0] > .23 * view.size[0] and h.point[1] > .18 * view.size[1]
    }
    if {"培养还需获取资源", "更换培养目标"} <= labels:
        return True
    # A locked card is valid evidence of rendering, never permission to enter.
    return any(row.cost is not None and row.entry != "待确认" for row in catalogue(view).stages)


def _reconnecting(view):
    # The dimmed page remains completely readable underneath the connection
    # spinner. Match the centered status line, never text inside a mail body.
    width, height = view.size
    return any(
        not h.icon and h.score >= .70
        and h.text.rstrip(".。…") in {"网络重新连接中", "网络重连中", "正在重新连接"}
        and abs(h.point[0] - width / 2) < width * .09
        and height * .40 < h.point[1] < height * .72
        for h in view.hits
    )


def _missing(view, screen, scene):
    if scene == "menu":
        # The mail icon can appear before either bank of menu tiles.
        if any(_blank(screen, box) for box in ((87, 245, 485, 465), (820, 245, 1190, 465))):
            return "菜单图标尚未展开"
    elif scene in _TABBED:
        if _blank(screen, (340, 100, 1220, 640), halves=True):
            return "列表或详情区域尚未显示"
        if scene == "training" and not _training_content(view):
            return "尚未读到完整副本卡片或培养目标"
    elif scene in _PANELS:
        # A genuine empty mailbox can have no list or message body. A derived
        # dim-button marker alone does not distinguish it from a loading page.
        if scene == "mailbox" and any(not h.icon for h in view.find("mail_empty")):
            return ""
        if _blank(screen, _PANELS[scene]):
            return "页面主体尚未显示"
    return ""


def check_content(view: View, screen: Image.Image) -> View:
    """A loading frame breaks a pair; a real prompt must still reach its guard."""
    if screen.size != screens.BASE or view.dark or view.transition or view.guard:
        return view
    scene = view.scene
    if scene == "home" and view.in_menu:
        scene = "menu"
    reconnecting = _reconnecting(view)
    if not reconnecting and scene != "menu" and scene not in _TABBED and scene not in _PANELS:
        return view
    if (screens.overlay(view, estate=scene == "estate") or screens.free_claim_blocked(view)
            or view.mail_issue or any(h.icon == "gift_conflict" for h in view.hits)):
        return view
    reason = "网络重新连接中" if reconnecting else _missing(view, screen, scene)
    if not reason:
        return view
    pending = PendingContent(scene, reason, tuple(view.hits))
    return View(view.size, [], transition=True, pc=view.pc, pending_content=pending)
