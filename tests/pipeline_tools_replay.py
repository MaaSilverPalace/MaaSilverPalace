"""Shared runners, screens and graph setup for activity and tool pipelines."""

from __future__ import annotations

import shutil
from pathlib import Path

from msa import coffee
from msa.dungeons import GROUPS
from msa.flow import Runner, TaskOptions, Timing
from msa.pipeline import (
    PIPELINE_DIR,
    handlers_activity,
    handlers_tools,
)
from msa.pipeline.handlers_enter import register as register_navigation
from msa.pipeline.runtime import build_base_registry
from msa.viewport import BASE
from msa.vision import Hit, View

OUR_JSON_FILES = (
    "core.json",
    "nav_pc.json",
    "nav_android.json",
    "practice_lesson.json",
    "growth.json",
    "locate.json",
    "activity.json",
)
WEEKLY_GIFT = {"tab": "week", "name": "赠送任意角色5次礼物", "progress": "0/5"}
GIFT_TASK = {"tab": "week", "name": "赠送任意角色3次礼物", "progress": "0/3"}


def _h(text: str, x: int, y: int, icon: str = "", score: float = 0.99) -> Hit:
    return Hit(text, (x - 10, y - 8, 20, 16), score, icon)


def _build_registry():
    registry = build_base_registry()
    register_navigation(registry)
    handlers_tools.register(registry)
    handlers_activity.register(registry)
    return registry


_REGISTRY = _build_registry()


