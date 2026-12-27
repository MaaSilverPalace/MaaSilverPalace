"""Sign-in event selection, reward verification and calendar navigation."""

from __future__ import annotations

import pytest

from msa import screens
from msa.flow import Manual, TaskOptions
from msa.pipeline import run_pipeline
from msa.vision import View
from msa.vision_helpers import pc_sign_sidebar
from tests.pipeline_daily_replay import (
    _daily_registry,
    _make_runner,
    _opening_strip,
    _prepare_daily_pipeline_dir,
    activity_view,
    fortnight_week_view,
    hit,
    pc_city_view,
    popup_view,
)


@pytest.mark.parametrize("pc", [False, True])
def test_sign_weak_paid_makeup_must_not_authorize_free_claim(tmp_path, pc):
    page = activity_view("开幕签到", "今日可领", pc=pc)
    page.hits.append(hit("付费补签", 759, 500, .70))
    assert page.sign_status == "unknown" and not page.single("sign_take")
    runner, dev, _, _ = _make_runner([page], is_pc=pc)
    result = run_pipeline(
        runner, {"op": "run", "tasks": ["sign"]}, root=tmp_path,
        registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
    )
    assert result != "done" and not dev.inputs


def _android_events(dy=0):
    labels = ("成长叙事", "拾星入夜", "都市游览", "活动预告", "故事回顾", "相片纪念")
    return View(screens.BASE, [hit("城中大事", 167, 46), *(
        hit(label, 142, 167 + 89 * index + dy) for index, label in enumerate(labels)
    )])


def test_android_both_sign_events_absent_requires_full_stable_sidebar(tmp_path):
    first = _android_events()
    gap = _android_events()
    gap.hits.pop(3)
    assert first.scene == "event_list" and not gap.event_rows
    runner, dev, events, _ = _make_runner(
        [first, first, gap, _android_events(2), first, _android_events(-1)]
    )
    assert run_pipeline(
        runner, {"op": "run", "tasks": ["sign"]}, root=tmp_path,
        registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
    ) == "done"
    assert not dev.inputs and dev.captures >= 6
    assert events[-1][1]["status"] == "empty"
    assert "十四日推演、开幕签到入口未显示" in events[-1][1]["message"]


@pytest.mark.parametrize("problem", ["clipped", "ambiguous", "moving"])
def test_android_incomplete_sidebar_cannot_prove_expired_sign_events(problem):
    page = _android_events()
    if problem == "clipped":
        page.hits.pop()
    elif problem == "ambiguous":
        page.hits[1] = hit("十四日推寅", 144, 167, .9)
    else:
        page = _android_events(28)
    assert not page.event_rows and page.scene != "event_list"


@pytest.mark.parametrize("claim", [True, False])
def test_sign_completed_event_disappears_from_loaded_sidebar(tmp_path, claim):
    page = activity_view("十四日推演", "已领取", "明日可领")
    page.hits = [h for h in page.hits if h.text != "开幕签到"]
    page.hits.append(hit("关闭", 1185, 42, icon="close"))
    runner, dev, events, _ = _make_runner([page], options=TaskOptions(claim_sign=claim, check_sign=not claim))
    assert run_pipeline(
        runner, {"op": "run", "tasks": ["sign"]}, root=tmp_path,
        registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
    ) == "done"
    assert not dev.inputs and not runner.confirmed_signs
    assert events[-1][1]["status"] == "empty"
    assert events[-1][1]["message"] == "十四日推演今日已领取 · 开幕签到入口未显示，已跳过"


