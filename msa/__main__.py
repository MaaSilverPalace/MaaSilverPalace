"""One JSON request per worker. Exit or loss of the parent cancels the worker."""

import base64
import io
import json
import os
import sys
import threading
from dataclasses import asdict
from datetime import datetime
from functools import cache

from PIL import Image

from msa import diagnostics
from msa.adb import Android, DeviceError, FocusLost, discover
from msa.capabilities import pc_request, pc_status
from msa.flow import Runner, TaskOptions, Timing, paced_delay, plan
from msa.ledger import Ledger, control, exclusive
from msa.pipeline import Stopped, is_stopped, request_stop, run_pipeline
from msa.pipeline.runtime import clear_engine_cache
from msa.practice import Practice
from msa.probes import HomeMonitor
from msa.states import Journal, State, identify, inactive
from msa.viewport import ScreenDevice, Viewport
from msa.vision import ICONS, USER, Vision, save_icon

cancel = threading.Event()


def wait(seconds=0):
    if cancel.wait(seconds):
        raise Stopped()


def emit(kind, **data):
    try:
        print(json.dumps(dict(event=kind, **data), ensure_ascii=False), flush=True)
    except OSError:
        if not cancel.is_set():
            raise


def preview(image: Image.Image, *, pc=False):
    viewport = Viewport.detect(image, pc=pc)
    if viewport:
        image = viewport.image(image)
    result = (Vision(pc=True) if pc else Vision()).read(image)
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
        icons=[h.icon for h in result.hits if h.template_match],
    )


def _run_request(runner, request):
    return run_pipeline(runner, request, root=USER)


