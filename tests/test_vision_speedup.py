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

from msa import adb
from msa.adb import Android, DeviceError, _adb_socket_shell
from msa.vision import (
    ICONS,
    SCENE_TEMPLATES,
    Vision,
    _load_resource,
    _provider_candidates,
    as_bgr,
)


def _fake_resource(succeed_on: set[str], *, fail_setter: set[str] = frozenset(), raise_on: set[str] = frozenset()):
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

    factory, calls = _fake_resource({"cpu"}, fail_setter={"auto"}, raise_on={"directml"})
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


def test_scene_templates_only_reference_known_icons():
    for scene, allowed in SCENE_TEMPLATES.items():
        assert allowed <= set(ICONS), f"Unknown icon in SCENE_TEMPLATES[{scene!r}]"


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
    reward_ocr[:] = [SimpleNamespace(text="无关文案", box=(100, 100, 80, 20), score=0.99)]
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
    view3 = v.read(img)
    assert view3.scene == "warrant_book"
    assert set(seen_templates) == {"close.png", "warrant_log.png"}
    assert daylight_calls == []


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
        if "mCurrentFocus" in body:
            out = f"  mCurrentFocus=Window{{123 u0 {adb.PACKAGE}/.Main}}\r\n".encode()
            conn.sendall(_v2_packet(1, out) + _v2_packet(3, bytes([0])))
        elif body == "fail_cmd":
            conn.sendall(_v2_packet(2, b"permission denied\n") + _v2_packet(3, bytes([1])))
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
        assert phone.shell("drop_mid", allow_fail=True) == "partial"

        missing = Android("127.0.0.1:16999")
        missing._adb_port = server.port
        assert missing.foreground() is False
        with pytest.raises(DeviceError, match="device not found"):
            missing.shell("wm", "size")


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
        conn.sendall(f"mCurrentFocus=Window{{1 u0 {adb.PACKAGE}/.Game}}\r\n".encode())

    monkeypatch.setattr("msa.adb.adb_path", lambda: "fake_adb")
    cli_calls = []
    monkeypatch.setattr("msa.adb.execute", lambda args, **k: cli_calls.append(args) or "cli_ok")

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