def test_pc_sign_rechecks_only_the_selected_row_before_skipping_absent_tab():
    def frame(offset, second_read):
        view = View(screens.BASE, [
            hit("城中大事", 85, 43), hit("十四日推演", 1146, 157),
            hit("今日已领取", 790, 390), hit("成长叙事", 79, 212 + offset),
            hit("拾星入夜", 76, 283 + offset),
        ], pc=True)
        crops = {(49, 129 + offset, 84, 24): "十四日推演", (51, 130 + offset, 86, 22): second_read}
        pc_sign_sidebar(view, crops.__getitem__)
        return view

    absent = frame(0, "开幕签到")
    assert not absent.single("fortnight") and not absent.single("opening")
    good = [frame(offset, "十四日推演") for offset in (-1, 2, 0)]
    runner, dev, _, _ = _make_runner(good, is_pc=True)
    assert runner.next_sign(absent, ["opening"], ["fortnight"]) == (None, good[-1])
    assert dev.captures == 3 and not dev.inputs

    runner, dev, _, _ = _make_runner([good[0], absent, good[1]], is_pc=True)
    with pytest.raises(Manual, match="未确认开幕签到"):
        runner.next_sign(good[0], ["opening"], ["fortnight"])
    assert not dev.inputs


def test_pc_sign_selected_opening_recovers_between_sidebar_rows_without_hiding_other_tab():
    view = View(screens.BASE, [
        hit("城中大事", 86, 43), hit("开幕签到", 1202, 127),
        hit("十四日推演", 88, 140), hit("成长叙事", 80, 282),
        hit("已领取", 700, 629), hit("明日可领", 826, 629),
    ], pc=True)
    crops = {(49, 199, 84, 24): "开幕签到", (51, 200, 86, 22): "开幕签到"}
    pc_sign_sidebar(view, crops.__getitem__)
    assert view.single("opening").point == (91, 211)
    assert view.single("fortnight").point == (88, 140)


def test_sign_check_only_multi_event_reports_available_without_claiming(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)
    first_done = activity_view("十四日推演", "已领取", "明日可领")
    second_avail = activity_view("开幕签到", "已领取", "明日可领")
    second_avail.hits.append(hit("待领取", 696, 629))

    def on_input(action, dev):
        if action == ("tap", 134, 256):
            dev.frames = [second_avail]

    runner, dev, events, _ = _make_runner(
        [first_done],
        options=TaskOptions(claim_sign=False, check_sign=True),
        on_input=on_input,
    )
    status = run_pipeline(
        runner,
        {"op": "run", "tasks": ["sign"]},
        root=tmp_path,
        registry=_daily_registry(),
        pipeline_dir=pdir,
    )
    assert status == "done"
    # Only switched tab to opening; never tapped (696, 629)!
    assert dev.inputs == [(134, 256)]
    assert events[-1] == (
        "task",
        {"task": "sign", "status": "available", "message": "仅检查 · 开幕签到可签，未领取"},
    )


def test_sign_multi_event_claim_with_showcase_award_and_23px_check(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)

    def make_card(name: str, x: int, y: int, claimed: bool) -> View:
        v = activity_view(name, "已领取", "明日可领")
        v.hits.append(hit("已领取" if claimed else "待领取", x, y))
        return v

    first = make_card("十四日推演", 1065, 385, False)
    first_done = make_card("十四日推演", 1065, 385, True)
    second = make_card("开幕签到", 696, 629, False)
    second_done = make_card("开幕签到", 696 + 20, 629, True)  # within 23px
    showcase = View(
        screens.BASE,
        [
            hit("馨西亚二世", 187, 278),
            hit("千金", 128, 252),
            hit("证人", 134, 344),
            hit("点击空白处继续", 646, 654),
        ],
    )
    award = popup_view("5")

    stage = {"step": 0}

    def on_input(action, dev):
        if action == ("tap", 1065, 385):
            stage["step"] = 1
            dev.frames = [showcase]
        elif action == ("tap", 646, 654):
            stage["step"] = 2
            # Closing the showcase takes several frames before the receipt arrives.
            dev.frames = [showcase, showcase, award]
        elif action == ("tap", 640, 664) and stage["step"] == 2:
            stage["step"] = 3
            dev.frames = [first_done]
        elif action == ("tap", 134, 256):
            stage["step"] = 4
            dev.frames = [second]
        elif action == ("tap", 696, 629):
            stage["step"] = 5
            dev.frames = [award]
        elif action == ("tap", 640, 664) and stage["step"] == 5:
            stage["step"] = 6
            dev.frames = [second_done]

    runner, dev, events, _ = _make_runner(
        [first],
        options=TaskOptions(claim_sign=True),
        on_input=on_input,
    )
    status = run_pipeline(
        runner,
        {"op": "run", "tasks": ["sign"]},
        root=tmp_path,
        registry=_daily_registry(),
        pipeline_dir=pdir,
    )
    assert status == "done"
    assert dev.inputs == [
        (1065, 385),
        (646, 654),
        (640, 664),
        (134, 256),
        (696, 629),
        (640, 664),
    ]
    assert runner.confirmed_signs == ["fortnight", "opening"]
    receipts = [d for k, d in events if k == "free_receipt"]
    assert [r["scope"] for r in receipts] == ["fortnight", "opening"]
    assert events[-1] == (
        "task",
        {"task": "sign", "status": "done", "message": "已检查十四日推演、开幕签到，领取 2 项"},
    )


