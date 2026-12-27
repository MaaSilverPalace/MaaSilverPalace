"""Shared offline combat frames and an input recorder with a simulated clock."""

from msa import combat
from msa.dungeons import GROUPS
from msa.flow import Runner, TaskOptions
from msa.vision import Hit, View


def hit(text, x, y, icon=""):
    return Hit(text, (x - 6, y - 6, 12, 12), 1, icon)


def panel(*rows):
    return View((1280, 720), [hit(*row) for row in rows])


def offer():
    return panel(
        ("领取奖励", 295, 151),
        ("可消耗精力领取对应奖励，请确认是否领取", 479, 220),
        ("消耗x30获取奖励", 506, 308),
        ("消耗x60获取2倍奖励", 520, 419),
        ("放弃奖励", 496, 544),
        ("领取奖励", 782, 544),
        ("121/240+", 1151, 39),
    )


def stage():
    return panel(
        ("实战锻炼", 163, 44),
        ("敌方情报", 896, 284),
        ("阅历5", 923, 351),
        ("实战锻炼·一阶", 928, 91),
        ("进入历练", 1038, 663),
        ("消耗：30", 1039, 617),
        ("119/240+", 1055, 40),
    )


def defeat_page():
    return panel(
        ("战斗失败", 638, 190),
        ("提示", 640, 247),
        ("角色阅历", 401, 518),
        ("动机", 560, 518),
        ("演绎", 717, 518),
        ("手法", 876, 518),
        ("复苏", 640, 663),
        ("60ms", 256, 702),
    )


def equipment_cards(start):
    rows = []
    for i, title in enumerate(tuple(GROUPS["equipment"]["stages"])[start:start + 4]):
        x = 350 + 236 * i
        rows.extend([(title, x, 183), ("30", x + 122, 182), ("前往", x + 50, 611)])
    return panel(
        ("待办事项", 155, 31), ("历练", 144, 52),
        ("日常筹备", 137, 267, "daily"), ("行装整顿", 133, 428, "equipment"),
        *rows,
    )


def travel_panel(x=1002):
    return panel(
        ("燃烧实验", 876, 42),
        ("可获得奖励：", 853, 483),
        ("消耗精力：30", 1001, 607),
        ("快速移动", x, 663),
    )


def board(ready=True):
    return panel(
        ("城市地产", 161, 43),
        ("计划阶段", 639, 115),
        ("里程碑", 122, 213),
        ("购买流动沙龙", 200, 249),
        ("可获得奖励", 122, 300),
        ("当前可领取", 324, 85) if ready else ("04：58后可领取收益", 292, 84),
        ("28,879" if ready else "61,332", 897, 40),
        ("114,734" if ready else "115,816", 1026, 40),
    )


def earning(delta=0):
    view = board()
    view.hits.extend(
        [
            hit(f"{32_452 + delta:,}", 179, 119),
            hit("1,082", 353, 120),
            hit("+117/分钟", 123, 155),
            hit("+2/分钟", 342, 153),
        ]
    )
    return view


class Replay:
    def __init__(self, *frames):
        self.frames = iter(frames)
        self.t = 0
        self.actions = []
        self.templates = {
            "battle_exit": True,
            "battle_attack": True,
            "battle_prize": True,
        }

    def wait(self, seconds=0):
        self.t += seconds + 0.01

    def foreground(self):
        return True

    def screenshot(self):
        return next(self.frames)

    def read(self, view):
        return view

    def tap(self, *args):
        self.actions.append(("tap", *args))

    def gesture(self, *args):
        self.actions.append(("gesture", *args))

    def short_press(self, *args):
        self.actions.append(("press", *args))

    def runner(self, claim=True):
        return Runner(
            self,
            self,
            lambda *a, **k: None,
            self.wait,
            lambda: self.t,
            serial="test",
            options=TaskOptions(claim_estate=claim),
        )


def field_after_combat(monkeypatch, *frames, total=1):
    live = combat.Hud(0, 179, (1020, 540), "9085/9085", total)
    replay = Replay(live, *frames)

    def scan(_, frame, **kwargs):
        if isinstance(frame, combat.Hud):
            return frame
        # The first field frame arrives after the full-read debounce.
        replay.t += .5

    monkeypatch.setattr(combat, "scan", scan)
    return replay
