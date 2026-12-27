"""Offline tests for vision execution providers, template pruning, BGR reuse, and ADB socket shell."""

from __future__ import annotations

import socket
import struct
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from msa import adb, screens
from msa.adb import Android, DeviceError, _adb_socket_shell
from msa.viewport import ScreenDevice, StaleFrame
from msa.vision import (
    ICONS,
    SCENE_TEMPLATES,
    Hit,
    View,
    Vision,
    _load_resource,
    _provider_candidates,
    as_bgr,
)


def _fake_resource(
    succeed_on: set[str],
    *,
    fail_setter: set[str] = frozenset(),
    raise_on: set[str] = frozenset(),
):
    calls: list[str] = []

    class FakeResource:
        def __init__(self):
            self.selected = ""

        def _pick(self, name):
            calls.append(f"set:{name}")
            if name in raise_on:
                raise RuntimeError(f"{name} boom")
            if name in fail_setter:
                return False
            self.selected = name
            return True

        def use_auto_ep(self):
            return self._pick("auto")

        def use_directml(self):
            return self._pick("directml")

        def use_cpu(self):
            return self._pick("cpu")

        def post_bundle(self, _path):
            calls.append(f"bundle:{self.selected}")
            ok = self.selected in succeed_on
            return SimpleNamespace(wait=lambda: SimpleNamespace(succeeded=ok))

    return FakeResource, calls


def test_provider_selection_and_cpu_fallback(monkeypatch):
    monkeypatch.delenv("MSA_VISION_EP", raising=False)
    assert [name for name, _ in _provider_candidates("cpu")] == ["cpu"]
    assert [name for name, _ in _provider_candidates("directml")] == ["directml", "cpu"]

    factory, calls = _fake_resource({"auto"})
    _, chosen = _load_resource(factory, Path("dummy"), "auto")
    assert chosen == "auto"
    assert calls == ["set:auto", "bundle:auto"]

    factory, calls = _fake_resource(
        {"cpu"}, fail_setter={"auto"}, raise_on={"directml"}
    )
    _, chosen = _load_resource(factory, Path("dummy"), "auto")
    assert chosen == "cpu"
    assert "bundle:cpu" in calls

    factory, calls = _fake_resource({"cpu"})
    _, chosen = _load_resource(factory, Path("dummy"), "directml")
    assert chosen == "cpu"
    assert calls == ["set:directml", "bundle:directml", "set:cpu", "bundle:cpu"]

    factory, _ = _fake_resource(set())
    with pytest.raises(RuntimeError, match="OCR 模型加载失败"):
        _load_resource(factory, Path("dummy"), "cpu")


def test_as_bgr_reuses_valid_cached_buffer_and_handles_modes():
    bgr = np.zeros((4, 6, 3), dtype=np.uint8)
    bgr[1, 2] = (10, 20, 30)  # B=10, G=20, R=30
    frame = Image.fromarray(bgr[:, :, ::-1], "RGB")
    frame.info["msa_bgr"] = bgr
    out = as_bgr(frame)
    assert out is bgr

    # Invalid shape or non-contiguous cache must not be reused blindly.
    frame.info["msa_bgr"] = bgr[:, :, ::-1]  # non-contiguous
    rebuilt = as_bgr(frame)
    assert rebuilt is not bgr
    assert rebuilt.flags.c_contiguous
    assert tuple(rebuilt[1, 2]) == (10, 20, 30)

    rgba = Image.new("RGBA", (3, 2), (30, 20, 10, 255))
    converted = as_bgr(rgba)
    assert converted.shape == (2, 3, 3)
    assert tuple(converted[0, 0]) == (10, 20, 30)


