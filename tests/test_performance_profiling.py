"""Offline checks for the P0.2 stage timer and the P1.1 PC same-frame reuse."""

from PIL import Image
import pytest

from msa import combat, profiling
from msa.flow import Manual, Runner, TaskOptions
from msa.pipeline import handlers_enter, nav_common
from msa.pipeline.context import PipelineSession
from msa.practice import Practice
from msa.viewport import ScreenDevice
from msa.vision import Vision, View


@pytest.fixture(autouse=True)
def _profile_off():
    profiling.configure(enabled=False, output="")
    profiling.reset()
    yield
    profiling.configure(enabled=False, output="")
    profiling.reset()


def _stages():
    return profiling.snapshot()["stages"]


def test_profiling_aggregates_times_by_dimension_and_counts_events():
    assert profiling.snapshot() == {"stages": [], "counters": []}
    profiling.configure(enabled=True)
    with profiling.node("NodeA"):
        profiling.record("stage", 30.0, platform="PC", capture="ADB")
        profiling.record("stage", 10.0, platform="PC", capture="ADB")
        profiling.bump("fallback", platform="PC")
    profiling.record("stage", 5.0, platform="Android", capture="ADB")
    snapshot = profiling.snapshot()
    pc = next(s for s in snapshot["stages"] if s["dimensions"]["platform"] == "PC")
    android = next(s for s in snapshot["stages"] if s["dimensions"]["platform"] == "Android")
    assert pc["count"] == 2 and pc["total"] == 40.0
    assert pc["p50"] == 10.0 and pc["p95"] == 30.0 and pc["max"] == 30.0
    assert pc["dimensions"]["node"] == "NodeA" and pc["dimensions"]["capture"] == "ADB"
    assert android["count"] == 1 and android["dimensions"].get("node", "") == ""
    assert snapshot["counters"] == [
        {
            "name": "fallback",
            "dimensions": {"node": "NodeA", "platform": "PC"},
            "count": 1,
        }
    ]
    # Disabled again: nothing is recorded.
    before = profiling.snapshot()
    profiling.configure(enabled=False)
    profiling.record("stage", 99.0)
    profiling.bump("fallback")
    assert profiling.snapshot() == before


def test_vision_timer_counts_roi_reads_as_part_of_the_full_read_only():
    profiling.configure(enabled=True)
    vision = Vision.__new__(Vision)
    vision.pc = True
    vision._batch = None
    vision.provider = "auto"
    vision.fallback = ""
    vision._read_depth = 0
    seen = []

    def fake_read(image):
        vision.recognize("nested", object(), None)  # inside read: part of full
        return "view"

    vision._read = fake_read
    vision._recognize = lambda kind, params, data: seen.append(kind) or []

    assert vision.read(None) == "view"
    vision.recognize("direct", object(), None)  # outside read: partial
    assert seen == ["nested", "direct"]
    stages = {s["stage"]: s for s in _stages()}
    full, partial = stages["recognize.full"], stages["recognize.partial"]
    assert full["count"] == 1 and partial["count"] == 1
    assert full["dimensions"]["platform"] == "PC"
    assert full["dimensions"]["backend"] == "auto"
    assert vision._read_depth == 0


def test_screen_device_timing_names_actual_resample_and_input():
    profiling.configure(enabled=True)

    class Raw:
        is_pc = True

        def __init__(self):
            self.tapped = None

        def screenshot(self):
            return Image.new("RGB", (1920, 1080), (20, 30, 40))

        def tap(self, x, y):
            self.tapped = (x, y)

    raw = Raw()
    device = ScreenDevice(raw)
    assert device.screenshot().size == (1280, 720)
    assert device.screenshot(fast_pc=True).size == (1280, 720)
    device.tap(10, 20)
    assert raw.tapped == (15, 30)  # 1280x720 -> 1920x1080 input transform

    stages = _stages()
    captures = [s for s in stages if s["stage"] == "capture.raw"]
    assert captures and all(s["count"] == 2 for s in captures)
    assert {s["dimensions"]["capture"] for s in captures} == {"PC"}
    resamples = {
        s["dimensions"]["resample"]: s
        for s in stages
        if s["stage"] == "capture.normalize"
    }
    assert set(resamples) == {"LANCZOS", "INTER_AREA"}
    inputs = [s for s in stages if s["stage"] == "input"]
    assert inputs and inputs[0]["dimensions"]["action"] == "tap"
    assert inputs[0]["dimensions"]["platform"] == "PC"


class _CountingVision:
    """Minimal PC vision whose full read is instrumented like Vision.read."""

    pc = True
    backend = "fast"

    def __init__(self):
        self.per_frame = []
        self.view = View((1280, 720), [], pc=True)

    def read(self, image):
        self.per_frame[-1] += 1
        profiling.record("recognize.full", 0.01, platform="PC", backend="fast")
        return self.view

    def recognize(self, kind, params, data):
        return []


