"""Shared warrant devices, pipeline registry and screen builders."""

from __future__ import annotations

import shutil
from pathlib import Path

from msa.flow import Runner, TaskOptions, Timing
from msa.ledger import exclusive
from msa.pipeline import PIPELINE_DIR
from msa.pipeline.handlers_enter import register as register_navigation
from msa.pipeline.handlers_warrant import register as register_warrant
from msa.pipeline.runtime import build_base_registry
from msa.screens import BASE
from msa.vision import Hit, View
from tests.msa_replay import hit
from tests.test_level_rewards import RGB


def _build_registry():
    registry = build_base_registry()
    register_navigation(registry)
    register_warrant(registry)
    return registry


def _pipeline_dir(tmp_path: Path) -> Path:
    dest = tmp_path / "pipeline"
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("core.json", "nav_pc.json", "nav_android.json", "roam.json", "warrant.json"):
        shutil.copy2(PIPELINE_DIR / name, dest / name)
    return dest


def _make_runner(
    device,
    *,
    options=None,
    serial="test",
    lock_root: Path | None = None,
    daily_stage=None,
):
    events = []

    def emit(kind, **fields):
        # Mirror __main__.py:notify lock behavior: "warrant" and "free_receipt"
        # acquire exclusive(root) so any emission inside exclusive(root) deadlocks.
        if lock_root is not None and kind in ("warrant", "free_receipt"):
            with exclusive(lock_root):
                pass
        events.append((kind, fields))
        if hasattr(device, "events"):
            device.events.append((kind, fields))

    runner = Runner(
        device,
        device,
        emit,
        wait=device.wait,
        clock=lambda: device.now,
        serial=serial,
        timing=Timing(page_seconds=10, poll_ms=400),
        options=TaskOptions.parse(options) if isinstance(options, dict) else (options or TaskOptions()),
    )
    runner.daily_stage = daily_stage
    return runner, events


def _android_home(in_menu=False):
    hits = [Hit("菜单", (1180, 34, 24, 24), 0.98, "menu")]
    if in_menu:
        hits.extend(
            [
                Hit("城中大事", (1040, 144, 40, 20), 0.98, "events"),
                Hit("侦探行令", (1040, 304, 40, 20), 0.98, "warrant"),
                Hit("待办事项", (280, 300, 40, 20), 0.98, "guide"),
            ]
        )
    return View(BASE, hits)


def _pc_home():
    return View(
        BASE,
        [
            Hit("Esc", (1180, 34, 24, 24), 0.98, "menu"),
            hit("功能轮盘Tab", 1201, 690),
            hit("抓取", 1210, 522),
            hit("观察", 1210, 550),
            hit("跳跃Space", 1210, 606),
            hit("冲刺Shift", 1210, 634),
            hit("Alt", 1225, 68),
        ],
        pc=True,
    )


def _pc_warrant_log(claimed=()):
    items = [
        ("登录游戏1次", "1/1", "领取"),
        ("消耗任意精力", "1/1", "已领取"),
        ("累计获得2000点盎司", "400/2000", "前往"),
        ("任意角色施放技能3次", "3/3", "已领取"),
    ]
    hits = [
        hit("侦探行令", 97, 32),
        hit("纪事", 100, 52),
        Hit("5", (31, 145, 52, 49), 1, "warrant_level"),
        hit("600/1000", 116, 175),
        hit("本周经验上限：3600/12000", 850, 175),
        hit("剩余时间：63天11小时", 90, 657),
        Hit("行录", (520, 30, 24, 24), 1, "warrant_book"),
        Hit("纪事", (580, 30, 24, 24), 1, "warrant_log"),
        hit("当日纪事", 130, 300),
        hit("本周纪事", 130, 364),
        hit("本期纪事", 130, 428),
    ]
    for i, (title, progress, button) in enumerate(items):
        y = 270 + i * 76
        hits.extend(
            [
                hit(title, 420, y),
                hit(progress, 367, y + 40),
                hit("已领取" if i in claimed else button, 1126, y + 17),
            ]
        )
    return View(BASE, hits, active_warrant="day", pc=True)


def _award_popup(*, pc=False, x=640):
    return View(
        BASE,
        [
            hit("已获得", 640, 156 if pc else 194),
            hit("点击空白区域关闭", x, 664),
            hit("100", 640, 445 if pc else 463),
        ],
        reward_rgb=RGB,
        pc=pc,
    )


def _android_roam_view(has_row=True, has_chest=False, score="80", second_row=False):
    hits = [
        hit("待办事项", 154, 30),
        hit("城中漫游", 164, 53),
        Hit("关闭", (1175, 32, 20, 20), 0.98, "close"),
        hit(score, 150, 593),
    ]
    if has_row:
        hits.extend(
            [
                hit("进度1/1", 350, 254),
                hit("领取", 1125, 219),
            ]
        )
    if second_row:
        hits.extend([hit("进度2/2", 350, 394), hit("领取", 1125, 359)])
    if has_chest:
        hits.append(Hit("80", (99, 257, 30, 30), 1, "roam_gift"))
    return View(BASE, hits)


def _pc_roam_training_view():
    return View(
        BASE,
        [
            hit("待办事项", 97, 32),
            hit("历练", 89, 51),
            hit("城中漫游", 251, 158),
            hit("日常筹备", 233, 281),
            hit("潜质探索", 233, 347),
            hit("94/240+", 1079, 38),
        ],
        pc=True,
    )


def _pc_roam_guide_view(has_row=True, score="60"):
    hits = [
        hit("待办事项", 97, 32),
        hit("城中漫游", 104, 51),
        hit(score, 251, 542),
    ]
    if has_row:
        hits.extend(
            [
                hit("进度1/1", 401, 270),
                hit("领取", 1028, 243),
            ]
        )
    return View(BASE, hits, pc=True)
