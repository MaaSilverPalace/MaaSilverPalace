"""Unstable daily screens must never reuse a tap or a stale target."""

import pytest

from msa import entry, growth, roam, screens, warrant, warrant_items, warrant_rewards
from msa.flow import Manual, TaskOptions
from msa.pipeline import run_pipeline
from msa.vision import View
from tests.msa_replay import goal, hit, warrant_frame
from tests.pipeline_daily_replay import (
    _daily_registry,
    _make_runner,
    _opening_strip,
    _prepare_daily_pipeline_dir,
    mail_view,
    popup_view,
)
from tests.pipeline_enter_replay import _monthly_card_reward
from tests.pipeline_warrant_replay import (
    _android_roam_view,
    _pc_roam_guide_view,
    _pc_warrant_log,
)
from tests.test_chronicle import log_page
from tests.test_level_rewards import book_view, detail, icon, reward
from tests.test_pc_adaptation import overview
from tests.test_pc_layout import training as pc_training


def _blank(pc=False):
    return View(screens.BASE, [], pc=pc)


def _loading(pc=False):
    return View(screens.BASE, [], transition=True, pc=pc)


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("case", ["available", "empty", "unstable"])
def test_roam_waits_for_the_list_after_a_transition(pc, case):
    row = _pc_roam_guide_view if pc else _android_roam_view
    empty = row(has_row=False)
    gap = _loading(pc)
    last = row() if case == "available" else empty
    frames = [empty, gap, empty, gap, empty, gap if case == "unstable" else last]
    runner, dev, *_ = _make_runner(frames, is_pc=pc)
    runner.task = "roam"
    if case == "unstable":
        with pytest.raises(Manual):
            roam.next_target(runner)
    else:
        page, button = roam.next_target(runner)
        assert page is last and bool(button) == (case == "available")
    assert dev.captures == 6 and not dev.inputs


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("case", ["recovered", "changed", "unstable"])
def test_warrant_list_requires_fresh_same_tab_pair_after_loading(pc, case):
    row = _pc_warrant_log if pc else log_page
    page, fresh, last = row(), row(), row()
    if case == "changed":
        fresh.active_warrant = "week"
    gap = _loading(pc)
    frames = [gap, fresh, last] if case != "unstable" else [gap, fresh] * 3
    runner, dev, *_ = _make_runner([page, *frames], is_pc=pc)
    runner.task = "warrant"
    listing = warrant.walk_tab(runner, runner.observe(), "day")
    if case == "recovered":
        assert next(listing) is last and dev.captures == 4
    else:
        with pytest.raises(Manual):
            next(listing)
    assert not dev.inputs


def test_warrant_loading_after_a_swipe_never_repeats_the_input():
    page, fresh, last = (warrant_frame("week") for _ in range(3))
    runner, dev, *_ = _make_runner([page, page, _loading(), fresh, last])
    runner.task = "warrant"
    dev.scroll_warrant = dev.inputs.append
    listing = warrant.walk_tab(runner, runner.observe(), "week")
    assert next(listing) is last and dev.captures == 5
    assert dev.inputs == [False]


def _roam_row(pc, dx):
    page = _pc_roam_guide_view() if pc else _android_roam_view()
    x, y = page.hits[-1].point
    page.hits[-1] = hit("领取", x + dx, y)
    return page


@pytest.mark.parametrize("pc", [False, True])
def test_roam_row_settles_in_a_new_position_then_claims_once(pc):
    first, next_row, last = (_roam_row(pc, dx) for dx in (-14, 4, 7))
    runner, dev, *_ = _make_runner([_blank(pc), first, next_row, last], is_pc=pc)
    runner.task = "roam"
    taken = set()
    roam.claim_once(runner, first, roam.target(first), taken)
    with pytest.raises(Manual, match="不重复"):
        roam.claim_once(runner, last, roam.target(last), taken)
    assert dev.inputs == [last.hits[-1].point]
    assert dev.captures == 4


@pytest.mark.parametrize("case", ["moving", "price", "progress", "row"])
def test_roam_conflict_cannot_be_cleared_by_a_later_match(case):
    first, changed = _roam_row(False, -14), _roam_row(False, 14)
    if case == "progress":
        changed.hits[-2] = hit("进度2/2", 350, 254)
    elif case == "price":
        changed.hits.append(hit("购买60晶体", 640, 350))
    elif case == "row":
        changed = _android_roam_view(has_row=False, second_row=True)
    frames = [changed, first] * 3 if case == "moving" else [_blank(), changed, first]
    runner, dev, *_ = _make_runner(frames)
    runner.task = "roam"
    taken = set()
    with pytest.raises(Manual):
        roam.claim_once(runner, first, roam.target(first), taken)
    assert not taken and not dev.inputs


