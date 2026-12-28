"""Inspect the PC CN client's saved display settings. Writes require an explicit flag."""

import argparse
import csv
import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

BACKUPS = Path(__file__).resolve().parents[1] / ".local" / "pc-resolution"
INI = Path("SilverPalace/Saved/Config/WindowsClient/GameUserSettings.ini")
SECTION = b"[/Script/Engine.GameUserSettings]"
WINDOWED_1080P = {
    "ResolutionSizeX": 1920,
    "ResolutionSizeY": 1080,
    "LastUserConfirmedResolutionSizeX": 1920,
    "LastUserConfirmedResolutionSizeY": 1080,
    "FullscreenMode": 2,
    "LastConfirmedFullscreenMode": 2,
}


def find_settings(root=None):
    if root is None:
        appdata = os.getenv("APPDATA")
        if not appdata:
            raise ValueError("找不到 APPDATA，请用 --game-dir 指定游戏目录。")
        binding = Path(appdata) / "SilverPalaceLauncherCN/game_install_binding.conf.dat"
        # Only the first line of the launcher binding is JSON.
        rows = json.loads(binding.read_bytes().partition(b"\n")[0])
        if not isinstance(rows, list):
            raise ValueError("国服启动器的安装记录格式不匹配。")
        roots = {
            Path(row["SilverPalacerPath"])
            for row in rows
            if isinstance(row, dict) and isinstance(row.get("SilverPalacerPath"), str)
        }
        roots = {
            p
            for p in roots
            if p.is_absolute() and (p / "SilverPalaceClient.exe").is_file()
        }
        if len(roots) != 1:
            raise ValueError("未能定位唯一的 PC 国服，请用 --game-dir 指定游戏目录。")
        root = roots.pop()
    if not (root / "SilverPalaceClient.exe").is_file() or not (root / INI).is_file():
        raise ValueError("请检查游戏目录并先启动一次 PC 国服，生成游戏设置。")
    return root / INI


def display_settings(raw, changes=None):
    """Edit only the numeric fields, preserving the SDK block, encoding and newlines."""
    lines = raw.splitlines(keepends=True)
    current = {}
    active = False
    found = False
    for index, line in enumerate(lines):
        stripped = line.removeprefix(b"\xef\xbb\xbf").strip()
        if stripped.startswith(b"["):
            active = stripped == SECTION
            if active and found:
                raise ValueError("游戏配置段重复，已停止。")
            found |= active
            continue
        if not active:
            continue
        name, sep, value = line.partition(b"=")
        key = name.strip().decode("ascii", errors="replace")
        if key not in WINDOWED_1080P:
            continue
        if key in current or not sep or not re.fullmatch(rb"\s*\d+\s*", value):
            raise ValueError(f"配置项 {key} 重复或格式异常。")
        current[key] = int(value)
        if changes is not None and changes[key] != current[key]:
            lines[index] = (
                name + sep + re.sub(rb"\d+", str(changes[key]).encode(), value)
            )
    if current.keys() != WINDOWED_1080P.keys():
        raise ValueError("分辨率或窗口模式配置不完整，已停止。")
    return current, b"".join(lines)


class ClientRunning(ValueError):
    """The client is already running, including before it creates a window."""


def check_stopped():
    """Reject a running game. Return CN launcher PIDs from the same snapshot."""
    if not os.getenv("SystemRoot") or os.name != "nt":
        raise ValueError("仅支持在 Windows 上写入 PC 国服配置。")
    tasklist = Path(os.environ["SystemRoot"]) / "System32/tasklist.exe"
    output = subprocess.check_output(
        [str(tasklist), "/fo", "csv", "/nh"],
        timeout=10,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    rows = list(csv.reader(output.decode("latin1").splitlines()))
    names = {row[0].lower() for row in rows if row}
    if "tasklist.exe" not in names:
        raise ValueError("无法确认游戏是否已退出。")
    if names & {"silverpalaceclient.exe", "silverpalaceclient-win64-shipping.exe"}:
        raise ClientRunning("请先退出 PC 游戏客户端，再修改配置。")
    return frozenset(
        int(row[1]) for row in rows
        if len(row) >= 2 and row[0].lower() == "silverpalacelaunchercn.exe" and row[1].isdecimal()
    )


def update(path, changes, *, backups=None, expected=None):
    original = path.read_bytes()
    if expected is not None and original != expected:
        raise ValueError("配置刚刚发生变化，已取消写入。")
    current, updated = display_settings(original, changes)
    if updated == original:
        return current, None
    check_stopped()
    backups = BACKUPS if backups is None else backups
    backups.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        dir=backups, prefix="GameUserSettings-", suffix=".ini", delete=False
    ) as backup:
        backup.write(original)
    # On Windows tempfile can treat a denied create as a name collision
    # and retry indefinitely in a protected game directory.
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    tmp = temp.open("xb")
    try:
        with tmp:
            tmp.write(updated)
        check_stopped()
        if path.read_bytes() != original:
            raise ValueError("配置刚刚发生变化，已取消写入。")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return display_settings(path.read_bytes())[0], Path(backup.name)


def main():
    parser = argparse.ArgumentParser(description="查看 PC 国服保存的分辨率，默认只读。")
    parser.add_argument(
        "--game-dir", type=Path, help="包含 SilverPalaceClient.exe 的目录"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--apply", action="store_true", help="备份后设为 1920×1080 窗口模式"
    )
    mode.add_argument("--restore", type=Path, help="从指定备份恢复六项显示设置")
    args = parser.parse_args()
    try:
        path = find_settings(args.game_dir)
        changes = WINDOWED_1080P if args.apply else None
        if args.restore:
            changes, _ = display_settings(args.restore.read_bytes())
        settings, backup = update(path, changes)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    if backup:
        print(f"已备份到 {backup}")
    print(path)
    for key, value in settings.items():
        print(f"{key}={value}")


if __name__ == "__main__":
    main()
