"""Offline PC event-list replays. No device or game connection is needed."""

import pytest

from msa import screens
from msa.flow import Manual, TaskOptions
from msa.pipeline import run_pipeline
from msa.vision import Hit, View
from tests.pipeline_daily_replay import (
    _daily_registry,
    _make_runner,
    _prepare_daily_pipeline_dir,
    hit,
    pc_esc_menu_view,
    pc_estate_board,
)


def listing(first="成长叙事", offset=0):
    rows = [first, "拾星入夜", "课题搭档", "搭档首演", "街头探路指南", "假想实验"]
    return View(screens.BASE, [
        hit("城中大事", 86, 43),
        *(hit(text, 80 + offset, 141 + 71 * i + offset) for i, text in enumerate(rows)),
        Hit("活动列表", (45, 487 + offset, 160, 18), 1, "pc_event_list"),
    ], pc=True)


def completed_list(*, tick=True, first="成长叙事", offset=0):
    view = listing(first, offset)
    view.hits[6] = hit("十四日推演", 88 + offset, 496 + offset)
    # The central banner belongs to a different event, never a sign-in reward.
    view.hits.extend([hit("抽取", 976, 625), hit("抽取十次", 1120, 625)])
    if tick:
        view.hits.append(Hit("已完成", (149, 461 + offset, 42, 36), 1, "pc_event_done"))
    return view


@pytest.mark.parametrize("claim", [True, False])
def test_pc_checked_row_and_missing_tab_never_click_a_paid_banner(tmp_path, claim):
    runner, dev, events, _ = _make_runner(
        [completed_list()], is_pc=True, serial="pc-cn-sign",
        options=TaskOptions(claim_sign=claim, check_sign=not claim),
    )
    assert run_pipeline(
        runner, {"op": "run", "tasks": ["sign"]}, root=tmp_path,
        registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
    ) == "done"
    assert not dev.inputs and not runner.confirmed_signs
    assert events[-1][1]["status"] == "empty"
    assert events[-1][1]["message"] == "十四日推演已完成 · 开幕签到入口未显示，已跳过"
    assert not (tmp_path / "actions.jsonl").exists()


def test_pc_tick_and_name_must_recover_together_before_skipping():
    unread = completed_list()
    unread.hits.pop(6)
    runner, dev, _, _ = _make_runner(
        [completed_list(), completed_list(tick=False), unread,
         completed_list(offset=1), completed_list(offset=-1), completed_list()], is_pc=True
    )
    runner.task = "sign"
    assert runner.sign() == ("empty", "十四日推演已完成 · 开幕签到入口未显示，已跳过")
    assert dev.captures == 6 and not dev.inputs


@pytest.mark.parametrize("already_active", [True, False])
def test_pc_completed_active_tab_without_cards_does_not_wait_for_a_reward(tmp_path, already_active):
    active = completed_list()
    active.hits.append(hit("十四日推演", 1146, 157))
    assert active.scene == "signin" and active.sign_status == "unknown"

    def advance(action, dev):
        if action == ("tap", 88, 496):
            dev.frames = [active]

    runner, dev, events, now = _make_runner(
        [active if already_active else completed_list(tick=False)],
        is_pc=True, serial="pc-cn-sign", on_input=advance,
    )
    assert run_pipeline(
        runner, {"op": "run", "tasks": ["sign"]}, root=tmp_path,
        registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
    ) == "done"
    assert events[-1][1]["message"] == "十四日推演已完成 · 开幕签到入口未显示，已跳过"
    assert dev.inputs == ([] if already_active else [(88, 496)])
    assert not runner.confirmed_signs and now[0] < runner.timing.page_seconds
    if already_active:
        assert dev.captures == 3


@pytest.mark.parametrize("centres,stable", [
    ([(77, 141), (93, 142), (78, 140)], True),
    ([(77, 141), (96, 141)] * 3, False),
    ([(77, 137), (77, 144)] * 3, False),
])
def test_pc_sidebar_crop_shift_does_not_mask_row_movement(centres, stable):
    frames = []
    for x, y in centres:
        view = completed_list()
        view.hits[1] = hit("成长叙事", x, y)
        frames.append(view)
    runner, dev, _, _ = _make_runner(frames, is_pc=True)
    runner.task = "sign"
    if stable:
        assert runner.sign() == ("empty", "十四日推演已完成 · 开幕签到入口未显示，已跳过")
        assert dev.captures == 3
    else:
        with pytest.raises(Manual):
            runner.sign()
    assert not dev.inputs


def test_pc_tick_flapping_or_appearing_during_final_check_suppresses_input():
    for frames in (
        [completed_list(), completed_list(tick=False)] * 3,
        [completed_list(tick=False)] * 3 + [completed_list()],
    ):
        runner, dev, _, _ = _make_runner(frames, is_pc=True)
        runner.task = "sign"
        with pytest.raises(Manual):
            runner.sign()
        assert not dev.inputs


def test_pc_tick_vetoes_a_stale_claim_button_on_the_active_page():
    first, latest = completed_list(tick=False), completed_list()
    for view in (first, latest):
        view.hits.extend([hit("十四日推演", 1146, 157), hit("今日签到", 790, 390)])
    runner, dev, _, _ = _make_runner([latest], is_pc=True)
    runner.task = "sign"
    with pytest.raises(Manual, match="签到状态已变化"):
        runner.press(first, "sign_take", "今日免费奖励")
    assert not dev.inputs


