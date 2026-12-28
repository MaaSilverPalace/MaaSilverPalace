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
    from msa.combat_modes import COMBAT_MODES
    from msa.dungeons import GROUP_BY_NAME, GROUPS
    from tools.pc_probe_battle import DEFAULT_TRIAL_STAGE, TRIAL_ROUNDS, TRIAL_STAGES

    cli = argparse.ArgumentParser(description="PC 国服实测与截图回放，F10 急停")
    cli.add_argument("--log", type=Path, help="本次新建的 UTF-8 日志")
    cli.add_argument("--data", type=Path, help="与桌面端共用的 user 目录")
    cli.add_argument("--vision", choices=("auto", "fast", "cpu", "directml"),
                     help="仅为本次进程选择识别后端，fast 对应默认打包版")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="只读检查窗口、分辨率、权限，无需 OCR")
    commands.add_parser("launch", help="从官方启动器进入游戏，沿用登录和月卡流程，不修改分辨率")
    check = commands.add_parser("check-stages", help="逐个点击历练卡片，核实地图或难度后返回，不传送、不挑战")
    targets = check.add_mutually_exclusive_group(required=True)
    targets.add_argument("--stage", action="append", choices=tuple(GROUP_BY_NAME))
    targets.add_argument("--group", choices=(*GROUPS, "all"))
    trial = commands.add_parser("trial", help="最高已解锁难度，逐局放弃奖励并退出，不补充精力")
    trial.add_argument("--stage", default=DEFAULT_TRIAL_STAGE, choices=TRIAL_STAGES)
    trial.add_argument("--rounds", type=int, choices=TRIAL_ROUNDS, default=1)
    trial.add_argument("--mode", choices=COMBAT_MODES,
                       help="仅本次覆盖战斗模式，默认沿用本机副本计划和战斗设置")
    find = commands.add_parser("find-card", help="仅在行装整顿列表查找目标卡，核实后停止，不点前往")
    find.add_argument("--stage", choices=tuple(GROUPS["equipment"]["stages"]), default="逃犯的计谋")
    find.add_argument("--mode", choices=("wheel", "drag", "auto"), default="auto")
    commands.add_parser("confirm-exit", help="仅确认放弃奖励并退出当前历练")
    commands.add_parser("reward-preview", help="战后寻路，核对奖励页后放弃奖励并退出")
    resume_trial = commands.add_parser("resume-trial", help="接续已击败目标的实测局，寻路后放弃奖励退出")
    resume_trial.add_argument("--stage", required=True, choices=TRIAL_STAGES)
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
    if (view.scene.startswith("coffee_") or any(
        h.text in ("暂停中", "结束经营") for h in view.hits
    )) and (step := exit_page(view)):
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
        area = Viewport.detect(frame, pc=True)
        if not area:
            raise ValueError(f"第 {index} 张截图未确认 16:9 或 21:9 游戏区域")
        log(f"#{index} {describe(vision.read(area.image(frame)))}")


