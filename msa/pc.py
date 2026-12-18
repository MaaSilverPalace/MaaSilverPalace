"""Silver Palace CN. The launcher, game and Android instance are separate targets."""

from __future__ import annotations

import hashlib
import os
import subprocess
import time
from pathlib import Path

from tools.pc_resolution import WINDOWED_1080P, check_stopped, find_settings, update

from .adb import DeviceError, FocusLost
from .ledger import control
from .pc_window import TARGET, Channel, Desktop, checked
from .vision import USER

PREFIX = "pc-cn-"
SHIPPING = Path("SilverPalace/Binaries/Win64/SilverPalaceClient-Win64-Shipping.exe")


def identity(root):
    return PREFIX + hashlib.sha256(str(root).casefold().encode()).hexdigest()[:16]


def install():
    path = find_settings()
    root = path.parents[4].resolve()
    if (
        str(root).startswith("\\\\")
        or not (root / SHIPPING).is_file()
        or path.resolve() != root / path.relative_to(path.parents[4])
    ):
        raise DeviceError("未确认本机的 PC 国服客户端和配置文件")
    return root, path


def status(window):
    if not window:
        return "未启动", "待启动核实"
    width, height = window.size
    return ("窗口模式" if window.framed else "全屏模式"), f"{width}x{height}"


def require_input(desktop, window, label):
    if desktop.elevated(window.pid) and desktop.elevated(os.getpid()) is False:
        raise DeviceError(
            label + "以管理员身份运行，当前助手不能发送输入。请手动进入游戏，"
            "或以相同权限重新打开 MaaSilverPalace。"
        )


def scan(emit, wait, *, apply=False):
    root, ini = install()
    serial = identity(root)
    desktop = Desktop()
    with control(USER, serial):
        wait(0)
        window = desktop.locate(root / SHIPPING)
        warning = ""
        if window is None:
            note = "游戏未启动，启动后核对窗口尺寸"
            if apply:
                _, backup = update(ini, WINDOWED_1080P, backups=USER / "pc-resolution")
                if backup:
                    emit("log", message="已备份游戏设置 · " + str(backup))
                note = "已保存 1920 × 1080 窗口模式，启动后核对实际尺寸"
            launcher = os.getenv("MSA_PC_LAUNCHER")
            if launcher:
                current = desktop.locate(Path(launcher), launcher=True)
                if (
                    current
                    and desktop.elevated(current.pid)
                    and desktop.elevated(os.getpid()) is False
                ):
                    warning = "启动器权限较高，请手动进入游戏后运行任务"
        else:
            if desktop.elevated(window.pid) and desktop.elevated(os.getpid()) is False:
                warning = "游戏权限较高，需以相同权限运行助手"
            if apply and not window.ready:
                window = prepare_window(desktop, window, wait, emit)
            note = (
                "已核实 1920 × 1080 窗口"
                if window.ready
                else "当前窗口不符，运行任务时会重新调整"
            )
        mode, size = status(window)
        emit(
            "pc_status",
            serial=serial,
            size=size,
            mode=mode,
            warning=warning,
            message=note,
            foreground=desktop.focused(window),
        )
    return "done"


def activate_window(desktop, window, wait, label, emit=None):
    """Only during startup. Never regain focus in the middle of a run."""
    require_input(desktop, window, label)
    for tick in range(31):
        wait(0.1 if tick else 0)
        current = desktop.read(window.hwnd)
        if not current or current.pid != window.pid or current.hwnd != window.hwnd:
            raise FocusLost(label + "窗口已变化，已停止激活")
        if tick and desktop.focused(current):
            return current
        if tick in (0, 3, 9, 18):
            if emit and not desktop.focused(current):
                emit("pc_focus")
            desktop.activate(current)
    raise FocusLost(f"未能激活{label}，请将其切到前台后重试")