def prepare_pipeline_dir(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("tools_activity_pipeline")
    for name in OUR_JSON_FILES:
        shutil.copy2(PIPELINE_DIR / name, root / name)
    return root


class ScriptDevice:
    def __init__(self, frames, *, is_pc: bool = False, foreground: bool = True):
        self.frames = list(frames)
        self.is_pc = is_pc
        self._foreground = foreground
        self.captures = 0
        self.taps: list[tuple[int, int]] = []
        self.presses: list[tuple[int, int, int]] = []
        self.scrolls: list[str] = []

    def foreground(self) -> bool:
        return self._foreground

    def exit_reason(self):
        return None

    def screenshot(self):
        self.captures += 1
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    def tap(self, x: int, y: int):
        self.taps.append((x, y))

    def back(self):
        self.taps.append(("back", 0))

    def short_press(self, x: int, y: int, ms: int):
        self.presses.append((x, y, ms))

    def scroll_growth(self, up: bool):
        self.scrolls.append("up" if up else "down")

    def scroll_warrant(self, up: bool):
        self.scrolls.append("warrant_up" if up else "warrant_down")


class ViewVision:
    def __init__(self):
        self.reads = 0

    def read(self, image):
        self.reads += 1
        assert isinstance(image, View)
        return image


def _make_runner(frames, *, serial: str = "emu-1", is_pc: bool = False, foreground: bool = True):
    events: list[tuple[str, dict]] = []
    now = [0.0]

    def emit(kind, **fields):
        events.append((kind, fields))

    def wait(seconds=0):
        now[0] += seconds

    device = ScriptDevice(frames, is_pc=is_pc, foreground=foreground)
    runner = Runner(
        device,
        ViewVision(),
        emit,
        wait=wait,
        clock=lambda: now[0],
        serial=serial,
        timing=Timing(page_seconds=10, poll_ms=400),
        options=TaskOptions(),
    )
    return runner, device, events


# ---------------------------------------------------------------------------
# View Builders
# ---------------------------------------------------------------------------


def _practice_view(instruction: str = "短按", *, hold: bool = False) -> View:
    hits = [
        _h("退出", 91, 50, "battle_exit"),
        _h("标题", 188, 260, "practice_title"),
        _h("普攻", 1020, 540, "battle_attack"),
        _h("角色教学 · 侦探", 188, 220),
        _h(instruction, 600, 50),
    ]
    if hold:
        hits.append(_h("蓄力攻击", 188, 260))
    return View(BASE, hits)


def _home_view() -> View:
    return View(
        BASE,
        [
            _h("菜单", 40, 40, "menu"),
            _h("行令", 90, 40, "warrant"),
        ],
    )


def _growth_view(*labels: Hit, name: str = "雾宁") -> View:
    return View(
        BASE,
        [
            _h("待办事项", 150, 30),
            _h("历练", 149, 55),
            _h("城中漫游", 172, 114),
            _h("历练", 412, 114),
            _h("作战范式", 651, 114),
            _h("195/240+", 985, 40),
            *(
                _h(g["label"], 135, 267 + 81 * i)
                for i, g in enumerate(GROUPS.values())
            ),
            _h("培养目标", 130, 185),
            _h(name, 109, 208),
            _h("培养还需获取资源", 381, 178),
            _h("更换培养目标", 1067, 608),
            *labels,
        ],
    )


def _warrant_log_view(
    tab: str,
    rows: list[tuple[str, str, str]],
    *,
    extra: list[Hit] | None = None,
) -> View:
    hits = [
        _h("侦探行令", 154, 30),
        _h("纪事", 144, 54),
        _h("5", 192, 125),
        _h("600/1000", 268, 134),
        _h("本周经验上限：3600/12000", 930, 134),
        _h("剩余时间：63天11小时", 234, 662),
        _h("解锁「真理的信标」", 1082, 667),
        _h("等级购买", 350, 126),
        _h("当日纪事", 285, 289),
        _h("本周纪事", 285, 369),
        _h("本期纪事", 285, 449),
    ]
    for i, (title, progress, button_text) in enumerate(rows):
        y = 253 + i * 95
        hits.extend(
            [
                _h(title, 581, y),
                _h(progress, 581, y + 48),
                _h(button_text, 1055, y + 20),
            ]
        )
    if extra:
        hits.extend(extra)
    return View(BASE, hits, active_warrant=tab)


def _gift_selected_view() -> View:
    return View(
        BASE,
        [
            _h("赠送礼物", 163, 44),
            _h("默契等级", 1135, 126),
            _h("清空选择", 887, 664),
            _h("赠送", 1107, 663),
            _h("馨西亚二世", 974, 180),
            _h("馨西亚二世今日可接受", 1118, 440),
            _h("今日可赠送：11", 1138, 510),
            _h("大耳兔奶糖", 254, 398),
            _h("可作为礼物赠送", 254, 436),
            _h("0/500", 1135, 232, "trust"),
            _h("+200", 1090, 232, "gain"),
            _h("2", 1107, 474, "gift_limit"),
            _h("已选", 123, 583, "gift_mark"),
            _h("偏好礼物", 123, 583, "gift_choice"),
            _h("1/1", 138, 602, "gift_amount"),
        ],
    )


def _coffee_menu_view(balance: int = 300, score: int = 854) -> View:
    view = View(
        BASE,
        [
            _h("咖啡工坊", 163, 44),
            _h("日常营业", 181, 92),
            _h("营业目标", 542, 334),
            _h("营业奖励", 541, 482),
            _h("入门指南", 143, 181),
            _h("入门指南", 569, 202),
            _h("历史最高营收额", 571, 254),
            _h("达到250营收", 575, 377),
            _h("开始制作", 1036, 616),
            _h(f"{score}PT", 883, 255),
        ],
    )
    coffee.add_fields(
        view,
        lambda rect: {1002: f"{balance}/300", 694: "4", 848: f"{score}.PT", 994: "开始制作"}[
            rect[0]
        ],
    )
    return view


def _coffee_result_view(balance: int = 300) -> View:
    view = View(
        BASE,
        [
            _h("营业完成", 640, 156),
            _h("经营评分", 556, 197),
            _h("跳过并退出", 357, 663),
            _h("重新挑战", 639, 663),
            _h("领取奖励", 922, 663),
            _h("有营业奖励需要耗费空闲行程领取，可能获得", 639, 449),
        ],
    )
    coffee.add_fields(view, lambda rect: "4" if rect[0] == 954 else f"{balance}/300")
    return view


def _coffee_beans_view() -> View:
    return View(BASE, [_h("咖啡豆", 912, 138), _h("杯型", 902, 325)])


def _gift_locked_view() -> View:
    return View(
        BASE,
        [
            _h("侧写", 139, 31),
            _h("尚未解锁该同谋", 370, 331),
            _h("提前揭示", 226, 451),
            _h("焚尽灰姑娘", 276, 378, "cinder_story"),
            _h("关闭", 1185, 42, "close"),
        ],
    )