def find_card(runner, name, mode):
    """Exercise catalogue navigation only. Never select a card or open its map."""
    from msa import combat_nav, screens
    from msa.dungeons import GROUPS, energy_cost
    from msa.flow import Manual
    from msa.states import identify
    from msa.ui_stability import near, stable_pair

    group = "equipment"
    order = tuple(GROUPS[group]["stages"])
    if name not in order or mode not in ("wheel", "drag", "auto"):
        raise ValueError("请指定行装整顿副本和有效的滚动方式")
    runner.task = "battle"
    runner.pc_scroll_mode = mode
    runner.log(f"行装整顿 · 查找「{name}」 · {mode} · 不点前往")

    def titles(view):
        visible = combat_nav._scroll_titles(view, order)
        return "、".join(f"{order[i]} x={x}" for i, (x, _) in visible) or "未读清标题"

    page = combat_nav.training(runner)
    if not page.pc or page.scene != "training" or screens.overlay(page):
        raise Manual("未确认 PC 历练目录，未切换列表")
    if identify(page).key != group:
        if not page.single(group):
            page = combat_nav.wait_for(
                runner, {"training", "growth", *GROUPS},
                check=lambda view: view.pc and not screens.overlay(view) and view.single(group),
            )
        if identify(page).key != group:
            runner.press(page, group, GROUPS[group]["label"])
            page = combat_nav.wait_for(runner, {group})

    runner.log("查找前 · " + titles(page))
    found = combat_nav._find_card(runner, page, name)

    def observe(index):
        view = found if not index else combat_nav.read(runner)
        if not view.pc or view.size != screens.BASE or screens.overlay(view):
            raise Manual("历练目录出现异常，已停止")
        state = identify(view).key
        if view.dark or view.transition or state in ("unknown", "training"):
            return None
        if state != group:
            raise Manual("已离开行装整顿列表，已停止")
        if button := combat_nav.card(view, name):
            return button.point, view

    pair = stable_pair(runner.wait, observe, lambda a, b: near(a[0], b[0], 8))
    if not pair:
        raise Manual(f"未连续确认「{name}」的标价和前往按钮，未点击")
    point, current = pair[1]
    runner.log("查找后 · " + titles(current))
    runner.log(f"已连续核实「{name}」 · 标价 {energy_cost(name)} · 前往 {point} · 未点击")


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
    if not window and args.command != "launch":
        raise RuntimeError("请先打开 PC 国服")
    if window:
        pc.require_input(desktop, window, "PC 国服")
    from msa import __main__ as worker
    from msa.flow import Runner
    from msa.ledger import control
    from msa.viewport import ScreenDevice
    from msa.vision import USER, Vision
    from tools.pc_probe_coffee import exit_peak, play_peak

    def emit(kind, **fields):
        if kind in ("log", "error", "state", "task", "result") and fields.get("message"):
            log(fields["message"])

    log("准备检测 · F10 停止")
    threading.Thread(target=worker.watch_pc_stop, daemon=True).start()
    try:
        if args.command in ("trial", "request"):
            worker.emit = emit
        if args.command == "trial":
            from tools.pc_probe_battle import play_trials

            play_trials(worker, serial, args.stage, args.rounds, log, mode=args.mode)
            return
        if args.command == "request":
            # Let the existing worker own locks, ledger and task authorization.
            status = worker.handle(request)
            log(f"执行器返回 {status}")
            if status != "done":
                raise RuntimeError("请求未完成")
            return
        with control(USER, serial):
            device = pc.PCDevice(serial, worker.wait, emit)
            try:
                vision = Vision(pc=True)
                if args.vision:
                    note = f" · 回退原因 {vision.fallback}" if vision.fallback else ""
                    log(f"识别后端 · {vision.backend}{note}")
                device.prepare(vision, args.command == "launch")
                runner = Runner(ScreenDevice(device), vision, emit, wait=worker.wait,
                                serial=serial, auto_launch=False)
                if args.command == "launch":
                    runner.task = "enter"
                    log(runner.enter("battle")[1])
                    return
                if args.command == "check-stages":
                    from tools.pc_probe_stages import check_stages

                    check_stages(runner, args.stage, args.group)
                    return
                if args.command == "find-card":
                    find_card(runner, args.stage, args.mode)
                    return
                if args.command == "confirm-exit":
                    from tools.pc_probe_battle import confirm_exit
                    confirm_exit(runner)
                    return
                if args.command == "resume-trial":
                    from msa.ledger import Ledger, exclusive
                    from tools.pc_probe_battle import resume_trial

                    with exclusive(USER):
                        resume_trial(runner, Ledger(serial, emit, USER), args.stage)
                    return
                if args.command == "reward-preview":
                    from msa import combat_nav
                    from tools.pc_probe_battle import (
                        DEFAULT_TRIAL_STAGE,
                        decline_reward,
                    )

                    runner.battle_name = DEFAULT_TRIAL_STAGE
                    combat_nav.follow(runner)
                    log("已打开确认页，未提交领取")
                    decline_reward(runner)
                    return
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
    # Parse before importing msa.vision, which resolves the user folder at import time.
    args = parser().parse_args()
    if args.data:
        os.environ["MSA_DATA"] = str(args.data.resolve(strict=True))
    if args.vision:
        os.environ["MSA_VISION_EP"] = args.vision
    started = time.monotonic()
    with args.log.open("x", encoding="utf-8") if args.log else nullcontext(sys.stdout) as out:
        def log(text):
            print(f"[{time.monotonic()-started:6.2f}s] {text}", file=out, flush=True)

        try:
            if args.vision:
                log(f"本次识别设置 · {args.vision}")
            run(args, log)
        except (OSError, ValueError, RuntimeError, ImportError, KeyError, TypeError) as exc:
            log(f"停止 · {exc}")
            return 1
        log("结束")
        return 0


if __name__ == "__main__":
    sys.exit(main())
