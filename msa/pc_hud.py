"""Read PC key legends in the same normalized space as the daily and combat flows."""

import re

from . import screens
from .vision import Hit


def hotkeys(view):
    return {
        h.text.upper()
        for h in view.hits
        if not h.icon
        and h.score >= 0.90
        and h.point[0] > 780
        and h.point[1] > 480
        and h.text.upper() in ("Q", "E", "R", "SPACE", "SHIFT")
    }


def enrich(view):
    if view.size != screens.BASE or view.dark or view.guard or view.in_menu:
        return
    # ESC is also printed on dialogs. Require the world skill bar plus a
    # separate group of shortcuts, or the calibrated home anchor.
    keys = hotkeys(view)
    if not {"E", "Q"} <= keys:
        return
    top = [h for h in view.hits if h.score >= 0.88 and not h.icon and h.point[1] < 135]
    shortcuts = {h.text for h in top if re.fullmatch(r"F[1-9]", h.text)}
    escape = [h for h in top if h.text.casefold() == "esc"]
    if (
        len(escape) == 1
        and (len(shortcuts) >= 2 or view.single("home_anchor"))
        and not view.find("menu")
        and not view.find("battle_exit")
        and not any(screens.GOAL.fullmatch(h.text) for h in view.hits)
    ):
        view.hits.append(Hit("Esc", escape[0].box, escape[0].score, "menu"))


def interaction(view, label):
    if (
        not getattr(view, "pc", False)
        or view.guard
        or view.in_menu
        or not view.single("menu")
        or any(
            re.search("购买|支付|补充|消耗|放弃|是否|确认|取消|重试", h.text)
            for h in view.hits
            if not h.icon and h.score >= 0.6
        )
    ):
        return None
    hits = [
        h
        for h in view.hits
        if not h.icon
        and h.text == label
        and h.score >= 0.95
        and 650 < h.point[0] < 1050
        and 235 < h.point[1] < 510
    ]
    if len(hits) != 1:
        return None
    x, y = hits[0].point
    prompts = [
        h
        for h in view.hits
        if h.text.upper() == "F"
        and h.score >= 0.88
        and 25 < x - h.point[0] < 180
        and abs(y - h.point[1]) < 15
    ]
    return hits[0] if len(prompts) == 1 else None


def battle(view, *, expected_total=0):
    from .combat import Hud

    if view.size != screens.BASE or view.dark or screens.overlay(view) or view.in_menu:
        return None
    if not {"Q", "E"} <= hotkeys(view):
        return None
    objectives, clocks, health = [], [], []
    for h in view.hits:
        if h.score < 0.90 or h.icon:
            continue
        x, y = h.point
        if x < 425 and 95 < y < 415 and (goal := screens.GOAL.fullmatch(h.text)):
            objectives.append(tuple(map(int, goal.groups())))
        if (
            500 < x < 780
            and 25 < y < 190
            and (clock := screens.CLOCK.fullmatch(h.text))
        ):
            clocks.append(int(clock[1]) * 60 + int(clock[2]))
        if (
            400 < x < 850
            and y > 570
            and (hp := re.fullmatch(r"([1-9]\d{0,3})/([1-9]\d{2,3})", h.text))
            and int(hp[1]) <= int(hp[2])
        ):
            health.append(h.text)
    if len(objectives) != 1 or len(clocks) != 1 or len(health) != 1:
        return None
    kills, total = objectives[0]
    if (
        kills > total
        or total > 30
        or not 0 < clocks[0] <= 300
        or expected_total
        and expected_total != total
    ):
        return None
    return Hud(kills, clocks[0], (640, 360), health[0], total)
