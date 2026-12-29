"""Silver Palace CN. The launcher, game and Android instance are separate targets."""

from __future__ import annotations

import hashlib
import os
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from tools.pc_resolution import ClientRunning, check_stopped, find_settings

from .adb import DeviceError, FocusLost
from .ledger import control
from .pc_display import DisplayPlan
from .pc_window import (
    CaptureNotReady,
    Channel,
    Desktop,
    WindowPaused,
    checked,
    resolution_message,
)
from .ui_stability import reset_observations
from .viewport import StaleFrame, pc_aspect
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
    if (width, height) == (0, 0):
        return "窗口已最小化", "恢复后核实"
    return ("窗口模式" if window.framed else "全屏模式"), f"{width}x{height}"


def require_input(desktop, window, label):
    if desktop.elevated(window.pid) and desktop.elevated(os.getpid()) is False:
        raise DeviceError(
            label + "以管理员身份运行，当前助手不能发送输入。请以相同权限重新打开 MaaSilverPalace。"
        )


def _launcher_path():
    from .startup import pc_launcher

    return os.getenv("MSA_PC_LAUNCHER") or pc_launcher()


def scan(emit, wait):
    from .capabilities import pc_status

    # Report the launcher even when client verification fails.
    launcher = _launcher_path()
    emit("pc", path=launcher)
    root, _ = install()
    serial = identity(root)
    desktop = Desktop()
    with control(USER, serial):
        wait(0)
        window = desktop.locate(root / SHIPPING)
        warning = ""
        if window is None:
            note = "游戏未启动，启动后核对窗口尺寸"
            if launcher:
                current = desktop.locate(Path(launcher), launcher=True)
                if (
                    current
                    and desktop.elevated(current.pid)
                    and desktop.elevated(os.getpid()) is False
                ):
                    warning = "启动器权限较高，请以相同权限运行助手"
        else:
            if desktop.elevated(window.pid) and desktop.elevated(os.getpid()) is False:
                warning = "游戏权限较高，需以相同权限运行助手"
            note = (
                "游戏进程仍在运行，窗口已最小化。开始任务时会先恢复窗口"
                if window.size == (0, 0)
                else f"已核实 {aspect} 游戏画面" if (aspect := pc_aspect(window.size))
                else resolution_message(window.size)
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
        if window:
            require_resolution(window)
    return "done"


def _request_activation(desktop, window, emit):
    if emit and not desktop.focused(window):
        emit("pc_focus")
    desktop.activate(window)


def activate_window(desktop, window, wait, label, emit=None, *, deadline=None):
    """Only during startup. Never regain focus in the middle of a run."""
    require_input(desktop, window, label)
    # Keep the quick initial attempts. A slow foreground hand-off can use the
    # remaining startup budget, polling more gently after the first 3 seconds.
    extra = max(0, deadline - time.monotonic()) if deadline is not None else 0
    for tick in range(31 + int(extra * 2)):
        delay = .5 if tick > 30 else .1 if tick else 0
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            delay = min(delay, remaining)
        wait(delay)
        current = desktop.read(window.hwnd)
        if not current or current.pid != window.pid or current.hwnd != window.hwnd:
            raise FocusLost(label + "窗口已变化，已停止激活")
        if deadline is not None and time.monotonic() >= deadline:
            break
        if tick and desktop.focused(current):
            return current
        if tick == 31 and emit:
            emit("log", message=f"等待{label}切到前台，确认前不会点击")
        if tick in (0, 3, 9, 18) or tick > 30 and (tick - 31) % 4 == 0:
            _request_activation(desktop, current, emit)
    raise FocusLost(f"未能激活{label}，请将其切到前台后重试")


def require_resolution(window):
    # A minimized window has no measurable client area until restored.
    if window.size != (0, 0) and not pc_aspect(window.size):
        raise DeviceError(resolution_message(window.size))


def prepare_window(desktop, window, wait, emit=None, *, deadline=None):
    """Attach to a supported client without changing its display mode."""
    require_resolution(window)
    current = activate_window(desktop, window, wait, "PC 国服", emit, deadline=deadline)
    if current.size == (0, 0):
        raise FocusLost("游戏已最小化，请恢复游戏窗口后重试")
    require_resolution(current)
    wait(.25 if deadline is None else max(0, min(.25, deadline - time.monotonic())))
    if deadline is not None and time.monotonic() >= deadline:
        raise DeviceError("启动超时，未连接游戏窗口")
    desktop.guard(current)
    return current


def _launcher_label(view):
    if view.guard or view.dark or view.transition:
        return None
    w, h = view.size
    hits = [
        hit
        for hit in view.hits
        if not hit.icon and hit.text.rstrip(".…") in ("开始游戏", "等待中")
        and hit.score >= 0.94
        and 0.79 * w < hit.point[0] < 0.94 * w
        and 0.73 * h < hit.point[1] < 0.87 * h
    ]
    return hits[0] if len(hits) == 1 else None


def play_button(view):
    label = _launcher_label(view)
    return label.point if label and label.text == "开始游戏" else None


def launcher_config_error(view):
    """The CN launcher's standalone error dialog, never an input target."""
    labels = {
        hit.text.replace("異", "异").replace(" ", "")
        for hit in view.hits if not hit.icon and hit.score >= .9
    }
    return (
        not view.guard and not view.transition
        and {"获取配置异常", "好的"} <= labels
        and any("请稍后重试" in t and "联系客服" in t and "(-25)" in t for t in labels)
    )


class PCDevice:
    is_pc = True
    _needs_frame = False
    _cold_launch = False
    _startup_resize_from = None
    display_plan = DisplayPlan()
    startup_timeout = 90
    startup_deadline = None

    def _check_start_deadline(self):
        if self.startup_deadline is not None and time.monotonic() >= self.startup_deadline:
            raise DeviceError("PC 启动等待超时，请检查官方启动器和游戏窗口")

    def change_display(self, *, closing):
        if (self.display_plan.exit if closing else self.display_plan.start) == "keep":
            return
        self.wait(0)
        try:
            root, path = install()
            if root != self.root or identity(root) != self.serial:
                raise DeviceError("PC 安装目录已变化，未调整分辨率")
            message = self.display_plan.apply(path, USER / "pc-resolution" / self.serial, closing=closing)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            phase = "恢复分辨率失败" if closing and self.display_plan.exit == "restore" else (
                "退出后调整分辨率失败" if closing else "启动前调整分辨率失败"
            )
            raise DeviceError(f"{phase} · {exc}") from exc
        self.emit("log", message=message)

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
        launcher = Path(_launcher_path())
        if (
            not launcher.is_absolute()
            or launcher.name.lower() != "launcher.exe"
            or not launcher.is_file()
            or str(launcher).startswith("\\\\")
            or not any(launcher.parent.glob("*/SilverPalaceLauncherCN.exe"))
        ):
            raise DeviceError("请先选择已安装的国服启动器")
        # A launcher hidden in the tray can own the same process before and
        # after running Launcher.exe. Never start a duplicate loading game.
        try:
            previous_pids = check_stopped()
        except ClientRunning:
            return
        self.change_display(closing=False)
        self.wait(0)
        self._check_start_deadline()
        self.emit("log", message="等待官方启动器 · 仅识别「开始游戏」")
        existing = self.desktop.locate(launcher, launcher=True)
        if not existing:
            self._open_launcher(launcher)
        # Initialising DirectML can take several seconds. The launcher may
        # replace its splash window or change its geometry during this time.
        if callable(vision):
            vision = vision()
        window = self._launch_when_ready(launcher, vision, previous_pids=previous_pids)
        if window:
            return window, vision

    @staticmethod
    def _open_launcher(launcher):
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
            # The launcher may require UAC or the outer job may forbid breakaway.
            os.startfile(str(launcher), cwd=str(launcher.parent))

    def _reopen_waiting_launcher(self, launcher, window, vision, io):
        """One normal close of a pre-existing, persistently idle CN launcher."""
        self.wait(0)
        if (not self.desktop.focused(window)
                or self.desktop.foreground_dialog(window)
                or self.desktop.locate(launcher, launcher=True) != window):
            raise FocusLost("国服启动器窗口已改变，未重开")
        if self.desktop.locate(self.game):
            return
        label = _launcher_label(vision.read(io.image()))
        if not label or not label.text.startswith("等待中"):
            raise DeviceError("启动器等待状态已改变，未重开")
        try:
            check_stopped()
        except ClientRunning:
            return
        if self.desktop.locate(launcher, launcher=True) != window or self.desktop.foreground_dialog(window):
            raise FocusLost("国服启动器窗口已改变，未重开")
        self.emit("log", message="国服启动器持续等待且无游戏进程，尝试正常退出并重开一次")
        self.wait(0)
        self._check_start_deadline()
        self.desktop.request_close(window)
        for tick in range(90):
            self.wait(.5)
            self._check_start_deadline()
            if self.desktop.locate(self.game):
                return
            if self.desktop.foreground_dialog(window):
                break
            if tick in (19, 59):
                self.emit("log", message="等待原国服启动器退出，未重复启动")
            if self.desktop.executable(window.pid) is not None:
                continue
            try:
                launchers = check_stopped()
            except ClientRunning:
                return
            # A failed path lookup alone does not prove the tray process exited.
            if window.pid in launchers:
                continue
            if launchers:
                raise DeviceError("检测到其他国服启动器进程，未重复启动")
            if self.desktop.locate(launcher, launcher=True) is not None:
                break
            self.wait(0)
            self._check_start_deadline()
            self._open_launcher(launcher)
            return self._launch_when_ready(launcher, vision)
        raise DeviceError("原启动器未退出，请检查启动器提示或从托盘退出后重试")

    def _check_launcher_dialog(self, window, vision):
        """A foreground prompt blocks activation even when its contents are unknown."""
        dialog = self.desktop.foreground_dialog(window)
        if not dialog:
            return False
        # Only examine the known small, centred configuration error. Do not
        # activate, dismiss or log arbitrary dialogs (e.g. account prompts).
        w, h = dialog.size
        if not (400 <= w <= 490 and 260 <= h <= 320) or any(
            abs(2 * (dialog.origin[i] - window.origin[i]) + dialog.size[i] - window.size[i]) > 24
            for i in (0, 1)
        ):
            return True
        try:
            view = vision.read(Channel(self.desktop, dialog, self.wait).image())
        except FocusLost:
            return True
        if launcher_config_error(view) and self.desktop.foreground_dialog(window) == dialog:
            raise DeviceError("官方启动器获取配置异常（-25），请稍后重试或退出并重开启动器")
        return True

    def _launch_when_ready(self, launcher, vision, *, previous_pids=()):
        """Bind only to the current launcher. Never retry a dispatched click."""
        started = time.monotonic()
        deadline = self.startup_deadline or started + 35
        max_attempts = int(self.startup_timeout / .4) + 1 if self.startup_deadline else 80
        bound = None
        io = None
        previous = None
        activated = False
        next_activation = 0
        last_reason = ""
        waiting = False
        idle_since = None
        idle_frames = 0
        attempts = 0

        def note(reason):
            nonlocal last_reason
            if reason != last_reason:
                self.emit("log", message=reason)
                last_reason = reason

        while time.monotonic() < deadline and attempts < max_attempts:
            attempts += 1
            if not waiting:
                idle_since = None
                idle_frames = 0
            waiting = False
            self.wait(max(0, min(.4, deadline - time.monotonic())))
            self._check_start_deadline()
            if self.desktop.locate(self.game):
                return
            window = self.desktop.locate(launcher, launcher=True)
            if not window:
                bound = io = previous = None
                note("正在等待国服启动器主窗口")
                continue
            if not activated:
                if self._check_launcher_dialog(window, vision):
                    note("国服启动器有前台弹窗，等待提示关闭")
                    continue
                # Keep polling for the game while Windows grants foreground access.
                # Only request focus before the first successful acquisition.
                if time.monotonic() >= next_activation:
                    require_input(self.desktop, window, "国服启动器")
                    if self.desktop.read(window.hwnd) != window:
                        note("国服启动器正在更换窗口，等待重新识别")
                        continue
                    self._check_start_deadline()
                    _request_activation(self.desktop, window, self.emit)
                    next_activation = time.monotonic() + (2 if next_activation else .4)
            if not self.desktop.focused(window):
                bound = io = previous = None
                note("国服启动器不在前台，请切回「白银之城」启动器，正在等待" if activated
                     else "正在尝试将国服启动器切到前台，确认前不会点击")
                continue
            activated = True
            if window != bound:
                require_input(self.desktop, window, "国服启动器")
                previous = None
                idle_since = None
                idle_frames = 0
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
            label = _launcher_label(view)
            if not label or label.text != "开始游戏":
                previous = None
                if label and label.text.startswith("等待中"):
                    waiting = True
                    if bound.pid in previous_pids:
                        if idle_since is None:
                            idle_since = time.monotonic()
                        idle_frames += 1
                    note("国服启动器显示「等待中」，正在检测客户端，未点击")
                    # Preserve the old 35 s idle threshold within the shared
                    # budget. A stuck pre-existing launcher may be reopened once.
                    if (idle_frames >= 3 and time.monotonic() - started >= 35
                            and time.monotonic() - idle_since >= 25):
                        break
                else:
                    note("国服启动器 · " + (view.guard or "等待「开始游戏」，请检查更新或登录提示"))
                continue
            button = label.point
            previous_pids = ()  # Never restart once a play button has been seen.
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
            self._check_start_deadline()
            try:
                io.click(*button)
            except FocusLost as exc:
                raise FocusLost("未能确认国服启动器在前台且按钮无遮挡，已停止启动") from exc
            self.emit("log", message="已点击开始游戏，等待 PC 客户端")
            return bound
        self._check_start_deadline()
        if waiting:
            try:
                check_stopped()
            except ClientRunning:
                return
            if (bound.pid in previous_pids and idle_since is not None
                    and idle_frames >= 3 and time.monotonic() - idle_since >= 25):
                return self._reopen_waiting_launcher(launcher, bound, vision, io)
            raise DeviceError("启动器一直显示「等待中」，未检测到游戏进程，请退出并重开官方启动器后重试")
        raise DeviceError(f"启动等待超时，未点击开始游戏 · {last_reason}")

    def _wait_for_client(self, launch):
        started = time.monotonic()
        deadline = self.startup_deadline or started + self.startup_timeout
        click_deadline = started + self.startup_timeout if launch and self.startup_deadline is not None else deadline
        next_status = 12
        final_checked = False

        def confirm_client():
            # A verified game process or stable window can credit launcher
            # time once. Never move the cutoff with each subsequent poll.
            nonlocal deadline
            if deadline >= click_deadline:
                return False
            self._check_start_deadline()
            deadline = self.startup_deadline = click_deadline
            return True

        while time.monotonic() < deadline:
            self.wait(max(0, min(.6, deadline - time.monotonic())))
            window = self.desktop.locate(self.game)
            if window:
                self.wait(max(0, min(1.2, deadline - time.monotonic())))
                self._check_start_deadline()
                if window == self.desktop.locate(self.game):
                    confirm_client()
                    return window
                continue
            if launch:
                self._check_launcher_dialog(*launch)
            now = time.monotonic()
            elapsed = int(now - started)
            # A late Play click may leave less time than the first status poll.
            final_probe = not final_checked and deadline < click_deadline and 0 < deadline - now <= 2
            if elapsed >= next_status or final_probe:
                final_checked |= final_probe
                next_status = elapsed + 20
                try:
                    check_stopped()
                except ClientRunning:
                    status_text = "游戏进程已启动，等待窗口"
                    if confirm_client():
                        status_text += "，从点击开始游戏起计时"
                except (ValueError, OSError, subprocess.TimeoutExpired):
                    status_text = "等待游戏窗口，请查看官方启动器"
                else:
                    status_text = "尚未检测到游戏进程，请查看官方启动器提示"
                self.emit("log", message=f"{status_text} · 已等待 {elapsed} 秒")
        raise DeviceError("启动超时，请检查官方启动器提示和运行权限")

    def prepare(self, vision, auto_launch):
        self.startup_deadline = None
        self._startup_resize_from = None
        window = self.desktop.locate(self.game)
        # prepare_entry consumes startup_deadline before the first splash frame.
        self._cold_launch = window is None
        if window and auto_launch and self.display_plan.start != "keep":
            self.emit("log", message="PC 客户端已在运行，跳过启动前设置，直接核对实际分辨率")
        if not window:
            if not auto_launch:
                raise DeviceError("未开启自动启动，请先进入 PC 国服")
            self.startup_deadline = time.monotonic() + self.startup_timeout
            self.emit("log", message=f"等待 PC 启动器和游戏窗口，限时 {self.startup_timeout} 秒")
            launch = None
            try:
                check_stopped()
            except ClientRunning:
                pass  # A running game may still be loading its window.
            else:
                root, _ = install()
                if root != self.root:
                    raise DeviceError("启动前 PC 安装目录已变化，请重新检测")
                launch = self._start(vision)
            window = self._wait_for_client(launch)
        require_resolution(window)
        # The same delay applies when attaching to an already running game.
        # The factory supplied by the worker caches this model across startup.
        if callable(vision):
            vision()
            self.wait(0)
            current = self.desktop.locate(self.game)
            if not current or current.pid != window.pid:
                raise FocusLost("初始化识别时 PC 客户端已变化，请重新检测")
            window = current
        self._check_start_deadline()
        deadline = self.startup_deadline or time.monotonic() + self.startup_timeout
        window = prepare_window(self.desktop, window, self.wait, self.emit, deadline=deadline)
        # A visible client can precede its first capturable frame. Only the
        # initial connection is retryable, never a capture or an input job.
        attempts = 0
        while True:
            try:
                self.channel = Channel(self.desktop, window, self.wait)
                break
            except CaptureNotReady:
                # A cold start shares the launcher's deadline. An already
                # running game has no startup timer, so limit attachment.
                if self.startup_deadline is None and attempts >= 2:
                    raise
                if not attempts:
                    self.emit("log", message="PC 截图通道尚未就绪，等待并重新核对游戏窗口")
                attempts += 1
                delay = min(.6 * attempts, 2)
                if self.startup_deadline is not None:
                    delay = max(0, min(delay, self.startup_deadline - time.monotonic()))
                self.wait(delay)
                self._check_start_deadline()
                current = self.desktop.locate(self.game)
                if not current or current.pid != window.pid or current.hwnd != window.hwnd:
                    raise FocusLost("截图连接时游戏窗口已变化，已停止") from None
                require_resolution(current)
                self.desktop.guard(current)
                window = current
        self._client = self.desktop.watch_client(window)
        self._startup_until = time.monotonic() + 120
        self.emit("info", **self.info())
        self.emit("log", message=f"PC 国服 · 已核对 {window.size[0]} × {window.size[1]} {status(window)[0]}，F10 停止输入")

    def _startup_frame_changed(self):
        """Rebind once before the first input, only for a verified frame switch."""
        if not self.channel:
            return False
        old = self.channel.window
        current = self.desktop.locate(self.game)
        if not current or current.pid != old.pid:
            return False
        require_resolution(current)
        if time.monotonic() >= getattr(self, "_startup_until", 0):
            return False
        if current.framed == old.framed or not self.desktop.focused(current):
            return False
        # A cold launch can replace a windowed splash with the monitor's
        # native fullscreen size. Never carry input across that switch.
        resized = current.size != old.size
        if resized and (not self._cold_launch or current.hwnd != old.hwnd
                        or not pc_aspect(current.size)):
            return False
        self.wait(.35)
        self.desktop.guard(current)
        require_input(self.desktop, current, "PC 国服")
        self._startup_until = 0
        self.channel = Channel(self.desktop, current, self.wait)
        self._needs_frame = True
        if resized:
            self._startup_resize_from = old.size
        reset_observations()
        self.emit("log", message=f"游戏启动后切换到{status(current)[0]}，已重新核对 {current.size[0]} × {current.size[1]}")
        self.emit("info", **self.info())
        return True

    def _wait_for_window(self, pause):
        """Wait without focus changes or input. Resume only at a new observation."""
        self._needs_frame = True
        reset_observations()
        if self.channel.release_failed:
            raise DeviceError("按键或鼠标未确认释放，无法继续")
        old = self.channel.window
        self.emit("log", message=f"{pause}，等待窗口恢复，最多 60 秒")
        if pause.assistant:
            self.emit("assistant_occluded")
        previous = None
        for _ in range(120):
            self.wait(.5)
            current = self.desktop.read(old.hwnd)
            if not current or current.hwnd != old.hwnd or current.pid != old.pid:
                raise FocusLost("原游戏窗口已关闭或被替换，已停止输入")
            try:
                self.desktop.guard(current, pause.point)
            except WindowPaused:
                previous = None
                continue
            if current.size != old.size:
                require_resolution(current)
                raise DeviceError("运行中分辨率发生变化，已停止输入。请重新运行。")
            if current != previous:
                previous = current
                continue
            if self.desktop.executable(current.pid) != self.game:
                raise FocusLost("游戏客户端已变化，已停止输入")
            # FramePool is bound to this HWND. Only its physical origin can
            # move between monitors, never the dimensions of the client.
            self.channel.window = current
            if old.framed != current.framed:
                self.emit("info", **self.info())
            self.emit("log", message="游戏窗口已恢复，重新读取当前画面")
            return
        raise FocusLost("等待游戏窗口恢复超时，已停止输入")

    def ensure_visible(self, x, y):
        """An obscured control needs a new recognition, never a delayed click."""
        if self._needs_frame:
            return False
        try:
            self.channel.guard((x, y))
            return True
        except WindowPaused as pause:
            self._wait_for_window(pause)
            return False

    def _input(self):
        if self._needs_frame:
            raise FocusLost("窗口恢复后尚未重新观察，已停止输入")
        self._startup_until = 0
        return self.channel

    def foreground(self):
        if not self.channel:
            return False
        if self.desktop.focused(self.channel.window):
            return True
        try:
            self.desktop.guard(self.channel.window)
        except WindowPaused as pause:
            self._wait_for_window(pause)
            return True
        except FocusLost:
            pass
        return self._startup_frame_changed()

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
        # After the window disappears the shipping process can take another
        # 20–30 seconds to exit. Send a single close, never dismiss dialogs.
        for tick in range(90):
            self.wait(0.5)
            if tick == 19:
                if self.desktop.locate(self.game) is not None:
                    break
                self.emit("log", message="游戏窗口已关闭，等待客户端进程退出")
            if self.desktop.executable(window.pid) != self.game:
                try:
                    check_stopped()
                except ClientRunning:
                    continue
                if self.display_plan.exit != "keep":
                    self.emit("log", message="PC 客户端已退出，正在核对游戏分辨率配置")
                    self.change_display(closing=True)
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
            require_resolution(window)
            self.channel = Channel(self.desktop, window, self.wait)
        try:
            frame = self.channel.image()
        except WindowPaused as pause:
            self._wait_for_window(pause)
            frame = self.channel.image()
        except FocusLost:
            if not self._startup_frame_changed():
                raise
            frame = self.channel.image()
        if self._startup_resize_from:
            frame.info["msa_startup_from"] = self._startup_resize_from
            self._startup_resize_from = None
        self._needs_frame = False
        return frame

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

    def next_interaction(self):
        self._input().next_interaction()

    def coffee_space(self, ms=65):
        """Space submits a café step. Holding it controls the heat gauge."""
        if type(ms) is not int or not 40 <= ms <= 1230:
            raise DeviceError("工坊空格键时长超出范围")
        self._input().hold([0x20], ms)

    def short_press(self, x, y, duration_ms):
        self._input().attack(duration_ms)

    def combat_action(self, move, ms):
        key = {"技能": "E", "技能长按": "E", "绝技": "Q"}.get(move.name)
        if move.name == "切换角色":
            if move.slot not in (1, 2, 3, 4):
                raise DeviceError("未核实 PC 编队序号，已停止")
            key = str(move.slot)
        try:
            if key:
                self._input().hold([ord(key)], ms)
            elif move.name in ("普攻", "普攻长按"):
                self._input().attack(ms)
            else:
                raise DeviceError("未知 PC 战斗操作，已停止")
        except WindowPaused as pause:
            # Channel has already released held keys/buttons before this wait.
            self._wait_for_window(pause)
            raise StaleFrame("战斗中断，等待新画面") from pause

    def gesture(self, x, y, xx, yy, ms):
        self._input().drag(x, y, xx, yy, ms)

    def drag_list(self, x, y, xx, yy):
        self._input().drag(x, y, xx, yy, 160, stepped=True)

    def drag_cards(self, x, y, xx, yy, flick):
        self._input().drag_cards(x, y, xx, yy, flick=flick)

    def wheel_cards(self, x, y, direction):
        self._input().wheel_cards(x, y, direction)

    @contextmanager
    def _motion(self):
        """Abandon a partial movement. The caller must observe before any new input."""
        try:
            yield self._input()
        except WindowPaused as pause:
            self._wait_for_window(pause)

    def walk(self, dx, dy, ms):
        keys = [ord("W" if dy < 0 else "S")]
        if abs(dx) >= 19:
            keys.append(ord("D" if dx > 0 else "A"))
        with self._motion() as channel:
            channel.hold(keys, ms)

    def turn(self, dx, dy, ms):
        steps = max(1, ms // 32)
        with self._motion() as channel:
            for i in range(steps):
                channel.guard()
                checked(
                    channel.io.post_relative_move(
                        round((i + 1) * dx / steps) - round(i * dx / steps),
                        round((i + 1) * dy / steps) - round(i * dy / steps),
                    )
                )
                self.wait(ms / steps / 1000)