def track(device, data):
    monitoring = data["op"] == "watch"
    timing = Timing.parse(data.get("timing"))
    options = TaskOptions.parse(data.get("options"))
    source = {
        "watch": "只读监测",
        "pc_probe": "PC 国服探测",
        "growth": "培养目标",
        "practice": "战斗工具",
        "locate": "纪事定位",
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
        if kind in ("growth", "warrant"):
            fields.update(
                serial=data["serial"], at=datetime.now().isoformat(timespec="seconds")
            )
        emit(kind, **fields)

    try:
        pc = getattr(device, "is_pc", False) is True
        if pc != data["serial"].startswith("pc-cn-"):
            raise DeviceError("当前控制器与所选设备不匹配，已停止运行")
        partial = False
        if pc and data["op"] in ("run", "practice"):
            status = pc_status(USER)
            emit("pc_capabilities", **status)
            planned = pc_request(data, options, emit, ready=status["battleReady"])
            if planned is None:
                reason = "任务已跳过"
                return "skip"
            partial = planned is not data
            data = planned

        @cache
        def load_vision():
            return Vision(pc=True) if pc else Vision()

        if pc and data["op"] == "run" and data.get("pcDisplay") is not None:
            from msa.pc_display import DisplayPlan

            display = DisplayPlan.parse(data["pcDisplay"])
            device.display_plan = DisplayPlan(
                start=display.start if data.get("autoLaunch") is True else "keep",
                exit=display.exit if data.get("closeAfterRun") is True else "keep",
            )
        auto_launch = data.get("autoLaunch", data["op"] != "activity") is True
        if data["op"] == "activity":
            from msa.pipeline.handlers_activity import clearing_coffee

            auto_launch = auto_launch and clearing_coffee(data)
        if pc and not monitoring:
            # Use the user's launch gesture before loading the OCR models.
            # A cold launcher may need vision before the game appears.
            device.startup_timeout = max(10, min(120, int(data.get("timeout", 90))))
            try:
                device.prepare(
                    load_vision,
                    auto_launch and data["op"] in ("run", "pc_probe", "activity"),
                )
            except (DeviceError, Stopped) as exc:
                if data["op"] != "run":
                    raise
                # Enter_Start has not fired yet. Report only a terminal event
                # here so successful launches still have one normal start.
                stopped = is_stopped(exc)
                status = "stopped" if stopped else "failed"
                reason = "准备 PC 游戏时已停止" if stopped else str(exc)
                if not stopped:
                    diagnostics.exception(exc, "PC 游戏启动失败")
                emit("task", task="enter", status=status, message=reason)
                return status
        vision = load_vision()
        if (pc and data["op"] == "run" and "battle" in data.get("tasks", ())
                and "battle_prize" not in vision.templates):
            planned = pc_request(data, options, emit, ready=False)
            if planned is None:
                reason = "任务已跳过"
                return "skip"
            partial = partial or planned is not data
            data = planned
        if vision.backend == "fast":
            emit("log", message="图像识别 · DirectML 快速模式")
        elif vision.fallback:
            emit(
                "log",
                message=f"快速模式不可用，已切回 MaaFramework · {vision.fallback}",
            )
        if not pc and data.get("fastCapture", True) is True:
            device.prefer_mumu(reuse_focus=True)
        device = ScreenDevice(device)
        if data["op"] == "pc_probe":
            # The launcher can start the client. Never call Runner.enter or
            # send input to the game during recognition of the first page.
            for _ in range(35):
                wait(0.6)
                state = identify(vision.read(device.screenshot()))
                report(state)
                if state.key not in ("unknown", "black", "world_loading"):
                    reason = "已核实 PC 窗口与画面"
                    emit("log", message=reason + " · " + state.summary)
                    return "done"
            reason = "PC 截图正常，尚未识别出稳定页面"
            emit("error", message=reason)
            return "manual"
        if monitoring:
            home = HomeMonitor()
            while True:
                wait()
                try:
                    # screenshot() checks focus before and after each capture.
                    state = home.read(vision, device.screenshot())
                except FocusLost:
                    home.reset()
                    state = inactive(device)
                except DeviceError:
                    home.reset()
                    # A restart may interrupt the capture between the two focus checks.
                    state = State("interrupted", "画面中断，正在重新检测", "wait")
                wait()
                report(state)
                wait(1 if state.mode == "wait" else timing.monitor_seconds)
        runner = Runner(
            device,
            vision,
            notify,
            wait=lambda seconds=0: wait(paced_delay(seconds, runner.task, runner.last_state)),
            on_state=report,
            serial=data["serial"],
            auto_launch=auto_launch,
            restart_after_update=data.get("restartAfterUpdate", True),
            farm_revision=data.get("farmRevision"),
            timeout=data.get("timeout", 90),
            timing=timing,
            options=options,
        )
        runner.allow_weekly = data.get("allowWeekly") is True
        runner.farm_targets = data.get("farmTargets")
        runner.single_stage = data.get("singleStage")
        runner.accept_saved_plan = data.get("acceptSavedPlan") is True
        request = dict(data)
        if request["op"] == "practice":
            request["practice"] = Practice.parse(request.get("practice"))
            request.setdefault("intent", "lesson")
        elif request["op"] == "run" and "battle" in request.get("tasks", ()):
            request["battle"] = Practice.parse(request.get("battle"))
        outcome = _run_request(runner, request)
        if partial and outcome == "done":
            reason = "其余任务已完成，自动战斗已跳过"
            return "partial"
        reason = {
            "done": "任务完成", "manual": "需确认", "failed": "任务失败",
            "skip": "任务已跳过", "partial": "部分完成", "stopped": "停止任务",
        }[outcome]
        if data["op"] == "locate" and outcome == "done":
            reason = "已定位入口，未执行纪事"
        return outcome
    except Stopped:
        reason = "暂停监测" if monitoring else "停止任务"
        return "stopped"
    finally:
        device.close_focus_reader()
        # Write before exiting, even if the parent has closed the output pipe.
        final = journal.finish(reason)
        if final and not cancel.is_set():
            emit("observation", item=final)


def handle(data):
    command = data["op"]
    if command == "activity" and data.get("mode") != "run" and (
        data.get("mode") not in ("check", "archive")
        or not isinstance(data.get("mission"), dict) or not data["mission"].get("tab")
        or any(not isinstance(data.get(k), str) or not data[k].strip() for k in ("serial", "token"))
    ):
        raise ValueError("请从任务中心运行此任务或选择需要核对的原记录")
    # Never reinterpret the retired 30-point request as a full farming plan.
    if command == "run" and (
        data.get("intent") == "daily_single" or data.get("dailyStage") is not None
    ):
        raise ValueError("旧版单局日常已停用，请在体力计划中确认刷本设置。")
    if (
        command == "run"
        and "sign" in (data.get("tasks") or ())
        and not plan(data["tasks"], TaskOptions.parse(data.get("options")))
    ):
        return "done"
    if command == "pc_display":
        from msa.pc import scan

        # Older desktops may still send apply=true. Detection is read-only.
        return scan(emit, wait)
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
        preview(image, pc=data.get("pc") is True)
        return "done"
    if command == "calibrate":
        key = data["key"]
        image = Image.open(
            io.BytesIO(base64.b64decode(data["png"], validate=True))
        ).convert("RGB")
        pc = data.get("pc") is True
        viewport = Viewport.detect(image, pc=pc)
        if not viewport:
            raise ValueError("请在 16:9 或 21:9 游戏画面中标定图标" if pc else "请在横屏 16:9 游戏画面中标定图标")
        save_icon(viewport.image(image), key, viewport.rect(data["box"]), pc=pc)
        if pc:
            emit("pc_capabilities", **pc_status(USER))
        emit("log", message="已保存本机模板 · " + ICONS[key])
        preview(image, pc=pc)
        return "done"
    pc = data["serial"].startswith("pc-cn-")
    if "pc" in data and data["pc"] is not pc:
        raise DeviceError("请求的平台和所选设备不匹配，请重新连接")
    if pc:
        from msa.pc import PCDevice

        device = PCDevice(data["serial"], wait, emit)
    else:
        device = Android(data["serial"], wait)
        device.capture_log = lambda message: emit("log", message=message)
    if command == "pc_restore_display":
        if not pc:
            raise ValueError("仅 PC 国服支持恢复分辨率")
        from msa.pc_display import DisplayPlan

        with control(USER, data["serial"]):
            device.display_plan = DisplayPlan(exit="restore")
            device.change_display(closing=True)
            return "done"
    if command == "pc_probe":
        if not pc:
            raise ValueError("启动探测仅用于 PC 国服")
        with control(USER, data["serial"]):
            return track(device, data)
    if command == "watch":
        return track(device, data)
    info = device.info()
    emit("info", **info)
    if command == "info":
        return "done"
    if not info["version"]:
        raise DeviceError("未检测到《白银之城》安卓国服，请先安装。")
    if command == "preview":
        if pc:
            with control(USER, data["serial"]):
                try:
                    device.prepare(None, False)
                    preview(device.screenshot(), pc=True)
                finally:
                    device.close_focus_reader()
        else:
            if data.get("fastCapture", True) is True:
                device.prefer_mumu()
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
        peek.argtypes = [
            wintypes.HANDLE,
            wintypes.LPVOID,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD),
        ]
        peek.restype = wintypes.BOOL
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
    request_stop()


