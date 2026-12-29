import json

import pytest

from msa.pc_display import DisplayPlan
from tools import pc_resolution as pc

ORIGINAL = (
    b"\xef\xbb\xbf[Other]\r\nResolutionSizeX=7\r\nraw=\xff\r\n"
    b"[/Script/Engine.GameUserSettings]\r\n"
    b"ResolutionSizeX=3440\r\nResolutionSizeY=1440\r\n"
    b"LastUserConfirmedResolutionSizeX=3440\r\nLastUserConfirmedResolutionSizeY=1440\r\n"
    b"FullscreenMode = 1 \r\nLastConfirmedFullscreenMode=1\r\n"
    b"PreferredFullscreenMode=1\r\nDesiredScreenWidth=1280\r\n[Other2]\r\nFullscreenMode=0"
)


@pytest.fixture
def ini(tmp_path, monkeypatch):
    root = tmp_path / "Silver Palace"
    path = root / pc.INI
    path.parent.mkdir(parents=True)
    path.write_bytes(ORIGINAL)
    (root / "SilverPalaceClient.exe").touch()
    binding = tmp_path / "SilverPalaceLauncherCN/game_install_binding.conf.dat"
    binding.parent.mkdir()
    binding.write_text(
        json.dumps([{"SilverPalacerPath": str(root), "version": 1}]) + "\n" + "a" * 64,
        encoding="utf-8",
    )
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(pc, "BACKUPS", tmp_path / "backups")
    return path


def test_reads_launcher_binding_without_writing(ini):
    assert pc.find_settings() == ini
    settings, backup = pc.update(ini, None)
    assert settings["ResolutionSizeX"] == 3440
    assert not pc.BACKUPS.exists() and backup is None
    assert ini.read_bytes() == ORIGINAL


def test_stopped_game_exposes_only_previous_cn_launcher_pids(monkeypatch):
    listing = (b'"tasklist.exe","12"\r\n"SilverPalaceLauncherCN.exe","34"\r\n'
               b'"SilverPalaceMonitorCN.exe","56"\r\n"Launcher.exe","78"\r\n'
               b'"SilverPalaceLauncherCN.exe",""\r\n')
    monkeypatch.setattr(pc.subprocess, "check_output", lambda *a, **kw: listing)
    assert pc.check_stopped() == {34}


def test_windowed_backup_noop_and_selective_restore(ini, monkeypatch):
    monkeypatch.setattr(pc, "check_stopped", lambda: None)
    current, backup = pc.update(ini, pc.WINDOWED_1080P)
    assert backup.read_bytes() == ORIGINAL
    assert current == pc.WINDOWED_1080P
    expected = ORIGINAL.replace(b"3440", b"1920").replace(b"1440", b"1080")
    expected = expected.replace(b"Mode = 1 ", b"Mode = 2 ").replace(
        b"ConfirmedFullscreenMode=1", b"ConfirmedFullscreenMode=2"
    )
    assert ini.read_bytes() == expected
    assert pc.update(ini, pc.WINDOWED_1080P) == (current, None)
    assert list(pc.BACKUPS.iterdir()) == [backup]
    ini.write_bytes(expected.replace(b"1280", b"1600"))
    pc.update(ini, pc.display_settings(backup.read_bytes())[0])
    assert ini.read_bytes() == ORIGINAL.replace(b"1280", b"1600")


@pytest.mark.parametrize(
    "invalid",
    [
        ORIGINAL.replace(b"ResolutionSizeY=1440", b"Other=1440"),
        ORIGINAL.replace(b"3440", b"unknown"),
        ORIGINAL.replace(
            b"ResolutionSizeX=3440", b"ResolutionSizeX=3440\nResolutionSizeX=1280"
        ),
        ORIGINAL + b"\n" + pc.SECTION,
    ],
)
def test_refuse_unrecognized_ini(ini, invalid):
    ini.write_bytes(invalid)
    with pytest.raises(ValueError):
        pc.update(ini, pc.WINDOWED_1080P)
    assert ini.read_bytes() == invalid and not pc.BACKUPS.exists()