def prepare_window(desktop, window, wait, emit=None):
    hwnd = window.hwnd
    current = activate_window(desktop, window, wait, "PC 国服", emit)
    if not current.framed:
        # Toggle once and check the actual frame before trying any resize.
        Channel(desktop, current, wait).hold([0x12, 0x0D], 70)
        for _ in range(35):
            wait(0.1)
            current = desktop.read(hwnd)
            if not current or current.pid != window.pid:
                raise DeviceError("切换显示模式时游戏窗口已变化，请重新检测")
            if current.framed:
                break
        else:
            raise DeviceError("未切到窗口模式，请在游戏内选择窗口化后重新检测")
    if current.size != TARGET:
        desktop.resize(current)
    for _ in range(25):
        wait(0.12)
        current = desktop.read(hwnd)
        if current and current.pid == window.pid and current.ready:
            desktop.guard(current)
            wait(0.22)
            desktop.guard(current)
            return current
    raise DeviceError("未确认 1920 × 1080 游戏客户区，已停止输入")


def play_button(view):
    if view.guard or view.dark:
        return None
    w, h = view.size
    hits = [
        hit
        for hit in view.hits
        if hit.text == "开始游戏"
        and hit.score >= 0.94
        and 0.79 * w < hit.point[0] < 0.94 * w
        and 0.73 * h < hit.point[1] < 0.87 * h
    ]
    return hits[0].point if len(hits) == 1 else None


