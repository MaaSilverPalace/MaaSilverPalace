"""One JSON request per worker. Exit or loss of the parent cancels the worker."""

import base64
import io
import json
import os
import sys
import threading
from dataclasses import asdict
from datetime import datetime

from PIL import Image

from msa import jobs
from msa.adb import Android, DeviceError, discover
from msa.flow import Manual, Runner, TaskOptions, Timing
from msa.growth import scan_growth
from msa.ledger import Ledger, control, exclusive
from msa.mission import locate
from msa.practice import Practice
from msa.states import Journal, State, identify, inactive
from msa.viewport import ScreenDevice, Viewport
from msa.vision import ICONS, USER, Vision, save_icon

cancel = threading.Event()


class Stopped(Exception):
    pass


def wait(seconds=0):
    if cancel.wait(seconds):
        raise Stopped()


def emit(kind, **data):
    print(json.dumps(dict(event=kind, **data), ensure_ascii=False), flush=True)


def preview(image: Image.Image):
    viewport = Viewport.detect(image)
    if viewport:
        image = viewport.image(image)
    result = Vision().read(image)
    state = identify(result)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    # Ship only geometry and scene names to the UI. OCR strings may contain private data.
    boxes = [list(h.box) for h in result.hits]
    emit(
        "frame",
        png=base64.b64encode(buffer.getvalue()).decode("ascii"),
        width=image.width,
        height=image.height,
        scene=state.label,
        message=state.summary,
        boxes=boxes,
        icons=[h.icon for h in result.hits if h.icon],
    )


def track(device, data):
    monitoring = data["op"] == "watch"
    timing = Timing.parse(data.get("timing"))
    options = TaskOptions.parse(data.get("options"))
    source = {
        "watch": "只读监测",
        "growth": "培养目标",
        "practice": "战斗工具",
        "locate": "纪事定位",
        "activity": "纪事执行",
    }
    journal = Journal(data["serial"], source.get(data["op"], "日常任务"))
    reason = "异常中断"

    def report(state):
        for item in journal.observe(state):
            emit("observation", item=item)
        emit(
            "state",
            message=state.summary,
            seconds=int(journal.clock() - journal.began),
            **asdict(state),
        )

    def notify(kind, **fields):
        if kind == "free_receipt":
            from msa.free_rewards import record

            with exclusive(USER):
                record(Ledger(data["serial"], emit), **fields)
            return
        if kind == "warrant":
            with exclusive(USER):
                Ledger(data["serial"], emit).reconcile(fields["items"])
        if kind in ("growth", "warrant"):
            fields.update(
                serial=data["serial"], at=datetime.now().isoformat(timespec="seconds")
            )
        emit(kind, **fields)

    try:
        vision = Vision()
        if vision.backend == "fast":
            emit("log", message="图像识别 · DirectML 快速模式")
        elif vision.fallback:
            emit("log", message=f"快速模式不可用，已切回 MaaFramework · {vision.fallback}")
        if data.get("fastCapture", True) is True:
            device.prefer_mumu()
        device = ScreenDevice(device)
        if monitoring:
            while True:
                wait()
                try:
                    if not device.foreground():
                        state = inactive(device)
                    else:
                        state = identify(vision.read(device.screenshot()))
                except DeviceError:
                    # A restart may interrupt the capture between the two focus checks.
                    state = State("interrupted", "画面中断，正在重新检测", "wait")
                wait()
                report(state)
                wait(1 if state.mode == "wait" else timing.monitor_seconds)
        runner = Runner(
            device,
            vision,
            notify,
            wait=wait,
            on_state=report,
            serial=data["serial"],
            auto_launch=data.get("autoLaunch", True),
            restart_after_update=data.get("restartAfterUpdate", True),
            farm_revision=data.get("farmRevision"),
            timeout=data.get("timeout", 90),
            timing=timing,
            options=options,
        )
        runner.allow_weekly = data.get("allowWeekly") is True
        runner.farm_targets = data.get("farmTargets")
        runner.daily_stage = data.get("dailyStage")
        runner.single_stage = data.get("singleStage")
        if data["op"] == "activity":
            try:
                outcome = jobs.run(runner, data)
            except Manual as exc:
                emit("error", message=str(exc))
                outcome = "manual"
        elif data["op"] in ("growth", "locate"):
            try:
                outcome = (
                    scan_growth(runner)
                    if data["op"] == "growth"
                    else locate(runner, data.get("mission"))
                )
            except Manual as exc:
                emit("error", message=str(exc))
                outcome = "manual"
        elif data["op"] == "practice":
            outcome = runner.practice(
                Practice.parse(data.get("practice")), data.get("intent", "lesson")
            )
        else:
            tasks = data["tasks"]
            battle = Practice.parse(data.get("battle")) if "battle" in tasks else None
            outcome = runner.run(tasks, battle=battle, intent=data.get("intent"))
        reason = {"done": "任务完成", "manual": "等待手动处理", "failed": "任务失败"}[
            outcome
        ]
        if data["op"] == "locate" and outcome == "done":
            reason = "已定位入口，未执行纪事"
        if data["op"] == "activity" and outcome == "done":
            reason = (
                "资源预览已生成"
                if data["mode"] == "preview"
                else "已归档未核实记录"
                if data["mode"] == "archive"
                else "资源记录已核对"
                if data.get("mission", {}).get("tab")
                in ("estate", "battle", "refill", "warrant", "level")
                else "咖啡工坊单局记录已更新"
                if data.get("mission", {}).get("tab") == "coffee"
                else "操作结束，进度以纪事为准"
            )
        return outcome
    except Stopped:
        reason = "暂停监测" if monitoring else "停止任务"
        return "stopped"
    finally:
        # Write before exiting, even if the parent has closed the output pipe.
        final = journal.finish(reason)
        if final and not cancel.is_set():
            emit("observation", item=final)


