"""MuMu may paint the entire event sidebar before rendering the event itself."""

import pytest
from PIL import Image, ImageDraw

from msa import screens
from msa.flow import Manual, TaskOptions
from msa.pipeline import run_pipeline
from msa.vision import Vision
from tests.pipeline_daily_replay import (
    _daily_registry,
    _make_runner,
    _prepare_daily_pipeline_dir,
    activity_view,
    hit,
)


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