def test_scene_and_guard_follow_same_frame_enrichment():
    box = (625, 186, 30, 16)
    frame = View((1280, 720), [Hit("获得道具", box)])
    assert frame.scene == "reward" and not frame.guard
    frame.hits[0] = Hit("用户协议与隐私政策", box)
    assert frame.scene == "manual" and frame.guard
    frame.hits[0] = Hit("获得道具", box)
    assert not frame.guard and frame.scene == "reward"
    frame.transition = True
    assert frame.scene == "world_loading"
    frame.dark = True
    assert frame.scene == "black"


def test_live_benchmark_excludes_warmup_and_stops_on_focus_loss(monkeypatch):
    from tools import benchmark_vision as bench

    monkeypatch.setattr(adb, "adb_path", lambda: "unused")
    device = Android("test")
    monkeypatch.setattr(bench, "Android", lambda serial: device)
    monkeypatch.setattr(device, "info", lambda: {"foreground": True})
    frame = Image.new("RGB", (1280, 720))
    monkeypatch.setattr(adb, "connect_mumu", lambda *a: lambda: frame)
    monkeypatch.setattr(
        adb, "execute", lambda *a, **kw: pytest.fail("unexpected ADB input")
    )
    focus = iter([True] * 10 + [True, False])
    monkeypatch.setattr(device, "foreground", lambda: next(focus))
    reads = []

    def read(image):
        reads.append(image)
        return View(image.size, [], dark=True)

    vision = SimpleNamespace(read=read)
    result = bench.live(vision, "test", 2)
    assert len(reads) == 5
    assert result["states"] == {"black": 2}
    assert all(
        result[k]["frames"] == 2 for k in ("capture", "recognition", "end_to_end")
    )
    with pytest.raises(adb.FocusLost):
        bench.live(vision, "test", 1)
    assert len(reads) == 5


def test_scene_templates_only_reference_known_icons():
    for scene, allowed in SCENE_TEMPLATES.items():
        assert allowed <= set(ICONS), f"Unknown icon in SCENE_TEMPLATES[{scene!r}]"


def test_roi_uses_original_coordinates_and_falls_back_on_same_frame():
    from maa.pipeline import JOCR, JRecognitionType

    v = Vision.__new__(Vision)
    v.provider = "auto"
    v.fallback = ""
    pixels = np.arange(20 * 40 * 3, dtype=np.uint8).reshape(20, 40, 3)
    requests = []

    def batch(data, **kwargs):
        requests.append(data)
        raise RuntimeError("simulated device loss")

    def original(kind, params, data):
        requests.append(data)
        assert kind == JRecognitionType.OCR and params.only_rec
        assert not any(params.roi) and data.flags.c_contiguous
        return [SimpleNamespace(box=[0, 0, 5, 6])]

    v._batch = SimpleNamespace(read=batch)
    v._maa = original
    params = JOCR(roi=(10, 8, 5, 6), only_rec=True)
    hits = v.recognize(JRecognitionType.OCR, params, pixels)
    assert hits[0].box == [10, 8, 5, 6]
    assert requests[0] is requests[1] and np.array_equal(
        requests[0], pixels[8:14, 10:15]
    )
    assert params.roi == (10, 8, 5, 6)
    assert v.backend == "auto" and v.fallback == "RuntimeError"
    pixels.fill(0)
    v.recognize(JRecognitionType.OCR, params, pixels)
    assert len(requests) == 3 and not requests[-1].any()


def test_single_line_recognition_keeps_one_separate_tasker():
    from maa.pipeline import JOCR, JRecognitionType

    v = Vision.__new__(Vision)
    v.provider = "auto"
    v._batch = v._line_engine = None
    events = []

    def fake_tasker(name):
        def post(kind, params, data):
            events.append(name)
            rec = SimpleNamespace(filtered_results=[])
            result = SimpleNamespace(nodes=[SimpleNamespace(recognition=rec)])
            return SimpleNamespace(wait=lambda: SimpleNamespace(get=lambda: result))

        return SimpleNamespace(
            post_recognition=post, clear_cache=lambda: events.append("clear")
        )

    def engine(provider):
        events.append("initialize")
        return fake_tasker("line"), object(), provider

    v.tasker = fake_tasker("full")
    v._engine = engine
    for single in (False, True, False, True):
        v.recognize(
            JRecognitionType.OCR, JOCR(only_rec=single), np.zeros((10, 20, 3), np.uint8)
        )
    assert events == [
        "full",
        "clear",
        "initialize",
        "line",
        "clear",
        "full",
        "clear",
        "line",
        "clear",
    ]


