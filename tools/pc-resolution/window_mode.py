"""Local Silver Palace CN display helper. All actions require an explicit choice."""
import ctypes as ct
from ctypes import wintypes as wt
import json
from pathlib import Path
import re
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools import pc_resolution as pc

TARGET = (1920, 1080)


def local_mode(data):
    modes = [tab["setting_list"]["100002"]["value"]
             for system in data if system["system"] == "GameSetting"
             for version in system["versions"] if version["version"] == 1
             for param in version["params"] if param["param"] == "LocalCommonSetting"
             for tab in param["paramValue"] if isinstance(tab["setting_list"], dict)
             and "100002" in tab["setting_list"]]
    if len(modes) != 1 or type(modes[0]) is not int or modes[0] not in (1, 2):
        raise ValueError("无法识别当前游戏的窗口模式，未修改。")
    return modes[0]


def change_json(raw, pattern, get, value):
    # Preserve the surrounding bytes, including all other preferences.
    data = json.loads(raw)
    old = get(data)
    matches = list(re.finditer(pattern, raw))
    if len(matches) != 1 or type(old) is not int or int(matches[0][1]) != old:
        raise ValueError("配置项缺失、重复或格式变化，未修改。")
    a, b = matches[0].span(1)
    new = raw[:a] + str(value).encode("ascii") + raw[b:]
    if get(json.loads(new)) != value:
        raise ValueError("配置目标不匹配，未修改。")
    return old, new


def checked_replace(ini, before, after):
    with ini.open("r+b") as f:
        if f.read() != before:
            raise ValueError("配置有变化，已取消。")

        def write_checked(data):
            f.seek(0)
            f.write(data)
            f.truncate()
            f.seek(0)
            if f.read() != data:
                raise OSError("写入校验失败")

        try:
            write_checked(after)
        except (OSError, KeyboardInterrupt):
            write_checked(before)
            raise


def save(ini, desired, backups, *, mode, index):
    pc.check_stopped()
    cache = ini.parents[2] / "LocalCache"
    common = cache / "Common.json"
    graphics = cache / "GraphicsQuality.json"
    paths = (ini, graphics, common)
    before = {p: p.read_bytes() for p in paths}
    old, after = {}, {}
    old["ini"], after[ini] = pc.display_settings(before[ini], desired)
    old["WindowedResolution"], after[graphics] = change_json(
        before[graphics], rb'"WindowedResolution"\s*:\s*(\d+)',
        lambda data: data["WindowedResolution"], index)
    old["100002"], after[common] = change_json(
        before[common], rb'"100002"\s*:\s*\{\s*"value"\s*:\s*(\d+)\s*\}',
        local_mode, mode)
    if before == after:
        print("三份配置已符合目标，无需修改。")
        return
    # Store only display values. Common.json also contains unrelated login data.
    backups.mkdir(parents=True, exist_ok=True)
    backup = backups / ("display-before-" + uuid.uuid4().hex + ".json")
    with backup.open("x", encoding="utf8") as out:
        json.dump(old, out, indent=2)
    if json.loads(backup.read_bytes()) != old:
        raise ValueError("备份校验失败，已取消。")
    print("原显示参数备份", backup)
    written = []
    try:
        for p in paths:
            if before[p] != after[p]:
                pc.check_stopped()
                checked_replace(p, before[p], after[p])
                written.append(p)
        if any(p.read_bytes() != after[p] for p in paths):
            raise ValueError("显示设置校验失败。")
    except BaseException:
        for p in reversed(written):
            if p.read_bytes() == after[p]:
                checked_replace(p, after[p], before[p])
        raise
    print("三份显示配置已校验。")