def _goal_row(dy=0, *, cost="30", name="雾宁", weekly=""):
    labels = [hit("通用材料", 339, 208), hit("前往", 1109, 374 + dy)]
    if weekly:
        labels.extend([
            hit("本周剩余收取奖励次数：" + weekly, 435, 330 + dy),
            hit("告别与焚毁", 387, 371 + dy),
        ])
    else:
        labels.append(hit("重力实验", 387, 371 + dy))
    if cost:
        labels.append(hit(cost, 981, 373 + dy))
    return goal(*labels, name=name)


def test_growth_waits_for_two_complete_rows_and_scrolls_once():
    first, end = _goal_row(), _goal_row(44)
    frames = [_goal_row(cost=""), _blank(), _goal_row(16), _goal_row(19), _blank(), end]
    runner, dev, *_ = _make_runner(frames)
    dev.scroll_growth = lambda up: dev.inputs.append((up, dev.captures))
    assert growth.move_page(runner, growth.growth_view(first), True) == growth.growth_view(end)
    assert dev.inputs == [(True, 4)]


@pytest.mark.parametrize("cost", ["30", "60"])
def test_pc_growth_verifies_rows_before_and_after_a_single_scroll(cost):
    def row(dy=0, price="30"):
        return pc_training(
            ("培养目标", 231, 217), ("培养还需获取资源", 433, 210),
            ("更换培养目标", 981, 554), ("通用材料", 399, 234), ("雾宁", 216, 234),
            ("实战锻炼", 437, 430 + dy), (price, 914, 429 + dy), ("前往", 1014, 429 + dy),
        )

    start = growth.growth_view(row())
    frames = [_blank(True), row(-20), row(-17), row(-30, cost), row(-30)]
    runner, dev, *_ = _make_runner(frames, is_pc=True)
    dev.scroll_growth = lambda up: dev.inputs.append((up, dev.captures))
    if cost == "30":
        assert growth.move_page(runner, start, True) == growth.growth_view(row(-30))
    else:
        with pytest.raises(Manual):
            growth.move_page(runner, start, True)
    assert dev.inputs == [(True, 3)]


@pytest.mark.parametrize("case", ["moving", "price", "quota", "character", "charge"])
def test_growth_swipe_stops_on_conflicting_goal(case):
    first = _goal_row(weekly="3/3") if case == "quota" else _goal_row()
    changed = _goal_row(18)
    if case == "price":
        changed = _goal_row(cost="60")
    elif case == "quota":
        changed = _goal_row(weekly="2/3")
    elif case == "character":
        changed = _goal_row(name="另一位")
    elif case == "charge":
        changed.hits.append(hit("支付", 629, 350))
    frames = [changed, first] * 3 if case == "moving" else [_blank(), changed, first]
    runner, dev, *_ = _make_runner(frames)
    dev.scroll_growth = dev.inputs.append
    with pytest.raises(Manual):
        growth.move_page(runner, growth.growth_view(first), True)
    assert not dev.inputs


def _receipt():
    return {
        **warrant_rewards.receipt(reward(True), reward(True)),
        "state": "verified",
        "receipt": True,
    }


def _detail(dx):
    page = detail(0)
    page.hits[-2:] = [
        icon("item_x", 1047 + dx, 117),
        icon("item_focus", warrant_items.SLOTS[0] + dx, 639),
    ]
    return page


def test_detail_rechecks_the_receipt_and_uses_the_latest_close():
    frames = [detail(0), _blank(), _detail(-3), _detail(3), _detail(2), book_view(False)]
    runner, dev, *_ = _make_runner(frames)
    runner.task = "warrant"
    page = warrant_items.resume_detail(runner, _receipt(), runner.observe())
    assert page.scene == "warrant_book"
    assert dev.inputs == [(1049, 117)]


@pytest.mark.parametrize("case", ["moving", "title", "owned", "focus", "duplicate", "icons", "charge"])
def test_detail_does_not_close_a_different_item(case):
    changed = _detail(3)
    if case == "title":
        changed.hits[3] = hit("本能的秘藏箱", 600, 169)
    elif case == "owned":
        changed.hits[4] = hit("19", 379, 435)
    elif case == "focus":
        changed = detail(1)
    elif case == "duplicate":
        changed.hits.append(icon("item_focus", warrant_items.SLOTS[1], 639))
    elif case == "icons":
        changed.detail_icons = changed.detail_icons[::-1]
    elif case == "charge":
        changed.hits.append(hit("购买60晶体", 600, 350))
    frames = (
        [_detail(-3), changed] * 3 if case == "moving"
        else [detail(0), _blank(), changed, detail(0)]
    )
    runner, dev, *_ = _make_runner(frames)
    runner.task = "warrant"
    with pytest.raises(Manual):
        warrant_items.resume_detail(runner, _receipt(), runner.observe())
    assert not dev.inputs


