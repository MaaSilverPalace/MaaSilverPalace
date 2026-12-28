"""Local diagnostic artifacts from the real pipeline callbacks, using only offline frames."""

import json
from types import SimpleNamespace

import pytest
from PIL import Image

from msa import failure_trace
from msa.adb import DeviceError
from msa.flow import Manual
from msa.pipeline import Stopped, run_pipeline
from msa.pipeline.runtime import _check_resources, build_base_registry
from msa.ui_stability import stable_pair
from msa.vision import Hit, View, Vision
from tests.pipeline_daily_replay import hit, mail_view
from tests.test_pipeline_runtime import _make_runner, _write_graph


def image(i=1):
    return Image.new("RGB", (1280, 720), (i, 75, 120))


def run(tmp_path, runner, action):
    registry = build_base_registry()
    registry.register_action("CheckPage", action)
    _write_graph(
        tmp_path,
        "trace",
        {
            "Growth_Start": {
                "recognition": {"type": "DirectHit"},
                "action": {"type": "Custom", "param": {"custom_action": "CheckPage"}},
                "pre_delay": 0,
                "post_delay": 0,
            }
        },
    )
    return run_pipeline(
        runner,
        {"op": "growth"},
        root=tmp_path,
        registry=registry,
        pipeline_dir=tmp_path,
    )


def evidence(root):
    return [
        json.loads(f.read_text(encoding="utf-8"))
        for f in (root / "failures").glob("*/recognition.json")
    ]


@pytest.mark.parametrize("pc", [True, False])
def test_failure_records_pre_input_and_latest_reads_no_extra_capture(tmp_path, pc):
    pages = [mail_view(pc=pc) for _ in range(6)]
    for p in pages:
        p.hits += [hit("UID 123456789", 300, 60), hit("token=secret-value", 490, 60),
                   hit("信件正文", 350, 300)]
    runner, device, events = _make_runner(
        [image(i) for i in range(1, 7)],
        is_pc=pc,
        views=pages,
        serial=("pc-cn-" if pc else "") + "never-store-device",
    )

    def fail(session, *_):
        # Cache hits must not count as new samples or replace the failing frame.
        session.cache.observe(runner)
        session.cache.observe(runner)
        runner.device.tap(80, 115)
        stable_pair(
            runner.wait,
            lambda i: runner.observe() and None,
            lambda *_: False,
            attempts=5,
        )
        raise Manual("按钮未稳定 token=private-value")

    assert run(tmp_path, runner, fail) == "manual"
    assert device.captures == 6 and device.taps == [(80, 115)]
    (report,) = evidence(tmp_path)
    assert report["task"] == "growth" and report["node"] == "Growth_Start"
    assert report["platform"] == ("PC" if pc else "Android")
    assert report["status"] == "manual" and "按钮未稳定" in report["reason"]
    assert any(i["kind"] == "timeout" for i in report["events"])
    assert [f["frame"] for f in report["frames"]] == [1, 4, 5, 6]
    assert [f["before_input"] for f in report["frames"]] == [True, False, False, False]
    (directory,) = (tmp_path / "failures").iterdir()
    for f in report["frames"]:
        assert f["scene"] == "mailbox"
        assert any(h["score"] >= 0.9 and len(h["box"]) == 4 for h in f["hits"])
        with Image.open(directory / f["image"]) as saved:
            assert saved.getpixel((40, 640))[0] == f["frame"]
            for point in ((300, 60), (490, 60), (350, 300), (1210, 702)):
                assert saved.getpixel(point) == (0, 0, 0)
    assert all(
        s not in str(report)
        for s in ("123456789", "private-value", "secret-value", "never-store-device", "信件正文")
    )
    assert any(directory.name in f["message"] for k, f in events if k == "log")
    assert events[-1][0] == "error"


@pytest.mark.parametrize("cancel", [False, True])
def test_stop_and_success_write_nothing(tmp_path, cancel):
    runner, device, _ = _make_runner([image()])

    def check(session, *_):
        runner.observe()
        if cancel:
            raise DeviceError("已按 F10，停止 PC 输入")
        session.record_task("growth", "done", "ok")

    if cancel:
        with pytest.raises(Stopped):
            run(tmp_path, runner, check)
    else:
        assert run(tmp_path, runner, check) == "done"
    assert device.captures == 1 and not (tmp_path / "failures").exists()


def test_write_failure_preserves_reason_and_never_retries_input(tmp_path):
    runner, device, events = _make_runner([image()])
    (tmp_path / "failures").write_text("occupied", encoding="utf-8")

    def check(*_):
        runner.observe()
        runner.device.tap(170, 230)
        raise Manual("未核对回执")

    assert run(tmp_path, runner, check) == "manual"
    assert device.captures == 1 and device.taps == [(170, 230)]
    assert events[-1] == ("error", {"message": "未核对回执"})


def test_sensitive_page_omits_image_and_ocr_even_in_direct_vision_read(tmp_path):
    runner, _, _ = _make_runner([image()])
    trace = failure_trace.FailureTrace(runner, tmp_path, "run")
    vision = Vision.__new__(Vision)
    vision._read = lambda im: View(im.size, [Hit("输入验证码", (40, 50, 120, 30))])
    with failure_trace.recording(trace):
        vision.read(image())
        failure_trace.fail("manual", "等待登录")
    (report,) = evidence(tmp_path)
    (frame,) = report["frames"]
    assert frame["omitted"] == "受保护页面"
    assert "hits" not in frame and not list((tmp_path / "failures").glob("*/*.png"))


