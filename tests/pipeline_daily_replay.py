"""Offline mail, sign-in and estate views with an isolated daily pipeline runner."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from msa import pc_hud, screens
from msa.flow import Runner, TaskOptions, Timing
from msa.pipeline import PIPELINE_DIR
from msa.pipeline.handlers_daily import register as register_daily
from msa.pipeline.handlers_enter import register as register_navigation
from msa.pipeline.runtime import build_base_registry
from msa.vision import Hit, View


def _daily_registry():
    reg = build_base_registry()
    register_navigation(reg)
    register_daily(reg)
    return reg


def _prepare_daily_pipeline_dir(tmp_path: Path, *, with_stub_enter: bool = True) -> Path:
    """Copy core + mail/sign/estate JSONs (plus optional stub enter) into tmp_path."""
    pdir = tmp_path / "pipeline"
    pdir.mkdir(parents=True, exist_ok=True)
    for name in ("core.json", "nav_pc.json", "nav_android.json", "mail.json", "sign.json", "estate.json"):
        shutil.copy2(PIPELINE_DIR / name, pdir / name)
    if with_stub_enter:
        stub = {
            "Enter_Start": {
                "recognition": {"type": "DirectHit"},
                "action": {
                    "type": "Custom",
                    "param": {
                        "custom_action": "MSA_BeginTask",
                        "custom_action_param": {"task": "enter"},
                    },
                },
                "next": ["Enter_Done"],
                "pre_delay": 0,
                "post_delay": 0,
            },
            "Enter_Done": {
                "recognition": {"type": "DirectHit"},
                "action": {
                    "type": "Custom",
                    "param": {
                        "custom_action": "MSA_FinishTask",
                        "custom_action_param": {
                            "task": "enter",
                            "status": "done",
                            "message": "已确认游戏画面",
                        },
                    },
                },
                "next": ["Run_End"],
                "pre_delay": 0,
                "post_delay": 0,
            },
        }
        (pdir / "enter_stub.json").write_text(
            json.dumps(stub, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return pdir


def hit(text: str, x: int, y: int, score: float = 1.0, icon: str = "") -> Hit:
    return Hit(text, (x - 20, y - 10, 40, 20), score, icon)


def page(*labels: str, pc: bool = False) -> View:
    return View(
        screens.BASE,
        [Hit(label, (460 + 110 * i, 515, 80, 32)) for i, label in enumerate(labels)],
        pc=pc,
    )


def mail_view(*, empty: bool = False, pc: bool = False) -> View:
    if pc:
        hits = [
            Hit("邮件", (70, 33, 38, 19), 1),
            Hit("领取全部", (221, 644, 63, 20), 1),
            Hit("删除已读", (69, 644, 64, 20), .999),
        ]
        if empty:
            hits.append(Hit("领取全部不可用", hits[1].box, 1, "mail_empty"))
        return View(screens.BASE, hits, pc=True)
    from tests.msa_replay import android_mailbox

    return android_mailbox("暂无可领取附件" if empty else "领取全部")


def popup_view(number: str = "10", *extra: Hit) -> View:
    return View(
        screens.BASE,
        [
            hit("已获得", 639, 193),
            hit(number, 640, 463),
            hit("点击空白区域关闭", 640, 664),
            *extra,
        ],
    )


def reward_view() -> View:
    return page("获得奖励", "点击空白处关闭")


def activity_view(title: str, *labels: str, pc: bool = False) -> View:
    hits = [
        hit("城中大事", 86 if pc else 167, 43 if pc else 46),
        hit("十四日推演", 149, 167),
        hit("开幕签到", 134, 256),
        hit(title, 1150, 151),
        *[hit(t, 700 + 100 * i, 388) for i, t in enumerate(labels)],
    ]
    return View(screens.BASE, hits, pc=pc)


def fortnight_week_view(second: bool, labels: list[str]) -> View:
    frame = activity_view("十四日推演")
    x, key = (631, "fortnight_prev") if second else (1220, "fortnight_next")
    frame.hits.append(Hit("翻页", (x - 15, 394, 30, 30), 1.0, key))
    short, long = (720, 858, 1065), (720, 858, 996, 1134)
    rows = (long, short) if second else (short, long)
    points = [(px, py) for py, cols in zip((385, 574), rows) for px in cols]
    frame.hits.extend(hit(t, *pt) for t, pt in zip(labels, points))
    return frame


def estate_board(*, ready: bool = True, bonds: int = 100_000, coins: int = 5_000) -> View:
    if not ready:
        bonds += 32_453
        coins += 1_082
    status = hit("当前可领取", 324, 85) if ready else hit("04:59后可领取收益", 292, 84)
    return View(
        screens.BASE,
        [
            hit("城市地产", 161, 43),
            hit("计划阶段", 639, 115),
            hit("里程碑", 122, 213),
            hit(f"{bonds:,}", 900, 40),
            hit(f"{coins:,}", 1026, 40),
            status,
        ],
    )


def estate_earning(delta: int = 0) -> View:
    view = estate_board(ready=True)
    view.hits.extend(
        [
            hit(f"{32_452 + delta:,}", 179, 119),
            hit("1,082", 353, 120),
            hit("+117/分钟", 123, 155),
            hit("+2/分钟", 342, 153),
        ]
    )
    return view


def pc_estate_board(*, ready: bool = True, bonds: int = 172_792, coins: int = 15_442) -> View:
    if not ready:
        bonds += 10_171
        coins += 122
    hits = [
        hit("城市地产", 103, 42),
        hit("计划阶段", 639, 100),
        hit("里程碑", 68, 178),
        hit(f"{bonds:,}", 1008, 40),
        hit(f"{coins:,}", 1105, 40),
    ]
    if ready:
        hits.extend(
            [
                hit("当前可领取", 242, 75),
                hit("10,171", 122, 103),
                hit("122", 265, 103),
                hit("+166/分钟", 68, 132),
                hit("+2/分钟", 248, 132),
            ]
        )
    else:
        hits.append(hit("04:59后可领取收益", 214, 75))
    return View(screens.BASE, hits, pc=True)


def pc_city_view() -> View:
    view = View(
        screens.BASE,
        [
            Hit("Enter", (76, 683, 16, 8), 1.0),
            Hit("功能轮盘Tab", (1193, 685, 16, 8), 1.0),
            Hit("观察", (1215, 545, 16, 8), 1.0),
            Hit("召唤马匹", (1203, 574, 16, 8), 1.0),
            Hit("跳跃", (1202, 602, 16, 8), 1.0),
            Hit("冲刺Shift", (1204, 630, 16, 8), 1.0),
        ],
        pc=True,
    )
    pc_hud.enrich(view)
    return view


def pc_esc_menu_view() -> View:
    return View(
        screens.BASE,
        [
            Hit("城中大事", (292, 315, 16, 8), 1.0),
            Hit("角色", (437, 315, 16, 8), 1.0),
            Hit("地图", (1042, 315, 16, 8), 1.0),
            Hit("侦探行令", (968, 315, 16, 8), 1.0),
            Hit("待办事项", (363, 315, 16, 8), 1.0),
            Hit("地产", (894, 395, 16, 8), 1.0),
            Hit("邮箱", (936, 213, 16, 8), 1.0, "mail"),
        ],
        pc=True,
    )


class FakeDailyDevice:
    """Deterministic fake device supporting scripted screen transitions."""

    def __init__(self, frames, *, is_pc: bool = False, on_input=None):
        self.frames = list(frames)
        self.is_pc = is_pc
        self.inputs = []
        self.captures = 0
        self._on_input = on_input

    def foreground(self):
        return True

    def exit_reason(self):
        return None

    def screenshot(self):
        self.captures += 1
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    def tap(self, x, y):
        self.inputs.append((x, y))
        if self._on_input:
            self._on_input(("tap", x, y), self)

    def back(self):
        self.inputs.append("back")
        if self._on_input:
            self._on_input(("back",), self)

    def shortcut(self, name):
        self.inputs.append(("key", name))
        if self._on_input:
            self._on_input(("key", name), self)

    def gesture(self, x, y, xx, yy, ms):
        self.inputs.append(("gesture", x, y, xx, yy, ms))
        if self._on_input:
            self._on_input(("gesture", x, y, xx, yy, ms), self)


class PassThroughVision:
    @staticmethod
    def read(frame):
        return frame


def _make_runner(
    frames,
    *,
    is_pc: bool = False,
    serial: str = "",
    options: TaskOptions | None = None,
    timing: Timing | None = None,
    on_input=None,
):
    events = []
    now = [0.0]

    def emit(kind, **fields):
        events.append((kind, fields))

    def wait(seconds=0):
        now[0] += seconds

    dev = FakeDailyDevice(frames, is_pc=is_pc, on_input=on_input)
    runner = Runner(
        dev,
        PassThroughVision(),
        emit,
        wait=wait,
        clock=lambda: now[0],
        serial=serial,
        options=options or TaskOptions(),
        timing=timing or Timing(page_seconds=10, poll_ms=400),
    )
    return runner, dev, events, now


def _opening_strip(statuses, *, arrow: str, tomorrow: bool = False):
    cols = (
        (426, 563, 701, 838, 975, 1113)
        if arrow == "opening_next"
        else (458, 595, 733, 870, 1007, 1145)
    )
    hits = [
        hit("城中大事", 138, 44),
        hit("开幕签到", 1154, 149),
        hit("干幕签到", 138, 253, 0.88),
        Hit(
            "向右查看" if arrow == "opening_next" else "向左查看",
            (1204, 488, 30, 30) if arrow == "opening_next" else (326, 485, 30, 30),
            1.0,
            arrow,
        ),
    ]
    for x, label in zip(cols, statuses):
        hits.append(hit(label, x, 629, 0.99))
    if tomorrow:
        hits.append(hit("明日可领", 1130, 378, 0.99))
    return View(screens.BASE, hits)
