"""MuMu may paint the entire event sidebar before rendering the event itself."""

import pytest
from PIL import Image, ImageDraw

from msa import screens, vision_fields
from msa.flow import Manual, TaskOptions
from msa.pipeline import run_pipeline
from msa.vision import View, Vision
from tests.pipeline_daily_replay import (
    _daily_registry,
    _make_runner,
    _prepare_daily_pipeline_dir,
    activity_view,
    hit,
)


def _clipped(edge="bottom", *, dy=0, last="私人委托", partial="搭档演", title="拾星入夜",
             header="城中大事", cropped="城中大事", short=None, second="悬赏令",
             fragment="悬赏", second_score=.91):
    # MuMu shows either the top or the bottom of a seven-card sidebar.
    frame = Image.new("RGB", screens.BASE)
    draw = ImageDraw.Draw(frame)
    top = edge == "bottom"
    for y in ((197, 622, 640) if top else (112, 127, 641)):
        draw.line((93, y + dy, 282, y + dy), fill="#ebd6aa", width=2)
    labels = (partial if top else "搭档首演", "假想实验", "悬赏令", "私人委托", "重案追踪")
    ys = (254, 343, 431, 520, 609) if top else (184, 273, 361, 450, 539)
    hits = [hit(header, 162, 44), hit("关闭", 1185, 42, icon="close"), hit(title, 1158, 139)]
    hits += [hit(text, 132, y + dy) for text, y in zip(labels, ys)]
    if not top:
        if short is not None:
            hits[5] = hit(fragment, 118, 360 + dy, score=short)
        hits.append(hit(last, 134, 627 + dy))
    page = View(screens.BASE, hits)

    def read(box, threshold):
        if box[:2] == (119, 30):
            return cropped
        if box == (95, 349, 80, 22) and threshold <= second_score:
            return second
        return {(96, 155): "拾星入夜", (96, 243): "搭档首演", (95, 242): "搭档首演",
                (96, 350): "悬赏令"}.get(box[:2], "")

    vision_fields.recover_event_sidebar(page, frame, read)
    return page


def test_android_clipped_events_restore_only_corroborated_labels():
    page = _clipped()
    assert page.event_clip == "bottom" and _clipped("top").event_clip == "top"
    assert [h.text for h in page.event_rows[:2]] == ["拾星入夜", "搭档首演"]
    assert not _clipped(title="其他活动").event_rows
    assert not _clipped(partial="开幕签").event_rows
    assert _clipped(partial="新活动").event_rows[1].text == "新活动"
    assert _clipped("top", header="城中大事。").scene == "event_list"
    assert not _clipped("top", header="城中大事。", cropped="其他活动").event_rows
    assert not _clipped("top", header="城中大事录").event_rows


@pytest.mark.parametrize("reverse", [False, True])
def test_android_clipped_events_check_one_scroll_after_recovery(reverse):
    first, second = ("top", "bottom") if reverse else ("bottom", "top")
    gap = View(screens.BASE, [], transition=True)
    slide = View(screens.BASE, [hit("返回", 1123, 41, icon="inner_home")])
    assert slide.scene == "inner_page"
    frames = [_clipped(first), gap, _clipped(first, dy=1), _clipped(first), _clipped(first, dy=-1),
              slide, _clipped(first), _clipped(second, header="城中大事。"),
              _clipped(second, dy=2), _clipped(second)]
    runner, dev, _, _ = _make_runner(frames[1:])
    assert runner.next_sign(frames[0], ["opening", "fortnight"], []) == (None, frames[-1])
    assert dev.inputs == [("gesture", 213, 375 if reverse else 540, 213, 540 if reverse else 375, 530)]
    assert dev.captures == len(frames) - 1