def test_do_not_overwrite_concurrent_changes(ini, monkeypatch):
    monkeypatch.setattr(pc, "check_stopped", lambda: ini.write_bytes(ORIGINAL + b"\n"))
    with pytest.raises(ValueError, match="发生变化"):
        pc.update(ini, pc.WINDOWED_1080P)
    assert ini.read_bytes() == ORIGINAL + b"\n"
    assert list(ini.parent.iterdir()) == [ini]


def test_protected_game_directory_fails_once_and_keeps_original(ini, monkeypatch):
    monkeypatch.setattr(pc, "check_stopped", lambda: None)
    original_open = pc.Path.open
    attempts = []

    def guarded_open(path, mode="r", *args, **kwargs):
        if path.parent == ini.parent and mode == "xb":
            attempts.append(path)
            raise PermissionError("protected")
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(pc.Path, "open", guarded_open)
    with pytest.raises(PermissionError, match="protected"):
        pc.update(ini, pc.WINDOWED_1080P)
    assert len(attempts) == 1
    assert ini.read_bytes() == ORIGINAL and list(ini.parent.iterdir()) == [ini]


@pytest.mark.skipif(pc.os.name != "nt", reason="Windows process inventory")
@pytest.mark.parametrize(
    "client", [b"SilverPalaceClient.exe", b"SilverPalaceClient-Win64-Shipping.exe"]
)
def test_running_client_blocks_write(ini, monkeypatch, client):
    listing = b'"tasklist.exe","123"\r\n"' + client + b'","456"\r\n'
    monkeypatch.setattr(pc.subprocess, "check_output", lambda *a, **kw: listing)
    with pytest.raises(ValueError, match="先退出"):
        pc.update(ini, pc.WINDOWED_1080P)
    assert ini.read_bytes() == ORIGINAL and not pc.BACKUPS.exists()


def test_queue_keeps_game_settings_by_default(ini, tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "check_stopped", lambda: pytest.fail("unexpected write"))
    folder = tmp_path / "queue"
    for closing in (False, True):
        DisplayPlan().apply(ini, folder, closing=closing)
    assert not folder.exists() and ini.read_bytes() == ORIGINAL


