"""Silver Palace CN. The launcher, game and Android instance are separate targets."""

from __future__ import annotations

import hashlib
import os
import subprocess
import time
from pathlib import Path

from tools.pc_resolution import (
    WINDOWED_1080P,
    ClientRunning,
    check_stopped,
    find_settings,
    update,
)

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
    from .capabilities import pc_status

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
                if window.size == TARGET
                else "当前窗口不符，运行任务时会重新调整"
            )
        mode, size = status(window)
        emit(
            "pc_status",
            serial=serial,
            size=size,
            mode=mode,
            warning=warning,
            capabilities=pc_status(USER),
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
    if view.guard or view.dark or view.transition:
        return None
    w, h = view.size
    hits = [
        hit
        for hit in view.hits
        if not hit.icon and hit.text == "开始游戏"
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
        self._client = None
        self._startup_until = 0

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
        except ClientRunning:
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
        # Initialising DirectML can take several seconds. The launcher may
        # replace its splash window or change its geometry during this time.
        if callable(vision):
            vision = vision()
        self._launch_when_ready(launcher, vision)

    def _launch_when_ready(self, launcher, vision):
        """Bind only to the current launcher. Never retry a dispatched click."""
        deadline = time.monotonic() + 35
        bound = None
        io = None
        previous = None
        activated = False
        last_reason = ""
        attempts = 0

        def note(reason):
            nonlocal last_reason
            if reason != last_reason:
                self.emit("log", message=reason)
                last_reason = reason

        while time.monotonic() < deadline and attempts < 80:
            attempts += 1
            self.wait(0.4)
            if self.desktop.locate(self.game):
                return
            window = self.desktop.locate(launcher, launcher=True)
            if not window:
                bound = io = previous = None
                note("正在等待国服启动器主窗口")
                continue
            if not activated:
                try:
                    window = activate_window(
                        self.desktop, window, self.wait, "国服启动器", self.emit
                    )
                except FocusLost:
                    if self.desktop.read(window.hwnd) == window:
                        raise
                    note("国服启动器正在更换窗口，等待重新识别")
                    continue
                activated = True
            if not self.desktop.focused(window):
                # Once foreground activation succeeded the user may have
                # switched apps. Wait for them, without stealing focus again.
                bound = io = previous = None
                note("国服启动器不在前台，请切回「白银之城」启动器，正在等待")
                continue
            if window != bound:
                require_input(self.desktop, window, "国服启动器")
                previous = None
                io = Channel(self.desktop, window, self.wait)
                bound = window
                note(f"已连接国服启动器 · {window.size[0]} × {window.size[1]} · 核对开始游戏")
            try:
                image = io.image()
            except FocusLost:
                bound = io = previous = None
                note("国服启动器窗口或前台状态变化，正在重新核对")
                continue
            view = vision.read(image)
            self.wait(0)
            if not self.desktop.focused(window):
                bound = io = previous = None
                note("识别期间国服启动器位置或焦点变化，已丢弃旧画面")
                continue
            button = play_button(view)
            if not button:
                previous = None
                note("国服启动器 · " + (view.guard or "等待「开始游戏」，请检查更新或登录提示"))
                continue
            if not previous or max(abs(a - b) for a, b in zip(button, previous)) > 4:
                previous = button
                continue
            try:
                check_stopped()
            except ClientRunning:
                return
            self.wait(0)
            if self.desktop.locate(self.game):
                return
            if self.desktop.locate(launcher, launcher=True) != bound:
                bound = io = previous = None
                note("提交前国服启动器窗口发生变化，重新核对按钮")
                continue
            # Channel checks focus, PID, geometry and occlusion at the point
            # of input. An uncertain submission is never replayed.
            try:
                io.click(*button)
            except FocusLost as exc:
                raise FocusLost("未能确认国服启动器在前台且按钮无遮挡，已停止启动") from exc
            self.emit("log", message="已点击开始游戏，等待 PC 客户端")
            return
        raise DeviceError(f"启动等待超时，未点击开始游戏 · {last_reason}")

    def prepare(self, vision, auto_launch):
        window = self.desktop.locate(self.game)
        if not window:
            if not auto_launch:
                raise DeviceError("未开启自动启动，请先进入 PC 国服")
            try:
                check_stopped()
            except ClientRunning:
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
        # The same delay applies when attaching to an already running game.
        # The factory supplied by the worker caches this model across startup.
        if callable(vision):
            vision()
            self.wait(0)
            current = self.desktop.locate(self.game)
            if not current or current.pid != window.pid:
                raise FocusLost("初始化识别时 PC 客户端已变化，请重新检测")
            window = current
        if window.size == TARGET and not window.framed:
            # Some CN clients drop their caption during shader compilation.
            # Do not send Alt+Enter to an already correctly sized client.
            window = activate_window(self.desktop, window, self.wait, "PC 国服", self.emit)
            self.wait(.25)
            self.desktop.guard(window)
        if window.size != TARGET or window.framed:
            window = prepare_window(self.desktop, window, self.wait, self.emit)
        self.channel = Channel(self.desktop, window, self.wait)
        self._client = self.desktop.watch_client(window)
        self._startup_until = time.monotonic() + 120
        self.emit("info", **self.info())
        self.emit("log", message=f"PC 国服 · 已核对 1920 × 1080 {status(window)[0]}，F10 停止输入")

    def _startup_frame_changed(self):
        """Rebind once before the first input, only for a verified frame switch."""
        if not self.channel or time.monotonic() >= getattr(self, "_startup_until", 0):
            return False
        old = self.channel.window
        current = self.desktop.locate(self.game)
        if (not current or current.pid != old.pid or current.size != old.size
                or current.size != TARGET):
            return False
        if current == old and not self.desktop.focused(current):
            self.emit("log", message="尚未操作游戏，等待 PC 国服回到前台，最多 15 秒")
            for _ in range(30):
                self.wait(.5)
                if time.monotonic() >= self._startup_until or self.desktop.read(old.hwnd) != old:
                    return False
                if self.desktop.focused(old):
                    self.desktop.guard(old)
                    self.emit("log", message="游戏已回到前台，重新读取当前画面")
                    return True
            return False
        if current.framed == old.framed or not self.desktop.focused(current):
            return False
        self.wait(.35)
        self.desktop.guard(current)
        require_input(self.desktop, current, "PC 国服")
        self._startup_until = 0
        self.channel = Channel(self.desktop, current, self.wait)
        self.emit("log", message=f"游戏启动后切换到{status(current)[0]}，已重新核对 1920 × 1080")
        self.emit("info", **self.info())
        return True

    def _input(self):
        self._startup_until = 0
        return self.channel

    def foreground(self):
        return bool(self.channel and (self.desktop.focused(self.channel.window)
                                      or self._startup_frame_changed()))

    def at_launcher(self):
        return False

    def exit_reason(self):
        if getattr(self, "_client", None):
            code = self.desktop.client_exit_code(self._client)
            # Only explicit fatal exception statuses count. A normal quit, a
            # user killing the game, a lost handle or a hidden window do not.
            if code in (0xC0000005, 0xC0000374, 0xC0000409):
                return 4
            if code == 0:
                return 1
        return None

    def recover_client(self, vision):
        self.wait(0)
        if self.exit_reason() != 4 or self.desktop.locate(self.game) is not None:
            raise FocusLost("未确认 PC 客户端异常退出，未重启")
        self.close_focus_reader()
        self.prepare(vision, True)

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
                except ClientRunning:
                    continue
                return
        raise DeviceError("已请求关闭游戏，客户端仍在运行，请检查退出提示")

    def close_focus_reader(self):
        if getattr(self, "_client", None):
            self.desktop.k.CloseHandle(self._client)
            self._client = None
        self.channel = None

    def screenshot(self):
        if not self.channel:
            window = self.desktop.locate(self.game)
            if not window or not self.desktop.focused(window):
                raise FocusLost("PC 游戏不在前台")
            if window.size != TARGET:
                raise DeviceError("未确认 1920 × 1080 窗口，请先应用窗口设置")
            self.channel = Channel(self.desktop, window, self.wait)
        try:
            return self.channel.image()
        except FocusLost:
            if not self._startup_frame_changed():
                raise
            return self.channel.image()

    def tap(self, x, y):
        self._input().click(x, y)

    def back(self):
        self._input().hold([0x1B], 65)

    def shortcut(self, name):
        code = {"F1": 0x70, "F2": 0x71, "L": ord("L")}.get(name)
        if code is None:
            raise DeviceError("未核实的 PC 导航快捷键")
        self._input().hold([code], 82)

    def interact(self):
        self._input().hold([ord("F")], 85)

    def short_press(self, x, y, duration_ms):
        self._input().attack(duration_ms)

    def combat_action(self, move, ms):
        key = {"技能": "E", "技能长按": "E", "绝技": "Q"}.get(move.name)
        if move.name == "切换角色":
            if move.slot not in (1, 2, 3):
                raise DeviceError("未核实 PC 编队序号，已停止")
            key = str(move.slot)
        if key:
            self._input().hold([ord(key)], ms)
        elif move.name in ("普攻", "普攻长按"):
            self._input().attack(ms)
        else:
            raise DeviceError("未知 PC 战斗操作，已停止")

    def gesture(self, x, y, xx, yy, ms):
        self._input().drag(x, y, xx, yy, ms)

    def walk(self, dx, dy, ms):
        keys = [ord("W" if dy < 0 else "S")]
        if abs(dx) >= 19:
            keys.append(ord("D" if dx > 0 else "A"))
        self._input().hold(keys, ms)

    def turn(self, dx, dy, ms):
        self._startup_until = 0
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