@pytest.mark.parametrize("pc", [False, True])
@pytest.mark.parametrize("mode", ["adaptive", "party"])
def test_battle_hud_keeps_counts_without_forcing_a_full_read(tmp_path, monkeypatch, pc, mode):
    from msa import combat, roles
    from msa.viewport import PCFrame

    runner, device, _ = _make_runner([image().resize((1920, 1080))], is_pc=pc)
    runner.device.bound = PCFrame.viewport
    runner.battle_total = 10
    trace = failure_trace.FailureTrace(runner, tmp_path, "run")
    progress = SimpleNamespace(pc=pc, weekly=False, kills=2)
    rotation = combat.Rotation(mode)
    rotation.choose(combat.Controls(roles.DETECTIVE, pc=pc), 0, 42)
    inputs = SimpleNamespace(next_frame=0, rotation=rotation)
    monkeypatch.setattr(combat, "scan", lambda *_a, **_k: combat.Hud(3, seconds=41))
    with failure_trace.recording(trace):
        frame = combat._capture_battle_frame(runner, progress, inputs)
        if pc:
            assert isinstance(frame.image, PCFrame) and frame.image._full is None
        assert not (tmp_path / "failures").exists()
        failure_trace.fail("manual", "战斗进度未变化", task="battle")
    assert device.captures == 1 and runner.vision.reads == 0
    (report,) = evidence(tmp_path)
    (saved,) = report["frames"]
    assert saved["hud"] == {"kills": 3, "total": 10, "seconds": 41}
    assert saved["scene"] == "battle_hud"
    with Image.open(next((tmp_path / "failures").glob("*/frame-1.png"))) as picture:
        assert picture.size == (1280, 720) and picture.getpixel((1200, 702)) == (0, 0, 0)


def test_task_boundaries_deduplication_and_retention(tmp_path, monkeypatch):
    monkeypatch.setattr(failure_trace, "KEEP_FAILURES", 2)
    runner, _, _ = _make_runner([image()])
    other = tmp_path / "failures" / "unrelated"
    other.mkdir(parents=True)
    trace = failure_trace.FailureTrace(runner, tmp_path, "run")
    with failure_trace.recording(trace):
        for task in ("enter", "coffee", "gift"):
            failure_trace.begin(task, task)
            failure_trace.observed(image(), mail_view())
            failure_trace.fail("manual", "缺少按钮")
            failure_trace.observed(image(), View((1280, 720), []))
            failure_trace.fail("manual", "已返回主界面")
    reports = evidence(tmp_path)
    assert other.is_dir() and {r["task"] for r in reports} == {"coffee", "gift"}
    assert all(
        len(r["frames"]) == 1 and r["frames"][0]["scene"] == "mailbox" for r in reports
    )
    assert all(r["reason"] == "缺少按钮" for r in reports)


def test_resource_failures_are_saved_before_the_other_page_opens(tmp_path, monkeypatch):
    runner, device, _ = _make_runner([image(1), image(2)])
    trace = failure_trace.FailureTrace(runner, tmp_path, "run")

    def missing(r):
        r.observe()
        return False

    monkeypatch.setattr("msa.energy_clock.report", missing)
    monkeypatch.setattr("msa.leisure.report", missing)
    with failure_trace.recording(trace):
        assert _check_resources(runner) == "manual"
    reports = evidence(tmp_path)
    assert device.captures == 2 and {r["node"] for r in reports} == {
        "leisure",
        "energy_clock",
    }
    assert all(r["task"] == "resources" and len(r["frames"]) == 1 for r in reports)


def test_queue_saves_failing_page_then_stops_until_a_new_request(tmp_path, monkeypatch):
    from msa.pipeline.actions import begin_task

    runner, device, _ = _make_runner(
        [image(1), image(2), image(3)],
        views=[mail_view(), View((1280, 720), []), View((1280, 720), [])],
    )

    def execute(session, entry, *args, **kwargs):
        if "mail" not in session.queue:
            begin_task(session, "estate")
            runner.observe()
            session.capture_error(DeviceError("读取地产页面失败"))
        else:
            begin_task(session, "mail")
            runner.observe()
            session.capture_error(Manual("未能确认附件状态"))
        return False, session

    monkeypatch.setattr("msa.pipeline.runtime.execute_graph", execute)
    monkeypatch.setattr(runner, "_daily_handoff", lambda: pytest.fail("unexpected handoff"))
    assert run_pipeline(runner, {"op": "run", "tasks": ["mail", "estate"]}, root=tmp_path) == "manual"
    (report,) = evidence(tmp_path)
    assert report["task"] == "mail" and report["frames"][0]["scene"] == "mailbox"
    assert device.captures == 1 and not device.taps
    assert run_pipeline(runner, {"op": "run", "tasks": ["estate"]}, root=tmp_path) == "failed"
    reports = evidence(tmp_path)
    assert {(r["task"], r["status"]) for r in reports} == {
        ("mail", "manual"), ("estate", "failed")
    }
    assert len(reports) == 2 and all(len(r["frames"]) == 1 for r in reports)
    assert device.captures == 2 and not device.taps
