"""No installed players, ADB or windows are touched by these fixtures."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from msa import __main__ as worker_cli
from msa import players, startup
from msa.__main__ import Stopped
from msa.adb import DeviceError
from msa.flow import Manual
from msa.ledger import control, exclusive
from msa.players import Machine, Player

ADDRESS = "127.0.0.1:16416"


@pytest.mark.parametrize("enabled", [True, False])
def test_debug_preview_uses_capture_preference(monkeypatch, enabled):
    events = []
    phone = SimpleNamespace(
        info=lambda: {"version": "test"},
        prefer_mumu=lambda: events.append("mumu"),
        screenshot=lambda: "frame",
    )
    monkeypatch.setattr(worker_cli, "Android", lambda *_: phone)
    monkeypatch.setattr(worker_cli, "emit", lambda *args, **kwargs: None)
    monkeypatch.setattr(worker_cli, "preview", events.append)
    worker_cli.handle({"op": "preview", "serial": ADDRESS, "fastCapture": enabled})
    assert events == (["mumu", "frame"] if enabled else ["frame"])


@pytest.mark.parametrize("legacy", [{"intent": "daily_single"}, {"dailyStage": "燃烧实验"}])
def test_retired_daily_request_is_rejected_before_connecting(legacy):
    with pytest.raises(ValueError, match="旧版单局日常已停用"):
        worker_cli.handle({"op": "run", "tasks": ["enter", "battle"], **legacy})


@pytest.mark.parametrize("op", ["run", "practice", "growth", "locate", "activity"])
def test_concurrent_window_never_sends_a_second_input_stream(tmp_path, monkeypatch, op):
    seen = []
    phone = SimpleNamespace(info=lambda: {"version": "test"})
    monkeypatch.setattr(worker_cli, "USER", tmp_path)
    monkeypatch.setattr(worker_cli, "Android", lambda *_: phone)
    monkeypatch.setattr(worker_cli, "emit", lambda *a, **k: None)

    def track(_, request):
        seen.append(request["op"])
        with exclusive(tmp_path):
            return "done"

    monkeypatch.setattr(worker_cli, "track", track)
    req = {"op": op, "serial": ADDRESS}
    if op == "activity":
        req["mode"] = "run"
    with control(tmp_path, "LOCALHOST:16416"):
        with pytest.raises(Manual, match="正在操作此设备"):
            worker_cli.handle(req)
        assert not seen
        assert worker_cli.handle({**req, "op": "watch"}) == "done"
        assert worker_cli.handle({**req, "serial": "127.0.0.1:16448"}) == "done"
    assert worker_cli.handle(req) == "done"
    assert seen == ["watch", op, op]


@pytest.mark.parametrize("mode", ["preview", "execute", "check", "archive"])
def test_activity_accepts_only_one_request_runs(mode):
    with pytest.raises(ValueError, match="任务中心"):
        worker_cli.handle({"op": "activity", "mode": mode, "serial": ADDRESS})


def test_interrupted_queue_releases_device_lock(tmp_path):
    with pytest.raises(Stopped), control(tmp_path, ADDRESS):
        raise Stopped()
    with control(tmp_path, ADDRESS), exclusive(tmp_path):
        pass


@pytest.mark.parametrize(
    "kind,text,idx,title,active,args",
    [
        (
            "ld",
            "2,雷电 2,1,2,1,8271,9233,1280,720,240",
            "2",
            "雷电 2",
            True,
            ["launch", "--index", "2"],
        ),
        (
            "ld",
            "0,模拟器,0,0,0,-1,-1",
            "0",
            "模拟器",
            False,
            ["launch", "--index", "0"],
        ),
        (
            "nox",
            "Nox_2,夜神 2,2032678,1704928,3567547，7456",
            "Nox_2",
            "夜神 2",
            True,
            ["launch", "-name:夜神 2"],
        ),
        ("memu", "3,逍遥,0,0,-1", "3", "逍遥", False, ["start", "-i", "3", "-t"]),
    ],
)
def test_vendor_lists_and_argv(kind, text, idx, title, active, args):
    player = Player(kind, Path("console.exe"))
    (machine,) = players.read_rows(kind, text)
    assert machine == Machine(idx, title, active)
    assert player.launch_args(machine) == args
    assert list(players.read_rows(kind, "error: no matching emulator")) == []


def test_mumu_offline_instance_later_reports_port():
    data = {"1": {"name": "测试", "is_process_started": False}}
    player = Player("mumu", Path("foo/MuMuManager.exe"))
    (off,) = players.read_mumu(json.dumps(data))
    assert not off.running and not player.address(off)
    assert player.launch_args(off) == ["control", "-v", "1", "launch"]
    data["1"].update(is_process_started=True, adb_port=16416)
    (pending,) = players.read_mumu(json.dumps(data))
    assert pending.running and not player.address(pending)
    data["1"]["is_android_started"] = True
    (on,) = players.read_mumu(json.dumps(data))
    assert player.address(on) == ADDRESS
    assert player.key(off) == player.key(on)
    assert Player("mumu", Path("bar/MuMuManager.exe")).key(on) != player.key(on)


def test_blue_config_and_non_default_instance():
    raw = """bst.instance.Pie64.display_name="蓝叠 1"
