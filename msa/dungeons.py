"""Training catalogue and card associations in the game UI."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

GROUPS = json.loads(
    (Path(__file__).resolve().parents[1] / "assets" / "dungeons.json").read_text(
        encoding="utf-8"
    )
)


GROUP_BY_NAME = {name: key for key, group in GROUPS.items() for name in group["stages"]}
GROUP_LABELS = frozenset(group["label"] for group in GROUPS.values())


def energy_cost(name):
    return GROUPS[GROUP_BY_NAME[name]]["energy"]


@dataclass(frozen=True)
class Stage:
    category: str
    name: str
    material: str
    cost: int | None
    entry: str


@dataclass(frozen=True)
class Catalogue:
    group: str
    energy: str
    stages: tuple[Stage, ...]


def card_controls(view, layout, x, y):
    """The price and travel button belong to the same platform-specific card."""
    if layout == "grid":
        if getattr(view, "pc", False) is True:
            return x - 56, y + 90, x + 15, y + 90
        return x - 58, y + 114, x + 22, y + 114
    if getattr(view, "pc", False) is True:
        return x + 97, y, x + 39, y + 343
    return x + 122, y, x + 50, y + 430


def catalogue(view) -> Catalogue:
    """Associate OCR hits in one card only. Layout anchors are in a 1280 × 720 frame."""
    w, h = view.size
    labels = [
        (t.text, t.point[0] * 1280 / w, t.point[1] * 720 / h)
        for t in view.hits
        if not t.icon and t.score >= 0.78
    ]
    energy = ""
    for text, x, y in labels:
        if 900 < x < (1100 if getattr(view, "pc", False) is True else 1060) and y < 76:
            found = re.fullmatch(r"(\d{1,4}/[1-9]\d{1,3})[+＋]?", text)
            if found:
                energy = found[1]
    if any(text in ("培养还需获取资源", "更换培养目标") for text, _, _ in labels):
        return Catalogue("", energy, ())
    cards = [(label, x, y) for label, x, y in labels if x > 294 and 155 < y < 575]
    groups = [
        key
        for key, group in GROUPS.items()
        if any(t in group["stages"] for t, _, _ in cards)
    ]
    if len(groups) != 1:
        return Catalogue("", energy, ())
    key = groups[0]
    group = GROUPS[key]
    stages = []
    for name, material in group["stages"].items():
        anchors = [(x, y) for text, x, y in cards if text == name]
        if len(anchors) != 1:
            continue
        x, y = anchors[0]
        cx, cy, bx, by = card_controls(view, group["layout"], x, y)
        costs = [
            int(t)
            for t, tx, ty in labels
            if re.fullmatch(r"[1-9]\d{0,2}", t)
            and abs(tx - cx) < 36
            and abs(ty - cy) < 18
        ]
        buttons = [
            t
            for t, tx, ty in labels
            if t in ("前往", "未解锁", "暂未开放", "未开放")
            and abs(tx - bx) < 45
            and abs(ty - by) < 22
        ]
        stages.append(
            Stage(
                group["label"],
                name,
                material,
                costs[0] if len(costs) == 1 else None,
                buttons[0] if len(buttons) == 1 else "待确认",
            )
        )
    return Catalogue(key, energy, tuple(stages))
