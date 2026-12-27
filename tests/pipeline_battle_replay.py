"""Offline battle frames, a scripted device and isolated pipeline plans."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

from msa import daily, game_day, warrant
from msa.flow import Runner, TaskOptions, Timing
from msa.pipeline import handlers_battle
from msa.pipeline.routes import PIPELINE_DIR
from msa.pipeline.runtime import build_base_registry
from msa.vision import Hit, View


def _hit(text: str, x: int, y: int, icon: str = "", score: float = 0.99) -> Hit:
    return Hit(text, (x - 6, y - 6, 12, 12), score, icon)


def _view(*rows, unlocked_tier: int = 0, pc: bool = False) -> View:
    v = View((1280, 720), [_hit(*r) for r in rows])
    v.unlocked_tier = unlocked_tier
    v.pc = pc
    return v


def _stage_view(
    name: str = "实战锻炼",
    tier: str = "一阶",
    energy_text: str = "120/240+",
    *,
    unlocked_tier: int = 2,
    cost: int = 30,
    pc: bool = False,
    with_close: bool = True,
) -> View:
    enemy_label = "阅历29" if name == "实战锻炼" and tier == "二阶" else "阅历5"
    if pc:
        rows = [
            (name, 108, 42),
            ("敌方情报", 997, 253),
            (enemy_label, 1021, 307),
            (f"{name}·{tier}", 1026, 81),
            ("进入历练", 1112, 657),
            (f"消耗：{cost}", 1113, 621),
            (energy_text, 1150, 40),
        ]
    else:
        rows = [
            (name, 163, 44),
            ("敌方情报", 896, 284),
            (enemy_label, 923, 351),
            (f"{name}·{tier}", 928, 91),
            ("进入历练", 1038, 663),
            (f"消耗：{cost}", 1039, 617),
            (energy_text, 1055, 40),
        ]
    if with_close:
        rows.append(("关闭", 1230 if pc else 1185, 42, "close"))
    return _view(*rows, unlocked_tier=unlocked_tier, pc=pc)


def _training_view(energy_text: str = "120/240+") -> View:
    page = _view(
        ("待办事项", 140, 42, "guide"),
        ("历练", 160, 42, "training"),
        ("日常筹备", 120, 120, "daily"),
        ("潜质探索", 120, 200, "potential"),
        ("装备获取", 120, 280, "equipment"),
        ("手法积累", 120, 360, "technique"),
        ("重案回顾", 120, 440, "cases"),
        (energy_text.rstrip("+"), 1000, 39),
    )
    page.refill_plus = (1049, 41)
    return page


def _refill_dialog(
    option_text: str,
    energy_text: str = "120/240+",
    stock: str = "5",
    crystals: str = "1200",
) -> View:
    return _view(
        ("选择精力补充方式", 375, 200),
        (option_text, 640, 399),
        (stock, 580, 343),
        (crystals, 700, 343),
        ("确认", 782, 544),
        ("取消", 495, 544),
        (energy_text, 1007, 39),
        (crystals, 1175, 40),
    )


class ScriptedDevice:
    def __init__(self, frames, *, is_pc: bool = False):
        self.frames = list(frames)
        self.is_pc = is_pc
        self.t = 0.0
        self.taps: list[tuple] = []
        self.events: list[tuple[str, dict]] = []
        self.templates = {
            "battle_exit": True,
            "battle_attack": True,
            "battle_prize": True,
        }
        self.pc = is_pc

    def foreground(self):
        return True

    def exit_reason(self):
        return None

    def wait(self, seconds: float = 0):
        self.t += seconds + 0.01

    def screenshot(self):
        if not self.frames:
            raise AssertionError("意外的多余截图调用")
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    def read(self, image):
        return image

    def tap(self, x, y):
        self.taps.append(("tap", x, y))

    def back(self):
        self.taps.append(("back",))

    def interact(self):
        self.taps.append(("interact",))

    def shortcut(self, name):
        self.taps.append(("shortcut", name))

    def short_press(self, x, y, ms):
        self.taps.append(("press", x, y, ms))

    def gesture(self, x, y, xx, yy, ms):
        self.taps.append(("gesture", x, y, xx, yy, ms))

    def emit(self, kind: str, **fields):
        self.events.append((kind, fields))


def _make_runner(
    frames,
    *,
    is_pc: bool = False,
    serial: str = "",
    options: TaskOptions | None = None,
) -> tuple[Runner, ScriptedDevice]:
    dev = ScriptedDevice(frames, is_pc=is_pc)
    default_serial = "pc-cn-test" if is_pc else "127.0.0.1:16384"
    runner = Runner(
        dev,
        dev,
        dev.emit,
        wait=dev.wait,
        clock=lambda: dev.t,
        serial=serial or default_serial,
        options=options or TaskOptions(warrant_tabs=("day",), claim_warrant=False),
        timing=Timing(page_seconds=10, poll_ms=400),
    )
    return runner, dev


def _battle_registry():
    from msa.pipeline.handlers_enter import register as register_navigation

    reg = build_base_registry()
    register_navigation(reg)
    handlers_battle.register(reg)
    return reg


def _isolated_pipeline_dir(tmp_path: Path, extra_nodes: dict | None = None) -> Path:
    """Copy core.json + battle.json into an isolated temp dir for independent testing."""
    pipe_dir = tmp_path / "pipeline"
    pipe_dir.mkdir(parents=True, exist_ok=True)
    for name in ("core.json", "nav_pc.json", "nav_android.json"):
        shutil.copy2(PIPELINE_DIR / name, pipe_dir / name)
    shutil.copy2(PIPELINE_DIR / "battle.json", pipe_dir / "battle.json")
    if extra_nodes:
        (pipe_dir / "stubs.json").write_text(
            json.dumps(extra_nodes, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return pipe_dir


def _write_plan(root: Path, serial: str, revision: str, goals: list[dict]) -> Path:
    path = root / "battle-plans.json"
    plan = {
        "Enabled": True,
        "Daily": True,
        "Revision": revision,
        "Since": game_day.start().isoformat(),
        "Goals": goals,
    }
    path.write_text(json.dumps({serial: plan}, ensure_ascii=False), encoding="utf-8")
    return path


def _chronicle_rows(*, energy_done: bool, complete: bool = True):
    rows = [
        warrant.Mission("day", daily.LOGIN, "1/1", "已领取"),
        warrant.Mission(
            "day",
            daily.ENERGY,
            "1/1" if energy_done else "0/1",
            "已领取" if energy_done else "进行中",
        ),
        warrant.Mission("day", "累计获得2000点盎司", "2000/2000" if energy_done else "0/2000", "已领取" if energy_done else "进行中"),
        warrant.Mission("day", "任意角色施放技能3次", "3/3" if energy_done else "0/3", "已领取" if energy_done else "进行中"),
    ]
    if not complete:
        rows.pop()
    return SimpleNamespace(rows=rows, tabs=["day"])