def test_fast_read_is_optional_and_does_not_guess_on_ambiguous_icons():
    batch = pytest.importorskip("msa.batch_ocr", exc_type=ImportError)
    rng = np.random.default_rng(1)
    data = rng.integers(0, 256, size=(64, 96, 3), dtype=np.uint8)
    tpl = data[10:26, 20:36].copy()
    assert batch.BatchOCR.match(data, tpl, 0.92)[0].box == [20, 10, 16, 16]
    data[30:46, 50:66] = tpl
    assert batch.BatchOCR.match(data, tpl, 0.92) is None
    assert batch.BatchOCR.match(data[:10], tpl, 0.92) is None
    assert batch.BatchOCR.match(np.zeros_like(data), tpl, 0.92) == []
    assert (
        batch.BatchOCR.__new__(batch.BatchOCR).read(data, line=False, threshold=0.5)
        is None
    )


@pytest.mark.parametrize(
    "size, expected",
    [
        ((160, 24), (1, 320)),
        ((194, 28), (1, 800)),
        ((400, 24), (1, 800)),
        ((401, 24), None),
    ],
)
def test_single_line_uses_smallest_fitting_graph_or_falls_back(size, expected):
    batch = pytest.importorskip("msa.batch_ocr", exc_type=ImportError)
    reader = batch.BatchOCR.__new__(batch.BatchOCR)
    calls = []

    def lines(data, boxes, count, width, threshold):
        calls.append((count, width))
        assert boxes == [(0, 0, *size)] and threshold == 0.87
        yield "single"

    reader._lines = lines
    w, h = size
    results = reader.read(np.zeros((h, w, 3), np.uint8), line=True, threshold=0.87)
    assert calls == ([expected] if expected else [])
    assert results == (["single"] if expected else None)


def test_full_page_uses_static_batches_and_decodes_only_real_boxes(monkeypatch, tmp_path):
    batch = pytest.importorskip("msa.batch_ocr", exc_type=ImportError)
    calls = []

    def session(model, shape):
        def run(outputs, inputs):
            pixels = inputs["x"]
            assert pixels.shape == shape
            # Black crops normalize to -1, unused slots stay zero.
            calls.append((shape[0], shape[3], np.count_nonzero(pixels[:, 0, 0, 0])))
            return np.ones((shape[0], 1)), np.ones((shape[0], 1), dtype=np.int64)

        return SimpleNamespace(run=run)

    monkeypatch.setattr(batch.ort, "get_available_providers", lambda: ["DmlExecutionProvider"])
    monkeypatch.setattr(batch.onnx, "load", lambda path: None)
    monkeypatch.setattr(batch, "_recognizer", lambda path, size: None)
    monkeypatch.setattr(batch, "_session", session)
    (tmp_path / "keys.txt").write_text("X", encoding="utf8")
    reader = batch.BatchOCR(tmp_path)
    assert set(reader.sessions) == {(1, 320), (3, 320), (1, 800)}
    boxes = [(i * 200, 0, w, 24) for i, w in enumerate((160, 180, 100, 161, 80, 120))]
    reader._detect = lambda data: boxes
    hits = reader.read(np.zeros((720, 1280, 3), np.uint8), line=False, threshold=0.5)
    assert sorted(calls) == [(1, 800, 1), (1, 800, 1), (3, 320, 1), (3, 320, 3)]
    assert [tuple(hit.box) for hit in hits] == boxes
    boxes.append((0, 80, 401, 24))
    calls.clear()
    assert reader.read(np.zeros((720, 1280, 3), np.uint8), line=False, threshold=0.5) is None
    assert not calls


