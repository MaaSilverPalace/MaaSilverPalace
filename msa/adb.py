"""ADB transport. Every command targets one previously selected device."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import struct
import subprocess
from datetime import datetime
from pathlib import Path

from PIL import Image

from .capture import connect_mumu

PACKAGE = "com.happyelements.silverpalace"
MUMU = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Netease/MuMu/nx_main"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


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
    if result.returncode and not allow_fail:
        reason = result.stderr.decode("utf-8", "replace").strip()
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


class Android:
    def __init__(self, serial: str, check=lambda: None):
        self.check = check
        if not re.fullmatch(r"[a-zA-Z0-9_.:\-]+", serial) or serial.startswith("-"):
            raise DeviceError("请选择一台已连接的安卓设备。")
        self.args = [adb_path(), "-s", serial]
        self._capture = None
        self._try_mumu = False
        self._display_size = None

    def prefer_mumu(self):
        self._try_mumu = True

    def shell(self, *args: str, **kwargs) -> str:
        return execute([*self.args, "shell", *args], **kwargs)

    def foreground(self) -> bool:
        windows = self.shell("dumpsys window | grep -m1 mCurrentFocus", allow_fail=True)
        line = next((s for s in windows.splitlines() if "mCurrentFocus=" in s), "")
        return bool(re.search(r"\s" + re.escape(PACKAGE) + r"/", line))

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
        windows = self.shell("dumpsys window | grep -m1 mCurrentFocus", allow_fail=True)
        if not windows.strip() or re.search(r"mCurrentFocus=\s*(?:null)?\s*$", windows):
            return None
        return bool(
            re.search(r"mCurrentFocus=.*\s" + re.escape(launcher) + r"/", windows)
        )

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
        self.require_focus()
        if self._try_mumu or self._capture is not None:
            try:
                if self._try_mumu:
                    self._try_mumu = False
                    self._capture = connect_mumu(
                        MUMU, self.args[0], self.args[-1], execute
                    )
                if self._capture is not None:
                    image = self._capture()
                    if image.width <= image.height:
                        raise ValueError("MuMu 尚未进入横屏")
                    if (
                        self._display_size
                        and tuple(sorted(image.size)) != self._display_size
                    ):
                        raise ValueError("增强截图与安卓输入分辨率不一致")
                    self.require_focus()
                    return image
            except FocusLost:
                raise
            except (RuntimeError, ValueError, OSError, ImportError, AttributeError):
                self._capture = None
                self.require_focus()
        return self._adb_screenshot()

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
        self.shell("input", "tap", str(x), str(y))

    def short_press(self, x: int, y: int, duration_ms: int):
        if duration_ms not in (50, 65, 80, 100):
            raise DeviceError("普攻短按时间无效")
        self.require_focus()
        self.check()
        self.shell("input", "swipe", str(x), str(y), str(x), str(y), str(duration_ms))

    def back(self):
        self.require_focus()
        self.check()
        self.shell("input", "keyevent", "4")

    def gesture(self, x, y, xx, yy, ms):
        self.require_focus()
        self.check()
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
