"""Windows client pixels, verified executable identity and foreground-only input."""

from __future__ import annotations

import ctypes as ct
import os
from contextlib import contextmanager
from ctypes import wintypes as wt
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from PIL import Image

from .adb import DeviceError, FocusLost
from .viewport import check_combat_frame, pc_aspect

TARGET = (1920, 1080)
CAPTION = 0x00C00000


class _MouseInput(ct.Structure):
    _fields_ = [
        ("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ct.c_size_t),
    ]


class _MouseEvent(ct.Structure):
    # MOUSEINPUT is the largest member of the Win32 INPUT union.
    _fields_ = [("type", wt.DWORD), ("mi", _MouseInput)]


def resolution_message(size):
    return (
        f"PC 游戏画面为 {size[0]} × {size[1]}，"
        "请在游戏设置中选择 16:9 或 21:9 画面（如 1920 × 1080 或 3440 × 1440）后重试"
    )


@dataclass(frozen=True)
class Window:
    hwnd: int
    pid: int
    origin: tuple[int, int]
    size: tuple[int, int]
    framed: bool


class CaptureNotReady(DeviceError):
    """Initial FramePool connection failed before this channel sent any input."""


class WindowPaused(FocusLost):
    """Only a verified, still-bound client can wait for visibility to return."""

    def __init__(self, message, *, point=None, assistant=False):
        super().__init__(message)
        self.point = point
        self.assistant = assistant


class Desktop:
    def __init__(self):
        u = self.u = ct.WinDLL("user32", use_last_error=True)
        k = self.k = ct.WinDLL("kernel32", use_last_error=True)
        a = self.a = ct.WinDLL("advapi32", use_last_error=True)
        u.SetProcessDpiAwarenessContext.argtypes = [wt.HANDLE]
        u.SetProcessDpiAwarenessContext.restype = wt.BOOL
        u.SetThreadDpiAwarenessContext.argtypes = [wt.HANDLE]
        u.SetThreadDpiAwarenessContext.restype = wt.HANDLE
        u.GetThreadDpiAwarenessContext.argtypes = []
        u.GetThreadDpiAwarenessContext.restype = wt.HANDLE
        u.GetAwarenessFromDpiAwarenessContext.argtypes = [wt.HANDLE]
        u.GetAwarenessFromDpiAwarenessContext.restype = ct.c_int
        # Set process-wide Per-Monitor V2 DPI awareness so MaaFramework's C++
        # callback threads see the same physical pixels as the main thread.
        if not u.SetProcessDpiAwarenessContext(-4):
            self._ensure_thread_dpi()
        k.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k.OpenProcess.restype = wt.HANDLE
        k.GetExitCodeProcess.argtypes = [wt.HANDLE, ct.POINTER(wt.DWORD)]
        k.GetExitCodeProcess.restype = wt.BOOL
        k.QueryFullProcessImageNameW.argtypes = [
            wt.HANDLE,
            wt.DWORD,
            wt.LPWSTR,
            ct.POINTER(wt.DWORD),
        ]
        k.QueryFullProcessImageNameW.restype = wt.BOOL
        k.CloseHandle.argtypes = [wt.HANDLE]
        k.CloseHandle.restype = wt.BOOL
        a.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ct.POINTER(wt.HANDLE)]
        a.OpenProcessToken.restype = wt.BOOL
        a.GetTokenInformation.argtypes = [
            wt.HANDLE,
            ct.c_int,
            wt.LPVOID,
            wt.DWORD,
            ct.POINTER(wt.DWORD),
        ]
        a.GetTokenInformation.restype = wt.BOOL
        self.callback = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        u.EnumWindows.argtypes = [self.callback, wt.LPARAM]
        u.EnumWindows.restype = wt.BOOL
        u.IsWindowVisible.argtypes = [wt.HWND]
        u.IsWindowVisible.restype = wt.BOOL
        u.GetClientRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT)]
        u.GetClientRect.restype = wt.BOOL
        u.ClientToScreen.argtypes = [wt.HWND, ct.POINTER(wt.POINT)]
        u.ClientToScreen.restype = wt.BOOL
        u.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
        u.GetWindowThreadProcessId.restype = wt.DWORD
        u.GetWindowLongW.argtypes = [wt.HWND, ct.c_int]
        u.GetWindowLongW.restype = wt.LONG
        u.GetForegroundWindow.argtypes = []
        u.GetForegroundWindow.restype = wt.HWND
        u.IsIconic.argtypes = [wt.HWND]
        u.IsIconic.restype = wt.BOOL
        u.ShowWindowAsync.argtypes = [wt.HWND, ct.c_int]
        u.ShowWindowAsync.restype = wt.BOOL
        u.SetForegroundWindow.argtypes = [wt.HWND]
        u.SetForegroundWindow.restype = wt.BOOL
        u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        u.PostMessageW.restype = wt.BOOL
        u.WindowFromPoint.argtypes = [wt.POINT]
        u.WindowFromPoint.restype = wt.HWND
        u.GetCursorPos.argtypes = [ct.POINTER(wt.POINT)]
        u.GetCursorPos.restype = wt.BOOL
        u.GetAncestor.argtypes = [wt.HWND, wt.UINT]
        u.GetAncestor.restype = wt.HWND
        u.GetAsyncKeyState.argtypes = [ct.c_int]
        u.GetAsyncKeyState.restype = ct.c_short
        u.GetSystemMetrics.argtypes = [ct.c_int]
        u.GetSystemMetrics.restype = ct.c_int
        u.SendInput.argtypes = [wt.UINT, ct.POINTER(_MouseEvent), ct.c_int]
        u.SendInput.restype = wt.UINT

    def _ensure_thread_dpi(self):
        u = self.u
        if (
            u.GetAwarenessFromDpiAwarenessContext(u.GetThreadDpiAwarenessContext()) != 2
            and not u.SetThreadDpiAwarenessContext(-4)
        ):
            raise DeviceError("无法确认 Windows 像素缩放，未操作")

    def executable(self, pid):
        process = self.k.OpenProcess(0x1000, False, pid)
        if not process:
            return None
        try:
            name = ct.create_unicode_buffer(32768)
            size = wt.DWORD(len(name))
            if self.k.QueryFullProcessImageNameW(process, 0, name, ct.byref(size)):
                return Path(name.value)
        finally:
            self.k.CloseHandle(process)

    def watch_client(self, window):
        # Read-only process handle. Keeping it prevents PID reuse during a run.
        handle = self.k.OpenProcess(0x1000, False, window.pid)
        if handle and self.read(window.hwnd) != window:
            self.k.CloseHandle(handle)
            return None
        return handle

    def client_exit_code(self, handle):
        code = wt.DWORD()
        if handle and self.k.GetExitCodeProcess(handle, ct.byref(code)):
            return code.value

    def elevated(self, pid):
        """Query only the Windows elevation flag, without changing either process."""
        process = self.k.OpenProcess(0x1000, False, pid)
        if not process:
            return None
        api = self.a
        token, flag, size = wt.HANDLE(), wt.DWORD(), wt.DWORD()
        try:
            if not api.OpenProcessToken(wt.HANDLE(process), 8, ct.byref(token)):
                return None
            if api.GetTokenInformation(
                token, 20, ct.byref(flag), ct.sizeof(flag), ct.byref(size)
            ):
                return bool(flag.value)
        finally:
            if token.value:
                self.k.CloseHandle(token)
            self.k.CloseHandle(process)

    def read(self, hwnd):
        self._ensure_thread_dpi()
        u = self.u
        rect, pt, pid = wt.RECT(), wt.POINT(), wt.DWORD()
        if not (
            u.IsWindowVisible(hwnd)
            and u.GetClientRect(hwnd, ct.byref(rect))
            and u.ClientToScreen(hwnd, ct.byref(pt))
            and u.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        ):
            return None
        style = u.GetWindowLongW(hwnd, -16)
        return Window(
            hwnd,
            pid.value,
            (pt.x, pt.y),
            (rect.right, rect.bottom),
            style & CAPTION == CAPTION,
        )

    def locate(self, exe, *, launcher=False):
        choices = []

        def visit(hwnd, unused):
            window = self.read(hwnd)
            if not window or (
                (window.size[0] < 640 or window.size[1] < 360)
                and not self.u.IsIconic(hwnd)
            ):
                return True
            path = self.executable(window.pid)
            if path is None:
                return True
            if launcher:
                if (
                    path.name.lower() == "silverpalacelaunchercn.exe"
                    and path.parent.parent == exe.parent
                ):
                    choices.append(window)
            elif path == exe:
                choices.append(window)
            return True

        if not self.u.EnumWindows(self.callback(visit), 0):
            raise DeviceError("无法读取 PC 窗口列表")
        if len(choices) > 1:
            raise DeviceError("有多个匹配的国服窗口，请仅保留一个")
        return choices[0] if choices else None

    def focused(self, window):
        return bool(
            window
            and self.u.GetForegroundWindow() == window.hwnd
            and not self.u.IsIconic(window.hwnd)
            and self.read(window.hwnd) == window
        )

    def foreground_dialog(self, owner):
        """Return a foreground secondary window of this exact process only."""
        hwnd = self.u.GetForegroundWindow()
        if not hwnd or hwnd == owner.hwnd or self.read(owner.hwnd) != owner:
            return None
        other = self.read(hwnd)
        if other and other.pid == owner.pid and self.focused(other):
            return other
        return None

    def activate(self, window):
        # Restore a minimized client only. Restoring a maximized client
        # would change the user's chosen resolution.
        if self.u.IsIconic(window.hwnd):
            self.u.ShowWindowAsync(window.hwnd, 9)
        if self.u.GetForegroundWindow() != window.hwnd:
            self.u.SetForegroundWindow(window.hwnd)

    def guard(self, window, point=None):
        self._ensure_thread_dpi()
        # Reading the state also consumes the short-tap bit. Stop here if the
        # input guard sees it before the worker's F10 watcher.
        if self.u.GetAsyncKeyState(0x79) & 0x8001:
            raise DeviceError("已按 F10，停止 PC 输入")
        if not self.focused(window):
            current = self.read(window.hwnd)
            if current and current.pid == window.pid and self.u.IsIconic(current.hwnd):
                raise WindowPaused("游戏已最小化，已停止输入")
            if current and current.pid == window.pid and current.size != window.size:
                if pc_aspect(window.size) and not pc_aspect(current.size):
                    raise DeviceError(resolution_message(current.size))
                before, after = window.size, current.size
                raise FocusLost(
                    f"游戏客户区从 {before[0]} × {before[1]} 变为 {after[0]} × {after[1]}，已停止输入"
                )
            if current and current.pid == window.pid:
                if current.framed != window.framed:
                    raise WindowPaused("游戏切换了全屏或窗口模式，已停止输入")
                if current.origin != window.origin:
                    raise WindowPaused("游戏窗口位置已变化，已停止输入")
                raise WindowPaused("游戏已切到后台，已停止输入")
            raise FocusLost("原游戏窗口已关闭或被替换，已停止输入")
        if point is not None:
            x, y = point
            w, h = window.size
            if not 0 <= x < w or not 0 <= y < h:
                raise DeviceError("操作位置超出游戏客户区")
            left, top = window.origin
            target = self.u.WindowFromPoint(wt.POINT(left + x, top + y))
            owner = self.u.GetAncestor(target, 2) if target else None
            if owner != window.hwnd:
                covered_by = self.read(owner) if owner and os.getenv("MSA_PIPE") == "1" else None
                if covered_by and str(covered_by.pid) == os.getenv("MSA_DESKTOP_PID"):
                    raise WindowPaused("目标被助手窗口遮挡，已停止输入", point=point, assistant=True)
                raise WindowPaused("目标被其他窗口遮挡，已停止输入", point=point)

    def cursor(self, window):
        self._ensure_thread_dpi()
        pt = wt.POINT()
        if not self.u.GetCursorPos(ct.byref(pt)):
            raise DeviceError("无法核实鼠标位置，未切换交互选项")
        return pt.x - window.origin[0], pt.y - window.origin[1]

    def mouse_input(self, flags, x=0, y=0, *, data=0):
        event = _MouseEvent(0, _MouseInput(x, y, data & 0xffffffff, flags, 0, 0))
        if self.u.SendInput(1, ct.byref(event), ct.sizeof(event)) != 1:
            raise DeviceError("Windows 鼠标输入失败，请检查窗口和权限")

    def request_close(self, window):
        self.guard(window)
        if not self.u.PostMessageW(window.hwnd, 0x0010, 0, 0):  # WM_CLOSE
            raise DeviceError("游戏窗口拒绝了关闭请求，请检查运行权限")


