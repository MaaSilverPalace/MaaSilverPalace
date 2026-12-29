"""Contract and smoke tests for the MaaFramework 6.0.0 Pipeline runtime layer."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

from msa.__main__ import Stopped
from msa.adb import DeviceError
from msa.flow import Manual, Runner, TaskOptions, Timing
from msa.pipeline import (
    PipelineSession,
    build_default_registry,
    compile_request,
    execute_graph,
    load_pipeline_graph,
    reachable_nodes,
    request_stop,
    run_pipeline,
    run_subgraph,
    validate_pipeline_graph,
)
from msa.pipeline.runtime import build_base_registry
from msa.viewport import ScreenDevice, control_visible, upscaled_from
from msa.vision import Hit, View


class DummyDevice:
    def __init__(self, frames, *, is_pc=False):
        self.frames = list(frames)
        self.is_pc = is_pc
        self.captures = 0
        self.taps = []

    def foreground(self):
        return True

    def exit_reason(self):
        return None

    def screenshot(self):
        self.captures += 1
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    def tap(self, x, y):
        self.taps.append((x, y))

    def back(self):
        self.taps.append("back")

    def shortcut(self, name):
        self.taps.append(("key", name))

    def short_press(self, x, y, ms):
        self.taps.append((x, y, ms))

    def gesture(self, x, y, xx, yy, ms):
        self.taps.append((x, y, xx, yy, ms))


class DummyVision:
    def __init__(self, views=None):
        self.views = list(views or [])
        self.reads = 0
        self.last_image = None

    def read(self, image):
        self.reads += 1
        self.last_image = image
        if isinstance(image, View):
            return image
        if self.views:
            return self.views.pop(0) if len(self.views) > 1 else self.views[0]
        return View((1280, 720), [Hit("菜单", (10, 10, 20, 20), 0.99, "menu")])


def _make_runner(frames, *, is_pc=False, serial="", options=None, views=None):
    events = []
    clock_now = [0.0]

    def emit(kind, **fields):
        events.append((kind, fields))

    def wait(seconds=0):
        clock_now[0] += seconds

    raw = DummyDevice(frames, is_pc=is_pc)
    device = ScreenDevice(raw) if isinstance(frames[0], Image.Image) else raw
    runner = Runner(
        device,
        DummyVision(views),
        emit,
        wait=wait,
        clock=lambda: clock_now[0],
        serial=serial,
        options=options or TaskOptions(),
        timing=Timing(page_seconds=10, poll_ms=400),
    )
    return runner, raw, events


def _write_graph(tmp_path: Path, name: str, data: dict) -> Path:
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def test_direct_hit_skips_screencap(tmp_path):
    _write_graph(
        tmp_path,
        "direct",
        {
            "Entry": {
                "recognition": {"type": "DirectHit"},
                "action": {
                    "type": "Custom",
                    "param": {
                        "custom_action": "MSA_RecordResult",
                        "custom_action_param": {"status": "done", "message": "ok"},
                    },
                },
                "pre_delay": 0,
                "post_delay": 0,
            }
        },
    )
    runner, raw, _ = _make_runner([View((1280, 720), [])])
    session = PipelineSession(runner=runner, request={"op": "growth"})
    ok, session = execute_graph(
        session, "Entry", {}, build_base_registry(), pipeline_dir=tmp_path
    )
    assert ok
    assert raw.captures == 0
    assert session.terminal == ("done", "ok")


def test_covered_pc_target_invalidates_the_shared_frame_before_retry():
    runner, raw, _ = _make_runner([Image.new("RGB", (1920, 1080))], is_pc=True)
    cache = PipelineSession(runner=runner, request={"op": "run", "tasks": ["mail"]}).cache
    runner.device.set_invalidator(cache.invalidate)
    previous = cache.capture_fresh(runner)
    cache.preserve_once()
    raw.ensure_visible = lambda x, y: x != 150
    assert control_visible(runner.device, (110, 100))
    assert cache.snapshot is previous
    assert not control_visible(runner.device, (100, 100))
    assert cache.snapshot is None
    cache.begin_cycle()
    assert cache.capture_fresh(runner).frame_id > previous.frame_id
    assert not raw.taps


def test_frame_cache_shares_frame_preserves_metadata_and_invalidates_on_input(tmp_path):
    # 960x540 16:9 image gets normalized to 1280x720 with msa_content_height=540.
    img = Image.new("RGB", (960, 540), (30, 50, 70))
    runner, raw, _ = _make_runner([img])
    seen_heights = []
    branch_calls = []

    registry = build_base_registry()

    def check_branch(session, _ctx, argv, _params):
        session.cache.observe(session.runner)
        branch_calls.append(argv.node_name)
        seen_heights.append(upscaled_from(session.cache.snapshot.raw))
        return argv.node_name == "Branch_B"

    def do_tap(session, _ctx, _argv, _params):
        assert session.cache.snapshot is not None
        session.runner.device.tap(100, 100)
        # Tap must immediately invalidate FrameCache.
        assert session.cache.snapshot is None
        session.record_task("mail", "done", "tapped")
        return True

    registry.register_recognition("Test_Branch", check_branch)
    registry.register_action("Test_Tap", do_tap)

    _write_graph(
        tmp_path,
        "cache",
        {
            "Entry": {
                "recognition": {"type": "DirectHit"},
                "next": ["Branch_A", "Branch_B"],
                "rate_limit": 0,
                "timeout": 2000,
            },
            "Branch_A": {
                "recognition": {
                    "type": "Custom",
                    "param": {"custom_recognition": "Test_Branch"},
                },
                "pre_delay": 0,
                "post_delay": 0,
            },
            "Branch_B": {
                "recognition": {
                    "type": "Custom",
                    "param": {"custom_recognition": "Test_Branch"},
                },
                "action": {
                    "type": "Custom",
                    "param": {"custom_action": "Test_Tap"},
                },
                "pre_delay": 0,
                "post_delay": 0,
            },
        },
    )
    session = PipelineSession(runner=runner, request={"op": "run", "tasks": ["mail"]})
    ok, session = execute_graph(session, "Entry", {}, registry, pipeline_dir=tmp_path)
    assert ok
    assert branch_calls == ["Branch_A", "Branch_B"]
    assert raw.captures == 1
    assert runner.vision.reads == 1
    assert seen_heights == [540, 540]
    assert len(raw.taps) == 1
    assert session.terminal == ("done", "tapped")


def test_timeout_on_error_and_missing_terminal_status(tmp_path):
    registry = build_base_registry()
    registry.register_recognition("Never_Match", lambda *_args: None)

    _write_graph(
        tmp_path,
        "timeout",
        {
            "Growth_Start": {
                "recognition": {"type": "DirectHit"},
                "next": ["Wait_Node"],
                "rate_limit": 0,
                "timeout": 120,
                "on_error": ["On_Timeout"],
            },
            "Wait_Node": {
                "recognition": {
                    "type": "Custom",
                    "param": {"custom_recognition": "Never_Match"},
                }
            },
            "On_Timeout": {
                "recognition": {"type": "DirectHit"},
                "action": {
                    "type": "Custom",
                    "param": {
                        "custom_action": "MSA_RecordResult",
                        "custom_action_param": {"status": "manual", "message": "timeout"},
                    },
                },
            },
        },
    )
    runner, _, _ = _make_runner([View((1280, 720), [])])
    status = run_pipeline(
        runner, {"op": "growth"}, registry=registry, pipeline_dir=tmp_path
    )
    assert status == "manual"

    # Missing terminal status must return "failed" even when Tasker succeeds.
    _write_graph(
        tmp_path,
        "timeout",
        {
            "Growth_Start": {
                "recognition": {"type": "DirectHit"},
                "action": {
                    "type": "Custom",
                    "param": {"custom_action": "MSA_Noop"},
                },
            }
        },
    )
    status = run_pipeline(
        runner, {"op": "growth"}, registry=registry, pipeline_dir=tmp_path
    )
    assert status == "failed"


def test_subgraph_invocation_via_context_run_task(tmp_path):
    registry = build_base_registry()

    def outer_action(session, ctx, _argv, _params):
        _detail, sub = run_subgraph(session, ctx, "Sub_Entry")
        assert sub == {"status": "done", "message": "sub_ok", "node": "Sub_Entry"}
        session.record_task("growth", "done", "outer_ok")
        return True

    registry.register_action("Outer_Action", outer_action)

    _write_graph(
        tmp_path,
        "sub",
        {
            "Growth_Start": {
                "recognition": {"type": "DirectHit"},
                "action": {
                    "type": "Custom",
                    "param": {"custom_action": "Outer_Action"},
                },
            },
            "Sub_Entry": {
                "recognition": {"type": "DirectHit"},
                "action": {
                    "type": "Custom",
                    "param": {
                        "custom_action": "MSA_RecordResult",
                        "custom_action_param": {
                            "status": "done",
                            "message": "sub_ok",
                            "subgraph": True,
                        },
                    },
                },
            },
        },
    )
    runner, _, _ = _make_runner([View((1280, 720), [])])
    assert (
        run_pipeline(runner, {"op": "growth"}, registry=registry, pipeline_dir=tmp_path)
        == "done"
    )


def test_exception_capture_and_protocol_parity(tmp_path, capsys):
    registry = build_base_registry()

    def raise_manual(*_args):
        raise Manual("需要人工处理")

    def raise_f10(*_args):
        raise DeviceError("已按 F10，停止 PC 输入")

    registry.register_action("Raise_Manual", raise_manual)
    registry.register_action("Raise_F10", raise_f10)

    _write_graph(
        tmp_path,
        "errors",
        {
            "Growth_Start": {
                "recognition": {"type": "DirectHit"},
                "action": {
                    "type": "Custom",
                    "param": {"custom_action": "Raise_Manual"},
                },
            },
            "Practice_Lesson_Start": {
                "recognition": {"type": "DirectHit"},
                "action": {
                    "type": "Custom",
                    "param": {"custom_action": "Raise_F10"},
                },
            },
        },
    )
    runner, _, events = _make_runner([View((1280, 720), [])])
    assert (
        run_pipeline(runner, {"op": "growth"}, registry=registry, pipeline_dir=tmp_path)
        == "manual"
    )
    # growth emits "error" event on Manual, never leaks traceback to stderr.
    assert events[-1] == ("error", {"message": "需要人工处理"})
    assert "Traceback" not in capsys.readouterr().err

    # F10 DeviceError maps cleanly to Stopped.
    from msa.practice import Practice

    with pytest.raises(Stopped):
        run_pipeline(
            runner,
            {"op": "practice", "practice": Practice(), "intent": "lesson"},
            registry=registry,
            pipeline_dir=tmp_path,
        )


def test_thread_safe_request_stop(tmp_path):
    registry = build_base_registry()
    started = threading.Event()

    def spin_wait(*_args):
        started.set()
        time.sleep(0.02)

    registry.register_recognition("Spin_Wait", spin_wait)
    _write_graph(
        tmp_path,
        "cancel",
        {
            "Growth_Start": {
                "recognition": {"type": "DirectHit"},
                "next": ["Spin_Node"],
                "rate_limit": 0,
                "timeout": 10000,
            },
            "Spin_Node": {
                "recognition": {
                    "type": "Custom",
                    "param": {"custom_recognition": "Spin_Wait"},
                }
            },
        },
    )
    runner, _, _ = _make_runner([View((1280, 720), [])])
    session = PipelineSession(runner=runner, request={"op": "growth"})

    stopped_at = [0.0]

    def stop_soon():
        assert started.wait(timeout=6.0)
        stopped_at[0] = time.monotonic()
        request_stop()

    stopper = threading.Thread(target=stop_soon, daemon=True)
    stopper.start()
    ok, _ = execute_graph(session, "Growth_Start", {}, registry, pipeline_dir=tmp_path)
    finished_at = time.monotonic()
    stopper.join(timeout=2.0)
    assert not ok
    assert isinstance(session.error, Stopped)
    assert stopped_at[0] > 0
    assert finished_at - stopped_at[0] < 1.5


def test_worker_entry_and_callback_share_stop_exception():
    import runpy

    from msa.pipeline.context import Stopped as CallbackStopped

    worker = Path(__file__).resolve().parents[1] / "msa" / "__main__.py"
    assert runpy.run_path(str(worker))["Stopped"] is CallbackStopped


@pytest.mark.parametrize("mode", [
    "timeout", "missing_result", "missing_end", "success", "no_close", "manual", "failed", "close_error",
    "resources_only", "check_error", "no_check", "enter_only",
])
def test_each_task_and_queue_end_must_complete(tmp_path, mode, monkeypatch):
    from msa import energy_clock, leisure
    from msa.pipeline.actions import begin_task, finish_task

    registry = build_base_registry()

    def step(session, _ctx, argv, _params):
        task = "enter" if argv.node_name == "Enter_Done" else "mail"
        begin_task(session, task)
        if task == "enter" or mode not in ("missing_result", "timeout"):
            status = mode if task == "mail" and mode in {"manual", "failed"} else "done"
            finish_task(session, task, status, "ok")
        return True

    def node(action, *edges):
        return {
            "recognition": {"type": "DirectHit"},
            "action": {"type": "Custom", "param": {"custom_action": action}},
            "next": list(edges), "pre_delay": 0, "post_delay": 0,
        }

    registry.register_action("Probe_Step", step)
    registry.register_recognition("Probe_Wait", lambda *_: None)
    graph = {
        "Enter_Start": node("MSA_Noop", "Enter_Done"),
        "Enter_Done": node("Probe_Step", "Run_End"),
        "Mail_Start": node("Probe_Step", "Mail_Done"),
        "Mail_Done": node("MSA_Noop", "Run_End"),
        "Run_End": node("MSA_Noop" if mode == "missing_end" else "MSA_RunEnd"),
    }
    if mode == "timeout":
        graph["Mail_Start"].update(timeout=150, rate_limit=10)
        graph["Mail_Done"]["recognition"] = {
            "type": "Custom", "param": {"custom_recognition": "Probe_Wait"},
        }
    _write_graph(tmp_path, "queue", graph)
    runner, _, events = _make_runner([View((1280, 720), [])])
    closed = []
    summaries = []
    monkeypatch.setattr(energy_clock, "report", lambda _: summaries.append(("energy", len(closed))) or True)
    monkeypatch.setattr(leisure, "report", lambda _: summaries.append(("schedule", len(closed))) or mode != "check_error")

    def close():
        closed.append(True)
        if mode == "close_error":
            raise DeviceError("客户端未退出")

    runner.device.close_game = close
    tasks = ["enter"] if mode in ("resources_only", "enter_only") else ["enter", "mail"]
    outcome = run_pipeline(
        runner, {"op": "run", "tasks": tasks, "reportSchedule": mode not in ("no_check", "enter_only"),
                 "closeAfterRun": mode != "no_close"},
        registry=registry, root=tmp_path, pipeline_dir=tmp_path,
    )
    expected = {"success": "done", "no_close": "done", "manual": "manual", "close_error": "manual",
                "resources_only": "done", "no_check": "done", "enter_only": "done", "check_error": "manual"}
    assert outcome == expected.get(mode, "failed")
    checked = mode in ("success", "no_close", "close_error", "resources_only", "check_error")
    assert summaries == ([("energy", 0), ("schedule", 0)] if checked else [])
    assert any(kind == "task" and kw["task"] == "resources" for kind, kw in events) == checked
    if mode in ("success", "close_error", "resources_only", "no_check"):
        assert closed == [True]
        assert events[-1][1]["task"] == "exit"
        assert events[-1][1]["status"] == outcome
    else:
        assert not closed
    if mode in ("timeout", "missing_result"):
        assert events[-1][1]["task"] == "mail"
        assert events[-1][1]["status"] == "failed"


@pytest.mark.parametrize(("success", "answer"), [(False, "done"), (True, None), (None, "done")])
def test_subgraph_requires_native_success_and_business_result(success, answer):
    from types import SimpleNamespace

    runner, _, _ = _make_runner([View((1280, 720), [])])
    session = PipelineSession(runner=runner, request={"op": "growth"})
    session.subgraph_result = {"status": "outer"}

    def incomplete(*_args):
        if answer:
            session.subgraph_result["status"] = answer
        if success is not None:
            return SimpleNamespace(status=SimpleNamespace(succeeded=success))
        return None

    with pytest.raises(RuntimeError, match="Roam_Start"):
        run_subgraph(session, SimpleNamespace(run_task=incomplete), "Roam_Start")
    assert session.subgraph_result == {"status": "outer"}


def test_static_validator_and_platform_isolation():
    registry = build_default_registry()
    graph = load_pipeline_graph()
    assert validate_pipeline_graph(graph, registry) == []

    bad_graph = {
        "PC_Bad": {
            "recognition": {"type": "OCR"},
            "action": {"type": "Click"},
            "next": ["Android_Other", "Missing_Node"],
        },
        "Android_Other": {"recognition": {"type": "DirectHit"}},
    }
    errors = validate_pipeline_graph(bad_graph, registry)
    assert any("OCR" in e for e in errors)
    assert any("Click" in e for e in errors)
    assert any("PC 节点禁止跳转到安卓节点" in e for e in errors)
    assert any("Missing_Node" in e for e in errors)


@pytest.mark.parametrize("is_pc", [False, True])
@pytest.mark.parametrize("claim,check_sign", [(False, False), (False, True), (True, False)])
def test_all_selected_queues_keep_order_and_claim_scope(is_pc, claim, check_sign):
    from itertools import permutations

    from msa.pipeline.routes import TASK_DONE_NODES, TASK_ENTRY_NODES
    from msa.practice import Practice

    graph = load_pipeline_graph()
    runner, _, _ = _make_runner(
        [View((1280, 720), [])],
        is_pc=is_pc,
        serial="pc-cn-0123456789ab" if is_pc else "127.0.0.1:5555",
        options=TaskOptions(
            claim_mail=claim, claim_sign=claim, check_sign=check_sign, claim_estate=claim,
            claim_warrant=claim, claim_levels=claim,
        ),
    )
    choices = ["mail", "sign", "estate", "battle", "warrant"]
    commits = {
        "Mail_Claim", "Sign_ClaimEvent", "Estate_Claim", "Warrant_InspectAndClaim",
        "Warrant_BulkClaim", "Warrant_LevelRewards", "Roam_ClaimStep",
    }
    orders = (order for size in range(len(choices)+1) for order in permutations(choices, size))
    for order in orders:
        tasks = ["enter", *order]
        request = {"op": "run", "tasks": tasks}
        if "battle" in tasks:
            request.update(battle=Practice(mode="party", reward="auto"), intent="fight_auto")
        session = PipelineSession(runner=runner, request=request)
        entry, override = compile_request(session, graph)
        if not claim and not check_sign and "sign" in tasks:
            assert not any(n.startswith("Sign_") for n in reachable_nodes(graph, entry, override))
            tasks = [t for t in tasks if t != "sign"]
            if tasks == ["enter"]:
                assert session.queue == [] and entry == "Run_End"
                continue
        assert entry == "Enter_Start" and session.queue == tasks
        reached = reachable_nodes(graph, entry, override)
        assert {key for key, node in TASK_ENTRY_NODES.items() if node in reached} == set(tasks)
        targets = [TASK_ENTRY_NODES[name] for name in tasks[1:]] + ["Run_End"]
        for name, target in zip(tasks, targets, strict=True):
            assert override[TASK_DONE_NODES[name]]["next"] == [target]
        if not claim:
            assert not commits.intersection(reached)


@pytest.mark.parametrize("is_pc", [False, True])
def test_full_task_center_queue_honors_custom_order(is_pc):
    from msa.pipeline.routes import TASK_DONE_NODES, TASK_ENTRY_NODES
    from msa.practice import Practice

    runner, _, _ = _make_runner(
        [View((1280, 720), [])],
        is_pc=is_pc,
        serial="pc-cn-0123456789ab" if is_pc else "127.0.0.1:5555",
        options=TaskOptions(claim_warrant=True, claim_levels=True, claim_estate=True),
    )
    tasks = [
        "enter", "gift", "mail", "sign", "estate", "battle",
        "roam", "warrant", "coffee",
    ]
    request = {
        "op": "run",
        "tasks": tasks,
        "battle": Practice(mode="party", reward="auto", rounds=8),
        "intent": "fight_auto",
        "activities": {
            "gift": {"reserve": 1, "recipient": ""},
            "coffee": {"reserve": 0, "stage": "intro", "allowFirst": False},
        },
    }
    session = PipelineSession(runner=runner, request=request)
    graph = load_pipeline_graph()
    entry, override = compile_request(session, graph)
    assert session.queue == tasks
    reached = reachable_nodes(graph, entry, override)
    assert all(TASK_ENTRY_NODES[task] in reached for task in tasks)
    expected = [TASK_ENTRY_NODES[task] for task in tasks[1:]] + ["Run_End"]
    for task, target in zip(tasks, expected, strict=True):
        assert override[TASK_DONE_NODES[task]]["next"] == [target]


def test_platform_mismatch_rejected_and_check_mode_prunes_commits():
    runner, _, _ = _make_runner([View((1280, 720), [])], is_pc=False, serial="pc-cn-1")
    session = PipelineSession(runner=runner, request={"op": "growth"})
    with pytest.raises(Manual, match="PC 国服"):
        compile_request(session)

    # Verify check-mode reachability disconnects commit node.
    graph = {
        "Enter_Start": {"next": ["Enter_Done"]},
        "Enter_Done": {"next": ["Run_End"]},
        "Mail_Start": {"next": ["Mail_Read"]},
        "Mail_Read": {"next": ["Mail_Blocked", "Mail_Empty", "Mail_Available"]},
        "Mail_Blocked": {"next": ["Mail_Done"]},
        "Mail_Empty": {"next": ["Mail_Done"]},
        "Mail_Available": {"next": ["Mail_Commit"]},
        "Mail_Commit": {"next": ["Mail_Done"]},
        "Mail_Done": {"next": ["Run_End"]},
        "Run_End": {},
    }
    check_runner, _, _ = _make_runner(
        [View((1280, 720), [])], options=TaskOptions(claim_mail=False)
    )
    check_session = PipelineSession(
        runner=check_runner, request={"op": "run", "tasks": ["mail"]}
    )
    entry, override = compile_request(check_session, graph)
    reached = reachable_nodes(graph, entry, override)
    assert "Mail_Read" in reached
    assert "Mail_Commit" not in reached