class PCDevice:
    is_pc = True

    def __init__(self, serial, wait, emit):
        self.root, _ = install()
        self.serial = identity(self.root)
        if self.serial != serial:
            raise DeviceError("PC 安装目录与绑定记录不一致，请刷新 PC 国服")
        self.game = self.root / SHIPPING
        self.wait, self.emit = wait, emit
        self.desktop = Desktop()
        self.channel = None

    def info(self):
        window = self.desktop.locate(self.game)
        mode, size = status(window)
        return {
            "android": "Windows",
            "version": "PC 国服",
            "size": size,
            "mode": mode,
            "foreground": self.desktop.focused(window),
        }

    def _start(self, vision):
        from .startup import pc_launcher

        launcher = Path(os.getenv("MSA_PC_LAUNCHER") or pc_launcher())
        if (
            not launcher.is_absolute()
            or launcher.name.lower() != "launcher.exe"
            or not launcher.is_file()
            or str(launcher).startswith("\\\\")
            or not any(launcher.parent.glob("*/SilverPalaceLauncherCN.exe"))
        ):
            raise DeviceError("请先选择已安装的国服启动器")
        # Never start a duplicate while the client is still loading.
        try:
            check_stopped()
        except ValueError:
            return
        self.wait(0)
        self.emit("log", message="等待官方启动器 · 仅识别「开始游戏」")
        if not self.desktop.locate(launcher, launcher=True):
            flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
                subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0
            )
            try:
                subprocess.Popen(
                    [str(launcher)],
                    cwd=str(launcher.parent),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                )
            except OSError:
                # Fall back to ShellExecute when the launcher requires UAC elevation
                # or an outer job forbids breakaway.
                os.startfile(str(launcher), cwd=str(launcher.parent))
        for _ in range(40):
            self.wait(0.5)
            if self.desktop.locate(self.game):
                return
            window = self.desktop.locate(launcher, launcher=True)
            if window:
                break
        else:
            raise DeviceError("未找到国服启动器窗口，请手动打开游戏")
        window = activate_window(
            self.desktop, window, self.wait, "国服启动器", self.emit
        )
        if callable(vision):
            vision = vision()
        io = Channel(self.desktop, window, self.wait)
        previous = None
        for _ in range(12):
            self.wait(0.6)
            if self.desktop.locate(self.game):
                return
            button = play_button(vision.read(io.image()))
            if (
                button
                and previous
                and max(abs(a - b) for a, b in zip(button, previous)) <= 4
            ):
                check_stopped()
                io.click(*button)
                self.emit("log", message="已点击开始游戏，等待 PC 客户端")
                return
            previous = button
        raise DeviceError("启动器未出现稳定的「开始游戏」，请检查更新或手动启动")

    def prepare(self, vision, auto_launch):
        window = self.desktop.locate(self.game)
        if not window:
            if not auto_launch:
                raise DeviceError("未开启自动启动，请先进入 PC 国服")
            try:
                check_stopped()
            except ValueError:
                pass  # A running game may still be loading its window.
            else:
                root, ini = install()
                if root != self.root:
                    raise DeviceError("启动前 PC 安装目录已变化，请重新检测")
                _, backup = update(ini, WINDOWED_1080P, backups=USER / "pc-resolution")
                if backup:
                    self.emit("log", message="已备份 PC 显示设置 · " + str(backup))
                self._start(vision)
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                self.wait(0.6)
                window = self.desktop.locate(self.game)
                if window:
                    self.wait(1.2)
                    if window == self.desktop.locate(self.game):
                        break
            else:
                raise DeviceError("启动超时，请手动进入游戏并核对运行权限")
        window = prepare_window(self.desktop, window, self.wait, self.emit)
        self.channel = Channel(self.desktop, window, self.wait)
        self.emit("info", **self.info())
        self.emit("log", message="PC 国服 · 已核对 1920 × 1080 窗口，F10 停止输入")

    def foreground(self):
        return bool(self.channel and self.desktop.focused(self.channel.window))

    def at_launcher(self):
        return False

    def exit_reason(self):
        return None

    def launch(self):
        raise FocusLost("游戏窗口已改变，请重新启动任务")

    def close_game(self):
        window = self.channel.window if self.channel else None
        if window is None or self.desktop.locate(self.game) != window:
            raise DeviceError("游戏窗口已变化，未关闭游戏")
        self.wait(0)
        self.desktop.request_close(window)
        # The game can present a confirmation dialog. Never force-kill the client.
        for _ in range(20):
            self.wait(0.5)
            if self.desktop.executable(window.pid) != self.game:
                try:
                    check_stopped()
                except ValueError:
                    continue
                return
        raise DeviceError("已请求关闭游戏，客户端仍在运行，请检查退出提示")

    def close_focus_reader(self):
        self.channel = None

    def screenshot(self):
        if not self.channel:
            window = self.desktop.locate(self.game)
            if not window or not self.desktop.focused(window):
                raise FocusLost("PC 游戏不在前台")
            if not window.ready:
                raise DeviceError("未确认 1920 × 1080 窗口，请先应用窗口设置")
            self.channel = Channel(self.desktop, window, self.wait)
        return self.channel.image()

    def tap(self, x, y):
        self.channel.click(x, y)

    def back(self):
        self.channel.hold([0x1B], 65)

    def shortcut(self, name):
        code = {"F1": 0x70, "F2": 0x71, "L": ord("L")}.get(name)
        if code is None:
            raise DeviceError("未核实的 PC 导航快捷键")
        self.channel.hold([code], 82)

    def interact(self):
        self.channel.hold([ord("F")], 85)

    def short_press(self, x, y, duration_ms):
        self.channel.attack(duration_ms)

    def combat_action(self, move, ms):
        key = {"技能": "E", "技能长按": "E", "绝技": "Q"}.get(move.name)
        if move.name == "切换角色":
            if move.slot not in (1, 2, 3):
                raise DeviceError("未核实 PC 编队序号，已停止")
            key = str(move.slot)
        if key:
            self.channel.hold([ord(key)], ms)
        elif move.name in ("普攻", "普攻长按"):
            self.channel.attack(ms)
        else:
            raise DeviceError("未知 PC 战斗操作，已停止")

    def gesture(self, x, y, xx, yy, ms):
        self.channel.drag(x, y, xx, yy, ms)

    def walk(self, dx, dy, ms):
        keys = [ord("W" if dy < 0 else "S")]
        if abs(dx) >= 19:
            keys.append(ord("D" if dx > 0 else "A"))
        self.channel.hold(keys, ms)

    def turn(self, dx, dy, ms):
        steps = max(1, ms // 32)
        for i in range(steps):
            self.channel.guard()
            checked(
                self.channel.io.post_relative_move(
                    round((i + 1) * dx / steps) - round(i * dx / steps),
                    round((i + 1) * dy / steps) - round(i * dy / steps),
                )
            )
            self.wait(ms / steps / 1000)