def checked(job):
    if not job.wait().succeeded:
        raise DeviceError("PC 画面或输入请求失败，请检查游戏窗口和运行权限")
    return job


@contextmanager
def _release_inputs(channel):
    """Release every pressed key in reverse order, even after cancellation."""
    releases = []
    completed = False
    try:
        yield releases
        completed = True
    finally:
        failure = None
        for release, args in reversed(releases):
            try:
                checked(release(*args))
            except Exception as exc:  # noqa: BLE001 - always release the remaining inputs
                failure = exc
                channel.release_failed = True
        if completed and failure is not None:
            raise DeviceError("PC 按键或鼠标释放失败，已停止输入。请检查游戏窗口。") from failure


class Channel:
    """One controller is bound to one window for the entire run."""

    release_failed = False

    def __init__(self, desktop, window, wait):
        from maa.controller import Win32Controller
        from maa.define import LoggingLevelEnum
        from maa.define import MaaWin32ScreencapMethodEnum as Capture
        from maa.tasker import Tasker

        self.desktop, self.window, self.wait = desktop, window, wait
        Tasker.set_stdout_level(LoggingLevelEnum.Off)
        Tasker.set_log_dir("")
        Tasker.set_save_on_error(False)
        self.io = Win32Controller(window.hwnd, Capture.FramePool)
        if not self.io.set_screenshot_use_raw_size(True):
            raise DeviceError("无法使用原始窗口尺寸")
        if not self.io.post_connection().wait().succeeded:
            raise CaptureNotReady("无法连接 PC 窗口截图通道，请检查窗口状态和运行权限")

    def guard(self, point=None):
        self.wait(0)
        if self.release_failed:
            raise DeviceError("上一次按键或鼠标释放失败，请检查游戏窗口后重新运行")
        self.desktop.guard(self.window, point)

    def image(self):
        import numpy as np

        self.guard()
        try:
            array = checked(self.io.post_screencap()).get()
        finally:
            # A minimize during capture can also make the frame job fail.
            self.guard()
        if (array is None or array.ndim != 3 or array.shape[2] not in (3, 4)
                or array.shape[:2][::-1] != self.window.size or array.dtype != np.uint8):
            raise DeviceError("PC 截图与游戏客户区尺寸不一致，已停止")
        # Decode packed pixels directly. Reversing the last axis with a
        # negative stride forces a per-pixel copy on every 1080p frame.
        mode = "BGR" if array.shape[2] == 3 else "BGRX"
        pixels = np.ascontiguousarray(array)
        frame = Image.frombytes("RGB", self.window.size, pixels, "raw", mode)
        # FramePool returns an owned snapshot. Use the same validated BGR
        # buffer for the café resize instead of packing 1080p RGB back to BGR.
        if mode == "BGR" and pixels.flags.owndata:
            frame.info["msa_bgr"] = pixels
        return frame

    def click(self, x, y):
        self.guard((x, y))
        checked(self.io.post_click(x, y))

    def next_interaction(self):
        self.guard(self.desktop.cursor(self.window))
        checked(self.io.post_scroll(0, -120))

    def _guard_card_cursor(self, x, y):
        cursor = self.desktop.cursor(self.window)
        self.guard(cursor)
        if max(abs(x - cursor[0]), abs(y - cursor[1])) > 5:
            raise FocusLost("鼠标已离开历练目录目标位置，已停止操作")

    def wheel_cards(self, x, y, direction):
        self.guard((x, y))
        checked(self.io.post_touch_move(x, y))
        self.pause(120)
        # Eight detents shift the strip about 50 normalized pixels, well
        # above the recognition tolerance for a single title.
        for index in range(8):
            if index:
                self.wait(.035)
            self._guard_card_cursor(x, y)
            self.desktop.mouse_input(0x0800, data=-120 * direction)  # WHEEL

    def hold(self, keys, ms):
        with _release_inputs(self) as releases:
            for key in keys:
                self.guard()
                if not releases:
                    check_combat_frame()
                checked(self.io.post_key_down(key))
                releases.append((self.io.post_key_up, (key,)))
            self.pause(ms)

    def pause(self, ms):
        while ms > 0:
            self.wait(min(40, ms) / 1000)
            self.guard()
            ms -= 40

    def drag_cards(self, x, y, xx, yy, *, flick):
        """One foreground left-button drag, sampled on an elapsed-time axis."""
        self.guard((x, y))
        self.guard((xx, yy))
        desktop = self.desktop
        duration = .320 if flick else .600
        # SM_X/Y/CX/CYVIRTUALSCREEN include secondary displays at negative origins.
        left, top, width, height = (desktop.u.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        if min(width, height) <= 0:
            raise DeviceError("无法核实桌面坐标，未拖动")
        ox, oy = self.window.origin

        def move(px, py):
            self.guard((px, py))
            # Absolute, virtual desktop, no mouse-move coalescing. Aim at
            # pixel centres, so both display scaling and origin are accounted for.
            ax = ((ox + px - left) * 65536 + 32768) // width
            ay = ((oy + py - top) * 65536 + 32768) // height
            if not (0 <= ax < 65536 and 0 <= ay < 65536):
                raise FocusLost("历练目录已移出桌面，停止拖动")
            desktop.mouse_input(0x8000 | 0x4000 | 0x2000 | 0x0001, ax, ay)

        if desktop.u.GetAsyncKeyState(0x01) & 0x8000:
            raise FocusLost("鼠标左键已按下，未拖动")
        move(x, y)
        self.pause(120)
        self._guard_card_cursor(x, y)
        if desktop.u.GetAsyncKeyState(0x01) & 0x8000:
            raise FocusLost("鼠标左键已按下，未拖动")
        desktop.mouse_input(0x0002)  # LEFTDOWN
        try:
            self.pause(100)
            started = perf_counter()
            while True:
                self.wait(.010)
                t = min(1.0, (perf_counter() - started) / duration)
                # Build speed continuously and let go without decelerating.
                fraction = t * (.2 + .8 * t) if flick else t
                move(round(x + (xx - x) * fraction), round(y + (yy - y) * fraction))
                if t == 1:
                    break
        finally:
            # Release at the last moving sample to preserve scroll inertia,
            # including cleanup if the focus guard or F10 interrupted us.
            desktop.mouse_input(0x0004)  # LEFTUP
        self._guard_card_cursor(xx, yy)

    def drag(self, x, y, xx, yy, ms, *, stepped=False):
        self.guard((x, y))
        self.guard((xx, yy))
        if stepped:
            # The PC list can ignore the start of a continuous swipe. Hover
            # over its blank centre before pressing, then move one row at a time.
            checked(self.io.post_touch_move(x, y))
            self.pause(120)
            self.guard((x, y))
            cx, cy = self.desktop.cursor(self.window)
            if max(abs(x - cx), abs(y - cy)) > 5:
                raise FocusLost("鼠标已离开纪事列表，未拖动")
        check_combat_frame()
        checked(self.io.post_touch_down(x, y))
        with _release_inputs(self) as releases:
            releases.append((self.io.post_touch_up, ()))
            if stepped:
                self.pause(100)
            steps = 2 if stepped else max(1, ms // 32)
            for i in range(1, steps + 1):
                self.wait(ms / steps / 1000)
                point = round(x + (xx - x) * i / steps), round(y + (yy - y) * i / steps)
                self.guard(point)
                checked(self.io.post_touch_move(*point))
            if stepped:
                self.pause(220)  # Release after list inertia has stopped.

    def attack(self, ms):
        x, y = (n // 2 for n in self.window.size)
        self.guard((x, y))
        check_combat_frame()
        checked(self.io.post_touch_down(x, y))
        with _release_inputs(self) as releases:
            releases.append((self.io.post_touch_up, ()))
            self.pause(ms)