class _Device:
    is_pc = True

    def __init__(self, vision):
        self.vision = vision
        self.t = 0.0
        self.shots = 0

    def screenshot(self):
        self.shots += 1
        self.vision.per_frame.append(0)
        return Image.new("RGB", (1280, 720))

    def combat_action(self, *args):
        raise AssertionError("no input is authorized without a HUD")

    def wait(self, seconds=0):
        self.t += seconds + 0.02


def test_pc_combat_reuses_the_scan_view_and_reads_each_frame_at_most_once(monkeypatch):
    profiling.configure(enabled=True)
    vision = _CountingVision()
    device = _Device(vision)
    runner = Runner(
        device,
        vision,
        lambda *a, **k: None,
        device.wait,
        lambda: device.t,
        serial="test",
        options=TaskOptions(),
    )
    identified = []
    original = combat.identify
    monkeypatch.setattr(
        combat, "identify", lambda view: identified.append(view) or original(view)
    )
    with pytest.raises(Manual):
        combat.fight(runner, Practice(mode="basic"))

    assert device.shots > 20
    assert sum(vision.per_frame) == device.shots
    assert max(vision.per_frame) <= 1
    assert identified and all(view is vision.view for view in identified)

    snapshot = profiling.snapshot()
    counters = {c["name"]: c for c in snapshot["counters"]}
    assert counters["combat.recheck_branch"]["count"] > 0
    assert counters["combat.full_read_reused"]["count"] == counters["combat.recheck_branch"]["count"]
    reads = [s for s in snapshot["stages"] if s["stage"] == "combat.full_reads_per_frame"]
    assert reads and all(s["max"] == 1 for s in reads)
    assert any(s["stage"] == "wait.idle" and s["count"] > 0 for s in snapshot["stages"])


class _NavDevice:
    is_pc = False
    enhanced_capture = True

    def __init__(self, frames):
        self.frames = list(frames)
        self.captures = 0
        self.taps = []

    def screenshot(self):
        self.captures += 1
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    def tap(self, x, y):
        self.taps.append((x, y))


class _NavVision:
    backend = "fast"
    templates = {}
    edges = {}

    def __init__(self):
        self.reads = 0

    def read(self, image):
        self.reads += 1
        return View((1280, 720), [])


def _nav_session():
    clock = {"now": 0.0}
    raw = _NavDevice([Image.new("RGB", (1280, 720), (10, 20, 30))])
    vision = _NavVision()
    runner = Runner(
        ScreenDevice(raw),
        vision,
        lambda *a, **k: None,
        lambda seconds=0: clock.__setitem__("now", clock["now"] + seconds),
        lambda: clock["now"],
        serial="test",
    )
    session = PipelineSession(runner=runner, request={"op": "run"})
    runner.device.set_invalidator(session.cache.invalidate)
    session.scratch.update(
        {
            "nav.arrival": "menu",
            "nav.wait_scenes": {"home"},
            "nav.deadline": 5.0,
        }
    )
    return session, raw, vision


def test_nav_probe_frame_is_read_once_and_then_invalidated_by_input():
    session, raw, vision = _nav_session()
    assert handlers_enter._nav_wait_step(session, "nav.") is True
    # One observation at entry, one fresh probe frame from wait_for_arrival.
    assert raw.captures == 2 and vision.reads == 1
    assert session.cache.snapshot is not None
    session.cache.begin_cycle()
    view, state = session.cache.observe(session.runner)
    assert raw.captures == 2 and vision.reads == 2
    assert view.size == (1280, 720) and state.key == "unknown"
    # The next cycle asks for a fresh observation again.
    session.cache.begin_cycle()
    assert session.cache.snapshot is None
    session.cache.observe(session.runner)
    assert raw.captures == 3
    # An input invalidates immediately; the following observation re-captures.
    session.runner.device.tap(100, 100)
    assert session.cache.snapshot is None
    session.cache.observe(session.runner)
    assert raw.captures == 4 and len(raw.taps) == 1


def test_nav_empty_probe_or_failed_capture_leaves_no_frame_to_reuse(monkeypatch):
    with monkeypatch.context() as patch:
        session, raw, vision = _nav_session()
        patch.setattr(nav_common, "wait_for_arrival", lambda *a, **k: None)
        assert handlers_enter._nav_wait_step(session, "nav.") is True
        assert session.cache.snapshot is None
        session.cache.begin_cycle()
        session.cache.observe(session.runner)
        assert raw.captures == 2  # entry observation + fresh observation

    session, raw, vision = _nav_session()
    calls = {"n": 0}
    original = raw.screenshot

    def flaky():
        calls["n"] += 1
        if calls["n"] == 2:
            from msa.adb import FocusLost

            raise FocusLost("simulated focus loss")
        return original()

    raw.screenshot = flaky
    with pytest.raises(Exception):
        handlers_enter._nav_wait_step(session, "nav.")
    assert session.cache.snapshot is None
