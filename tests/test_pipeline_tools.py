"""Practice, growth scans and read-only destination lookup."""

from __future__ import annotations

import pytest

from msa import practice
from msa.pipeline import run_pipeline
from msa.viewport import BASE
from msa.vision import View
from tests.pipeline_tools_replay import (
    _REGISTRY,
    GIFT_TASK,
    WEEKLY_GIFT,
    _gift_locked_view,
    _growth_view,
    _h,
    _home_view,
    _make_runner,
    _practice_view,
    _warrant_log_view,
    prepare_pipeline_dir,
)

pipeline_dir = pytest.fixture(scope="module")(prepare_pipeline_dir)


# Practice_Lesson_Start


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


# Growth_Start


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


# Locate_Start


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