def apply_profile(ini, name):
    # Display indices depend on the installation. Keep them out of source control.
    path = pc.BACKUPS / "profiles.json"
    if not path.is_file():
        raise ValueError(f"缺少本机窗口参数 {path}，未修改配置。可选 2 临时调整。")
    profile = json.loads(path.read_bytes())[name]
    settings = profile["ini"]
    mode = profile["100002"]
    index = profile["WindowedResolution"]
    if (settings.keys() != pc.WINDOWED_1080P.keys()
            or any(type(n) is not int or n < 0 for n in settings.values())
            or type(index) is not int or index < 0
            or type(mode) is not int or mode not in (1, 2)
            or mode != settings["FullscreenMode"]
            or (name == "windowed" and settings != pc.WINDOWED_1080P)):
        raise ValueError("本机窗口参数异常，未修改配置。")
    save(ini, settings, pc.BACKUPS, mode=mode, index=index)


def ready(desktop, exe, timeout=180):
    """Wait through splash screens and the client's startup mode reset."""
    start = steady = time.monotonic()
    last = None
    while time.monotonic() - start < timeout:
        w = desktop.locate(exe)
        now = time.monotonic()
        if w != last:
            steady, last = now, w
        if (w and w.size[0] >= 1024 and w.size[1] >= 600
                and not desktop.u.IsIconic(w.hwnd) and now-steady >= 7):
            return w
        time.sleep(0.5)
    raise ValueError("等待超时。请确认国服已打开、未最小化，且工具与游戏权限相同。")


def fit(desktop, exe):
    u = desktop.u
    w = desktop.locate(exe)
    if not w:
        raise ValueError("没找到游戏主窗口，请等待游戏加载完成。")
    u.IsZoomed.argtypes = [wt.HWND]
    if u.IsIconic(w.hwnd) or u.IsZoomed(w.hwnd):
        raise ValueError("窗口已最小化或最大化，请先还原。")
    print("当前客户区", w.size)
    if w.framed and w.size == TARGET:
        return
    rect = wt.RECT()
    u.GetWindowRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT)]
    u.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
    u.MonitorFromWindow.restype = wt.HANDLE

    class Monitor(ct.Structure):
        _fields_ = [("size", wt.DWORD), ("screen", wt.RECT),
                    ("work", wt.RECT), ("flags", wt.DWORD)]

    u.GetMonitorInfoW.argtypes = [wt.HANDLE, ct.POINTER(Monitor)]
    info = Monitor(ct.sizeof(Monitor))
    if not (u.GetWindowRect(w.hwnd, ct.byref(rect)) and
            u.GetMonitorInfoW(u.MonitorFromWindow(w.hwnd, 2), ct.byref(info))):
        raise ct.WinError(ct.get_last_error())
    width = 1920 + rect.right - rect.left - w.size[0]
    height = 1080 + rect.bottom - rect.top - w.size[1]
    if not w.framed:
        style = u.GetWindowLongW(w.hwnd, -16) & 0xffffffff
        exstyle = u.GetWindowLongW(w.hwnd, -20) & 0xffffffff
        # Only a top-level, non-tool game popup. Leave child windows alone.
        if (style & 0xc0000000) != 0x80000000 or exstyle & 0x80:
            raise ValueError("未确认是无边框游戏主窗口，已跳过。")
        framed = (style & ~0x80000000) | 0x00cf0000
        u.GetDpiForWindow.argtypes = [wt.HWND]
        dpi = u.GetDpiForWindow(w.hwnd)
        u.AdjustWindowRectExForDpi.argtypes = [ct.POINTER(wt.RECT), wt.DWORD,
                                               wt.BOOL, wt.DWORD, wt.UINT]
        frame = wt.RECT(0, 0, *TARGET)
        if not dpi or not u.AdjustWindowRectExForDpi(ct.byref(frame), framed, False, exstyle, dpi):
            raise ct.WinError(ct.get_last_error())
        width, height = frame.right-frame.left, frame.bottom-frame.top
        u.SetWindowLongW.argtypes = [wt.HWND, ct.c_int, wt.LONG]

    def set_style(value):
        ct.set_last_error(0)
        if not u.SetWindowLongW(w.hwnd, -16, value) and ct.get_last_error():
            raise ct.WinError(ct.get_last_error())
    area = info.work
    dx, dy = area.right - area.left - width, area.bottom - area.top - height
    if min(dx, dy) < 0:
        raise ValueError("显示器可用区域放不下带边框的 1080p 窗口。")
    u.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ct.c_int, ct.c_int,
                               ct.c_int, ct.c_int, wt.UINT]
    if desktop.locate(exe) != w:
        raise ValueError("窗口刚刚发生变化，请重试。")
    # SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_ASYNCWINDOWPOS
    if not w.framed:
        set_style(framed)
    try:
        if not u.SetWindowPos(w.hwnd, None, area.left + dx//2, area.top + dy//2,
                              width, height, 0x4034):
            raise ct.WinError(ct.get_last_error())
        time.sleep(1.5)
        new = desktop.locate(exe)
        if not new or (new.pid, new.hwnd) != (w.pid, w.hwnd) or not new.framed or new.size != TARGET:
            raise ValueError("游戏没有接受 1080p 普通窗口，已尝试恢复。")
    except BaseException:
        old = desktop.read(w.hwnd)
        if old and old.pid == w.pid and desktop.executable(w.pid) == exe:
            if not w.framed:
                set_style(style)
            u.SetWindowPos(w.hwnd, None, rect.left, rect.top,
                           rect.right - rect.left, rect.bottom - rect.top, 0x4034)
        raise