def test_sign_fortnight_week_flip_and_pc_f1_shortcut(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)

    # Fortnight flip from week 1 (done + tomorrow) -> week 2 (other_week) -> empty
    first_week = fortnight_week_view(False, ["已领取"] * 5 + ["待签到"] * 2)
    first_week.hits.append(hit("明日可领", 970, 419))
    second_week = fortnight_week_view(True, ["待签到"] * 7)
    opening_done = activity_view("开幕签到", "今日已领取")

    def on_flip(action, dev):
        if action == ("tap", 1220, 409):
            dev.frames = [second_week]
        elif action == ("tap", 134, 256):
            dev.frames = [opening_done]

    runner, dev, events, _ = _make_runner(
        [first_week],
        options=TaskOptions(claim_sign=True),
        on_input=on_flip,
    )
    assert (
        run_pipeline(
            runner,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev.inputs == [(1220, 409), (134, 256)]
    assert events[-1] == (
        "task",
        {"task": "sign", "status": "empty", "message": "十四日推演、开幕签到今日均已领取"},
    )

    # PC F1 shortcut opens events directly from PC city
    pc_city = pc_city_view()
    pc_opening = activity_view("开幕签到", "今日已领取", pc=True)

    def on_pc_f1(action, dev):
        if action == ("key", "F1"):
            dev.frames = [pc_opening]

    runner_pc, dev_pc, events_pc, _ = _make_runner(
        [pc_city],
        is_pc=True,
        serial="pc-cn-1",
        options=TaskOptions(events=("opening",), claim_sign=True),
        on_input=on_pc_f1,
    )
    assert (
        run_pipeline(
            runner_pc,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev_pc.inputs == [("key", "F1")]
    assert events_pc[-1][1]["status"] == "empty"


def test_sign_taken_outside_23px_fails_and_2500ms_settled_without_popup(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)

    avail = activity_view("开幕签到", "已领取", "明日可领")
    avail.hits.append(hit("待领取", 696, 629))

    # Case A: taken card >23px away -> never settles -> manual
    wrong_done = activity_view("开幕签到", "已领取", "明日可领")
    wrong_done.hits.append(hit("已领取", 824, 629))

    runner_bad, dev_bad, _, _ = _make_runner(
        [avail],
        options=TaskOptions(events=("opening",), claim_sign=True),
        on_input=lambda act, d: setattr(d, "frames", [wrong_done]) if act == ("tap", 696, 629) else None,
    )
    assert (
        run_pipeline(
            runner_bad,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "manual"
    )
    assert dev_bad.inputs == [(696, 629)]

    # Case B: matching taken card without award popup -> waits >= 2.5s settled_since
    good_done = activity_view("开幕签到", "已领取", "明日可领")
    good_done.hits.append(hit("已领取", 696, 629))

    runner_ok, dev_ok, events_ok, now_ok = _make_runner(
        [avail],
        options=TaskOptions(events=("opening",), claim_sign=True),
        on_input=lambda act, d: setattr(d, "frames", [good_done]) if act == ("tap", 696, 629) else None,
    )
    assert (
        run_pipeline(
            runner_ok,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev_ok.inputs == [(696, 629)]
    assert now_ok[0] >= 2.5
    assert events_ok[-1][1]["status"] == "done"


def test_sign_opening_scrolls_right_for_day7_and_accepts_ocr_tab_variant(tmp_path):
    pdir = _prepare_daily_pipeline_dir(tmp_path)

    # 1. Sidebar tab misread as 干幕签到 still switches to 开幕签到,
    #    then Day 1-6 all claimed triggers horizontal swipe to claim Day 7.
    on_fortnight = View(
        screens.BASE,
        [
            hit("城中大事", 159, 44),
            hit("十四日推演", 1166, 152),
            hit("干幕签到", 138, 253, 0.88),
            hit("今日已领取", 720, 573),
        ],
    )
    day1_to_6_claimed = _opening_strip(["已领取"] * 6, arrow="opening_next")
    day7_available = _opening_strip(
        ["已领取"] * 5 + ["待领取"], arrow="opening_prev"
    )
    day7_claimed = _opening_strip(["已领取"] * 6, arrow="opening_prev")

    def on_day7(action, dev):
        if action == ("tap", 138, 253):
            dev.frames = [day1_to_6_claimed]
        elif action == ("gesture", 1050, 500, 450, 500, 450):
            dev.frames = [day7_available]
        elif action == ("tap", 1145, 629):
            dev.frames = [day7_claimed]

    runner, dev, events, _ = _make_runner(
        [on_fortnight],
        serial="emu-opening-d7",
        options=TaskOptions(claim_sign=True, events=("opening",)),
        on_input=on_day7,
    )
    assert (
        run_pipeline(
            runner,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert dev.inputs == [
        (138, 253),
        ("gesture", 1050, 500, 450, 500, 450),
        (1145, 629),
    ]
    assert events[-1] == (
        "task",
        {"task": "sign", "status": "done", "message": "已检查开幕签到，领取 1 项"},
    )

    # 2. Day 6 claimed settles cleanly on Day 1-6 view (all 6 taken + opening_next),
    #    and a subsequent check swipes right to verify Day 7 明日可领 without tapping.
    day6_available = _opening_strip(
        ["已领取"] * 5 + ["待领取"], arrow="opening_next"
    )
    day7_tomorrow = _opening_strip(
        ["已领取"] * 5 + ["待签到"], arrow="opening_prev", tomorrow=True
    )

    def on_day6(action, dev):
        if action == ("tap", 1113, 629):
            dev.frames = [day1_to_6_claimed]

    r6, d6, ev6, _ = _make_runner(
        [day6_available],
        serial="emu-opening-d6",
        options=TaskOptions(claim_sign=True, events=("opening",)),
        on_input=on_day6,
    )
    assert (
        run_pipeline(
            r6,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert d6.inputs == [(1113, 629)]
    assert ev6[-1][1]["status"] == "done"

    def on_recheck(action, dev):
        if action == ("gesture", 1050, 500, 450, 500, 450):
            dev.frames = [day7_tomorrow]

    r_done, d_done, ev_done, _ = _make_runner(
        [day1_to_6_claimed],
        serial="emu-opening-done",
        options=TaskOptions(claim_sign=True, events=("opening",)),
        on_input=on_recheck,
    )
    assert (
        run_pipeline(
            r_done,
            {"op": "run", "tasks": ["sign"]},
            root=tmp_path,
            registry=_daily_registry(),
            pipeline_dir=pdir,
        )
        == "done"
    )
    assert d_done.inputs == [("gesture", 1050, 500, 450, 500, 450)]
    assert ev_done[-1] == (
        "task",
        {"task": "sign", "status": "empty", "message": "开幕签到今日已领取"},
    )
