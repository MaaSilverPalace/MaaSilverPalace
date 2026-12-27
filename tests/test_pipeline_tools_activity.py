"""MaaFramework 6.0.0 pipeline tests for practice lesson, growth, locate, and activity."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from msa import coffee, estate, orders, practice, screens, warrant_rewards
from msa.dungeons import GROUPS
from msa.flow import Runner, TaskOptions, Timing
from msa.ledger import Ledger
from msa.pipeline import (
    PIPELINE_DIR,
    handlers_activity,
    handlers_tools,
    load_pipeline_graph,
    reachable_nodes,
    run_pipeline,
    validate_pipeline_graph,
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


@pytest.fixture(scope="module")
def pipeline_dir(tmp_path_factory) -> Path:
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


# ---------------------------------------------------------------------------
# 1. Static Validation & Reachability
# ---------------------------------------------------------------------------


def test_static_validation_all_four_json_files(pipeline_dir):
    registry = _build_registry()
    graph = load_pipeline_graph(pipeline_dir)
    assert validate_pipeline_graph(graph, registry) == []

    # Verify required milestone nodes exist and are reachable from each entry.
    assert {
        "Practice_Lesson_Start",
        "Practice_Lesson_Check",
        "Practice_Lesson_Run",
        "Practice_Lesson_Verify",
        "Practice_Lesson_Done",
        "Run_End",
    } <= reachable_nodes(graph, "Practice_Lesson_Start")

    assert {
        "Growth_Start",
        "Growth_VerifyPage",
        "Growth_RewindTop",
        "Growth_ScanPages",
        "Growth_EmitResult",
        "Run_End",
    } <= reachable_nodes(graph, "Growth_Start")

    assert {
        "Locate_Start",
        "Locate_Validate",
        "Locate_OpenWarrant",
        "Locate_FindTarget",
        "Locate_WaitGoal",
        "Locate_Done",
        "Run_End",
    } <= reachable_nodes(graph, "Locate_Start")

    assert {
        "Activity_Review_Start",
        "Activity_Review_Validate",
        "Activity_Review_Estate",
        "Activity_Review_Refill",
        "Activity_Review_Battle",
        "Activity_Review_Level",
        "Activity_Review_Warrant",
        "Activity_Review_Done",
        "Run_End",
    } <= reachable_nodes(graph, "Activity_Review_Start")

    assert {
        "Activity_Start",
        "Activity_Validate",
        "Activity_Gift_Preview",
        "Activity_Gift_Execute",
        "Activity_Gift_Check",
        "Activity_Coffee_Preview",
        "Activity_Coffee_Execute",
        "Activity_Coffee_Check",
        "Activity_Done",
        "Run_End",
    } <= reachable_nodes(graph, "Activity_Start")


# ---------------------------------------------------------------------------
# 2. Practice_Lesson_Start
# ---------------------------------------------------------------------------


def _pc_lesson(first_x=669):
    hits = [
        _h("Esc", 46, 60, score=.87),
        _h("角色教学·侦探", 95, 177),
        _h("普攻·双刃剑·真与诡教学", 123, 206),
        _h("锁定", 1211, 367),
        _h("化解", 1212, 395),
        _h("闪避Shift", 1200, 422),
    ]
    for i in range(3):
        x = first_x + i * 106
        hits.extend([_h("短按", x, 68), _h(f"普攻{i+1}段", x, 157)])
    return View(BASE, hits, pc=True)


def test_pc_practice_checks_scrolling_labels_before_each_attack(pipeline_dir):
    lesson = _pc_lesson()
    changed = _pc_lesson(533)
    changed.hits.append(_h("长按", 850, 68))
    runner, device, _ = _make_runner(
        [lesson, lesson, _pc_lesson(533), changed], is_pc=True, serial="pc-cn-test"
    )
    status = run_pipeline(
        runner,
        {"op": "practice", "intent": "lesson", "practice": practice.Practice()},
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "manual"
    assert device.presses == [(640, 360, 65)] * 2
    assert device.taps == []


@pytest.mark.parametrize("case", ["prompt", "wrong_role", "misaligned", "transition",
                                   "dark", "no_controls", "one_step", "android"])
def test_pc_lesson_rejects_ambiguous_controls(case):
    frame = _pc_lesson()
    if case == "prompt":
        frame.hits.append(_h("确认", 754, 426))
    elif case == "wrong_role":
        frame.hits[1] = _h("角色教学·其他", 95, 177)
    elif case == "misaligned":
        frame.hits = [h for h in frame.hits if h.text != "短按"]
        frame.hits.extend([_h("短按", x, 68) for x in (611, 717, 823)])
    elif case in ("dark", "transition"):
        setattr(frame, case, True)
    elif case == "no_controls":
        del frame.hits[3:6]
    elif case == "one_step":
        del frame.hits[8:]
    else:
        frame = _practice_view()
        frame.pc = True
    runner, device, _ = _make_runner([frame], is_pc=True, serial="pc-cn-test")
    assert practice.run_practice(runner, practice.Practice())[0] == "manual"
    assert not device.presses and not device.taps


def test_pc_practice_stops_as_soon_as_steps_fade_then_reports_hold(pipeline_dir):
    start = _pc_lesson()
    start.hits[2] = _h("普攻·双刃剑", 90, 206)
    start.hits.append(_h("真与诡教学", 162, 206))
    motion = _pc_lesson(428)
    motion.hits[1] = _h("角色教学：侦探", 95, 179)
    motion.hits[2] = _h("普攻·双刀剑·真与诡教学", 123, 206)
    motion.hits[3] = _h("锁定0", 1211, 367, score=.79)
    fade = View(BASE, start.hits[:6], pc=True)
    hold = View(BASE, fade.hits.copy(), pc=True)
    hold.hits[2] = _h("力攻击·双刃剑·真与诡教学", 129, 207)
    hold.hits.extend([_h("长按", 645, 67), _h("强化重击", 643, 157)])
    assert hold.scene == "practice_hold" and practice.target(hold) is None
    runner, device, events = _make_runner(
        [start, start, motion, fade, hold], is_pc=True, serial="pc-cn-test"
    )
    status = run_pipeline(
        runner,
        {"op": "practice", "intent": "lesson", "practice": practice.Practice()},
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "done" and device.presses == [(640, 360, 65)] * 2
    assert runner.clock() >= 2.8
    assert [f for k, f in events if k == "task"][-1]["message"].endswith("已停在蓄力教学")


def test_pc_lesson_requires_middle_caption_and_cannot_replace_a_different_role():
    from msa import pc_ui

    v = _pc_lesson(397)
    v.hits[7] = _h("普攻3", 397, 157)
    v.hits[9] = _h("普攻4联", 511, 158, score=.80)
    v.hits[11] = _h("普攻5段", 611, 157)
    v.hits[1] = _h("角色教学·其他", 95, 179)
    pc_ui._practice_fields(v, lambda *args: "角色教学·侦探")
    assert practice.target(v) is None and len(v.hits) == 12
    del v.hits[1]
    pc_ui._practice_fields(v, lambda *args: "角色教学·侦探")
    assert practice.target(v) == (640, 360)
    del v.hits[7]
    assert practice.target(v) is None


def test_practice_lesson_pass_to_hold(pipeline_dir, monkeypatch):
    monkeypatch.setattr(practice, "local_view", lambda _vision, img: img)
    lesson_frame = _practice_view("短按")
    hold_frame = _practice_view("长按", hold=True)
    # Frame 1: initial verify; Frames 2-4: 3 short presses; Frame 5: final hold verify
    runner, device, events = _make_runner(
        [lesson_frame, lesson_frame, lesson_frame, lesson_frame, hold_frame]
    )
    status = run_pipeline(
        runner,
        {
            "op": "practice",
            "intent": "lesson",
            "practice": practice.Practice(presses=3, hold_ms=65, interval_ms=500),
        },
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "done"
    assert runner.task == "practice"
    assert device.presses == [(1020, 540, 65)] * 3
    task_events = [fields for kind, fields in events if kind == "task"]
    assert task_events[0] == {
        "task": "practice",
        "status": "running",
        "message": "正在核对战斗画面",
    }
    assert task_events[-1] == {
        "task": "practice",
        "status": "done",
        "message": "普攻教学已通过 · 短按 3 次，已停在蓄力教学",
    }


def test_practice_lesson_manual_on_wrong_screen(pipeline_dir):
    runner, device, events = _make_runner([_home_view()])
    status = run_pipeline(
        runner,
        {
            "op": "practice",
            "intent": "lesson",
            "practice": practice.Practice(presses=3),
        },
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "manual"
    assert device.presses == []
    assert device.taps == []
    task_events = [fields for kind, fields in events if kind == "task"]
    assert task_events[-1] == {
        "task": "practice",
        "status": "manual",
        "message": "请先进入侦探定制训练的普攻短按教学，核对三个图标模板",
    }


def test_practice_lesson_manual_when_screen_changes_mid_run(pipeline_dir, monkeypatch):
    monkeypatch.setattr(practice, "local_view", lambda _vision, img: img)
    lesson_frame = _practice_view("短按")
    home_frame = _home_view()
    runner, device, events = _make_runner(
        [lesson_frame, lesson_frame, home_frame, home_frame]
    )
    status = run_pipeline(
        runner,
        {
            "op": "practice",
            "intent": "lesson",
            "practice": practice.Practice(presses=3),
        },
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "manual"
    assert len(device.presses) == 1
    task_events = [fields for kind, fields in events if kind == "task"]
    assert task_events[-1] == {
        "task": "practice",
        "status": "manual",
        "message": "练习画面已变化，已停止 · 短按 1 次",
    }


# ---------------------------------------------------------------------------
# 3. Growth_Start
# ---------------------------------------------------------------------------


def test_growth_read_only_scan_and_emit(pipeline_dir):
    first = _growth_view(
        _h("通用材料", 339, 208),
        _h("重力实验", 387, 371),
        _h("30", 981, 373),
        _h("前往", 1109, 374),
        _h("于采集区获取", 410, 493),
        _h("78", 990, 513),
        _h("前往", 1109, 494),
    )
    last = _growth_view(
        _h("大世界击败【狼人】类敌人后获取", 463, 214),
        _h("前往", 1107, 214),
        _h("英雄的道路", 398, 379),
        _h("30", 983, 380),
        _h("前往", 1109, 380),
        _h("本周剩余收取奖励次数：3/3", 435, 458),
        _h("告别与焚毁", 398, 499),
        _h("60", 983, 499),
        _h("前往", 1109, 499),
    )
    runner, device, events = _make_runner([first, first, last, last, last, last, first])
    status = run_pipeline(
        runner,
        {"op": "growth"},
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "done"
    assert device.taps == []
    assert device.presses == []
    assert device.scrolls == ["up", "up", "down"]
    growth_events = [fields for kind, fields in events if kind == "growth"]
    assert len(growth_events) == 1
    payload = growth_events[0]
    assert payload["name"] == "雾宁"
    assert payload["energy"] == "195/240"
    assert [(s["kind"], s["cost"]) for s in payload["sources"]] == [
        ("stage", 30),
        ("world", None),
        ("world", None),
        ("stage", 30),
        ("weekly", 60),
    ]
    assert payload["sources"][-1]["weekly"] == "3/3"


def test_growth_rejects_non_growth_page(pipeline_dir):
    runner, device, events = _make_runner([_home_view()])
    status = run_pipeline(
        runner,
        {"op": "growth"},
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "manual"
    assert device.taps == []
    assert device.scrolls == []
    assert all(kind != "growth" for kind, _ in events)
    assert events[-1] == (
        "error",
        {"message": "请打开「待办事项 → 历练 → 培养目标」，并保持同一角色"},
    )


# ---------------------------------------------------------------------------
# 4. Locate_Start
# ---------------------------------------------------------------------------


def test_locate_rejects_forbidden_word_near_go_button(pipeline_dir):
    bad_log = _warrant_log_view(
        "week",
        [("赠送任意角色5次礼物", "0/5", "前往")],
        extra=[_h("购买", 1020, 273)],
    )
    runner, device, events = _make_runner([bad_log])
    status = run_pipeline(
        runner,
        {"op": "locate", "mission": WEEKLY_GIFT},
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "manual"
    assert device.taps == []
    assert events[-1] == ("error", {"message": "未确认该行的「前往」，已停止定位"})


def test_locate_rejects_completed_mission(pipeline_dir):
    runner, device, _ = _make_runner([_home_view()])
    with pytest.raises(ValueError, match="已达标"):
        run_pipeline(
            runner,
            {
                "op": "locate",
                "mission": {"tab": "week", "name": "赠送任意角色5次礼物", "progress": "5/5"},
            },
            registry=_REGISTRY,
            pipeline_dir=pipeline_dir,
        )
    assert device.taps == []


def test_locate_handles_gift_locked_safely(pipeline_dir):
    log = _warrant_log_view("week", [("赠送任意角色3次礼物", "0/3", "前往")])
    locked = _gift_locked_view()
    runner, device, events = _make_runner([log, log, log, locked, locked, log])
    status = run_pipeline(
        runner,
        {"op": "locate", "mission": GIFT_TASK},
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "manual"
    # Tapped "前往" once, then tapped close on locked profile to return cleanly.
    assert device.taps == [(1055, 273), (1185, 42)]
    assert events[-1][0] == "error"
    assert "未提前揭示" in events[-1][1]["message"]


def test_locate_times_out_without_second_tap(pipeline_dir):
    log = _warrant_log_view("week", [("赠送任意角色5次礼物", "0/5", "前往")])
    loading = View(BASE, [_h("加载中", 640, 360)])
    runner, device, events = _make_runner([log, log, log, loading])
    status = run_pipeline(
        runner,
        {"op": "locate", "mission": WEEKLY_GIFT},
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "manual"
    # Must tap "前往" at most once even when destination never arrives.
    assert device.taps == [(1055, 273)]
    assert events[-1][0] == "error"
    assert "未确认目标页面" in events[-1][1]["message"]


# ---------------------------------------------------------------------------
# 5. Activity_Review_Start
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kind,task",
    [
        ("estate", screens.ESTATE),
        ("refill", screens.REFILL),
        ("warrant", {"tab": "warrant", "name": "纪事领取", "progress": ""}),
    ],
)
def test_activity_review_archive_forbidden_on_non_archivable_tabs(
    pipeline_dir, tmp_path, kind, task
):
    book = Ledger("emu-1", lambda *a, **kw: None, tmp_path)
    plan = book.preview(kind, task, {"v": 1}, f"{kind} preview", {})
    pending = book.save(plan, "pending", "submitted")

    runner, device, events = _make_runner([_home_view()], serial="emu-1")
    status = run_pipeline(
        runner,
        {
            "op": "activity",
            "serial": "emu-1",
            "mode": "archive",
            "mission": task,
            "token": pending["id"],
        },
        root=tmp_path,
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "manual"
    assert device.captures == 0
    assert events[-1] == ("error", {"message": "请先核对上次结果，未归档"})
    assert book.latest(kind)["state"] == "pending"


def test_activity_review_archive_allowed_on_battle(pipeline_dir, tmp_path):
    book = Ledger("emu-1", lambda *a, **kw: None, tmp_path)
    plan = book.preview("battle", screens.BATTLE, {"energy": 120}, "battle", {})
    unmatched = book.save(
        plan, "complete", "unmatched", claim=True, matched=False
    )

    runner, device, events = _make_runner([_home_view()], serial="emu-1")
    status = run_pipeline(
        runner,
        {
            "op": "activity",
            "serial": "emu-1",
            "mode": "archive",
            "mission": screens.BATTLE,
            "token": unmatched["id"],
        },
        root=tmp_path,
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "done"
    assert device.captures == 0
    assert book.latest("battle")["state"] == "expired"
    assert any(kind == "action" and fields["item"]["state"] == "expired" for kind, fields in events)


def test_activity_review_archive_allowed_on_level(pipeline_dir, tmp_path, monkeypatch):
    book = Ledger("emu-1", lambda *a, **kw: None, tmp_path)
    plan = book.preview(
        "level",
        warrant_rewards.TASK,
        {"level": 5, "xp": "600/1000"},
        "level claim",
        {"claim_levels": True},
    )
    pending = book.save(plan, "pending", "submitted")

    class _FakeStatus:
        def balances(self):
            return {"level": 6, "xp": "100/1000"}

    monkeypatch.setattr(warrant_rewards, "stable", lambda _runner: _FakeStatus())
    runner, _device, _events = _make_runner([_home_view()], serial="emu-1")
    status = run_pipeline(
        runner,
        {
            "op": "activity",
            "serial": "emu-1",
            "mode": "archive",
            "mission": warrant_rewards.TASK,
            "token": pending["id"],
        },
        root=tmp_path,
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "done"
    assert book.latest("level")["state"] == "expired"


def test_activity_review_check_estate_delegates(pipeline_dir, tmp_path, monkeypatch):
    book = Ledger("emu-1", lambda *a, **kw: None, tmp_path)
    plan = book.preview("estate", screens.ESTATE, {"gold": 100}, "estate", {})
    pending = book.save(plan, "pending", "submitted")

    called = []
    monkeypatch.setattr(
        estate,
        "reconcile",
        lambda _runner, b, row: called.append(row["id"]) or b.save(row, "complete", "ok"),
    )
    runner, _device, _events = _make_runner([_home_view()], serial="emu-1")
    status = run_pipeline(
        runner,
        {
            "op": "activity",
            "serial": "emu-1",
            "mode": "check",
            "mission": screens.ESTATE,
            "token": pending["id"],
        },
        root=tmp_path,
        registry=_REGISTRY,
        pipeline_dir=pipeline_dir,
    )
    assert status == "done"
    assert called == [pending["id"]]
    assert book.latest("estate")["state"] == "complete"


# ---------------------------------------------------------------------------
# 6. Activity_Start (coffee REPLAY, gift guard)
# ---------------------------------------------------------------------------


def test_activity_coffee_replay_preview_execute_and_check(
    pipeline_dir, tmp_path, monkeypatch
):
    menu = _coffee_menu_view(balance=300, score=854)
    beans = _coffee_beans_view()
    result_view = _coffee_result_view(balance=300)

    # 1) Preview REPLAY on coffee_menu
    prev_runner, prev_device, _ = _make_runner([menu, menu, menu], serial="emu-1")
    assert (
        run_pipeline(
            prev_runner,
            {
                "op": "activity",
                "serial": "emu-1",
                "mode": "preview",
                "mission": coffee.REPLAY,
                "activityOptions": {"stage": "intro", "reserve": 0},
            },
            root=tmp_path,
            registry=_REGISTRY,
            pipeline_dir=pipeline_dir,
        )
        == "done"
    )
    assert prev_device.taps == []
    book = Ledger("emu-1", lambda *a, **kw: None, tmp_path)
    plan = book.latest("coffee")
    assert plan["state"] == "preview"
    assert plan["replay"] is True

    # 2) Execute REPLAY: runs orders.serve, skips reward claim (357, 663), finishes replay.
    def fake_serve(_runner, submitted, goal, heat=False, *, seconds=None):
        assert goal == 250 and heat is False
        submitted(1, "果香型、小杯", 260)
        return 1

    monkeypatch.setattr(orders, "serve", fake_serve)
    exec_runner, exec_device, _ = _make_runner(
        [
            menu,  # stable 1
            menu,  # stable 2 -> tap 开始制作 (1036, 616)
            beans,  # until coffee_beans
            result_view,  # until coffee_result
            result_view,  # leave stable 1
            result_view,  # leave stable 2 -> tap 跳过并退出 (357, 663)
            menu,  # leave until coffee_menu
            menu,  # finish_replay observe
        ],
        serial="emu-1",
    )
    assert (
        run_pipeline(
            exec_runner,
            {
                "op": "activity",
                "serial": "emu-1",
                "mode": "execute",
                "mission": coffee.REPLAY,
                "token": plan["id"],
            },
            root=tmp_path,
            registry=_REGISTRY,
            pipeline_dir=pipeline_dir,
        )
        == "done"
    )
    assert exec_device.taps == [(1036, 616), (357, 663)]
    assert (922, 663) not in exec_device.taps  # Never tap "领取奖励"
    done_row = book.latest("coffee")
    assert done_row["state"] == "complete"
    assert "260 PT" in done_row["message"]

    # 3) Check interrupted REPLAY (pending) directly on coffee_menu -> read-only reconcile_menu
    plan2 = book.preview(
        "coffee",
        coffee.REPLAY,
        done_row["before"],
        "replay 2",
        {"stage": "intro", "reserve": 0},
        replay=True,
    )
    pending2 = book.save(plan2, "pending", "interrupted")
    chk_runner, chk_device, _ = _make_runner([menu, menu, menu], serial="emu-1")
    assert (
        run_pipeline(
            chk_runner,
            {
                "op": "activity",
                "serial": "emu-1",
                "mode": "check",
                "mission": coffee.REPLAY,
                "token": pending2["id"],
            },
            root=tmp_path,
            registry=_REGISTRY,
            pipeline_dir=pipeline_dir,
        )
        == "done"
    )
    assert chk_device.taps == []
    reconciled = book.latest("coffee")
    assert reconciled["state"] == "complete"
    assert reconciled["settlementSeen"] is False


def test_activity_gift_preview_and_options_mismatch_guard(pipeline_dir, tmp_path):
    gift_view = _gift_selected_view()
    runner, device, _ = _make_runner(
        [gift_view, gift_view, gift_view, gift_view], serial="emu-1"
    )
    assert (
        run_pipeline(
            runner,
            {
                "op": "activity",
                "serial": "emu-1",
                "mode": "preview",
                "mission": GIFT_TASK,
                "activityOptions": {"recipient": "馨西亚二世", "reserve": 0},
            },
            root=tmp_path,
            registry=_REGISTRY,
            pipeline_dir=pipeline_dir,
        )
        == "done"
    )
    assert device.taps == []
    book = Ledger("emu-1", lambda *a, **kw: None, tmp_path)
    plan = book.latest("gift")
    assert plan["state"] == "preview"

    # Changing activityOptions on execute must be rejected before any tap.
    exec_runner, exec_device, events = _make_runner([gift_view], serial="emu-1")
    assert (
        run_pipeline(
            exec_runner,
            {
                "op": "activity",
                "serial": "emu-1",
                "mode": "execute",
                "mission": GIFT_TASK,
                "token": plan["id"],
                "activityOptions": {"recipient": "馨西亚二世", "reserve": 5},
            },
            root=tmp_path,
            registry=_REGISTRY,
            pipeline_dir=pipeline_dir,
        )
        == "manual"
    )
    assert exec_device.taps == []
    assert events[-1] == ("error", {"message": "收礼人或预留数量已变更，请重新预览"})


def _single_activity(pipeline_dir, root, frames, task, options):
    # Standalone commands now inspect the starting page before task-specific reads.
    runner, device, _ = _make_runner([frames[0], *frames])
    outcome = run_pipeline(
        runner,
        {"op": "activity", "mode": "run", "mission": task, "activityOptions": options},
        root=root, registry=_REGISTRY, pipeline_dir=pipeline_dir,
    )
    return outcome, device.taps, Ledger(runner.serial, runner.emit, root)


def test_direct_gift_uses_selected_recipient_once(pipeline_dir, tmp_path):
    task = {"tab": "gift", "name": "赠礼", "progress": ""}
    before = _gift_selected_view()
    after = View(BASE, [
        _h("赠送礼物", 163, 44), _h("默契等级", 1135, 126),
        _h("馨西亚二世", 974, 180), _h("馨西亚二世今日可接受", 1118, 440),
        _h("今日可赠送：10", 1138, 510), _h("1", 1107, 474, "gift_limit"),
        _h("200/500", 1135, 232, "trust"), _h("请选择要赠送的礼物", 1120, 670),
    ])
    outcome, taps, book = _single_activity(
        pipeline_dir, tmp_path, [before] * 3 + [after] * 2, task,
        {"recipient": "馨西亚二世", "reserve": 0},
    )
    assert outcome == "done" and taps == [(1107, 663)]
    assert book.latest("gift")["state"] == "complete"


def test_direct_coffee_skips_paid_reward(pipeline_dir, tmp_path, monkeypatch):
    def serve(_runner, submitted, goal, heat=False, *, seconds=None):
        assert goal == 250 and not heat
        submitted(1, "果香型、小杯", 260)
        return 1

    monkeypatch.setattr(orders, "serve", serve)
    menu = _coffee_menu_view()
    frames = [menu] * 3 + [_coffee_beans_view()] + [_coffee_result_view(balance=300)] * 3 + [menu]
    outcome, taps, book = _single_activity(
        pipeline_dir, tmp_path, frames, coffee.REPLAY, {"stage": "intro", "reserve": 0}
    )
    assert outcome == "done" and taps == [(1036, 616), (357, 663)]
    assert book.latest("coffee")["state"] == "complete"


@pytest.mark.parametrize("after", [20, 21, 22])
def test_direct_coffee_claim_once_at_reserve(pipeline_dir, tmp_path, monkeypatch, after):
    monkeypatch.setattr(orders, "serve", lambda *args, **kwargs: 1)
    frames = ([_coffee_menu_view(24)] * 3 + [_coffee_beans_view()]
              + [_coffee_result_view(24)] * 3 + [_coffee_menu_view(after)] * 3)
    outcome, taps, book = _single_activity(
        pipeline_dir, tmp_path, frames, coffee.REPLAY,
        {"stage": "intro", "reserve": 20, "claimReward": True}
    )
    assert taps == [(1036, 616), (922, 663)]
    row = book.latest("coffee")
    assert row["claimSent"]
    if after in (20, 21):  # One point may regenerate while the receipt is open.
        assert outcome == "done" and row["state"] == "complete" and row["rewardClaimed"]
    else:
        assert outcome != "done" and not row.get("rewardClaimed")


def test_direct_coffee_too_low_skips_before_start(pipeline_dir, tmp_path):
    outcome, taps, book = _single_activity(
        pipeline_dir, tmp_path, [_coffee_menu_view(23)] * 3, coffee.REPLAY,
        {"stage": "intro", "reserve": 20, "claimReward": True}
    )
    assert outcome == "skip" and not taps and not book.latest("coffee")


def test_queued_coffee_under_reserve_is_skipped_without_opening_round(tmp_path):
    runner, device, events = _make_runner([_coffee_menu_view(23)])
    outcome = run_pipeline(
        runner, {"op": "run", "tasks": ["enter", "coffee"],
                 "activities": {"coffee": {"stage": "intro", "reserve": 20, "claimReward": True}}},
        root=tmp_path,
    )
    assert outcome == "done" and device.taps == []
    assert any(k == "task" and e["task"] == "coffee" and e["status"] == "skip" for k, e in events)