def watch_pc_stop():
    import ctypes

    pressed = ctypes.WinDLL("user32").GetAsyncKeyState
    pressed.argtypes = [ctypes.c_int]
    pressed.restype = ctypes.c_short
    _watch_f10(pressed)


def _watch_f10(pressed):
    # Ignore stale presses before this request, but honor an already held key.
    # The recent-press bit is best effort: a short tap can fall between polls
    # and another reader can consume it. Keep checking the down bit as well.
    mask = 0x8000
    while not cancel.is_set():
        if pressed(0x79) & mask:
            cancel.set()
            request_stop()
            return
        mask = 0x8001
        if cancel.wait(0.015):
            return


def main():
    if "--automas-bridge" in sys.argv[1:]:
        from msa.automas import bridge_main

        return bridge_main(sys.argv[1:])
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        message = json.loads(sys.stdin.readline())
        diagnostics.record_request(message)
        if os.name == "nt" and (
            message.get("op") == "pc_display"
            or str(message.get("serial", "")).startswith("pc-cn-")
            and message.get("op") not in ("watch", "info")
        ):
            threading.Thread(target=watch_pc_stop, daemon=True).start()
        if os.environ.get("MSA_PIPE") == "1":
            threading.Thread(target=watch_parent, daemon=True).start()
        status = handle(message)
    except Stopped:
        status = "stopped"
    except (TypeError, ValueError, OSError, RuntimeError, KeyError) as exc:
        if is_stopped(exc):
            status = "stopped"
        else:
            diagnostics.exception(exc, "请求失败")
            emit("error", message=str(exc))
            status = "failed"
    except Exception as exc:  # noqa: BLE001 - the process boundary must always emit a final status
        diagnostics.exception(exc, "未预期异常")
        emit("error", message=f"执行器异常 · {type(exc).__name__}，请检查运行环境。")
        status = "failed"
    finally:
        cancel.set()
        clear_engine_cache()
    try:
        emit("end", status=status)
    except OSError:
        pass
    return 1 if status in ("manual", "failed") else 0


if __name__ == "__main__":
    sys.exit(main())