def test_pc_tick_skips_only_its_own_row_and_opens_the_other_event():
    first = completed_list(first="开幕签到")
    done = completed_list(first="开幕签到")
    done.hits.extend([hit("开幕签到", 1202, 127), hit("今日已领取", 790, 390)])

    def advance(action, dev):
        if action == ("tap", 80, 141):
            dev.frames = [done]

    runner, dev, _, _ = _make_runner([first], is_pc=True, on_input=advance)
    runner.task = "sign"
    assert runner.sign() == ("empty", "开幕签到今日已领取 · 十四日推演已完成")
    assert dev.inputs == [(80, 141)] and not runner.confirmed_signs


def test_pc_completed_target_needs_no_other_rows_unless_proving_another_tab_absent():
    view = completed_list()
    view.hits.pop(2)
    runner, dev, _, _ = _make_runner(
        [view], is_pc=True, options=TaskOptions(events=("fortnight",)),
    )
    runner.task = "sign"
    assert runner.sign() == ("empty", "十四日推演已完成")
    assert not dev.inputs

    runner, dev, _, _ = _make_runner([view], is_pc=True)
    runner.task = "sign"
    with pytest.raises(Manual):
        runner.sign()
    assert not dev.inputs


def test_pc_event_name_outside_sidebar_cannot_authorize_a_tab_press():
    banner = listing()
    banner.hits.append(hit("十四日推演", 270, 370))
    runner, dev, _, _ = _make_runner([banner], is_pc=True)
    runner.task = "sign"
    with pytest.raises(Manual):
        runner.sign()
    assert not dev.inputs


@pytest.mark.parametrize("claim", [True, False])
def test_absent_sign_events_continue_to_estate_without_claiming(tmp_path, claim):
    def advance(action, dev):
        if action == ("tap", 300, 319):
            dev.frames = [listing()]
        elif action == ("back",):
            dev.frames = [pc_esc_menu_view()]
        elif action == ("tap", 902, 399):
            dev.frames = [pc_estate_board(ready=False)]

    runner, dev, events, _ = _make_runner(
        [pc_esc_menu_view()], is_pc=True, serial="pc-cn-sign", on_input=advance,
        options=TaskOptions(claim_sign=claim, check_sign=not claim, claim_estate=False),
    )
    assert run_pipeline(
        runner, {"op": "run", "tasks": ["sign", "estate"]}, root=tmp_path,
        registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
    ) == "done"
    assert dev.inputs == [(300, 319), "back", (902, 399)]
    assert not runner.confirmed_signs and not (tmp_path / "actions.jsonl").exists()
    assert any(
        kind == "task" and data["task"] == "sign" and data["status"] == "empty"
        and "十四日推演、开幕签到入口未显示，已跳过" in data["message"]
        for kind, data in events
    )
    assert events[-1][1]["task"] == "estate" and events[-1][1]["status"] == "empty"


def test_pc_event_list_restarts_absence_check_after_blank_and_moving_rows():
    blank = View(screens.BASE, [], pc=True)
    runner, dev, _, now = _make_runner(
        [listing(), blank, listing(offset=2), listing(offset=-1), listing()], is_pc=True
    )
    name, _ = runner.next_sign(listing(), ["fortnight", "opening"], [])
    assert name is None and dev.captures == 5
    assert not dev.inputs and now[0] < runner.timing.page_seconds


def test_pc_event_list_rejects_unstable_or_missing_rows():
    for other in (listing("邻里轶事"), View(screens.BASE, [], pc=True)):
        runner, dev, _, _ = _make_runner([other, listing()] * 3, is_pc=True)
        with pytest.raises(Manual):
            runner.next_sign(listing(), ["fortnight", "opening"], [])
        assert not dev.inputs


def test_pc_missing_selected_event_does_not_open_the_other_disabled_event():
    runner, dev, _, _ = _make_runner(
        [listing("开幕签到")], is_pc=True,
        options=TaskOptions(events=("fortnight",), claim_sign=True),
    )
    runner.task = "sign"
    assert runner.sign() == ("empty", "十四日推演入口未显示，已跳过")
    assert not dev.inputs and not runner.confirmed_signs


def test_pc_sign_tab_disappears_after_verified_claim(tmp_path):
    available = listing("十四日推演")
    available.hits.extend([hit("十四日推演", 1146, 157), hit("今日签到", 790, 390)])
    done = listing("十四日推演")
    done.hits.extend([hit("十四日推演", 1146, 157), hit("今日已领取", 790, 390)])

    def advance(action, dev):
        if action == ("tap", 790, 390):
            dev.frames = [done, listing()]

    runner, dev, events, _ = _make_runner(
        [available], is_pc=True, serial="pc-cn-sign", on_input=advance,
    )
    assert run_pipeline(
        runner, {"op": "run", "tasks": ["sign"]}, root=tmp_path,
        registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
    ) == "done"
    assert dev.inputs == [(790, 390)] and runner.confirmed_signs == ["fortnight"]
    assert events[-1][1]["message"] == "已检查十四日推演，领取 1 项 · 开幕签到入口未显示，已跳过"


@pytest.mark.parametrize("title", ["十四日推演", "开幕签到"])
def test_pc_sign_entry_reappears_and_only_the_visible_event_is_checked(title):
    done = listing(title)
    done.hits.extend([hit(title, 1146, 157), hit("今日已领取", 790, 390)])

    def advance(action, dev):
        if action == ("tap", 82, 143):
            dev.frames = [done]

    runner, dev, _, _ = _make_runner(
        [listing(), listing(title), listing(), listing(title, -1), listing(title), listing(title, 1),
         listing(title, 2)],
        is_pc=True,
        on_input=advance, options=TaskOptions(claim_sign=True),
    )
    runner.task = "sign"
    status, message = runner.sign()
    assert status == "empty" and f"{title}今日已领取" in message
    assert "入口未显示，已跳过" in message
    assert not runner.confirmed_signs and dev.inputs == [(82, 143)]