def handle(data):
    command = data["op"]
    if command in ("players", "boot"):
        from msa import startup

        return (
            startup.scan(data, emit)
            if command == "players"
            else startup.boot(data, emit, wait)
        )
    if command == "discover":
        items = discover(data.get("address", ""))
        emit("devices", items=items)
        return "done"
    if command == "inspect":
        image = Image.open(
            io.BytesIO(base64.b64decode(data["png"], validate=True))
        ).convert("RGB")
        preview(image)
        return "done"
    if command == "calibrate":
        key = data["key"]
        image = Image.open(
            io.BytesIO(base64.b64decode(data["png"], validate=True))
        ).convert("RGB")
        viewport = Viewport.detect(image)
        if not viewport:
            raise ValueError("请在横屏 16:9 游戏画面中标定图标")
        save_icon(viewport.image(image), key, viewport.rect(data["box"]))
        emit("log", message="已保存本机模板 · " + ICONS[key])
        preview(image)
        return "done"
    device = Android(data["serial"], wait)
    if command == "watch":
        return track(device, data)
    info = device.info()
    emit("info", **info)
    if command == "info":
        return "done"
    if not info["version"]:
        raise DeviceError("未检测到《白银之城》安卓国服，请先安装。")
    if command == "preview":
        preview(device.screenshot())
        return "done"
    if command in ("run", "practice", "growth", "locate", "activity"):
        with control(USER, data["serial"]):
            return track(device, data)
    raise ValueError("未知操作。")


def watch_parent():
    # The desktop keeps stdin open. If it dies, no further actions should be sent.
    if os.name == "nt":
        # A blocking CRT read locks stdin, which can also block native library
        # initialization and creation of adb subprocesses on Windows.
        import ctypes
        import msvcrt
        from ctypes import wintypes

        pipe = wintypes.HANDLE(msvcrt.get_osfhandle(0))
        peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
        available = wintypes.DWORD()
        while (
            peek(pipe, None, 0, None, ctypes.byref(available), None)
            and not available.value
        ):
            if cancel.wait(0.08):
                return
    else:
        try:
            os.read(0, 1)
        except OSError:
            pass
    cancel.set()


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        message = json.loads(sys.stdin.readline())
        if os.environ.get("MSA_PIPE") == "1" and message.get("op") in (
            "boot",
            "run",
            "watch",
            "practice",
            "growth",
            "locate",
            "activity",
        ):
            threading.Thread(target=watch_parent, daemon=True).start()
        status = handle(message)
    except Stopped:
        status = "stopped"
    except (TypeError, ValueError, OSError, RuntimeError, KeyError) as exc:
        emit("error", message=str(exc))
        status = "failed"
    except Exception as exc:  # noqa: BLE001 - the process boundary must always emit a final status
        emit("error", message=f"执行器异常 · {type(exc).__name__}，请检查运行环境。")
        status = "failed"
    emit("end", status=status)
    return 1 if status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
