"""Contract tests for the headless AUTO-MAS bridge."""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import pytest

from msa.automas import (
    EXIT_CODES,
    EXIT_FAILED,
    BridgeError,
    _watch_stdin,
    bridge_main,
    execute,
    normalize_request,
)

BATTLE = {
    "presses": 8,
    "hold_ms": 65,
    "interval_ms": 500,
    "mode": "basic",
    "reward": "single",
    "rounds": 1,
    "cap": 30,
}


def test_android_free_daily_normalizes_to_engine_request():
    request = normalize_request(
        {
            "platform": "android",
            "serial": " 127.0.0.1:16416 ",
            "tasks": ["mail", "sign", "estate", "warrant"],
            "options": {
                "claim_mail": True,
                "claim_sign": True,
                "claim_estate": True,
                "claim_warrant": True,
                "claim_levels": True,
                "warrant_tabs": ["day", "week", "season"],
            },
        }
    )

    assert request["op"] == "run"
    assert request["serial"] == "127.0.0.1:16416"
    assert request["pc"] is False
    assert request["reportSchedule"] is False
    assert request["tasks"] == ["mail", "sign", "estate", "warrant"]
    assert request["intent"] == "lesson"
    assert request["autoLaunch"] is True
    assert request["fastCapture"] is True
    assert request["activities"] == {}
    assert request["battle"] is None
    assert request["options"]["claim_estate"] is True


def test_platform_is_inferred_from_pc_serial(monkeypatch):
    monkeypatch.setattr("msa.automas._pc_serial", lambda: "should-not-be-called")
    request = normalize_request({"serial": "pc-cn-0123456789abcdef", "tasks": ["mail"]})
    assert request["pc"] is True
    assert "platform" not in request


def test_pc_platform_resolves_local_serial(monkeypatch):
    monkeypatch.setattr("msa.automas._pc_serial", lambda: "pc-cn-0123456789abcdef")
    request = normalize_request({"platform": "pc", "tasks": ["mail"]})
    assert request["serial"] == "pc-cn-0123456789abcdef"
    assert request["pc"] is True


def test_battle_intent_is_derived_from_settings():
    request = normalize_request(
        {
            "platform": "android",
            "serial": "emulator-5554",
            "tasks": ["mail", "battle"],
            "battle": BATTLE,
            "farmTargets": ["DRILL"],
        }
    )
    assert request["intent"] == "fight_single"
    assert request["battle"] == BATTLE
    assert request["farmTargets"] == ["DRILL"]


def test_single_stage_intent_uses_desktop_value():
    request = normalize_request(
        {
            "platform": "android",
            "serial": "emulator-5554",
            "tasks": ["battle"],
            "battle": BATTLE,
            "singleStage": "DRILL",
            "farmTargets": ["DRILL"],
        }
    )
    assert request["intent"] == "stage_single"


def test_saved_plan_approval_flag_is_forwarded():
    request = normalize_request(
        {
            "platform": "android",
            "serial": "emulator-5554",
            "tasks": ["mail"],
            "acceptSavedPlan": True,
        }
    )
    assert request["acceptSavedPlan"] is True
    assert (
        normalize_request(
            {"platform": "android", "serial": "emulator-5554", "tasks": ["mail"]}
        )["acceptSavedPlan"]
        is False
    )


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ([], "请求必须是 JSON 对象"),
        ({"tasks": ["mail"]}, "缺少 platform 或 serial"),
        ({"platform": "ios", "serial": "x", "tasks": ["mail"]}, "platform"),
        ({"platform": "android", "tasks": ["mail"]}, "ADB serial"),
        (
            {"platform": "android", "serial": "pc-cn-1", "tasks": ["mail"]},
            "安卓请求",
        ),
        ({"platform": "android", "serial": "x", "tasks": []}, "tasks"),
        ({"platform": "android", "serial": "x", "tasks": ["unknown"]}, "tasks"),
        ({"serial": "x", "tasks": ["enter"], "reportSchedule": "false"}, "reportSchedule"),
        ({"platform": "android", "serial": "x", "tasks": ["battle"]}, "battle"),
        (
            {"platform": "android", "serial": "x", "tasks": ["mail"], "extra": 1},
            "未知字段",
        ),
        (
            {"platform": "android", "serial": "x", "tasks": ["mail"], "options": {...}},
            "options",
        ),
        (
            {
                "platform": "android",
                "serial": "x",
                "tasks": ["mail"],
                "autoLaunch": "yes",
            },
            "autoLaunch",
        ),
    ],
)
def test_invalid_requests_are_rejected_before_launch(raw, message):
    with pytest.raises(BridgeError, match=message):
        normalize_request(raw)


