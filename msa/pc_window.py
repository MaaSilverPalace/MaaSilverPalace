"""Windows client pixels, verified executable identity and foreground-only input."""

from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from .adb import DeviceError, FocusLost

TARGET = (1920, 1080)
CAPTION = 0x00C00000


@dataclass(frozen=True)
class Window:
    hwnd: int
    pid: int
    origin: tuple[int, int]
    size: tuple[int, int]
    framed: bool

    @property
    def ready(self):
        return self.size == TARGET and self.framed


class Desktop:
    def __init__(self):
        u = self.u = ct.WinDLL("user32", use_last_error=True)
        k = self.k = ct.WinDLL("kernel32", use_last_error=True)
        u.SetThreadDpiAwarenessContext.argtypes = [wt.HANDLE]
        u.SetThreadDpiAwarenessContext.restype = wt.HANDLE
        if not u.SetThreadDpiAwarenessContext(-4):
            raise DeviceError("无法确认 Windows 像素缩放，未操作")
        k.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k.OpenProcess.restype = wt.HANDLE
        k.QueryFullProcessImageNameW.argtypes = [
            wt.HANDLE,
            wt.DWORD,
            wt.LPWSTR,
            ct.POINTER(wt.DWORD),
        ]
        k.CloseHandle.argtypes = [wt.HANDLE]
        u.GetForegroundWindow.restype = wt.HWND
        u.IsIconic.argtypes = u.IsZoomed.argtypes = [wt.HWND]
        u.ShowWindowAsync.argtypes = [wt.HWND, ct.c_int]
        u.SetForegroundWindow.argtypes = [wt.HWND]
        u.WindowFromPoint.argtypes = [wt.POINT]
        u.WindowFromPoint.restype = wt.HWND
        u.GetAncestor.argtypes = [wt.HWND, wt.UINT]
        u.GetAncestor.restype = wt.HWND
        u.GetAsyncKeyState.restype = ct.c_short
        self.callback = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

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

    def elevated(self, pid):
        """Query only the Windows elevation flag, without changing either process."""
        process = self.k.OpenProcess(0x1000, False, pid)
        if not process:
            return None
        api = ct.WinDLL("advapi32", use_last_error=True)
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

    def activate(self, window):
        if self.u.IsIconic(window.hwnd) or self.u.IsZoomed(window.hwnd):
            self.u.ShowWindowAsync(window.hwnd, 9)
        if self.u.GetForegroundWindow() != window.hwnd:
            self.u.SetForegroundWindow(window.hwnd)

    def guard(self, window, point=None):
        if self.u.GetAsyncKeyState(0x79) & 0x8000:
            raise DeviceError("已按 F10，停止 PC 输入")
        if not self.focused(window):
            raise FocusLost("游戏已切到后台、最小化或窗口已变化，已停止输入")
        if point is not None:
            x, y = point
            w, h = window.size
            if not 0 <= x < w or not 0 <= y < h:
                raise DeviceError("操作位置超出游戏客户区")
            left, top = window.origin
            target = self.u.WindowFromPoint(wt.POINT(left + x, top + y))
            if not target or self.u.GetAncestor(target, 2) != window.hwnd:
                raise FocusLost("目标被其他窗口遮挡，已停止输入")

    def resize(self, window):
        self.guard(window)
        if not window.framed:
            raise DeviceError("当前为全屏，请在游戏内选择窗口模式或退出后重新检测")
        outer = wt.RECT()
        if not self.u.GetWindowRect(window.hwnd, ct.byref(outer)):
            raise DeviceError("无法读取游戏窗口边界")
        # Include the actual frame margins at this window's current DPI.
        w = TARGET[0] + outer.right - outer.left - window.size[0]
        h = TARGET[1] + outer.bottom - outer.top - window.size[1]
        area = wt.RECT()
        if not self.u.SystemParametersInfoW(48, 0, ct.byref(area), 0):
            raise DeviceError("无法读取桌面可用区域")
        x = max(area.left, (area.left + area.right - w) // 2)
        y = max(area.top, (area.top + area.bottom - h) // 2)
        if not self.u.SetWindowPos(window.hwnd, 0, x, y, w, h, 0x0014):
            raise DeviceError("游戏拒绝调整窗口，请检查游戏和助手的运行权限")


def checked(job):
    if not job.wait().succeeded:
        raise DeviceError("PC 画面或输入请求失败，请检查游戏窗口和运行权限")
    return job


class Channel:
    """One controller is bound to one window for the entire run."""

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
        checked(self.io.post_connection())

    def guard(self, point=None):
        self.wait(0)
        self.desktop.guard(self.window, point)

    def image(self):
        self.guard()
        array = checked(self.io.post_screencap()).get()
        self.guard()
        if array is None or array.shape[:2][::-1] != self.window.size:
            raise DeviceError("PC 截图与游戏客户区尺寸不一致，已停止")
        return Image.fromarray(array[:, :, 2::-1])

    def click(self, x, y):
        self.guard((x, y))
        checked(self.io.post_click(x, y))

    def hold(self, keys, ms):
        down = []
        try:
            for key in keys:
                self.guard()
                checked(self.io.post_key_down(key))
                down.append(key)
            self.pause(ms)
        finally:
            for key in reversed(down):
                self.io.post_key_up(key).wait()

    def pause(self, ms):
        while ms > 0:
            self.wait(min(40, ms) / 1000)
            self.guard()
            ms -= 40

    def drag(self, x, y, xx, yy, ms):
        self.guard((x, y))
        self.guard((xx, yy))
        checked(self.io.post_touch_down(x, y))
        try:
            steps = max(1, ms // 32)
            for i in range(1, steps + 1):
                self.wait(ms / steps / 1000)
                point = round(x + (xx - x) * i / steps), round(y + (yy - y) * i / steps)
                self.guard(point)
                checked(self.io.post_touch_move(*point))
        finally:
            self.io.post_touch_up().wait()

    def attack(self, ms):
        x, y = (n // 2 for n in self.window.size)
        self.guard((x, y))
        checked(self.io.post_touch_down(x, y))
        try:
            self.pause(ms)
        finally:
            self.io.post_touch_up().wait()
