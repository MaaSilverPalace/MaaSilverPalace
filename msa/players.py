"""Local Windows player inventory. Instance identity does not depend on an ADB port."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

NAMES = {
    "mumu": "MuMu",
    "ld": "雷电",
    "nox": "夜神",
    "memu": "逍遥",
    "blue": "蓝叠",
}
TOOLS = {
    "mumumanager.exe": "mumu",
    "ldconsole.exe": "ld",
    "dnconsole.exe": "ld",
    "noxconsole.exe": "nox",
    "memuc.exe": "memu",
    "hd-player.exe": "blue",
}
FOLDERS = {
    "mumu": ("Netease/MuMu/nx_main", "Netease/MuMuPlayer-12.0/shell"),
    "ld": ("LDPlayer/LDPlayer9", "leidian/LDPlayer9", "ChangZhi/dnplayer2"),
    "nox": ("Nox/bin", "Bignox/BigNoxVM/RT"),
    "memu": ("Microvirt/MEmu",),
    "blue": ("BlueStacks_nxt", "BlueStacks_cn", "BlueStacks"),
}
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NEW_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
BREAKAWAY = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)


def uninstall_entries():
    if os.name != "nt":
        return
    import winreg

    path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for bits in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, path, 0, winreg.KEY_READ | bits) as root:
                    for i in range(winreg.QueryInfoKey(root)[0]):
                        try:
                            key = winreg.EnumKey(root, i)
                            with winreg.OpenKey(root, key) as entry:
                                title = winreg.QueryValueEx(entry, "DisplayName")[0]
                                if not isinstance(title, str) or not re.search(
                                    "MuMu|雷电模拟器|LDPlayer|夜神|NoxPlayer|蓝叠|BlueStacks|逍遥模拟器|MEmu|SilverPalaceLauncherCN|白银之城",
                                    title + " " + key,
                                    re.IGNORECASE,
                                ):
                                    continue
                                for field in (
                                    "InstallLocation",
                                    "DisplayIcon",
                                    "UninstallString",
                                ):
                                    try:
                                        val = winreg.QueryValueEx(entry, field)[0]
                                    except OSError:
                                        continue
                                    if isinstance(val, str) and val.strip():
                                        raw = os.path.expandvars(val.strip())
                                        quoted = re.match(r'^"([^"]+)"', raw)
                                        value = (
                                            quoted[1]
                                            if quoted
                                            else re.split(
                                                r"(?i)(?<=\.exe)[, ]", raw, 1
                                            )[0]
                                        )
                                        target = Path(value)
                                        if (
                                            target.is_absolute()
                                            and len(target.drive) == 2
                                        ):
                                            yield (
                                                key,
                                                title,
                                                target.parent
                                                if target.suffix.lower()
                                                in {".exe", ".ico"}
                                                else target,
                                            )
                        except OSError:
                            continue
            except OSError:
                continue


def installed():
    roots = []
    for entry, title, path in uninstall_entries():
        if entry.casefold() == "silverpalacelaunchercn" or title == "白银之城":
            continue
        roots.extend(
            [path, path / "nx_main", path / "shell", path / "bin", path / "MEmu"]
        )
    for root in (
        os.getenv("ProgramFiles"),
        os.getenv("ProgramFiles(x86)"),
        os.getenv("SystemDrive", "C:") + "/",
    ):
        if root:
            roots.extend(
                Path(root) / sub for group in FOLDERS.values() for sub in group
            )
    custom = os.getenv("MSA_PLAYER_PATH", "")
    paths = []
    if custom:
        exe = Path(custom)
        if (
            exe.is_absolute()
            and exe.name.lower() in TOOLS
            and not str(exe).startswith("\\\\")
        ):
            paths.append(exe)
    for folder in dict.fromkeys(roots):
        if folder.is_dir():
            paths.extend(folder / name for name in TOOLS)
    seen = set()
    for exe in paths:
        if not exe.is_file():
            continue
        kind = TOOLS[exe.name.lower()]
        key = (kind, exe.parent.resolve())
        if key not in seen:
            seen.add(key)
            yield Player(kind, exe.resolve())


def adb_candidates():
    for player in installed():
        for name in ("adb.exe", "nox_adb.exe", "HD-Adb.exe"):
            yield player.exe.with_name(name)


def output(exe, *args):
    result = subprocess.run(
        [str(exe), *args],
        cwd=exe.parent,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=5,
        creationflags=HIDDEN,
        check=True,
    )
    try:
        return result.stdout.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        return result.stdout.decode("gb18030", "replace").strip()


def endpoint(port):
    return (
        f"127.0.0.1:{int(port)}"
        if re.fullmatch(r"[0-9]{1,5}", str(port)) and 0 < int(port) < 65536
        else ""
    )


def serial_from(text):
    found = set()
    for line in text.splitlines():
        value = line.strip().replace("localhost:", "127.0.0.1:")
        if (
            re.fullmatch(r"emulator-[0-9]{1,5}", value)
            or value.startswith("127.0.0.1:")
            and endpoint(value[10:]) == value
        ):
            found.add(value)
    return found.pop() if len(found) == 1 else ""


@dataclass(frozen=True)
class Machine:
    index: str
    name: str
    running: bool
    serial: str = ""


def read_mumu(raw):
    block = json.loads(raw)
    if not isinstance(block, dict):
        return
    for key, item in block.items():
        if not isinstance(item, dict):
            continue
        idx = str(item.get("index", key))
        if not re.fullmatch(r"[0-9]{1,5}", idx):
            continue
        running = (
            item.get("is_process_started") is True
            or item.get("is_android_started") is True
        )
        serial = (
            endpoint(item.get("adb_port"))
            if item.get("is_android_started") is True
            else ""
        )
        yield Machine(idx, str(item.get("name") or "MuMu " + idx), running, serial)


def read_rows(kind, raw):
    for row in csv.reader(raw.replace("，", ",").splitlines()):
        parts = [p.strip() for p in row]
        if len(parts) < 5 or not parts[1]:
            continue
        idx, name = parts[:2]
        if kind == "nox":
            if len(parts) < 6 or not re.fullmatch(r"(?i)nox(?:_\d+)?", idx):
                continue
            running = parts[5].isdecimal() and int(parts[5]) > 0
        else:
            if not re.fullmatch(r"[0-9]{1,4}", idx):
                continue
            pos = 4 if kind == "ld" else 3
            if len(parts) <= pos + 1 or parts[pos] not in {"0", "1"}:
                continue
            pid = parts[pos + 1]
            running = parts[pos] == "1" or (pid.isdecimal() and int(pid) > 0)
        yield Machine(idx, name, running)


def read_blue(raw, running):
    data = {}
    for line in raw.splitlines():
        m = re.fullmatch(
            r'bst\.instance\.([A-Za-z0-9_]+)\.(display_name|adb_port|status\.adb_port)="([^"]*)"',
            line.strip(),
        )
        if m:
            data.setdefault(m[1], {})[m[2]] = m[3]
    for idx, fields in data.items():
        online = idx.lower() in running
        port = endpoint(fields.get("status.adb_port")) or endpoint(
            fields.get("adb_port")
        )
        yield Machine(
            idx, fields.get("display_name") or idx, online, port if online else ""
        )


def blue_running():
    # Only ask Windows for instance names, never log process arguments.
    ps = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    script = """Get-CimInstance Win32_Process -Filter "Name='HD-Player.exe'" -ErrorAction Stop | ForEach-Object {
    if ($_.CommandLine -match '--instance[= ]+"?([a-zA-Z0-9_]+)') { $Matches[1] } else { '?' }
    }"""
    values = (
        output(ps, "-NoProfile", "-NonInteractive", "-Command", script)
        .lower()
        .splitlines()
    )
    if "?" in values:
        raise ValueError("无法确认正在运行的蓝叠实例")
    return set(values)


@dataclass(frozen=True)
class Player:
    kind: str
    exe: Path

    def key(self, m):
        folder = hashlib.sha256(str(self.exe.parent).casefold().encode()).hexdigest()[
            :16
        ]
        return f"{self.kind}/{folder}/{m.index}"

    def machines(self):
        if self.kind == "mumu":
            rows = list(read_mumu(output(self.exe, "info", "-v", "all")))
        elif self.kind == "blue":
            conf = (
                Path(os.environ["ProgramData"])
                / self.exe.parent.name
                / "bluestacks.conf"
            )
            rows = list(read_blue(conf.read_text("utf-8-sig"), blue_running()))
        else:
            verb = {"ld": "list2", "memu": "listvms", "nox": "list"}[self.kind]
            rows = list(read_rows(self.kind, output(self.exe, verb)))
        names = Counter(m.name for m in rows)
        ids = Counter(m.index for m in rows)
        return [
            m
            for m in rows
            if ids[m.index] == 1 and (self.kind != "nox" or names[m.name] == 1)
        ]

    def launch_args(self, m):
        return {
            "mumu": ["control", "-v", m.index, "launch"],
            "ld": ["launch", "--index", m.index],
            "memu": ["start", "-i", m.index, "-t"],
            "nox": ["launch", "-name:" + m.name],
            "blue": ["--instance", m.index],
        }[self.kind]

    def launch(self, m):
        # The console may hand off to a long-lived window. Do not attach its
        # lifetime or standard streams to the JSON worker or its cancellation.
        cmd = [str(self.exe), *self.launch_args(m)]
        base_flags = HIDDEN | NEW_GROUP
        try:
            return subprocess.Popen(
                cmd,
                cwd=self.exe.parent,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=base_flags | BREAKAWAY,
            )
        except OSError as exc:
            if not BREAKAWAY or getattr(exc, "winerror", None) != 5:
                raise
            return subprocess.Popen(
                cmd,
                cwd=self.exe.parent,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=base_flags,
            )

    def address(self, m):
        if not m.running:
            return ""
        if self.kind in {"mumu", "blue"}:
            return m.serial
        args = {
            "ld": ["adb", "--index", m.index, "--command", "get-serialno"],
            "memu": ["adb", "-i", m.index, "get-serialno"],
            "nox": ["adb", "-name:" + m.name, "-command:get-serialno"],
        }[self.kind]
        return serial_from(output(self.exe, *args))


QUERY_ERRORS = (OSError, subprocess.SubprocessError, ValueError, csv.Error)


def inventory(notify):
    result = []
    for player in installed():
        try:
            rows = player.machines()
        except QUERY_ERRORS:
            notify(f"{NAMES[player.kind]} · 读取多开实例失败，请检查安装目录或手动连接")
            continue
        for m in rows:
            try:
                serial = player.address(m)
            except QUERY_ERRORS:
                serial = ""
            result.append(
                {
                    "key": player.key(m),
                    "brand": NAMES[player.kind],
                    "index": m.index,
                    "name": m.name,
                    "running": m.running,
                    "serial": serial,
                    "path": str(player.exe),
                }
            )
    return result