def test_batch_decode_keeps_repeated_digits_separated_by_ctc_blank():
    batch = pytest.importorskip("msa.batch_ocr", exc_type=ImportError)
    keys = ["", "1", "0"]
    ids = np.array([1, 1, 0, 1, 2, 2, 0])
    scores = np.array([0.97, 0.01, 0.0, 0.99, 0.95, 0.1, 0.0])
    text, score = batch._decode(ids, scores, keys)
    assert text == "110" and score == pytest.approx(0.97)
    assert batch._decode(ids * 0, scores, keys) == ("", 0)


@pytest.mark.parametrize("pc", [False, True])
def test_dark_and_transition_frames_retain_platform(monkeypatch, pc):
    v = Vision.__new__(Vision)
    v.pc = pc
    black = v.read(Image.new("RGB", (1280, 720)))
    assert black.pc is pc and black.dark
    monkeypatch.setattr("msa.vision.transition_card", lambda image: True)
    card = v.read(Image.new("RGB", (1280, 720), "grey"))
    assert card.pc is pc and card.transition


@pytest.mark.parametrize("label,valid", [("消耗:·30", True), ("消耗：130", False)])
def test_stage_price_crop_must_match_whole_number(monkeypatch, label, valid):
    v = Vision.__new__(Vision)
    v.templates = v.edges = v.menu_icons = {}
    v.mail_parts = []
    v.daylight_menu = lambda *args: None
    monkeypatch.setattr(screens, "stage_name", lambda view: "测试历练")

    def recognize(kind, params, data):
        if getattr(params, "only_rec", False):
            return [Hit("30", (1067, 606, 27, 24))]
        return [
            Hit(label, (1009, 607, 60, 20), .91),
            Hit("敌方情报", (866, 281, 60, 20)),
            Hit("进入历练", (1008, 653, 60, 20)),
        ]

    v.recognize = recognize
    view = v.read(Image.new("RGB", (1280, 720), "grey"))
    assert bool(screens.stage_price(view, "30")) is valid
    if not valid:
        assert any(h.text == label and h.score == .91 for h in view.hits)


def test_vision_read_prunes_irrelevant_templates(monkeypatch):
    from maa.pipeline import JRecognitionType

    v = Vision.__new__(Vision)
    v.templates = {
        "home_anchor": [10, 10, 50, 50, 1280, 720],
        "bag": [100, 10, 140, 50, 1280, 720],
        "menu": [1100, 10, 1140, 50, 1280, 720],
        "mail": [200, 100, 240, 140, 1280, 720],
        "close": [1165, 22, 1205, 62, 1280, 720],
        "warrant_log": [80, 190, 120, 230, 1280, 720],
        "battle_exit": [70, 30, 110, 70, 1280, 720],
    }
    v.edges, v.menu_icons, v.mail_parts = {}, {}, []
    daylight_calls = []
    v.daylight_menu = lambda *a: daylight_calls.append(a)

    # Frame that OCR identifies as "reward" (needs 0 templates)
    reward_ocr = [SimpleNamespace(text="获得道具", box=(600, 184, 80, 20), score=0.99)]
    seen_templates: list[str] = []

    def fake_recognize(kind, params, _data):
        if kind == JRecognitionType.OCR:
            return reward_ocr if not getattr(params, "only_rec", False) else []
        if kind == JRecognitionType.TemplateMatch:
            seen_templates.extend(params.template)
        return []

    v.recognize = fake_recognize
    img = Image.new("RGB", (1280, 720), (100, 100, 100))
    view = v.read(img)
    assert view.scene == "reward"
    assert seen_templates == []
    assert daylight_calls == []

    # Frame that OCR leaves as "unknown" (must scan all templates and daylight_menu)
    seen_templates.clear()
    daylight_calls.clear()
    reward_ocr[:] = [
        SimpleNamespace(text="无关文案", box=(100, 100, 80, 20), score=0.99)
    ]
    view2 = v.read(img)
    assert view2.scene == "unknown"
    assert set(seen_templates) == {k + ".png" for k in v.templates}
    assert len(daylight_calls) == 1

    # Frame identified as warrant_book (only close / warrant_* templates)
    seen_templates.clear()
    daylight_calls.clear()
    reward_ocr[:] = [
        SimpleNamespace(text="侦探行令", box=(114, 18, 80, 24), score=0.99),
        SimpleNamespace(text="行录", box=(140, 44, 40, 20), score=0.99),
        SimpleNamespace(text="等级购买", box=(760, 132, 72, 20), score=0.99),
    ]
    # The title can precede the actual reward rail. Render both rows of cards.
    for x in range(380, 1160, 140):
        img.paste("silver", (x, 186, x + 85, 302))
        img.paste("gold", (x, 390, x + 85, 516))
    view3 = v.read(img)
    assert view3.scene == "warrant_book"
    assert set(seen_templates) == {"close.png", "warrant_log.png"}
    assert daylight_calls == []


