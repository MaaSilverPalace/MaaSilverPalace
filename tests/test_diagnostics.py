import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from msa import adb, diagnostics
from msa.vision import Vision

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def work_dir():
    # A disposable workspace keeps interpreter-created logs away from real user data.
    path = ROOT / ".local" / f"diagnostics-test-{uuid.uuid4().hex}"
    path.mkdir(parents=True)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def test_redaction_handles_identity_variants_and_credentials(work_dir):
    root = work_dir / "MSA_DATA"
    profile = r"C:\Users\TestUserName"
    sample = (
        f"{profile}\\Desktop\\msa\\run.py "
        f"{profile.replace(chr(92), chr(47))}/cache "
        f"{profile.replace(chr(92), chr(92) * 2)}\\\\file.py "
        r'"cdk": "secret-123456" token=abc123 '
        "Authorization: Bearer abcdefghijk"
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("USERPROFILE", profile)
        patch.setenv("HOME", profile)
        cleaned = diagnostics.redact(sample, root=root)
    assert "TestUserName" not in cleaned
    assert "secret-123456" not in cleaned and "abc123" not in cleaned
    assert "abcdefghijk" not in cleaned
    assert "<USER>" in cleaned and "<REDACTED>" in cleaned
    assert diagnostics.redact(cleaned, root=root) == cleaned


def test_request_header_has_no_serial_or_payload(work_dir):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MSA_DATA", str(work_dir))
        assert diagnostics.record_request(
            {"op": "run", "serial": "PRIVATE-SERIAL-123", "tasks": ["secret-token"]},
            version="0.2.3",
        )
    text = (work_dir / "logs" / "engine.log").read_text("utf8")
    assert "op=run platform=android version=0.2.3" in text
    assert "PRIVATE-SERIAL" not in text and "secret-token" not in text


@pytest.mark.parametrize(
    ("exception", "expected_text", "generic"),
    [
        ("RuntimeError", "boom", False),
        ("AttributeError", "执行器异常 · AttributeError", True),
    ],
)
def test_worker_boundary_writes_traceback_and_keeps_protocol(
    work_dir, exception, expected_text, generic
):
    fake_profile = r"C:\Users\TestUserName"
    code = (
        "import msa.__main__ as m\n"
        f"def fail(data): raise {exception}({('boom ' + fake_profile + r'\\private.txt')!r})\n"
        "m.handle = fail\n"
        "raise SystemExit(m.main())\n"
    )
    env = {
        **os.environ,
        "MSA_DATA": str(work_dir),
        "MSA_VERSION": "0.2.3",
        "MSA_PIPE": "0",
    }
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", code],
        check=False,
        input='{"op":"info","serial":"private-device"}\n',
        capture_output=True,
        text=True,
        encoding="utf8",
        cwd=ROOT,
        env=env,
        timeout=45,
    )
    assert result.returncode == 1
    events = [
        json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")
    ]
    assert events[-1] == {"event": "end", "status": "failed"}
    assert any(
        event["event"] == "error" and expected_text in event["message"]
        for event in events
    )
    log = (work_dir / "logs" / "engine.log").read_text("utf8")
    assert "Traceback (most recent call last)" in log
    assert f"{exception}: boom" in log
    assert "in fail" in log and "line " in log
    assert "TestUserName" not in log and "private.txt" in log
    assert "<USER>" in log and "private-device" not in log
    assert str(work_dir) not in log


def test_rotation_is_bounded_and_keeps_newest(work_dir):
    root = work_dir
    chunk = "记录🙂" * 80000  # Multi-byte UTF-8 with an even character boundary.
    for marker in ("first", "second", "third"):
        assert diagnostics.write_log(marker + chunk, root=root)
    files = sorted(p.name for p in (root / "logs").iterdir())
    assert files == ["engine.log", "engine.log.1"]
    current = root / "logs" / "engine.log"
    previous = root / "logs" / "engine.log.1"
    assert current.stat().st_size <= diagnostics.MAX_LOG_BYTES
    assert previous.stat().st_size <= diagnostics.MAX_LOG_BYTES
    assert "third" in current.read_text("utf8")
    assert "first" not in previous.read_text("utf8")
    assert "second" in previous.read_text("utf8")


def test_oversize_single_record_keeps_hard_limit(work_dir):
    assert diagnostics.write_log(
        "HEAD" + "x" * 3000 + "TAIL", root=work_dir, max_bytes=1024
    )
    path = work_dir / "logs" / "engine.log"
    assert path.stat().st_size <= 1024
    content = path.read_text("utf8")
    assert "HEAD" in content and "TAIL" in content and "已截断" in content


def test_legacy_oversize_history_is_bounded_on_rotation(work_dir):
    folder = work_dir / "logs"
    folder.mkdir()
    (folder / "engine.log").write_text("legacy🙂" * 400000, encoding="utf-8")
    assert diagnostics.write_log("NEW_RECORD", root=work_dir)
    files = sorted(p.name for p in folder.iterdir())
    assert files == ["engine.log", "engine.log.1"]
    assert all(
        (folder / name).stat().st_size <= diagnostics.MAX_LOG_BYTES for name in files
    )
    assert "NEW_RECORD" in (folder / "engine.log").read_text("utf8")


def test_parallel_workers_share_bounded_log(work_dir):
    script_template = (
        "from msa.diagnostics import write_log\n"
        "worker = %r\n"
        "written = 0\n"
        "for i in range(90):\n"
        "    written += bool(write_log('worker-' + worker + '-' + str(i) + '字' * 5000))\n"
        "assert written > 0\n"
    )
    env = {**os.environ, "MSA_DATA": str(work_dir)}
    running = [
        subprocess.Popen(
            [sys.executable, "-c", script_template % str(index)], cwd=ROOT, env=env
        )
        for index in range(4)
    ]
    assert [process.wait(timeout=60) for process in running] == [0, 0, 0, 0]
    files = sorted(p.name for p in (work_dir / "logs").iterdir())
    assert files == ["engine.log", "engine.log.1"]
    assert all(
        (work_dir / "logs" / name).stat().st_size <= diagnostics.MAX_LOG_BYTES
        for name in files
    )


def test_adb_failure_records_sanitized_stderr(work_dir, monkeypatch):
    monkeypatch.setenv("MSA_DATA", str(work_dir))
    failure = SimpleNamespace(
        returncode=7, stderr=b"device C:\\Users\\Alice\\adb.log token=secret-999"
    )
    monkeypatch.setattr(adb.subprocess, "run", lambda *args, **kwargs: failure)
    with pytest.raises(adb.DeviceError):
        adb.execute(["adb", "private-device"], allow_fail=False)
    log = (work_dir / "logs" / "engine.log").read_text("utf8")
    assert "ADB 命令非零退出" in log and "exit_code=7" in log
    assert (
        "private-device" not in log and "secret-999" not in log and "<REDACTED>" in log
    )


def test_fast_vision_fallback_records_reason(work_dir, monkeypatch):
    monkeypatch.setenv("MSA_DATA", str(work_dir))
    vision = SimpleNamespace(_batch=object(), fallback="")
    try:
        raise RuntimeError("DirectML provider missing")
    except RuntimeError as error:
        Vision._disable_batch(vision, error)
    assert vision.fallback == "RuntimeError" and vision._batch is None
    log = (work_dir / "logs" / "engine.log").read_text("utf8")
    assert "快速识别初始化失败" in log and "DirectML provider missing" in log
    assert "Traceback" in log