@pytest.mark.parametrize("problem", ["no_move", "different_list", "missing_close", "new_overlay"])
def test_android_event_scroll_does_not_skip_uncertain_list(problem):
    first = _clipped()
    next_page = _clipped("top")
    if problem == "no_move":
        next_page = first
    elif problem == "different_list":
        next_page.hits[4] = hit("其他活动", 130, 273)
    elif problem == "missing_close":
        first.hits.pop(1)
        next_page = first
    else:
        next_page.hits.append(hit("确认购买", 720, 450))
    runner, dev, _, _ = _make_runner([first, first, next_page])
    with pytest.raises(Manual):
        runner.next_sign(first, ["opening", "fortnight"], [])
    assert len(dev.inputs) == (0 if problem == "missing_close" else 1)
    assert all(action[0] == "gesture" for action in dev.inputs)


def test_scrolled_short_label_must_agree_with_both_crops_and_the_previous_list():
    first = _clipped()
    last = [_clipped("top", short=score, dy=dy) for score, dy in ((.83, -1), (.84, 1), (.99, 0))]
    runner, dev, _, _ = _make_runner([first, first, *last])
    assert runner.next_sign(first, ["opening", "fortnight"], []) == (None, last[-1])
    assert dev.inputs == [("gesture", 213, 540, 213, 375, 530)]
    conflict = _clipped("top", short=.99, second="悬赏会")
    runner, dev, _, _ = _make_runner([first, first, conflict])
    with pytest.raises(Manual):
        runner.next_sign(first, ["opening", "fortnight"], [])
    assert dev.inputs == [("gesture", 213, 540, 213, 375, 530)]


@pytest.mark.parametrize("fragment,score", [("赏", .719), ("最赏", .50)])
def test_weak_sidebar_fragment_needs_a_matching_high_confidence_crop(fragment, score):
    page = _clipped("top", short=score, fragment=fragment, second_score=.99)
    assert page.event_rows[2].text == "悬赏令"
    assert not _clipped("top", short=score, fragment=fragment).event_rows
    assert not _clipped("top", short=score, fragment=fragment, second="悬赏会", second_score=.99).event_rows


def test_sidebar_conflict_keeps_original_text_and_blocks_completion():
    for text in ("别", "签到"):
        assert not _clipped("top", short=.71, fragment=text, second_score=.99).event_rows
    first = _clipped()
    other = _clipped("top", short=.99, fragment="最赏", second_score=.99)
    assert other.event_rows[2].text == "最赏"
    runner, dev, _, _ = _make_runner([first, first, other])
    with pytest.raises(Manual):
        runner.next_sign(first, ["opening", "fortnight"], [])
    assert dev.inputs == [("gesture", 213, 540, 213, 375, 530)]


def test_android_event_close_restarts_pair_only_on_same_clipped_list():
    first = _clipped("top")
    gap = _clipped("top", short=.71, fragment="赏")
    gap.hits.append(hit("返回", 1123, 41, icon="inner_home"))
    assert gap.scene == "inner_page"
    last = _clipped("top", dy=1)
    last.hits[1] = hit("关闭", 1188, 41, icon="close")
    runner, dev, _, _ = _make_runner([gap, first, last])
    assert runner.press(first, "close", "关闭城中大事") is last
    assert dev.inputs == [(1188, 41)] and dev.captures == 3

    for problem in ("unreadable", "other_page", "overlay"):
        if problem == "other_page":
            gap.event_clip = ""
        elif problem == "overlay":
            gap.event_clip = "top"
            gap.hits.append(hit("确认购买", 720, 450))
        runner, dev, _, _ = _make_runner([gap] if problem == "unreadable" else [gap, first, last])
        with pytest.raises(Manual):
            runner.press(first, "close", "关闭城中大事")
        assert not dev.inputs


def test_android_sign_event_on_last_card_is_not_skipped():
    first = _clipped()
    last = _clipped("top", last="十四日推演")
    runner, dev, _, _ = _make_runner([first, first, last])
    assert runner.next_sign(first, ["opening", "fortnight"], []) == ("fortnight", last)
    assert len(dev.inputs) == 1 and dev.inputs[0][0] == "gesture"


