"""ADB transport. Every command targets one previously selected device."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import socket
import struct
import subprocess
from datetime import datetime
from pathlib import Path

from PIL import Image

from . import diagnostics
from .capture import connect_mumu
from .viewport import check_combat_frame

PACKAGE = "com.happyelements.silverpalace"
MUMU = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Netease/MuMu/nx_main"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# MuMu Android 15 can crash in WindowManagerService.dumpDisplayContents.
# Read the actual input target, not the resumed activity behind a dialog.
DISPLAY_FOCUS = (
    "dumpsys input | sed -n -e '/^[[:space:]]*FocusedWindows:/{n;p;}' "
    "-e '/^[[:space:]]*FocusedWindow:/p'"
)


def _focus_package(line: str) -> str | None:
    match = re.fullmatch(
        r"(?:displayId=0,\s*|FocusedWindow:\s*)name='(?:Window\{)?"
        r"(?:[0-9a-fA-F]+\s+)?(?:u\d+\s+)?([\w.]+)/[^'\r\n]+'",
        line.strip(),
    )
    return match[1] if match else None


class DeviceError(RuntimeError):
    pass


class FocusLost(DeviceError):
    pass


def recent_exit(text: str, now: datetime) -> int | None:
    """Only use the most recent entry for the game process, never a child process."""
    match = re.search(
        r"timestamp=(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)[^\n]*\n\s*process="
        + re.escape(PACKAGE)
        + r"\s+reason=(\d+)\b",
        text,
    )
    if match:
        try:
            age = (now - datetime.fromisoformat(match[1])).total_seconds()
        except ValueError:
            return None
        if -2 <= age <= 120:
            return int(match[2])
    return None


def execute(args: list[str], timeout: int = 10, *, binary=False, allow_fail=False):
    try:
        result = subprocess.run(
            args,
            check=False,
            capture_output=True,
            timeout=timeout,
            creationflags=HIDDEN,
        )
    except subprocess.TimeoutExpired as exc:
        raise DeviceError("设备响应超时，请检查模拟器是否已完成启动。") from exc
    except OSError as exc:
        raise DeviceError("无法启动设备工具，请检查 ADB 安装。") from exc
    if result.returncode:
        reason = result.stderr.decode("utf-8", "replace").strip()
        diagnostics.warning(
            "ADB 命令非零退出",
            exit_code=result.returncode,
            stderr=diagnostics.summarize(reason, 2048) if reason else "<empty>",
        )
    if result.returncode and not allow_fail:
        raise DeviceError(reason[:180] or "ADB 操作失败，请重新检测设备。")
    return result.stdout if binary else result.stdout.decode("utf-8", "replace").strip()


def adb_path() -> str:
    for candidate in (os.getenv("MSA_ADB"), shutil.which("adb"), MUMU / "adb.exe"):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    from .players import adb_candidates

    for path in adb_candidates():
        if path.is_file():
            return str(path)
    raise DeviceError("未找到 ADB，请选择模拟器安装目录内的管理程序，或设置 MSA_ADB。")


def mumu_instances() -> dict[str, str]:
    manager = MUMU / "MuMuManager.exe"
    if not manager.is_file():
        return {}
    try:
        machines = json.loads(execute([str(manager), "info", "-v", "all"], timeout=5))
        return {
            f"127.0.0.1:{int(info['adb_port'])}": info.get("name") or "MuMu"
            for info in machines.values()
            if isinstance(info, dict)
            and info.get("is_android_started")
            and info.get("adb_port")
        }
    except (ValueError, AttributeError, DeviceError):
        return {}


def local_address(value: str) -> str:
    match = re.fullmatch(r"(?:127\.0\.0\.1|localhost):(\d{1,5})", value.strip())
    if not match or not 1 <= int(match[1]) <= 65535:
        raise DeviceError("请输入本机模拟器地址，例如 127.0.0.1:16416。")
    return f"127.0.0.1:{int(match[1])}"


def discover(address: str = "") -> list[dict]:
    adb = adb_path()
    instances = mumu_instances()
    requested = local_address(address) if address else None
    known = execute([adb, "devices"])
    for endpoint in [requested] if requested else instances:
        if f"{endpoint}\tdevice" not in known:
            execute([adb, "connect", endpoint], timeout=5, allow_fail=True)
    items = []
    for line in execute([adb, "devices", "-l"]).splitlines():
        fields = line.split()
        if len(fields) < 2 or fields[1] != "device":
            continue
        serial = fields[0]
        model = next((v[6:] for v in fields if v.startswith("model:")), "Android")
        items.append({"serial": serial, "name": instances.get(serial, model)})
    if requested and all(i["serial"] != requested for i in items):
        raise DeviceError("该端口未连接，请检查 MuMu 的 ADB 端口和调试状态。")
    return items


def _adb_server_port() -> int:
    raw = os.getenv("ANDROID_ADB_SERVER_PORT", "5037").strip()
    return int(raw) if raw.isdecimal() and 1 <= int(raw) <= 65535 else 5037


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        part = sock.recv(size - len(chunks))
        if not part:
            raise EOFError("unexpected EOF from adb server")
        chunks.extend(part)
    return bytes(chunks)


def _adb_send(sock: socket.socket, command: str) -> None:
    payload = command.encode("utf-8")
    if len(payload) > 0xFFFF:
        raise ValueError("ADB command too long")
    sock.sendall(f"{len(payload):04x}".encode("ascii") + payload)


def _adb_status(sock: socket.socket) -> tuple[bool, str]:
    status = _recv_exact(sock, 4)
    if status == b"OKAY":
        return True, ""
    if status == b"FAIL":
        length = int(_recv_exact(sock, 4).decode("ascii"), 16)
        reason = _recv_exact(sock, length).decode("utf-8", "replace").strip()
        return False, reason
    raise OSError(f"unexpected adb status: {status!r}")


def _adb_socket_shell(
    serial: str,
    command: str,
    *,
    timeout: int = 10,
    allow_fail: bool = False,
    host: str = "127.0.0.1",
    port: int | None = None,
) -> str | None:
    """Run an adb shell command directly over the adb server TCP protocol.

    Returns None only when the command could not be dispatched (e.g. adb server
    not yet running or unsupported shell,v2), allowing a safe fallback to adb CLI
    without ever duplicating an already-started command.
    """
    target_port = _adb_server_port() if port is None else port

    def open_transport():
        sock = socket.create_connection((host, target_port), timeout=timeout)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(timeout)
            _adb_send(sock, f"host:transport:{serial}")
            ok, reason = _adb_status(sock)
        except (OSError, EOFError, ValueError):
            sock.close()
            raise
        if not ok:
            sock.close()
            return None, reason
        return sock, ""

    try:
        sock, reason = open_transport()
    except TimeoutError as exc:
        raise DeviceError("设备响应超时，请检查模拟器是否已完成启动。") from exc
    except (OSError, EOFError, ValueError):
        return None
    if sock is None:
        if allow_fail:
            return ""
        raise DeviceError(reason[:180] or "ADB 操作失败，请重新检测设备。")

    # A lost OKAY is indistinguishable from a lost command. From the first
    # shell write onward only an explicit FAIL permits another transport.
    try:
        with sock:
            if command.startswith("input "):
                check_combat_frame()
            _adb_send(sock, f"shell,v2:{command}")
            ok, _ = _adb_status(sock)
            if ok:
                stdout: list[bytes] = []
                stderr: list[bytes] = []
                exit_code: int | None = None
                while True:
                    hdr = bytearray()
                    while len(hdr) < 5:
                        part = sock.recv(5 - len(hdr))
                        if not part:
                            break
                        hdr.extend(part)
                    if not hdr:
                        break
                    if len(hdr) < 5:
                        raise EOFError("truncated shell,v2 packet header")
                    pkt_id, size = struct.unpack("<BI", hdr)
                    payload = _recv_exact(sock, size) if size else b""
                    if pkt_id == 1:
                        stdout.append(payload)
                    elif pkt_id == 2:
                        stderr.append(payload)
                    elif pkt_id == 3 and payload:
                        exit_code = payload[0]
                if exit_code is None:
                    if allow_fail:
                        return ""
                    raise DeviceError("ADB 连接中断，请重新检测设备。")
                if exit_code != 0 and not allow_fail:
                    err = b"".join(stderr).decode("utf-8", "replace").strip()
                    raise DeviceError(err[:180] or "ADB 操作失败，请重新检测设备。")
                return (
                    b"".join(stdout)
                    .decode("utf-8", "replace")
                    .replace("\r\n", "\n")
                    .strip()
                )
    except DeviceError:
        raise
    except TimeoutError as exc:
        raise DeviceError("设备响应超时，请检查模拟器是否已完成启动。") from exc
    except (OSError, EOFError, ValueError) as exc:
        if allow_fail:
            return ""
        raise DeviceError("ADB 指令结果未知，已停止重发，请核对设备。") from exc

    # Fallback to shell v1 only for allow_fail commands (e.g. older adb servers).
    if not allow_fail:
        return None
    try:
        sock, _ = open_transport()
        if sock is None:
            return ""
        with sock:
            if command.startswith("input "):
                check_combat_frame()
            _adb_send(sock, f"shell:{command}")
            ok, _ = _adb_status(sock)
            if not ok:
                return None
            chunks: list[bytes] = []
            while True:
                part = sock.recv(4096)
                if not part:
                    break
                chunks.append(part)
            return (
                b"".join(chunks)
                .decode("utf-8", "replace")
                .replace("\r\n", "\n")
                .strip()
            )
    except TimeoutError as exc:
        raise DeviceError("设备响应超时，请检查模拟器是否已完成启动。") from exc
    except (OSError, EOFError, ValueError):
        return ""


class _FocusReader:
    """One read-only shell. Each screen check still requires a new numbered reply."""

    def __init__(self, address, serial):
        self.seq = 0
        self.sock = socket.create_connection(address, timeout=1)
        try:
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            for command in (
                f"host:transport:{serial}",
                "shell,v2,raw:while read n; do "
                + DISPLAY_FOCUS
                + '; echo "MSA:$n"; done',
            ):
                _adb_send(self.sock, command)
                if not _adb_status(self.sock)[0]:
                    raise OSError("focus reader unavailable")
        except (OSError, EOFError, ValueError):
            self.close()
            raise

    def read(self):
        self.seq += 1
        token = f"{self.seq}\n".encode("ascii")
        self.sock.sendall(struct.pack("<BI", 0, len(token)) + token)
        output = bytearray()
        for _ in range(16):
            kind, size = struct.unpack("<BI", _recv_exact(self.sock, 5))
            if kind not in (1, 2) or not 0 < size <= 4096:
                break
            payload = _recv_exact(self.sock, size)
            if kind == 2:
                # Never parse stderr as focus.
                continue
            output.extend(payload)
            if output.endswith(b"\n") and b"MSA:" in output:
                lines = output.splitlines()
                if lines[-1] != b"MSA:" + token.rstrip():
                    break
                if len(lines) == 2:
                    return lines[0].decode("utf-8", "replace")
                break
        raise OSError("incomplete or stale focus reply")

    def close(self):
        self.sock.close()


class Android:
    def __init__(self, serial: str, check=lambda: None):
        self.check = check
        if not re.fullmatch(r"[a-zA-Z0-9_.:\-]+", serial) or serial.startswith("-"):
            raise DeviceError("请选择一台已连接的安卓设备。")
        self.serial = serial
        self.args = [adb_path(), "-s", serial]
        self._capture = None
        self._try_mumu = False
        self.capture_log = None
        self._capture_source = ""
        self._capture_issue = ""
        self._display_size = None
        self._adb_host = "127.0.0.1"
        self._adb_port: int | None = None
        self._use_socket = os.getenv("MSA_ADB_DIRECT", "1").strip() != "0"
        self._focus_reader = None
        self._reuse_focus = False

    def prefer_mumu(self, *, reuse_focus=False):
        self._try_mumu = True
        self._capture_issue = ""
        self._reuse_focus = (
            reuse_focus and self._use_socket and self.serial.startswith("127.0.0.1:")
        )

    @property
    def enhanced_capture(self):
        return self._capture is not None

    def _report_capture(self, source):
        if source == self._capture_source:
            return
        self._capture_source = source
        if self.capture_log:
            reason = f" · {self._capture_issue}" if self._capture_issue else ""
            self.capture_log(f"实际截图方式 · {source}{reason}")

    def close_focus_reader(self):
        self._reuse_focus = False
        if self._focus_reader is not None:
            self._focus_reader.close()
            self._focus_reader = None

    def shell(self, *args: str, **kwargs) -> str:
        if self._use_socket and not kwargs.get("binary", False):
            reply = _adb_socket_shell(
                self.serial,
                " ".join(args),
                timeout=kwargs.get("timeout", 10),
                allow_fail=kwargs.get("allow_fail", False),
                host=self._adb_host,
                port=self._adb_port,
            )
            if reply is not None:
                return reply
            self.check()
        if args[:1] == ("input",):
            check_combat_frame()
        return execute([*self.args, "shell", *args], **kwargs)

    def foreground(self) -> bool:
        return _focus_package(self.shell(DISPLAY_FOCUS, allow_fail=True)) == PACKAGE

    def _capture_focus(self):
        # Keep input authorization on the independent, one-shot foreground check.
        if self._reuse_focus and self._capture is not None:
            try:
                if self._focus_reader is None:
                    address = (self._adb_host, self._adb_port or _adb_server_port())
                    self._focus_reader = _FocusReader(address, self.serial)
                line = self._focus_reader.read()
            except (OSError, EOFError, ValueError):
                # Start a fresh query after a partial reply or disconnect.
                self.close_focus_reader()
            else:
                if _focus_package(line) != PACKAGE:
                    raise FocusLost("《白银之城》未在前台，已停止读取画面和操作。")
                return
        self.require_focus()

    def at_launcher(self) -> bool | None:
        """Only True authorizes launching. None is a focus transition, never an app."""
        result = self.shell(
            "cmd package resolve-activity --brief -a android.intent.action.MAIN "
            "-c android.intent.category.HOME",
            allow_fail=True,
        )
        launcher = result.splitlines()[-1].split("/")[0] if "/" in result else ""
        if not re.fullmatch(r"[\w.]+", launcher) or launcher == "android":
            return False
        focused = _focus_package(self.shell(DISPLAY_FOCUS, allow_fail=True))
        return None if focused is None else focused == launcher

    def require_focus(self):
        if not self.foreground():
            raise FocusLost("《白银之城》未在前台，已停止读取画面和操作。")

    def exit_reason(self):
        if self.shell("pidof", PACKAGE, allow_fail=True):
            return None
        history = self.shell(
            "dumpsys", "activity", "exit-info", PACKAGE, allow_fail=True
        )
        return recent_exit(history, datetime.now())

    def info(self) -> dict:
        package = self.shell("dumpsys", "package", PACKAGE, allow_fail=True)
        version = re.search(r"\bversionName=([^\s]+)", package)
        size = re.findall(r"\d+x\d+", self.shell("wm", "size"))
        if size:
            self._display_size = tuple(sorted(map(int, size[-1].split("x"))))
        return {
            "version": version[1] if version else "",
            "android": self.shell("getprop", "ro.build.version.release"),
            "size": size[-1] if size else "",
            "foreground": self.foreground(),
        }

    def close_game(self):
        if not self.foreground():
            raise FocusLost("游戏不在前台，未关闭游戏")
        self.check()
        self.shell("am", "force-stop", PACKAGE)
        # A failed ADB connection must not be mistaken for a completed shutdown.
        processes = self.shell("ps", "-A").splitlines()
        if not processes or "PID" not in processes[0].split():
            raise DeviceError("无法确认游戏是否已关闭")
        if any(line.split()[-1:] == [PACKAGE] for line in processes[1:]):
            raise DeviceError("游戏进程仍在运行，请检查模拟器")

    def launch(self):
        result = self.shell(
            "cmd",
            "package",
            "resolve-activity",
            "--brief",
            "-c",
            "android.intent.category.LAUNCHER",
            PACKAGE,
        )
        activity = result.splitlines()[-1] if result else ""
        if not re.fullmatch(re.escape(PACKAGE) + r"/[\w.]+", activity):
            raise DeviceError("找不到国服启动入口，请确认游戏已安装。")
        self.check()
        reply = self.shell(
            "am",
            "start",
            "-a",
            "android.intent.action.MAIN",
            "-c",
            "android.intent.category.LAUNCHER",
            "-n",
            activity,
        )
        if "Error" in reply or "Exception" in reply:
            raise DeviceError("启动游戏失败，请在模拟器中手动打开。")

    def screenshot(self) -> Image.Image:
        self._capture_focus()
        if self._try_mumu or self._capture is not None:
            try:
                if self._try_mumu:
                    self._try_mumu = False
                    self._capture = connect_mumu(
                        MUMU, self.args[0], self.args[-1], execute
                    )
                    if self._capture is None:
                        self._capture_issue = "未匹配到可用的本机 MuMu 实例或增强截图组件"
                if self._capture is not None:
                    image = self._capture()
                    if image.width <= image.height:
                        raise ValueError("MuMu 尚未进入横屏")
                    if (
                        self._display_size
                        and tuple(sorted(image.size)) != self._display_size
                    ):
                        raise ValueError("增强截图与安卓输入分辨率不一致")
                    self._capture_focus()
                    self._report_capture("MuMu 增强截图")
                    return image
            except FocusLost:
                raise
            except (RuntimeError, ValueError, OSError, ImportError, AttributeError) as exc:
                stage = "取帧" if self._capture is not None else "连接"
                self._capture_issue = f"MuMu {stage}失败，已回退（{type(exc).__name__}）"
                self._capture = None
                self.close_focus_reader()
                self.require_focus()
        frame = self._adb_screenshot()
        if self._display_size and tuple(sorted(frame.size)) != self._display_size:
            raise DeviceError("ADB 截图与安卓输入分辨率不一致，已停止输入。请重新检测设备。")
        self._report_capture("ADB")
        return frame

    def _adb_screenshot(self):
        raw = execute(
            [*self.args, "exec-out", "screencap"], binary=True, allow_fail=True
        )
        frame = decode_raw(raw)
        if frame is not None:
            self.require_focus()
            return frame
        # Some vendors return a padded buffer or a non-RGBA format.
        self.require_focus()
        data = execute([*self.args, "exec-out", "screencap", "-p"], binary=True)
        self.require_focus()
        try:
            return Image.open(io.BytesIO(data)).convert("RGB")
        except OSError as exc:
            raise DeviceError("ADB 未返回有效的 PNG 画面，请检查模拟器。") from exc

    def tap(self, x: int, y: int):
        self.require_focus()
        self.check()
        check_combat_frame()
        self.shell("input", "tap", str(x), str(y))

    def short_press(self, x: int, y: int, duration_ms: int):
        if duration_ms not in (50, 65, 80, 100):
            raise DeviceError("普攻短按时间无效")
        self.require_focus()
        self.check()
        check_combat_frame()
        self.shell("input", "swipe", str(x), str(y), str(x), str(y), str(duration_ms))

    def back(self):
        self.require_focus()
        self.check()
        self.shell("input", "keyevent", "4")

    def gesture(self, x, y, xx, yy, ms):
        self.require_focus()
        self.check()
        check_combat_frame()
        self.shell("input", "swipe", str(x), str(y), str(xx), str(yy), str(ms))

    def scroll_warrant(self, up: bool, *, compact=False):
        # Blank text column, far from navigation, actions and purchase controls.
        self.require_focus()
        self.check()
        start, end = ("526", "409" if compact else "335") if up else ("317", "532")
        self.shell("input", "swipe", "756", start, "756", end, "680")

    def scroll_growth(self, up: bool):
        # Empty central strip of the 1280x720 training-goal list.
        self.require_focus()
        self.check()
        start, end = ("465", "320") if up else ("265", "546")
        self.shell("input", "swipe", "697", start, "697", end, "730")

    def scroll_training(self, size):
        # Start in the empty space to the right of the last row, away from stage links.
        width, height = size
        self.require_focus()
        self.check()
        x = str(round(0.55 * width))
        self.shell(
            "input",
            "swipe",
            x,
            str(round(0.768 * height)),
            x,
            str(round(0.472 * height)),
            "400",
        )


def decode_raw(data: bytes) -> Image.Image | None:
    if len(data) < 16:
        return None
    width, height, fmt = struct.unpack_from("<III", data)
    header = len(data) - width * height * 4
    if fmt not in (1, 2) or header not in (12, 16) or min(width, height) <= 0:
        return None
    return Image.frombytes("RGBA", (width, height), data[header:]).convert("RGB")
