"""Open a page or return home with platform-specific controls."""

from __future__ import annotations

import pytest

from msa import pc_ui
from msa.flow import Manual, Timing
from msa.pipeline import (
    PipelineSession,
    execute_graph,
    run_pipeline,
)
from msa.pipeline.handlers_enter import open_page, return_home
from msa.vision import Hit, View
from tests.pipeline_enter_replay import (
    _android_home,
    _android_mailbox,
    _android_signin,
    _hit,
    _icon,
    _make_runner,
    _pc_city,
    _pc_esc_menu,
    _pc_mailbox,
    _pc_signin,
    _pc_training,
    _pc_warrant_log,
    _pipeline_dir,
    _registry,
    _text_view,
)

# Dual-platform navigation: PC vs Android open_page & return_home


@pytest.mark.parametrize(
    "key,hotkey,label,dest_scene,dest_view_fn",
    [
        ("events", "F1", "城中大事", "signin", _pc_signin),
        ("guide", "F2", "待办事项", "training", _pc_training),
        ("warrant", "L", "侦探行令", "warrant_log", _pc_warrant_log),
    ],
)
def test_pc_open_page_uses_shortcuts_with_two_frame_world_anchor(
    tmp_path, key, hotkey, label, dest_scene, dest_view_fn
):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    city = _pc_city()
    dest = dest_view_fn()
    runner, dev, _ = _make_runner([city, city, dest], is_pc=True)
    runner.task = "sign" if key == "events" else "warrant" if key == "warrant" else "battle"
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
    session.scratch["nav.open"] = {"key": key, "label": label, "scenes": {dest_scene}}

    ok, session = execute_graph(session, "PC_OpenPage", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.shortcuts == [hotkey]
    assert dev.backs == 0
    assert dev.taps == [("key", hotkey)]
    assert session.scratch["nav.result_view"].scene == dest_scene

    # If the second frame changes (e.g. popup appears), shortcut must NOT be pressed.
    runner2, dev2, _ = _make_runner([city, _text_view("确认", pc=True)], is_pc=True)
    runner2.task = runner.task
    session2 = PipelineSession(runner=runner2, request={"op": "run", "tasks": ["enter"]})
    session2.scratch["nav.open"] = {"key": key, "label": label, "scenes": {dest_scene}}
    _ok, session2 = execute_graph(session2, "PC_OpenPage", {}, reg, pipeline_dir=pdir)
    assert isinstance(session2.error, Manual)
    assert dev2.shortcuts == []


def test_android_menu_and_close_reacquire_after_short_gaps(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()
    menu = _android_home(in_menu=True)
    box = _android_mailbox()
    runner, dev, _ = _make_runner([
        _android_home(), _android_home(), menu, _text_view(), _android_home(), menu, menu,
        box, box, _android_mailbox(with_close=False), box, box, _android_home(),
    ])
    runner.task = "mail"
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["mail"]})
    session.scratch["nav.open"] = {"key": "mail", "label": "邮箱", "scenes": {"mailbox"}}
    ok, session = execute_graph(session, "Android_OpenPage", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    ok, session = execute_graph(session, "Android_ReturnHome", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.taps == [(1190, 46), (1040, 213), (1185, 42)]


def test_pc_shortcut_and_exit_need_fresh_pairs_after_gaps(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()
    city, training, gap = _pc_city(), _pc_training(), _text_view(pc=True)
    runner, dev, _ = _make_runner([
        city, gap, city, city, training, training, gap, training, training, city,
    ], is_pc=True)
    runner.task = "battle"
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["battle"]})
    session.scratch["nav.open"] = {"key": "guide", "label": "待办事项", "scenes": {"training"}}
    ok, session = execute_graph(session, "PC_OpenPage", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    ok, session = execute_graph(session, "PC_ReturnHome", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.taps == [("key", "F2"), "back"]


def test_pc_open_page_esc_menu_for_mail_and_transition_grace(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    city = _pc_city()
    esc_menu = _pc_esc_menu(with_mail=True)
    pc_mb = _pc_mailbox()
    # Provide enough slow frames after clicking mail to trigger +20s transition grace once!
    slow_frames = [View((1280, 720), [], pc=True)] * 22
    runner, dev, events = _make_runner(
        [city, city, esc_menu, esc_menu, *slow_frames, pc_mb],
        is_pc=True,
        timing=Timing(page_seconds=10, poll_ms=500, post_tap_ms=500),
    )
    runner.task = "mail"
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["mail"]})
    session.scratch["nav.open"] = {"key": "mail", "label": "邮箱", "scenes": {"mailbox"}}

    ok, session = execute_graph(session, "PC_OpenPage", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.shortcuts == []
    assert dev.backs == 1
    assert dev.taps == ["back", (944, 217)]
    assert session.scratch["nav.result_view"].scene == "mailbox"
    assert any("继续等待 20 秒，不重复点击" in d.get("message", "") for _, d in events)


def test_pc_return_home_waits_for_stable_exit_anchor_and_rejects_changed_page(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    first = _pc_training()
    shifted = _pc_training()
    shifted.hits[0] = _hit("待办事项", 112, 32)
    runner, dev, _ = _make_runner([first, shifted, shifted, _pc_city()], is_pc=True)
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
    ok, session = execute_graph(session, "PC_ReturnHome", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.backs == 1
    assert dev.taps == ["back"]

    # Changed page mid-check must abort without sending Esc.
    runner2, dev2, _ = _make_runner([first, _pc_city()], is_pc=True)
    session2 = PipelineSession(runner=runner2, request={"op": "run", "tasks": ["enter"]})
    _ok, session2 = execute_graph(session2, "PC_ReturnHome", {}, reg, pipeline_dir=pdir)
    assert isinstance(session2.error, Manual)
    assert "PC 页面已变化" in str(session2.error)
    assert dev2.backs == 0


@pytest.mark.parametrize("case", ["shift", "gap", "missing", "wrong", "changed", "stalled"])
def test_pc_mail_return_uses_one_verified_exit(tmp_path, case):
    def mail(x=None):
        view = _pc_mailbox()
        if x:
            view.hits.append(_icon("close", x, 40))
        return view

    frames = {
        "shift": [mail(1228), mail(1232), _pc_city()],
        "gap": [mail(1228), mail(), mail(1231), mail(1229), _pc_city()],
        "missing": [mail(), mail(), _pc_city()],
        "wrong": [mail(935), mail(935), _pc_city()],
        "changed": [mail(1230), _pc_city()],
        "stalled": [mail(1230)] * 3,
    }[case]
    runner, dev, _ = _make_runner(frames, is_pc=True)
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
    ok, session = execute_graph(session, "PC_ReturnHome", {}, _registry(), pipeline_dir=_pipeline_dir(tmp_path))
    assert bool(ok and not session.error) == (case not in ("changed", "stalled"))
    assert dev.taps == {
        "shift": [(1232, 40)], "gap": [(1229, 40)], "missing": ["back"],
        "wrong": ["back"], "changed": [], "stalled": [(1230, 40)],
    }[case]


def test_pc_return_from_fortnight_when_header_ocr_includes_the_icon(tmp_path):
    def event(header):
        return View(
            (1280, 720),
            [
                header,
                _hit("十四日推演", 92, 143),
                _hit("十四日推演", 1144, 157),
                _hit("已领取", 983, 383),
                _hit("明日可领", 694, 416),
                _icon("close", 1230, 40),
            ],
            pc=True,
        )

    wide = event(Hit("城中大事", (26, 25, 118, 37)))
    narrow = event(Hit("城中大事", (60, 31, 80, 24)))
    runner, dev, _ = _make_runner([wide, narrow, _pc_city()], is_pc=True)
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
    ok, session = execute_graph(session, "PC_ReturnHome", {}, _registry(), pipeline_dir=_pipeline_dir(tmp_path))
    assert ok and session.error is None
    assert dev.taps == ["back"]

    narrow.hits.pop(0)
    assert pc_ui.exit_anchor(narrow) is None


def test_android_open_page_uses_icons_never_shortcuts(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    home = _android_home(in_menu=False)
    menu = _android_home(in_menu=True)
    signin = _android_signin()
    runner, dev, _ = _make_runner([home, home, menu, menu, signin], is_pc=False)
    runner.task = "sign"
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["sign"]})
    session.scratch["nav.open"] = {
        "key": "events",
        "label": "城中大事",
        "scenes": {"event_list", "signin"},
    }
    ok, session = execute_graph(session, "Android_OpenPage", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.shortcuts == []
    assert dev.taps == [(1190, 46), (280, 310)]
    assert session.scratch["nav.result_view"].scene == "signin"


def test_android_return_home_close_icon_and_mailbox_back_fallback(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # Mailbox with close icon -> taps close icon.
    mb_close = _android_mailbox(with_close=True)
    runner, dev, _ = _make_runner([mb_close, mb_close, _android_home()], is_pc=False)
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["enter"]})
    ok, session = execute_graph(session, "Android_ReturnHome", {}, reg, pipeline_dir=pdir)
    assert ok and session.error is None
    assert dev.taps == [(1185, 42)]
    assert dev.backs == 0

    # Mailbox without close icon -> 2nd frame check + Android back.
    mb_no_close = _android_mailbox(with_close=False)
    runner2, dev2, _ = _make_runner(
        [mb_no_close, mb_no_close, _android_home()], is_pc=False
    )
    session2 = PipelineSession(
        runner=runner2, request={"op": "run", "tasks": ["enter"]}
    )
    ok, session2 = execute_graph(
        session2, "Android_ReturnHome", {}, reg, pipeline_dir=pdir
    )
    assert ok and session2.error is None
    assert dev2.backs == 1
    assert dev2.taps == ["back"]


def test_nav_timeout_after_transition_grace(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    # Android menu tap -> target never arrives -> waits page_seconds + 20s grace -> Manual.
    menu = _android_home(in_menu=True)
    runner, dev, events = _make_runner(
        [menu, menu, View((1280, 720), [])],
        is_pc=False,
        timing=Timing(page_seconds=10, poll_ms=500, post_tap_ms=500),
    )
    runner.task = "sign"
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["sign"]})
    session.scratch["nav.open"] = {
        "key": "events",
        "label": "城中大事",
        "scenes": {"event_list", "signin"},
    }
    _ok, session = execute_graph(session, "Android_OpenPage", {}, reg, pipeline_dir=pdir)
    assert isinstance(session.error, Manual)
    assert "城中大事页面未打开" in str(session.error)
    assert dev.taps == [(280, 310)]  # Never taps a second time!
    assert dev.now >= 30.0
    assert any("继续等待 20 秒，不重复点击" in d.get("message", "") for _, d in events)


def test_open_page_and_return_home_subgraph_helpers_dual_platform(tmp_path):
    pdir = _pipeline_dir(tmp_path)
    reg = _registry()

    def outer_flow(session, context, _argv, _params):
        view = open_page(session, context, "events", "城中大事", {"signin", "event_list"})
        assert view.scene in {"signin", "event_list"}
        return_home(session, context, view)
        session.record_task("growth", "done", "nav_ok")
        return True

    reg.register_action("Test_OuterNav", outer_flow)
    (pdir / "test_outer.json").write_text(
        '{"Growth_Start": {"recognition": {"type": "DirectHit"}, "action": {"type": "Custom", "param": {"custom_action": "Test_OuterNav"}}, "pre_delay": 0, "post_delay": 0}}',
        encoding="utf-8",
    )

    # PC: F1 -> signin -> Esc -> city
    city = _pc_city()
    pc_sign = _pc_signin()
    pc_runner, pc_dev, _ = _make_runner(
        [city, city, pc_sign, pc_sign, city], is_pc=True
    )
    assert (
        run_pipeline(pc_runner, {"op": "growth"}, registry=reg, pipeline_dir=pdir)
        == "done"
    )
    assert pc_dev.shortcuts == ["F1"]
    assert pc_dev.backs == 1

    # Android: tap menu -> tap events -> signin -> tap close -> home
    home = _android_home(in_menu=False)
    menu = _android_home(in_menu=True)
    and_sign = _android_signin()
    and_runner, and_dev, _ = _make_runner(
        [home, home, menu, menu, and_sign, and_sign, home], is_pc=False
    )
    assert (
        run_pipeline(and_runner, {"op": "growth"}, registry=reg, pipeline_dir=pdir)
        == "done"
    )
    assert and_dev.shortcuts == []
    assert and_dev.taps == [(1190, 46), (280, 310), (1185, 42)]
