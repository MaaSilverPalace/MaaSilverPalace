"""Regression tests for process lifecycle, DPI awareness, locks, and pipeline safety."""

from __future__ import annotations

import ctypes as ct
import io
import json
import os
import threading
from ctypes import wintypes as wt
from pathlib import Path
from types import SimpleNamespace

import pytest
from maa.controller import CustomController
from maa.custom_action import CustomAction
from maa.resource import Resource
from maa.tasker import Tasker

from msa import __main__ as worker_main
from msa.adb import DeviceError
from msa.flow import Manual, Runner
from msa.ledger import exclusive
from msa.pc_window import Channel, Desktop
from msa.pipeline.context import FrameCache, PipelineSession, Stopped
from msa.states import State
from msa.vision import View


def test_frame_cache_store_observed_miss_captures_fresh_instead_of_reading_view():
    reads = []
    captures = 0

    class FakeDevice:
        current = None

        def screenshot(self):
            nonlocal captures
            captures += 1
            return f"raw-frame-{captures}"

    class FakeVision:
        def read(self, image):
            assert not isinstance(image, View), "View must never be passed to vision.read()"
            reads.append(image)
            return View((1280, 720), [])

    runner = Runner(FakeDevice(), FakeVision(), lambda *a, **k: None)
    runner.task = "mail"
    cache = FrameCache()
    initial = View((1280, 720), [])
    cache.store_observed(runner, initial, State("home", "主界面"), preserve_once=True)

    # Matching key hits the cached view with zero captures.
    v1, _ = cache.observe(runner, report=False)
    assert v1 is initial and captures == 0 and not reads

    # Changing task invalidates key match; must capture fresh instead of reading `View`.
    runner.task = "sign"
    v2, _ = cache.observe(runner, report=False)
    assert v2 is not initial and captures == 1 and reads == ["raw-frame-1"]


def test_pipeline_session_capture_error_preserves_stopped_under_concurrency():
    runner = Runner(SimpleNamespace(is_pc=False), SimpleNamespace(), lambda *a, **k: None)
    session = PipelineSession(runner=runner, request={"op": "run"})

    barrier = threading.Barrier(2)

    def send_stop():
        barrier.wait()
        for _ in range(200):
            session.capture_error(Stopped())

    def send_manual():
        barrier.wait()
        for _ in range(200):
            session.capture_error(Manual("普通中断"))

    t1 = threading.Thread(target=send_stop)
    t2 = threading.Thread(target=send_manual)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert isinstance(session.error, Stopped)


def test_exclusive_converts_open_permission_error_to_manual(monkeypatch, tmp_path):
    original_open = Path.open

    def locked_open(self, *args, **kwargs):
        if self.name == "actions.lock":
            raise PermissionError(13, "file in use")
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", locked_open)
    with pytest.raises(Manual, match="另一窗口"), exclusive(tmp_path, busy="另一窗口正在写入"):
        pass


def test_channel_hold_releases_remaining_keys_when_first_key_up_fails():
    released = []

    class FakeJob:
        def __init__(self, *, fail=False):
            self.succeeded = True
            self._fail = fail

        def wait(self):
            if self._fail:
                raise RuntimeError("key_up failed")
            return self

    class FakeIO:
        def post_key_down(self, key):
            return FakeJob()

        def post_key_up(self, key):
            released.append(key)
            # First key released (reversed) raises; second key must still be released.
            return FakeJob(fail=(key == 0x0D))

    channel = Channel.__new__(Channel)
    channel.io = FakeIO()
    channel.guard = lambda point=None: None
    channel.pause = lambda ms: None

    with pytest.raises(DeviceError, match="释放失败"):
        channel.hold([0x12, 0x0D], 50)
    assert released == [0x0D, 0x12]


def test_daily_handoff_propagates_f10_stop_signal():
    class FakeDevice:
        def screenshot(self):
            raise DeviceError("已按 F10，停止 PC 输入")

    runner = Runner(FakeDevice(), SimpleNamespace(), lambda *a, **k: None)
    runner.task = "mail"
    runner.last_state = State("mailbox", "邮箱", "ready")

    with pytest.raises(DeviceError, match="F10"):
        runner._daily_handoff()


def test_main_starts_parent_watcher_for_all_pipe_ops_and_clears_cache(monkeypatch):
    started_targets = []
    cleared = []

    class FakeThread:
        def __init__(self, *, target, daemon=False):
            self.target = target
            self.daemon = daemon

        def start(self):
            started_targets.append(self.target.__name__)

    monkeypatch.setenv("MSA_PIPE", "1")
    monkeypatch.setattr(worker_main.threading, "Thread", FakeThread)
    monkeypatch.setattr(worker_main, "handle", lambda data: "done")
    monkeypatch.setattr(worker_main, "clear_engine_cache", lambda: cleared.append(True))
    monkeypatch.setattr(worker_main.sys, "stdin", io.StringIO(json.dumps({"op": "players"}) + "\n"))
    output = io.StringIO()
    monkeypatch.setattr(worker_main.sys, "stdout", output)
    monkeypatch.setattr(worker_main.sys.stdin, "reconfigure", lambda **kw: None, raising=False)
    monkeypatch.setattr(worker_main.sys.stdout, "reconfigure", lambda **kw: None, raising=False)
    worker_main.cancel.clear()
    try:
        code = worker_main.main()
    finally:
        worker_main.cancel.clear()

    assert code == 0
    assert "watch_parent" in started_targets
    assert cleared == [True]
    assert json.loads(output.getvalue().strip()) == {"event": "end", "status": "done"}


@pytest.mark.skipif(os.name != "nt", reason="Windows-only DPI awareness check")
def test_desktop_dpi_awareness_applies_on_maa_callback_thread():
    desktop = Desktop()
    observed = []

    class DummyController(CustomController):
        def connect(self) -> bool:
            return True

        def request_uuid(self) -> str:
            return "dpi-test"

        def screencap(self):
            return None

    class CheckDpiAction(CustomAction):
        def run(self, context, argv):
            u = desktop.u
            u.GetThreadDpiAwarenessContext.restype = wt.HANDLE
            u.GetAwarenessFromDpiAwarenessContext.argtypes = [wt.HANDLE]
            u.GetAwarenessFromDpiAwarenessContext.restype = ct.c_int
            observed.append(
                u.GetAwarenessFromDpiAwarenessContext(u.GetThreadDpiAwarenessContext())
            )
            return CustomAction.RunResult(success=True)

    res = Resource()
    res.register_custom_action("CheckDpi", CheckDpiAction())
    ctrl = DummyController()
    assert ctrl.post_connection().wait().succeeded
    tasker = Tasker()
    assert tasker.bind(res, ctrl)
    tasker.post_task(
        "Start",
        {
            "Start": {
                "recognition": "DirectHit",
                "action": {"type": "Custom", "param": {"custom_action": "CheckDpi"}},
            }
        },
    ).wait()
    assert observed == [2]