@pytest.mark.parametrize("pending", [False, True])
def test_rejected_start_preserves_recovery_after_unrelated_ini_edit(ini, tmp_path, monkeypatch, pending):
    monkeypatch.setattr(pc, "check_stopped", lambda: None)
    folder = tmp_path / "queue"
    if pending:
        DisplayPlan(start="wide-full").apply(ini, folder, closing=False)
    changed = ini.read_bytes().replace(b"DesiredScreenWidth=1280", b"DesiredScreenWidth=1600")
    update = pc.update

    def concurrent_save(path, *args, **kwargs):
        path.write_bytes(changed)
        return update(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(pc, "update", concurrent_save)
        with pytest.raises(ValueError, match="发生变化"):
            DisplayPlan(start="1080-window").apply(ini, folder, closing=False)
    assert ini.read_bytes() == changed
    assert (folder / "restore.json").exists() == pending
    DisplayPlan(exit="restore").apply(ini, folder, closing=True)
    assert ini.read_bytes() == ORIGINAL.replace(b"DesiredScreenWidth=1280", b"DesiredScreenWidth=1600")


def test_queue_restore_keeps_original_through_restart_and_other_changes(ini, tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "check_stopped", lambda: None)
    folder = tmp_path / "queue"
    for start in ("1080-window", "1080-window", "1080-full", "wide-full"):
        plan = DisplayPlan.parse({"start": start, "exit": "restore"})
        note = plan.apply(ini, folder, closing=False)
        assert "启动预设" in note and "游戏窗口" in note
    settings, _ = pc.display_settings(ini.read_bytes())
    assert (settings["ResolutionSizeX"], settings["ResolutionSizeY"], settings["FullscreenMode"]) == (3440, 1440, 0)
    ini.write_bytes(ini.read_bytes().replace(b"1280", b"1600"))
    DisplayPlan(exit="restore").apply(ini, folder, closing=True)
    assert ini.read_bytes() == ORIGINAL.replace(b"1280", b"1600")
    assert not (folder / "restore.json").exists()
    assert len(list((folder / "backups").glob("*.ini"))) == 4


@pytest.mark.parametrize("relaunch", [False, True])
def test_restore_after_game_normalizes_fullscreen_to_borderless(ini, tmp_path, monkeypatch, relaunch):
    monkeypatch.setattr(pc, "check_stopped", lambda: None)
    folder = tmp_path / "queue"
    original = ORIGINAL.replace(b"3440", b"2560").replace(b"LastConfirmedFullscreenMode=1", b"LastConfirmedFullscreenMode=2")
    ini.write_bytes(original)
    plan = DisplayPlan(start="wide-full", exit="restore")
    for _ in range(2 if relaunch else 1):
        plan.apply(ini, folder, closing=False)
        # Seen at PC shutdown. The two confirmed dimensions and mode did not change.
        ini.write_bytes(ini.read_bytes().replace(b"FullscreenMode = 0 ", b"FullscreenMode = 1 "))
    plan.apply(ini, folder, closing=True)
    assert ini.read_bytes() == original
    assert not (folder / "restore.json").exists()


@pytest.mark.parametrize("change", [
    {"FullscreenMode": 1, "LastConfirmedFullscreenMode": 1},
    {"FullscreenMode": 1, "LastUserConfirmedResolutionSizeX": 2560},
    {"FullscreenMode": 1, "ResolutionSizeY": 1080},
    {"FullscreenMode": 2},
])
def test_restore_still_blocks_unrelated_fullscreen_changes(ini, tmp_path, monkeypatch, change):
    monkeypatch.setattr(pc, "check_stopped", lambda: None)
    folder = tmp_path / "queue"
    ini.write_bytes(ORIGINAL.replace(b"3440", b"2560"))
    plan = DisplayPlan(start="wide-full", exit="restore")
    plan.apply(ini, folder, closing=False)
    settings, _ = pc.display_settings(ini.read_bytes())
    _, changed = pc.display_settings(ini.read_bytes(), settings | change)
    ini.write_bytes(changed)
    with pytest.raises(ValueError, match="另行修改"):
        plan.apply(ini, folder, closing=True)
    assert ini.read_bytes() == changed and (folder / "restore.json").exists()


def test_close_preset_requires_stopped_process(ini, tmp_path, monkeypatch):
    folder = tmp_path / "queue"
    plan = DisplayPlan(exit="1440-full")

    def running():
        raise pc.ClientRunning()

    monkeypatch.setattr(pc, "check_stopped", running)
    with pytest.raises(pc.ClientRunning):
        plan.apply(ini, folder, closing=True)
    assert ini.read_bytes() == ORIGINAL
    monkeypatch.setattr(pc, "check_stopped", lambda: None)
    plan.apply(ini, folder, closing=True)
    settings, _ = pc.display_settings(ini.read_bytes())
    assert (settings["ResolutionSizeX"], settings["ResolutionSizeY"], settings["FullscreenMode"]) == (2560, 1440, 0)


def test_restore_refuses_external_display_edit(ini, tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "check_stopped", lambda: None)
    folder = tmp_path / "queue"
    plan = DisplayPlan(start="1080-window", exit="restore")
    plan.apply(ini, folder, closing=False)
    changed = ini.read_bytes().replace(b"1920", b"1600")
    ini.write_bytes(changed)
    with pytest.raises(ValueError, match="另行修改"):
        plan.apply(ini, folder, closing=True)
    assert ini.read_bytes() == changed and (folder / "restore.json").exists()


@pytest.mark.parametrize("start,exit_mode", [("1440-full", "keep"), ("keep", "invalid"), (1, "restore")])
def test_queue_rejects_unsupported_presets(start, exit_mode):
    with pytest.raises(ValueError):
        DisplayPlan.parse({"start": start, "exit": exit_mode})
