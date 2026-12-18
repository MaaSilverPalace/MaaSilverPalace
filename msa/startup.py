"""Wait for exactly one verified emulator. No game input or account changes."""

from __future__ import annotations

import time

from .adb import DeviceError, adb_path, execute
from .ledger import exclusive
from .players import (
    NAMES,
    QUERY_ERRORS,
    installed,
    inventory,
    serial_from,
    uninstall_entries,
)
from .states import Journal, State
from .vision import USER


def pc_launcher():
    for key, _, folder in uninstall_entries():
        if (
            key.lower() == "silverpalacelaunchercn"
            and (folder / "Launcher.exe").is_file()
        ):
            return str(folder / "Launcher.exe")
    return ""


def find_target(key):
    for player in installed():
        if not key.startswith(player.kind + "/"):
            continue
        try:
            matches = [m for m in player.machines() if player.key(m) == key]
        except QUERY_ERRORS:
            continue
        if len(matches) == 1:
            return player, matches[0]
    raise DeviceError("找不到所选模拟器实例，请刷新并重新选择。")


def ready(adb, serial):
    # Never use an implicit default transport, even when only one device is listed.
    if not serial or serial_from(serial) != serial:
        return False
    target = [adb, "-s", serial]
    if execute([*target, "get-state"], timeout=3, allow_fail=True) != "device":
        if not serial.startswith("127.0.0.1:"):
            return False
        execute([adb, "connect", serial], timeout=4, allow_fail=True)
    if (
        execute(
            [*target, "shell", "getprop", "sys.boot_completed"],
            timeout=4,
            allow_fail=True,
        )
        != "1"
    ):
        return False
    return execute(
        [*target, "shell", "pm", "path", "android"], timeout=4, allow_fail=True
    ).startswith("package:")


def ensure_player(key, report, wait, timeout=150, clock=time.monotonic, launch=True):
    if not isinstance(key, str) or not key:
        raise DeviceError("请选择模拟器实例")
    deadline = clock() + timeout
    report("detect", "核对模拟器实例")
    player, original = find_target(key)
    title = f"{NAMES[player.kind]} · {original.name}"
    adb = adb_path()
    process = None
    wait(0)
    if not original.running:
        if launch is not True:
            raise DeviceError("模拟器未启动，请刷新设备。")
        report("launch", "正在启动 " + title)
        process = player.launch(original)
    else:
        report("running", "已在运行 · " + title)
    expected = ""
    while clock() < deadline:
        wait(0)
        if process is not None and process.poll() not in (None, 0):
            raise DeviceError("模拟器启动命令失败，请检查安装和实例状态。")
        try:
            current = next((m for m in player.machines() if player.key(m) == key), None)
            if not current or not current.running:
                report("starting", "等待模拟器窗口 · " + title)
            else:
                if current.name != original.name:
                    raise DeviceError("实例名称已改变，请刷新后重新选择。")
                serial = player.address(current)
                if not serial:
                    report("port", "等待实例报告 ADB 地址")
                else:
                    if serial_from(serial) != serial or (
                        expected and expected != serial
                    ):
                        raise DeviceError("实例地址有变化，请重新检测。")
                    expected = serial
                    report("android", "等待安卓系统和应用服务 · " + serial)
                    try:
                        online = ready(adb, serial)
                    except DeviceError:
                        online = False
                    wait(0)
                    if online and clock() < deadline:
                        # Guard against the instance being replaced during connection.
                        rows = player.machines()
                        matches = [
                            m
                            for m in rows
                            if player.key(m) == key
                            and m.name == original.name
                            and m.running
                        ]
                        if len(matches) != 1 or player.address(matches[0]) != serial:
                            raise DeviceError("实例与 ADB 地址不再匹配，已停止。")
                        report("connected", "安卓系统已就绪 · " + serial)
                        return {"serial": serial, "name": current.name, "key": key}
        except QUERY_ERRORS:
            report("port", "等待多开管理器与 ADB 就绪")
        wait(min(1.5, max(0, deadline - clock())))
    raise DeviceError(
        f"{title} 在 {timeout} 秒内未就绪，请检查模拟器的本地 ADB 调试和实例状态。"
    )


def boot(data, emit, wait):
    key = data["key"]
    timeout = data.get("seconds", 150)
    if not isinstance(key, str) or type(timeout) != int or not 30 <= timeout <= 300:
        raise ValueError("模拟器启动参数无效")
    log = Journal(key, "模拟器启动")

    def report(code, label):
        state = State(
            "emulator_" + code, label, "ready" if code == "connected" else "wait"
        )
        previous = log.previous
        for item in log.observe(state):
            emit("observation", item=item)
        if previous != state:
            emit("boot", message=label)

    reason = "停止等待"
    try:
        with exclusive(USER / "startup"):
            item = ensure_player(
                key, report, wait, timeout, launch=data.get("launch") is True
            )
            wait(0)
            emit("connected", **item)
            reason = "设备就绪"
    except DeviceError as exc:
        reason = str(exc)
        raise
    finally:
        last = log.finish(reason)
        if last:
            try:
                emit("observation", item=last)
            except OSError:
                pass
    return "done"


def scan(data, emit):
    if data.get("pc"):
        emit("pc", path=pc_launcher())
    else:
        emit("players", items=inventory(lambda label: emit("log", message=label)))
    return "done"