def _events(state, *, dx=0, absent=False, size=screens.BASE, pc=False):
    # Recorded positions on 1280x720. A glowing badge on the last row and the
    # navigation icons are visible even before the body of the event exists.
    frame = Image.new("RGB", screens.BASE)
    draw = ImageDraw.Draw(frame)
    labels = ["拾星入夜", "搭档首演", "假想实验", "悬赏令", "私人委托",
              "城市见闻" if absent else "十四日推演"]
    rows = [hit("城中大事", 95 if pc else 155, 44)]
    for i, label in enumerate(labels):
        y = 141 + 71 * i if pc else (166, 255, 344, 433, 522, 609)[i]
        left, right = (46, 196) if pc else (90, 288)
        draw.rectangle((left, y - 46, right, y + 14), fill="#34345e", outline="#fae3b0")
        rows.append(hit(label, (96 if pc else 142) + dx, y))
    draw.rectangle((220, 560, 265, 599), fill="#ffd078")
    draw.rectangle((1100, 30, 1200, 50), fill="white")
    if state == "spinner":
        draw.ellipse((633, 340, 670, 377), fill="white")
    if state == "stale":
        rows.extend((hit("十四日推演", 1149, 143), hit("今日已领取", 838, 327)))
    if state in ("partial", "ready"):
        draw.rectangle((340, 100, 1220, 310), fill="#202538")
        draw.rectangle((840, 111, 1210, 260), fill="#afb7d0")
        rows.append(hit("拾星入夜", 1150, 140))
    if state == "ready":
        draw.rectangle((340, 310, 1220, 640), fill="#202538")
        draw.rectangle((530, 340, 900, 580), fill="#555978")
        rows.extend((hit("开启", 1063, 662), hit("十四日推演", 840, 565)))

    reader = Vision.__new__(Vision)
    reader.pc = pc
    reader._match_templates = lambda *_: False
    reader.recognize = lambda _, params, data: [] if getattr(params, "only_rec", False) else rows
    return reader.read(frame.resize(size))


@pytest.mark.parametrize("size", [screens.BASE, (1920, 1080)])
@pytest.mark.parametrize("state", ["empty", "spinner", "partial", "stale"])
def test_unrendered_event_panel_cannot_prove_presence_or_absence(state, size):
    view = _events(state, size=size)
    assert view.transition and not view.single("fortnight") and not view.event_rows
    assert view.sign_status != "done"
    ready = _events("ready", size=size)
    assert ready.scene == "event_list"
    assert ready.single("fortnight").point[0] < size[0] / 4


@pytest.mark.parametrize("state", ["empty", "partial", "spinner"])
def test_pc_waits_for_content_even_with_its_own_sidebar_layout(state):
    view = _events(state, pc=True)
    assert view.transition and not view.single("fortnight")
    assert _events("ready", pc=True).scene == "event_list"


@pytest.mark.parametrize("pipeline", [False, True])
def test_sign_waits_for_rendered_content_then_rechecks_the_sidebar(tmp_path, pipeline):
    blank, partial = _events("empty"), _events("partial")
    ready, latest = _events("ready", dx=2), _events("ready", dx=5)
    taps = []

    def select(action, device):
        taps.append((device.captures, action))
        device.frames = [activity_view("十四日推演", "今日可领")]

    options = TaskOptions(claim_sign=False, check_sign=True, events=("fortnight",))
    runner, dev, events, _ = _make_runner(
        [blank, blank, partial, ready, blank, ready, latest], options=options, on_input=select
    )
    if pipeline:
        assert run_pipeline(
            runner, {"op": "run", "tasks": ["sign"]}, root=tmp_path,
            registry=_daily_registry(), pipeline_dir=_prepare_daily_pipeline_dir(tmp_path),
        ) == "done"
        assert events[-1][1]["status"] == "available"
    else:
        runner.task = "sign"
        assert runner.sign()[0] == "available"
    assert taps == [(7, ("tap", 147, 609))]
    assert dev.inputs == [(147, 609)] and not runner.confirmed_signs


@pytest.mark.parametrize("absent", [True, False])
def test_repeated_blank_content_never_skips_or_selects_an_event(absent):
    runner, dev, *_ = _make_runner([_events("empty", absent=absent)])
    runner.task = "sign"
    with pytest.raises(Manual):
        runner.sign()
    assert not dev.inputs and not runner.confirmed_signs