def test_adb_rejects_first_mismatched_capture_even_on_mumu_fallback(monkeypatch):
    monkeypatch.setattr(adb, "adb_path", lambda: "fake")
    device = Android("test")
    device.foreground = lambda: True
    device.shell = lambda *a, **kw: "Physical size: 720x1280\nOverride size: 1080x1920"
    device.info()
    screen = ScreenDevice(device)
    device._capture = device._adb_screenshot = lambda: Image.new("RGB", (1280, 720))
    with pytest.raises(DeviceError, match="分辨率"):
        screen.screenshot()
    assert screen.current is screen.bound is None
    device._adb_screenshot = lambda: Image.new("RGB", (1920, 1080))
    assert screen.screenshot().size == (1280, 720)


@pytest.mark.parametrize("action", ["tap", "short_press", "gesture"])
def test_android_drops_stale_combat_input_after_focus_check(monkeypatch, action):
    monkeypatch.setattr(adb, "adb_path", lambda: "fake")
    device = Android("test")
    calls = []
    device.require_focus = lambda: calls.append("focus")
    device.shell = lambda *args: calls.append(args[0])
    args = {"tap": (5, 5), "short_press": (5, 5, 65), "gesture": (5, 5, 5, 5, 150)}
    with pytest.raises(StaleFrame), ScreenDevice(device).combat_deadline(
        .8, lambda: .9 if calls else .7
    ):
        getattr(device, action)(*args[action])
    assert calls == ["focus"]
    device.tap(5, 5)
    assert calls == ["focus", "focus", "input"]


class _MockAdbServer:
    """In-process TCP mock of the adb smart-socket protocol on 127.0.0.1:0."""

    def __init__(self, handler):
        self.handler = handler
        self.requests: list[str] = []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.sock.listen(8)
        self.sock.settimeout(0.2)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        self._thread.join(timeout=2)
        self.sock.close()

    @staticmethod
    def _recv_cmd(conn: socket.socket) -> str:
        hdr = b""
        while len(hdr) < 4:
            chunk = conn.recv(4 - len(hdr))
            if not chunk:
                return ""
            hdr += chunk
        size = int(hdr.decode("ascii"), 16)
        data = b""
        while len(data) < size:
            chunk = conn.recv(size - len(data))
            if not chunk:
                return ""
            data += chunk
        return data.decode("utf-8")

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(2)
                self.handler(conn, self._recv_cmd, self.requests)


def _v2_packet(pkt_id: int, data: bytes) -> bytes:
    return struct.pack("<BI", pkt_id, len(data)) + data