FAKE_ENGINE = """
import json, os, sys
request = json.loads(sys.stdin.readline())
print(json.dumps({"event": "log", "message": "测试 · " + request["serial"]}, ensure_ascii=False), flush=True)
print(json.dumps({"event": "task", "task": "mail", "status": "done"}), flush=True)
print(json.dumps({"event": "env", "pipe": os.environ.get("MSA_PIPE"), "data": os.environ.get("MSA_DATA"), "tasks": request["tasks"]}, ensure_ascii=False), flush=True)
if os.environ.get("FAKE_END", "1") == "1":
    print(json.dumps({"event": "end", "status": os.environ.get("FAKE_STATUS", "done")}), flush=True)
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
"""


def fake_engine() -> list[str]:
    return [sys.executable, "-X", "utf8", "-u", "-c", FAKE_ENGINE]


def test_execute_forwards_engine_events_and_environment():
    request = normalize_request(
        {"platform": "android", "serial": "127.0.0.1:16416", "tasks": ["mail"]}
    )
    data_dir = Path.cwd() / "user data"
    env = dict(os.environ, FAKE_STATUS="done")
    output = io.BytesIO()
    code = execute(
        request,
        out=output,
        command=fake_engine(),
        data_dir=data_dir,
        env=env,
    )

    assert code == EXIT_CODES["done"]
    lines = [
        json.loads(line) for line in output.getvalue().decode("utf-8").splitlines()
    ]
    assert [line["event"] for line in lines] == ["log", "task", "env", "end"]
    assert lines[0]["message"] == "测试 · 127.0.0.1:16416"
    assert lines[2] == {
        "event": "env",
        "pipe": "1",
        "data": str(data_dir.resolve()),
        "tasks": ["mail"],
    }


@pytest.mark.parametrize(
    ("status", "engine_exit"),
    [("done", 0), ("failed", 1), ("partial", 0), ("skip", 0), ("stopped", 0)],
)
def test_execute_maps_engine_end_status(status, engine_exit):
    request = normalize_request(
        {"platform": "android", "serial": "emulator-5554", "tasks": ["mail"]}
    )
    env = dict(os.environ, FAKE_STATUS=status, FAKE_EXIT=str(engine_exit))
    output = io.BytesIO()
    code = execute(
        request,
        out=output,
        command=fake_engine(),
        env=env,
    )

    assert code == EXIT_CODES[status]
    last = json.loads(output.getvalue().decode("utf-8").splitlines()[-1])
    assert last == {"event": "end", "status": status}


def test_missing_end_event_is_a_failure(capsys):
    request = normalize_request(
        {"platform": "android", "serial": "emulator-5554", "tasks": ["mail"]}
    )
    env = dict(os.environ, FAKE_END="0", FAKE_EXIT="1")
    output = io.BytesIO()
    code = execute(
        request,
        out=output,
        command=fake_engine(),
        env=env,
    )

    assert code == EXIT_FAILED
    assert "未返回结束状态" in capsys.readouterr().err
    assert [
        json.loads(line)["event"]
        for line in output.getvalue().decode("utf-8").splitlines()
    ] == [
        "log",
        "task",
        "env",
    ]


def test_bridge_cli_prints_request_without_executing(monkeypatch, capsys):
    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO(
            json.dumps(
                {
                    "platform": "android",
                    "serial": "127.0.0.1:16416",
                    "tasks": ["mail", "sign"],
                    "autoLaunch": False,
                },
                ensure_ascii=False,
            )
        ),
    )

    code = bridge_main(["--automas-bridge", "--request", "-", "--print-request"])

    assert code == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["op"] == "run"
    assert printed["tasks"] == ["mail", "sign"]
    assert printed["autoLaunch"] is False


def test_bridge_cli_reports_invalid_request(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"tasks": ["mail"]})))

    code = bridge_main(["--request", "-"])

    assert code == EXIT_FAILED
    assert "MSA AutoMAS 请求无效" in capsys.readouterr().err


class DummyStdin:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class DummyWorker:
    def __init__(self):
        self.stdin = DummyStdin()


@pytest.mark.parametrize("data", [b"", b"\n", b"\r", b"\x00"])
def test_watch_stdin_cancels_worker_on_eof_newline_or_nul(monkeypatch, data):
    worker = DummyWorker()
    monkeypatch.setattr(
        sys, "stdin", type("Stream", (), {"buffer": io.BytesIO(data)})()
    )
    _watch_stdin(worker)
    assert worker.stdin.closed