bst.instance.Pie64.adb_port="5555"
bst.instance.Pie64.status.adb_port="5587"
bst.instance.Nougat32.adb_port="5557"
"""
    a, b = players.read_blue(raw, {"pie64"})
    assert a.serial == "127.0.0.1:5587" and a.running and not b.running and not b.serial
    assert Player("blue", Path("HD-Player.exe")).launch_args(a) == [
        "--instance",
        "Pie64",
    ]


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("emulator-5554", "emulator-5554"),
        ("localhost:5557", "127.0.0.1:5557"),
        ("unknown", ""),
        ("192.168.1.2:5555", ""),
        ("127.0.0.1:65536", ""),
        ("127.0.0.1:0", ""),
        ("127.0.0.1:5555\n127.0.0.1:5557", ""),
        ("error: 127.0.0.1:5555", ""),
        ("--help", ""),
        ("5555", ""),
        ("usb-test", ""),
    ],
)
def test_only_local_unique_console_serial(raw, expected):
    assert players.serial_from(raw) == expected


def test_default_locations_and_custom_console(monkeypatch, tmp_path):
    monkeypatch.setattr(
        players, "uninstall_entries", lambda: [("LDPlayer", "LDPlayer", tmp_path)]
    )
    for var in ("ProgramFiles", "ProgramFiles(x86)", "SystemDrive"):
        monkeypatch.setenv(var, str(tmp_path))
    for name in ["ldconsole.exe", "dnconsole.exe", "NoxConsole.exe"]:
        (tmp_path / name).touch()
    custom = tmp_path / "custom"
    custom.mkdir()
    path = custom / "memuc.exe"
    path.touch()
    monkeypatch.setenv("MSA_PLAYER_PATH", str(path))
    assert sorted(x.kind for x in players.installed()) == ["ld", "memu", "nox"]
    path = custom / "some.exe"
    path.touch()
    monkeypatch.setenv("MSA_PLAYER_PATH", str(path))
    assert sorted(x.kind for x in players.installed()) == ["ld", "nox"]


def test_pc_only_known_registry_entry(monkeypatch, tmp_path):
    launcher = tmp_path / "Launcher.exe"
    launcher.touch()
    monkeypatch.setattr(
        startup, "uninstall_entries", lambda: [("other", "白银之城", tmp_path)]
    )
    assert startup.pc_launcher() == ""
    monkeypatch.setattr(
        startup,
        "uninstall_entries",
        lambda: [("SilverPalaceLauncherCN", "白银之城", tmp_path)],
    )
    assert startup.pc_launcher() == str(launcher)


def test_readiness_polls_android_and_package_manager(monkeypatch):
    commands = []
    answers = iter(
        [
            "offline",
            "connected",
            "0",
            "device",
            "1",
            "not ready",
            "device",
            "1",
            "package:/system/framework/framework-res.apk",
        ]
    )

    def run(args, **kw):
        commands.append(args)
        return next(answers)

    monkeypatch.setattr(startup, "execute", run)
    assert not startup.ready("adb", "8.8.8.8:5555") and not commands
    assert not startup.ready("adb", ADDRESS)
    assert not startup.ready("adb", ADDRESS)
    assert startup.ready("adb", ADDRESS)
    assert commands.count(["adb", "connect", ADDRESS]) == 1
    assert all(
        c[1:3] == ["-s", ADDRESS] or c == ["adb", "connect", ADDRESS] for c in commands
    )


class Clock:
    def __init__(self):
        self.time = 0

    def wait(self, seconds=0):
        self.time += seconds


def engine(monkeypatch, online=False):
    calls = []
    clock = Clock()
    app = SimpleNamespace(
        kind="mumu",
        key=lambda m: "mumu/fixture/" + m.index,
        address=lambda m: m.serial,
        launch=lambda m: calls.append(m.index),
    )

    def machines():
        return [
            Machine("0", "另一台", True, "127.0.0.1:16384"),
            Machine(
                "1",
                "测试",
                online or clock.time >= 1,
                ADDRESS if online or clock.time >= 3 else "",
            ),
        ]

    app.machines = machines
    monkeypatch.setattr(startup, "installed", lambda: [app])
    monkeypatch.setattr(startup, "adb_path", lambda: "adb")
    monkeypatch.setattr(startup, "ready", lambda a, s: s == ADDRESS and clock.time >= 5)
    return app, calls, clock


@pytest.mark.parametrize("online", [True, False])
def test_boot_exact_instance_and_reuse(monkeypatch, online):
    _, calls, clock = engine(monkeypatch, online)
    phases = []
    result = startup.ensure_player(
        "mumu/fixture/1",
        lambda code, _: phases.append(code),
        clock.wait,
        clock=lambda: clock.time,
    )
    assert result["serial"] == ADDRESS
    assert phases[-1] == "connected" and "android" in phases
    assert calls == ([] if online else ["1"])
    assert clock.time >= 5


def test_do_not_launch_on_refresh_or_missing_selection(monkeypatch):
    _, calls, clock = engine(monkeypatch)
    for key in ["mumu/fixture/9", "mumu/fixture/1"]:
        with pytest.raises(DeviceError):
            startup.ensure_player(key, lambda *_: None, clock.wait, launch=False)
    assert not calls


def test_cancel_and_timeout_never_try_another_instance(monkeypatch):
    _, calls, clock = engine(monkeypatch)
    with pytest.raises(DeviceError, match="未就绪"):
        startup.ensure_player(
            "mumu/fixture/1",
            lambda *_: None,
            clock.wait,
            timeout=3,
            clock=lambda: clock.time,
        )
    assert calls == ["1"]

    def cancel(_):
        raise Stopped()

    with pytest.raises(Stopped):
        startup.ensure_player("mumu/fixture/1", lambda *_: None, cancel)
    assert calls == ["1"]


def test_recheck_identity_after_connection(monkeypatch):
    player, _, clock = engine(monkeypatch, True)

    def ready(_a, _s):
        player.machines = lambda: [Machine("1", "测试", True, "127.0.0.1:16417")]
        return True

    monkeypatch.setattr(startup, "ready", ready)
    with pytest.raises(DeviceError, match="不再匹配"):
        startup.ensure_player("mumu/fixture/1", lambda *_: None, clock.wait)


def test_startup_journal_does_not_contain_commands_or_paths(monkeypatch, tmp_path):
    from msa.states import Journal

    monkeypatch.setattr(startup, "USER", tmp_path)
    log = tmp_path / "observations.jsonl"
    monkeypatch.setattr(
        startup, "Journal", lambda serial, label: Journal(serial, label, path=log)
    )
    _, calls, clock = engine(monkeypatch, True)
    clock.time = 6
    events = []
    assert (
        startup.boot(
            {"key": "mumu/fixture/1"},
            lambda event, **data: events.append((event, data)),
            clock.wait,
        )
        == "done"
    )
    assert not calls and len([x for x, _ in events if x == "connected"]) == 1
    entries = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    assert entries[0]["event"] == "进入" and entries[-1]["reason"] == "设备就绪"
    assert all(x["source"] == "模拟器启动" and "path" not in x for x in entries)