@pytest.mark.parametrize("line,expected", [
    ("    displayId=0, name='d52708c app.lawnchair/app.lawnchair.LawnchairLauncher'", "app.lawnchair"),
    (f"displayId=0, name='2e4a5e4 {adb.PACKAGE}/com.epicgames.unreal.GameActivity'", adb.PACKAGE),
    (f"FocusedWindow: name='Window{{a12 u0 {adb.PACKAGE}/.Game}}'", adb.PACKAGE),
    (f"displayId=1, name='12 {adb.PACKAGE}/.Game'", None),
    (f"displayId=0, name='12 Application Error: {adb.PACKAGE}/.Game'", None),
    (f"displayId=0, name='ActivityRecord{{123 u0 {adb.PACKAGE}/.Game t2}}'", None),
    (f"displayId=0, name='12 {adb.PACKAGE}/.Game'\n    displayId=1, name='23 other/.App'", None),
    ("  <none>", None),
])
def test_input_focus_only_uses_current_default_display_window(line, expected):
    assert adb._focus_package(line) == expected
    assert "dumpsys input" in adb.DISPLAY_FOCUS and "dumpsys window" not in adb.DISPLAY_FOCUS


def test_focus_channel_rejects_out_of_order_reply_and_ignores_stderr():
    def respond(conn, recv_cmd, log):
        log.append(recv_cmd(conn))
        conn.sendall(b"OKAY")
        log.append(recv_cmd(conn))
        conn.sendall(b"OKAY")
        for _ in range(2):
            packet = adb._recv_exact(conn, 7)
            log.append(packet)
            line = f"    displayId=0, name='2 {adb.PACKAGE}/.Game'\n".encode()
            conn.sendall(
                _v2_packet(1, line[:10])
                + _v2_packet(1, line[10:])
                + _v2_packet(2, b"Broken pipe\n")
                + _v2_packet(1, b"MSA:1\n")
            )

    with _MockAdbServer(respond) as server:
        reader = adb._FocusReader(("127.0.0.1", server.port), "test")
        try:
            assert adb.PACKAGE in reader.read()
            with pytest.raises(OSError, match="stale"):
                reader.read()
        finally:
            reader.close()
        assert server.requests[0] == "host:transport:test"
        assert adb.DISPLAY_FOCUS in server.requests[1]
        assert server.requests[2:] == [_v2_packet(0, b"1\n"), _v2_packet(0, b"2\n")]


def test_adb_socket_shell_v2_focus_and_errors(monkeypatch):
    def handle(conn, recv_cmd, log):
        transport = recv_cmd(conn)
        log.append(transport)
        if transport != "host:transport:127.0.0.1:16416":
            msg = b"device not found"
            conn.sendall(b"FAIL" + f"{len(msg):04x}".encode() + msg)
            return
        conn.sendall(b"OKAY")
        cmd = recv_cmd(conn)
        log.append(cmd)
        assert cmd.startswith("shell,v2:")
        body = cmd[len("shell,v2:") :]
        conn.sendall(b"OKAY")
        if body == adb.DISPLAY_FOCUS:
            out = f"  displayId=0, name='123 {adb.PACKAGE}/.Main'\r\n".encode()
            conn.sendall(_v2_packet(1, out) + _v2_packet(3, bytes([0])))
        elif body == "fail_cmd":
            conn.sendall(
                _v2_packet(2, b"permission denied\n") + _v2_packet(3, bytes([1]))
            )
        elif body == "drop_mid":
            conn.sendall(_v2_packet(1, b"partial"))
            # Close without exit packet

    monkeypatch.setattr("msa.adb.adb_path", lambda: "fake_adb")
    cli_calls = []
    monkeypatch.setattr("msa.adb.execute", lambda *a, **k: cli_calls.append(a) or "cli")

    with _MockAdbServer(handle) as server:
        phone = Android("127.0.0.1:16416")
        phone._adb_port = server.port
        assert phone.foreground() is True
        assert cli_calls == []

        with pytest.raises(DeviceError, match="permission denied"):
            phone.shell("fail_cmd")
        assert cli_calls == []

        # Mid-command disconnect after OKAY must NEVER fall back / retry execute()
        with pytest.raises(DeviceError, match="连接中断"):
            phone.shell("drop_mid")
        assert cli_calls == []
        assert phone.shell("drop_mid", allow_fail=True) == ""

        missing = Android("127.0.0.1:16999")
        missing._adb_port = server.port
        assert missing.foreground() is False
        with pytest.raises(DeviceError, match="device not found"):
            missing.shell("wm", "size")