@pytest.mark.parametrize("saved", [{"labels": ["另一件", "本能的秘藏箱"]}, {"owned": [19, 22]}])
def test_detail_conflict_with_a_recorded_receipt_blocks_resume(saved):
    runner, dev, *_ = _make_runner([detail(0)])
    runner.task = "warrant"
    with pytest.raises(Manual):
        warrant_items.resume_detail(runner, {**_receipt(), **saved}, runner.observe())
    assert not dev.inputs


def test_pc_return_never_escapes_a_charge_prompt_between_matching_pages():
    changed = overview()
    changed.hits.append(hit("购买60晶体", 640, 350))
    runner, dev, *_ = _make_runner([_blank(True), changed, overview()], is_pc=True)
    with pytest.raises(Manual):
        entry.unwind(runner, overview())
    assert not dev.inputs


def test_opening_waits_out_a_gap_then_swipes_only_once():
    first = _opening_strip(["已领取"] * 6, arrow="opening_next")
    last = _opening_strip(["已领取"] * 5 + ["待领取"], arrow="opening_prev")
    runner, dev, *_ = _make_runner([_blank(), first, first, first, last])
    assert runner._opening(first) is last
    assert dev.inputs == [("gesture", 1050, 500, 450, 500, 450)]


@pytest.mark.parametrize("case", ["opposite", "price"])
def test_opening_stops_on_a_different_direction_or_charge(case):
    first = _opening_strip(["已领取"] * 6, arrow="opening_next")
    changed = _opening_strip(
        ["已领取"] * 6, arrow="opening_prev" if case == "opposite" else "opening_next"
    )
    if case == "price":
        changed.hits.append(hit("购买60晶体", 640, 350))
    runner, dev, *_ = _make_runner([_blank(), changed, first])
    with pytest.raises(Manual):
        runner._opening(first)
    assert not dev.inputs


@pytest.mark.parametrize("pc", [False, True])
def test_monthly_card_amount_change_blocks_close_even_after_a_gap(pc):
    first = _monthly_card_reward(pc=pc)
    changed = _monthly_card_reward(qty="99", pc=pc)
    runner, dev, *_ = _make_runner([_blank(pc), changed, first], is_pc=pc)
    with pytest.raises(Manual):
        runner.handle_monthly(first)
    assert not dev.inputs and not runner.sent["monthly_card_close"]


@pytest.mark.parametrize("settles", [True, False])
@pytest.mark.parametrize("pipeline", [True, False])
def test_mail_rechecks_empty_after_dismissal_without_claiming_twice(tmp_path, settles, pipeline):
    ready, empty = mail_view(), mail_view(empty=True)

    def after_tap(action, dev):
        if action == ("tap", 338, 661):
            dev.frames = [popup_view()]
        elif action == ("tap", 640, 664):
            dev.frames = [empty, _blank(), empty if settles else ready]

    runner, dev, events, _ = _make_runner(
        [ready], on_input=after_tap, options=TaskOptions(claim_mail=True)
    )
    runner.task = "mail"
    if pipeline:
        run_pipeline(
            runner, {"op": "run", "tasks": ["mail"]}, root=tmp_path,
            registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
        )
        result = [e for k, e in events if k == "task" and e["task"] == "mail"][-1]
        assert result["status"] == ("done" if settles else "manual")
    elif settles:
        assert runner.claim(ready, "mail_all", "领取全部", "mail_empty")[0] == "done"
    else:
        with pytest.raises(Manual, match="不重复"):
            runner.claim(ready, "mail_all", "领取全部", "mail_empty")
    assert dev.inputs == [(338, 661), (640, 664)]


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("pipeline", [False, True])
@pytest.mark.parametrize("claim", [False, True])
@pytest.mark.parametrize("case", ["empty", "available", "conflict", "charge", "unstable"])
def test_mail_initial_empty_requires_consecutive_frames(tmp_path, pc, pipeline, claim, case):
    first = mail_view(empty=True, pc=pc)
    changed = mail_view(empty=case != "available", pc=pc)
    if case == "conflict":
        changed.hits.append(hit("领取全部", 340, 661))
    if case == "charge":
        changed.hits.append(hit("购买60晶体", 640, 350))
    gap = _loading(pc)
    frames = [first, gap, changed, first] if case != "unstable" else [first, gap] * 4
    runner, dev, events, _ = _make_runner(frames, is_pc=pc, options=TaskOptions(claim_mail=claim))
    runner.task = "mail"
    if pipeline:
        run_pipeline(
            runner, {"op": "run", "tasks": ["mail"]}, root=tmp_path,
            registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
        )
        result = [e for k, e in events if k == "task" and e["task"] == "mail"][-1]
        assert result["status"] == ("empty" if case == "empty" else "manual")
    elif case == "empty":
        assert runner.mail() == ("empty", "无需领取" if claim else "仅检查 · 无待领取附件")
    else:
        with pytest.raises(Manual):
            runner.mail()
    if case == "empty":
        assert dev.captures == 4
    assert not dev.inputs and not runner.claim_started