def watch(desktop, exe):
    print("等待国服窗口稳定，请通过官方启动器打开游戏。最多等 3 分钟，Ctrl+C 取消。")
    w = ready(desktop, exe)
    for attempt in range(3):
        if desktop.locate(exe) != w:
            raise ValueError("窗口刚刚变化，请重试。")
        fit(desktop, exe)
        print("正在复查 20 秒，请保持游戏窗口打开。")
        for _ in range(20):
            time.sleep(1)
            current = desktop.locate(exe)
            if not current or current.pid != w.pid or desktop.u.IsIconic(current.hwnd):
                raise ValueError("原窗口已关闭或最小化，停止调整。")
            if not current.framed or current.size != TARGET:
                print("检测到窗口回退", current.size)
                if attempt < 2:
                    current = ready(desktop, exe, 30)
                    if current.pid != w.pid:
                        raise ValueError("客户端已重启，停止调整。")
                    w = current
                break
        else:
            print("已连续确认 20 秒，普通窗口客户区为 1920 × 1080。本次生效，工具即将退出。")
            return
    raise ValueError("客户端多次覆盖窗口，已停止重试。请在游戏中切为窗口后再试。")


def watch_game(ini):
    from msa.pc import SHIPPING
    from msa.pc_window import Desktop

    root = ini.parents[len(pc.INI.parts) - 1]
    watch(Desktop(), root / SHIPPING)


def main():
    ini = pc.find_settings()
    if sys.argv[1:] == ["--watch"]:
        return watch_game(ini)
    settings, _ = pc.display_settings(ini.read_bytes())
    mode = {0: "全屏", 1: "无边框全屏", 2: "普通窗口"}.get(settings["FullscreenMode"], "未知")
    print("白银之城 · 国服    已保存", mode, settings["ResolutionSizeX"], "×", settings["ResolutionSizeY"])
    print("1  游戏已退出    恢复本机 1080p 普通窗口（同步三份配置）")
    print("2  启动前或启动后    临时调整窗口并复查，需与游戏权限相同")
    print("3  游戏已退出    恢复最初的无边框全屏显示设置")
    choice = input("输入数字后回车，直接回车退出  ").strip()
    if choice in ("1", "3"):
        apply_profile(ini, "windowed" if choice == "1" else "original")
    elif choice == "2":
        watch_game(ini)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("操作未完成。", exc)
        sys.exit(1)
