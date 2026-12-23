"""Windows client pixels, verified executable identity and foreground-only input."""

from __future__ import annotations

import ctypes as ct
from contextlib import suppress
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
        u.GetWindowRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT)]
        u.GetWindowRect.restype = wt.BOOL
        u.ClientToScreen.argtypes = [wt.HWND, ct.POINTER(wt.POINT)]
        u.ClientToScreen.restype = wt.BOOL
        u.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
        u.GetWindowThreadProcessId.restype = wt.DWORD
        u.GetWindowLongW.argtypes = [wt.HWND, ct.c_int]
        u.GetWindowLongW.restype = wt.LONG
        u.GetForegroundWindow.argtypes = []
        u.GetForegroundWindow.restype = wt.HWND
        u.IsIconic.argtypes = u.IsZoomed.argtypes = [wt.HWND]
        u.IsIconic.restype = u.IsZoomed.restype = wt.BOOL
        u.ShowWindowAsync.argtypes = [wt.HWND, ct.c_int]
        u.ShowWindowAsync.restype = wt.BOOL
        u.SetForegroundWindow.argtypes = [wt.HWND]
        u.SetForegroundWindow.restype = wt.BOOL
        u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        u.PostMessageW.restype = wt.BOOL
        u.SystemParametersInfoW.argtypes = [wt.UINT, wt.UINT, wt.LPVOID, wt.UINT]
        u.SystemParametersInfoW.restype = wt.BOOL
        u.SetWindowPos.argtypes = [
            wt.HWND,
            wt.HWND,
            ct.c_int,
            ct.c_int,
            ct.c_int,
            ct.c_int,
            wt.UINT,
        ]
        u.SetWindowPos.restype = wt.BOOL
        u.WindowFromPoint.argtypes = [wt.POINT]
        u.WindowFromPoint.restype = wt.HWND
        u.GetAncestor.argtypes = [wt.HWND, wt.UINT]
        u.GetAncestor.restype = wt.HWND
        u.GetAsyncKeyState.argtypes = [ct.c_int]
        u.GetAsyncKeyState.restype = ct.c_short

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

    def activate(self, window):
        if self.u.IsIconic(window.hwnd) or self.u.IsZoomed(window.hwnd):
            self.u.ShowWindowAsync(window.hwnd, 9)
        if self.u.GetForegroundWindow() != window.hwnd:
            self.u.SetForegroundWindow(window.hwnd)

    def guard(self, window, point=None):
        self._ensure_thread_dpi()
        if self.u.GetAsyncKeyState(0x79) & 0x8000:
            raise DeviceError("已按 F10，停止 PC 输入")
        if not self.focused(window):
            current = self.read(window.hwnd)
            if current and current.pid == window.pid and current.size != window.size:
                before, after = window.size, current.size
                raise FocusLost(
                    f"游戏客户区从 {before[0]} × {before[1]} 变为 {after[0]} × {after[1]}，已停止输入"
                )
            if current and current.pid == window.pid:
                if current.framed != window.framed:
                    raise FocusLost("游戏切换了全屏或窗口模式，已停止输入")
                if self.u.IsIconic(current.hwnd):
                    raise FocusLost("游戏已最小化，已停止输入")
                if current.origin != window.origin:
                    raise FocusLost("游戏窗口位置已变化，已停止输入")
                raise FocusLost("游戏已切到后台，已停止输入")
            raise FocusLost("原游戏窗口已关闭或被替换，已停止输入")
        if point is not None:
            x, y = point
            w, h = window.size
            if not 0 <= x < w or not 0 <= y < h:
                raise DeviceError("操作位置超出游戏客户区")
            left, top = window.origin
            target = self.u.WindowFromPoint(wt.POINT(left + x, top + y))
            if not target or self.u.GetAncestor(target, 2) != window.hwnd:
                raise FocusLost("目标被其他窗口遮挡，已停止输入")

    def request_close(self, window):
        self.guard(window)
        if not self.u.PostMessageW(window.hwnd, 0x0010, 0, 0):  # WM_CLOSE
            raise DeviceError("游戏窗口拒绝了关闭请求，请检查运行权限")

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
                with suppress(Exception):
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
            with suppress(Exception):
                self.io.post_touch_up().wait()

    def attack(self, ms):
        x, y = (n // 2 for n in self.window.size)
        self.guard((x, y))
        checked(self.io.post_touch_down(x, y))
        try:
            self.pause(ms)
        finally:
            with suppress(Exception):
                self.io.post_touch_up().wait()