@pytest.mark.parametrize("ack", [b"", b"OK", b"????"])
def test_lost_shell_ack_never_replays_input(monkeypatch, ack):
    def disconnect(conn, recv_cmd, log):
        log.append(recv_cmd(conn))
        conn.sendall(b"OKAY")
        log.append(recv_cmd(conn))
        if ack:
            conn.sendall(ack)

    monkeypatch.setattr(adb, "adb_path", lambda: "fake_adb")
    monkeypatch.setattr(adb, "execute", lambda *a, **k: pytest.fail("duplicate input"))
    with _MockAdbServer(disconnect) as server:
        phone = Android("test")
        phone._adb_port = server.port
        with pytest.raises(DeviceError, match="结果未知"):
            phone.shell("input", "tap", "580", "297")
        assert server.requests == ["host:transport:test", "shell,v2:input tap 580 297"]


def test_partial_focus_cannot_authorize_input(monkeypatch):
    def disconnect(conn, recv_cmd, log):
        log.append(recv_cmd(conn))
        conn.sendall(b"OKAY")
        log.append(recv_cmd(conn))
        line = f"displayId=0, name='1 {adb.PACKAGE}/.Game'".encode()
        conn.sendall(b"OKAY" + _v2_packet(1, line))

    monkeypatch.setattr(adb, "adb_path", lambda: "fake_adb")
    monkeypatch.setattr(adb, "execute", lambda *a, **k: pytest.fail("unexpected CLI"))
    with _MockAdbServer(disconnect) as server:
        phone = Android("test")
        phone._adb_port = server.port
        with pytest.raises(adb.FocusLost):
            phone.tap(580, 297)
        assert len(server.requests) == 2


def test_adb_socket_fallback_to_v1_and_cli(monkeypatch):
    def handle_v1_only(conn, recv_cmd, log):
        transport = recv_cmd(conn)
        log.append(transport)
        conn.sendall(b"OKAY")
        cmd = recv_cmd(conn)
        log.append(cmd)
        if cmd.startswith("shell,v2:"):
            msg = b"unsupported"
            conn.sendall(b"FAIL" + f"{len(msg):04x}".encode() + msg)
            return
        assert cmd.startswith("shell:")
        conn.sendall(b"OKAY")
        conn.sendall(f"FocusedWindow: name='1 {adb.PACKAGE}/.Game'\r\n".encode())

    monkeypatch.setattr("msa.adb.adb_path", lambda: "fake_adb")
    cli_calls = []
    monkeypatch.setattr(
        "msa.adb.execute", lambda args, **k: cli_calls.append(args) or "cli_ok"
    )

    with _MockAdbServer(handle_v1_only) as server:
        phone = Android("127.0.0.1:16416")
        phone._adb_port = server.port
        # allow_fail=True falls back from shell,v2 -> shell v1 without spawning adb.exe
        assert phone.foreground() is True
        assert cli_calls == []
        # allow_fail=False with unsupported shell,v2 falls back safely to CLI
        assert phone.shell("wm", "size") == "cli_ok"
        assert len(cli_calls) == 1

    # Server closed -> ConnectionRefused -> falls back safely to CLI
    assert _adb_socket_shell("127.0.0.1:16416", "wm size", port=server.port) is None
    assert phone.shell("wm", "size") == "cli_ok"
    assert len(cli_calls) == 2
