"""Task queue configuration, option parsing and shared runner types."""

from __future__ import annotations

from dataclasses import dataclass

from . import warrant
from .ui_stability import near
from .vision import EVENT_NAMES, Hit, View

NAMES = {
    "enter": "进入游戏",
    "mail": "邮件奖励",
    "sign": "活动签到",
    "warrant": "侦探行令",
    "estate": "地产收益",
    "battle": "自动战斗",
    "gift": "赠礼",
    "coffee": "咖啡工坊",
    "roam": "城中漫游",
}
GUIDE_PAGES = {"guide", "tutorial", "training"}
TASK_PAGES = {
    "estate": {"estate"},
    "warrant": set(warrant.PAGES),
    "sign": {"event_list", "signin"},
    "mail": {"mailbox"},
    "battle": GUIDE_PAGES | {"battle_stage", "battle_map"},
    "gift": {"gift_roles", "gift_identity", "gift_grid", "profile_gift", "gift_locked", "gift_visit", "gift_talk", "gift_bag", "gift_selected", *warrant.PAGES},
    "coffee": {"coffee_menu", "coffee_peak", "coffee_map", "city_events", "city_tasks", *warrant.PAGES},
    "roam": GUIDE_PAGES,
}


@dataclass(frozen=True)
class Timing:
    """Delay between observations is independent of the time allowed for a page."""

    page_seconds: int = 12
    poll_ms: int = 650
    post_tap_ms: int = 700
    monitor_seconds: int = 3

    @classmethod
    def parse(cls, values):
        if values is None:
            return cls()
        if not isinstance(values, dict):
            raise TypeError("自动化设置格式错误。")
        limits = {
            "page_seconds": (8, 30),
            "poll_ms": (350, 1500),
            "post_tap_ms": (500, 1500),
            "monitor_seconds": (2, 10),
        }
        for field, value in values.items():
            if field not in limits or type(value) is not int:
                raise ValueError("自动化设置字段无效。")
            low, high = limits[field]
            if not low <= value <= high:
                raise ValueError(f"自动化设置超出范围：{field}")
        return cls(**values)


@dataclass(frozen=True)
class TaskOptions:
    claim_mail: bool = True
    claim_sign: bool = True
    events: tuple[str, ...] = tuple(EVENT_NAMES)
    warrant_tabs: tuple[str, ...] = tuple(warrant.TABS)
    claim_estate: bool = False
    claim_warrant: bool = False
    claim_levels: bool = False
    check_sign: bool = False

    @property
    def sign_enabled(self):
        return self.claim_sign or self.check_sign

    @classmethod
    def parse(cls, values):
        if values is None:
            return cls()
        if not isinstance(values, dict):
            raise TypeError("任务设置格式错误。")
        if values.keys() - {
            "claim_mail",
            "claim_sign",
            "check_sign",
            "claim_estate",
            "claim_warrant",
            "claim_levels",
            "events",
            "warrant_tabs",
        }:
            raise ValueError("无法识别的任务设置。")
        for key in (
            "claim_mail",
            "claim_sign",
            "check_sign",
            "claim_estate",
            "claim_warrant",
            "claim_levels",
        ):
            if not isinstance(values.get(key, True), bool):
                raise TypeError("领取设置无效。")

        def subset(key, choices, *, allow_empty=False):
            default = [] if key == "warrant_tabs" and values.get("claim_levels") else list(choices)
            entries = values.get(key, default)
            if (
                not isinstance(entries, list)
                or (not entries and not allow_empty)
                or any(
                    not isinstance(entry, str) or entry not in choices
                    for entry in entries
                )
                or len(set(entries)) != len(entries)
            ):
                raise ValueError("请选择有效的活动或纪事。")
            return tuple(name for name in choices if name in entries)

        if values.get("claim_warrant") and not values.get("warrant_tabs"):
            raise ValueError("领取纪事需要明确选择检查范围。")
        check_sign = values.get("check_sign", False)
        claim_sign = values.get("claim_sign", not check_sign)
        if check_sign and claim_sign:
            raise ValueError("签到不能同时设置为仅检查和自动领取。")
        return cls(
            values.get("claim_mail", True),
            claim_sign,
            subset("events", EVENT_NAMES, allow_empty=not (claim_sign or check_sign)),
            subset("warrant_tabs", warrant.TABS, allow_empty=True),
            values.get("claim_estate", False),
            values.get("claim_warrant", False),
            values.get("claim_levels", False),
            check_sign,
        )


class Manual(RuntimeError):
    pass


class PageTimeout(Manual):
    """A navigation timeout, never a failed payment or receipt check."""


class ActivityLocked(Manual):
    """Known prerequisite missing before any spending. Other tasks may proceed."""


def plan(selected, options=None):
    if not selected or any(key not in NAMES for key in selected):
        raise ValueError("请选择至少一项任务。")
    if options is not None and not options.sign_enabled and "sign" in selected:
        selected = [key for key in selected if key != "sign"]
        # An otherwise empty sign-in request needs no game preflight either.
        if not selected or set(selected) == {"enter"}:
            return []
    # Enter is always the preflight. Keep the caller's first occurrence of every task.
    return list(dict.fromkeys(("enter", *selected)))


def stable(old: View, a: Hit, new: View, b: Hit | None):
    return (
        old.scene == new.scene
        and old.event_name == new.event_name
        and old.size == new.size
        and b is not None
        and (a.text, a.icon) == (b.text, b.icon)
        and near(a.point, b.point, 12)
    )
