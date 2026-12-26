"""PC diagnostics and explicitly requested tests. Run python -m tools.pc_probe -h."""

import argparse
import json
import os
import sys
import threading
import time
from contextlib import nullcontext
from pathlib import Path


def positive(value):
    if not value.isdecimal() or not 0 < int(value) <= 99999:
        raise argparse.ArgumentTypeError("需要正整数")
    return int(value)


def parser():
    cli = argparse.ArgumentParser(description="PC 国服实测与截图回放，F10 急停")
    cli.add_argument("--log", type=Path, help="本次新建的 UTF-8 日志")
    cli.add_argument("--data", type=Path, help="与桌面端共用的 user 目录")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="只读检查窗口、分辨率、权限，无需 OCR")
    observe = commands.add_parser("observe", help="激活已有窗口并识别，不发送游戏输入")
    observe.add_argument("--frames", type=positive, default=1)
    replay = commands.add_parser("replay", help="离线识别一组本机截图，不连接游戏")
    replay.add_argument("files", nargs="+", type=Path)
    peak = commands.add_parser("peak", help="从峰值营业页开一局，提前结算，不领奖")
    target = peak.add_mutually_exclusive_group(required=True)
    target.add_argument("--points", type=positive)
    target.add_argument("--orders", type=positive)
    resume = commands.add_parser("peak-exit", help="仅从暂停或结算页继续，核对本局分数及订单数")
    resume.add_argument("--revenue", type=positive, required=True)
    resume.add_argument("--orders", type=positive, required=True)
    request = commands.add_parser("request", help="核实 PC 执行器任务 JSON，默认仅预览请求")
    request.add_argument("file", type=Path)
    request.add_argument("--execute", action="store_true", help="实际执行请求，可能消耗资源")
    return cli


def task_request(path, serial):
    request = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(request, dict) or request.get("op") not in (
        "run", "practice", "growth", "locate", "activity",
    ):
        raise ValueError("仅支持队列、战斗工具、培养和纪事请求")
    if request.get("pc", True) is not True or request.get("serial", serial) != serial:
        raise ValueError("请求与本机 PC 国服不符")
    if any(request.get(key) for key in ("autoLaunch", "closeAfterRun", "pcDisplay")):
        raise ValueError("实测工具仅连接已启动的游戏，不自动开关游戏或修改分辨率")
    return dict(request, pc=True, serial=serial, autoLaunch=False, restartAfterUpdate=False)


def describe(view):
    from msa.states import identify
    from tools.pc_probe_coffee import exit_page

    state = identify(view)
    text = f"{view.scene} · {state.summary}"
    # The pause and exit dialogs are not normal task scenes.
    if view.scene.startswith("coffee_") or any(
        h.text in ("暂停中", "结束经营") for h in view.hits
    ):
        if step := exit_page(view):
            text += f" · {step.action} {step.values}"
    return text


def replay(files, log):
    from PIL import Image
    from msa.viewport import Viewport
    from msa.vision import Vision

    vision = Vision(pc=True)
    for index, path in enumerate(files, 1):
        with Image.open(path) as source:
            frame = source.convert("RGB")
        # 1080p client with the Windows border and title bar, for offline captures only.
        if frame.size == (1922, 1112):
            frame = frame.crop((1, 31, 1921, 1111))
        area = Viewport.detect(frame)
        if not area:
            raise ValueError(f"第 {index} 张截图未确认 16:9 游戏区域")
        log(f"#{index} {describe(vision.read(area.image(frame)))}")


def run(args, log):
    if args.command == "replay":
        replay(args.files, log)
        return
    if sys.platform != "win32":
        raise ValueError("PC 实测需要 Windows")
    from msa import pc
    from msa.pc_window import Desktop

    root, _ = pc.install()
    serial = pc.identity(root)
    desktop = Desktop()
    window = desktop.locate(root / pc.SHIPPING)
    if args.command == "status":
        mode, size = pc.status(window)
        log(f"PC 国服 · {mode} · {size}")
        if window:
            log(f"前台 {desktop.focused(window)} · 游戏提权 {desktop.elevated(window.pid)}"
                f" · 工具提权 {desktop.elevated(os.getpid())}")
        return
    if args.command == "request":
        request = task_request(args.file, serial)
        log(f"请求 {request['op']} · 任务 {request.get('tasks', [])}")
        if not args.execute:
            log("只预览，未执行")
            return
    if not window:
        raise RuntimeError("请先打开 PC 国服")
    pc.require_input(desktop, window, "PC 国服")
    from msa import __main__ as worker
    from msa.flow import Runner
    from msa.ledger import control
    from msa.viewport import ScreenDevice
    from msa.vision import USER, Vision
    from tools.pc_probe_coffee import exit_peak, play_peak

    def emit(kind, **fields):
        if kind in ("log", "error", "state") and fields.get("message"):
            log(fields["message"])

    log("准备检测 · F10 停止")
    threading.Thread(target=worker.watch_pc_stop, daemon=True).start()
    try:
        if args.command == "request":
            # Let the existing worker own locks, ledger and task authorization.
            worker.emit = emit
            status = worker.handle(request)
            log(f"执行器返回 {status}")
            if status != "done":
                raise RuntimeError("请求未完成")
            return
        with control(USER, serial):
            device = pc.PCDevice(serial, worker.wait, emit)
            try:
                vision = Vision(pc=True)
                device.prepare(vision, False)
                runner = Runner(ScreenDevice(device), vision, emit, wait=worker.wait,
                                serial=serial, auto_launch=False)
                if args.command == "observe":
                    for _ in range(args.frames):
                        worker.wait()
                        log(describe(vision.read(runner.device.screenshot())))
                elif args.command == "peak":
                    play_peak(runner, points=args.points, orders=args.orders)
                elif args.command == "peak-exit":
                    exit_peak(runner, revenue=args.revenue, orders=args.orders, resume=True)
            finally:
                device.close_focus_reader()
    except worker.Stopped:
        raise RuntimeError("已按 F10 停止") from None
    finally:
        worker.cancel.set()


def main():
    # Parse before importing msa: user-folder locations are resolved at import time.
    args = parser().parse_args()
    if args.data:
        os.environ["MSA_DATA"] = str(args.data.resolve(strict=True))
    started = time.monotonic()
    with args.log.open("x", encoding="utf-8") if args.log else nullcontext(sys.stdout) as out:
        def log(text):
            print(f"[{time.monotonic()-started:6.2f}s] {text}", file=out, flush=True)

        try:
            run(args, log)
        except (OSError, ValueError, RuntimeError, ImportError, KeyError, TypeError) as exc:
            log(f"停止 · {exc}")
            return 1
        log("结束")
        return 0


if __name__ == "__main__":
    sys.exit(main())
